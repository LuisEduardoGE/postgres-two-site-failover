"""Flood a data centre on your laptop and see whether Postgres fails over.

    python lab.py demo two-sites      # flood site 1: the replica refuses to take over
    python lab.py demo three-sites    # same flood, one vote moved: it takes over
    python lab.py demo link-cut       # nothing breaks, and a healthy primary steps down

Step by step: up, status, flood, cut-link, down, each followed by a layout.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parent
LAYOUTS = ("two-sites", "three-sites")

# How long the two-site replica is watched before we say "it never took over".
# Patroni's leader lock expires after 30 seconds, so this is three times that.
HOLD_SECONDS = 90


class LabError(RuntimeError):
    """Something a reader can act on: the message is the whole story."""


def docker(*args: str, timeout: float = 600) -> str:
    try:
        process = subprocess.Popen(
            ["docker", *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        raise LabError("Docker is not installed, or not on the PATH.") from None
    try:
        out, err = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        stop(process)
        raise LabError(f"No answer after {timeout:.0f} s: docker {' '.join(args)}") from None
    if process.returncode:
        raise LabError(err.strip() or out.strip())
    return out.strip()


def stop(process: subprocess.Popen) -> None:
    """On Windows, "docker compose" is a child of docker.exe and outlives it unless told to go."""
    if sys.platform == "win32":
        tree = ["taskkill", "/F", "/T", "/PID", str(process.pid)]
        subprocess.run(tree, capture_output=True, check=False)
    process.kill()
    process.communicate()


def check_docker() -> None:
    try:
        docker("version", timeout=30)
    except LabError as error:
        if "not installed" in str(error):
            raise
        raise LabError("Docker is not answering. Start Docker and try again.") from None


class Lab:
    def __init__(self, layout: str, project: str | None = None):
        self.layout = layout
        self.project = project or f"tsf-{layout}"

    def compose(self, *args: str, timeout: float = 600) -> str:
        return docker(
            "compose",
            *("--project-name", self.project),
            *("--file", str(ROOT / "compose.yaml")),
            *("--file", str(ROOT / f"compose.{self.layout}.yaml")),
            *args,
            timeout=timeout,
        )

    # The cluster

    def sites(self) -> dict[str, list[str]]:
        services = json.loads(self.compose("config", "--format", "json"))["services"]
        found: dict[str, list[str]] = {}
        for name, service in sorted(services.items()):
            for network in service["networks"]:
                if network.startswith("site"):
                    found.setdefault(network, []).append(name)
        return dict(sorted(found.items()))

    def running(self) -> list[str]:
        return sorted(self.compose("ps", "--services", "--status", "running").split())

    def up(self) -> None:
        """A clean cluster: pg1 is the primary, pg2 its synchronous standby."""
        self.down()
        self.compose("up", "--detach", "--build", "etcd1", "etcd2", "etcd3", "pg1")
        self.wait_until("pg1 to become the primary", lambda: self.is_primary("pg1"), 120)
        self.compose("up", "--detach", "pg2")
        self.wait_until("pg2 to be in sync", lambda: self.sync_standby("pg1") == "pg2", 120)
        self.sql("pg1", "CREATE TABLE ledger (id serial PRIMARY KEY, note text)")

    def down(self) -> None:
        self.compose("down", "--volumes", "--remove-orphans", "--timeout", "2")

    def ready(self) -> bool:
        """Two healthy Postgres servers, and a replica on record as safe to promote."""
        return {"pg1", "pg2"} <= set(self.running()) and self.sync_standby("pg1") != ""

    def start(self, service: str) -> None:
        self.compose("start", service)

    # The failures

    def flood(self) -> None:
        """Site 1 is gone: everything in it stops at once, with no goodbye."""
        self.compose("kill", *self.sites()["site1"])

    def cut_link(self) -> None:
        """Every server keeps running, but site 2 is on its own."""
        for service in self.sites()["site2"]:
            container = self.compose("ps", "--quiet", service)
            try:
                docker("network", "disconnect", f"{self.project}_link", container)
            except LabError as error:
                if "is not connected" in str(error):
                    raise LabError("The link is already cut.") from None
                raise

    def switchover(self, to: str) -> None:
        self.patronictl("pg1", "switchover", "--candidate", to, "--force")
        other = "pg1" if to == "pg2" else "pg2"
        self.wait_until(f"{to} to become the primary", lambda: self.is_primary(to), 120)
        self.wait_until(f"{other} to be in sync", lambda: self.sync_standby(to) == other, 120)

    # What the servers say

    def sql(self, node: str, query: str) -> str:
        return self.compose(
            *("exec", "-T", node, "psql", "-U", "postgres", "-qAtX"),
            *("-v", "ON_ERROR_STOP=1", "-c", query),
            timeout=20,
        )

    def patronictl(self, node: str, *args: str) -> str:
        config = ("-c", "/etc/patroni.yml")
        return self.compose("exec", "-T", node, "patronictl", *config, *args, timeout=60)

    def state(self, node: str) -> str:
        try:
            in_recovery = self.sql(node, "SELECT pg_is_in_recovery()")
        except LabError:
            return "no answer"
        return {"f": "primary", "t": "read-only"}[in_recovery]

    def is_primary(self, node: str) -> bool:
        return self.state(node) == "primary"

    def sync_standby(self, primary: str) -> str:
        """The replica Patroni has on record, in etcd, as safe to promote.

        Postgres reports "sync" a second or two before Patroni writes that record. A flood in
        between leaves a replica that may not be promoted in any layout.
        """
        try:
            members = json.loads(self.patronictl(primary, "list", "--format", "json"))
        except LabError:
            return ""
        return "".join(m["Member"] for m in members if m["Role"] == "Sync Standby")

    def has_majority(self, vote: str) -> bool:
        """Can this etcd node still reach more than half of the votes?"""
        try:
            self.compose("exec", "-T", vote, "etcdctl", "--command-timeout=3s", "get", "/")
        except LabError:
            return False
        return True

    def save(self, node: str, note: str) -> None:
        self.sql(node, f"INSERT INTO ledger (note) VALUES ('{note}')")

    def notes(self, node: str) -> list[str]:
        return self.sql(node, "SELECT note FROM ledger ORDER BY id").splitlines()

    def wait_until(self, what: str, check: Callable[[], bool], timeout: float) -> float:
        began = time.monotonic()
        while not check():
            if time.monotonic() - began > timeout:
                raise LabError(f"Waited {timeout:.0f} s for {what}.")
            time.sleep(0.5)
        return time.monotonic() - began


def role(lab: Lab, node: str, up: list[str]) -> str:
    if node not in up:
        return "lost"
    if node.startswith("etcd"):
        return "vote, sees a majority" if lab.has_majority(node) else "vote, no majority"
    return f"Postgres, {lab.state(node)}"


def show(lab: Lab) -> None:
    up = lab.running()
    for site, nodes in lab.sites().items():
        print(f"  {site[:-1]} {site[-1]}")
        for node in sorted(nodes, reverse=True):
            print(f"    {node:6} {role(lab, node, up)}")


def try_to_save(lab: Lab, node: str, note: str) -> None:
    print(f"\nINSERT on {node}:")
    try:
        lab.save(node, note)
    except LabError as error:
        print(f"  {str(error).splitlines()[0]}")
    else:
        print("  saved")


def demo_flood(lab: Lab) -> None:
    lab.save("pg1", "paid before the flood")
    print("\nFlooding site 1.")
    lab.flood()
    print(f"Watching pg2 for up to {HOLD_SECONDS} s.")
    try:
        waited = lab.wait_until("", lambda: lab.is_primary("pg2"), HOLD_SECONDS)
        print(f"pg2 took over after {waited:.0f} s.\n")
    except LabError:
        print(f"{HOLD_SECONDS} s later, pg2 has not taken over.\n")
    show(lab)
    print("\nRows on pg2:")
    for note in lab.notes("pg2"):
        print(f"  {note}")
    try_to_save(lab, "pg2", "paid after the flood")


def demo_link_cut(lab: Lab) -> None:
    print("Moving the primary to pg2, in site 2.")
    lab.switchover("pg2")
    print("\nCutting the link between the sites. Every server keeps running.")
    lab.cut_link()
    began = time.monotonic()
    with ThreadPoolExecutor() as pool:
        insert = pool.submit(lab.save, "pg2", "paid in site 2 during the cut")
        lab.wait_until("pg2 to step down", lambda: not lab.is_primary("pg2"), HOLD_SECONDS)
        print(f"pg2 stepped down after {time.monotonic() - began:.0f} s.")
        confirmed = insert.exception() is None
    print(f"INSERT sent to pg2 right after the cut: {'' if confirmed else 'never '}confirmed.")
    lab.wait_until("pg1 to take over", lambda: lab.is_primary("pg1"), HOLD_SECONDS)
    print(f"pg1 took over after {time.monotonic() - began:.0f} s.")
    lab.wait_until("pg2 to come back", lambda: lab.state("pg2") == "read-only", 120)
    print(f"pg2 came back read-only after {time.monotonic() - began:.0f} s.\n")
    show(lab)
    try_to_save(lab, "pg2", "paid in site 2 after the cut")


def demo(name: str) -> None:
    lab = Lab("two-sites" if name == "link-cut" else name)
    print(f"Starting {lab.layout}. The first run builds an image, so give it a few minutes.\n")
    try:
        lab.up()
        show(lab)
        demo_link_cut(lab) if name == "link-cut" else demo_flood(lab)
    finally:
        lab.down()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo").add_argument("name", choices=[*LAYOUTS, "link-cut"])
    for name in ("up", "status", "flood", "cut-link", "down"):
        commands.add_parser(name).add_argument("layout", choices=LAYOUTS)
    args = parser.parse_args(argv)
    try:
        check_docker()
        if args.command == "demo":
            demo(args.name)
            return 0
        lab = Lab(args.layout)
        if args.command == "up":
            lab.up()
        elif args.command == "down":
            lab.down()
            return 0
        else:
            if not (lab.running() if args.command == "status" else lab.ready()):
                raise LabError(f"The lab is not ready. Run: python lab.py up {args.layout}")
            if args.command == "flood":
                lab.flood()
            elif args.command == "cut-link":
                lab.cut_link()
        show(lab)
    except LabError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
