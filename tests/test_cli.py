import time

import pytest

import lab


@pytest.fixture
def docker_answers(monkeypatch):
    monkeypatch.setattr(lab, "check_docker", lambda: None)


@pytest.mark.parametrize("command", ["flood", "cut-link", "status"])
def test_without_a_cluster_it_says_what_to_run(command, docker_answers, capsys, monkeypatch):
    monkeypatch.setattr(lab.Lab, "running", lambda self: [])
    assert lab.main([command, "two-sites"]) == 1
    assert "Run: python lab.py up two-sites" in capsys.readouterr().err


def test_flood_waits_for_a_replica_that_may_be_promoted(docker_answers, capsys, monkeypatch):
    """Flooding earlier would show a refusal that has nothing to do with the votes."""
    monkeypatch.setattr(lab.Lab, "running", lambda self: ["etcd1", "etcd2", "etcd3", "pg1", "pg2"])
    monkeypatch.setattr(lab.Lab, "sync_standby", lambda self, primary: "")
    monkeypatch.setattr(lab.Lab, "flood", lambda self: pytest.fail("flooded too early"))
    assert lab.main(["flood", "three-sites"]) == 1
    assert "not ready" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["demo", "up", "status", "flood", "cut-link", "down"])
def test_docker_not_running_is_one_sentence(command, capsys, monkeypatch):
    monkeypatch.setenv("DOCKER_HOST", "tcp://127.0.0.1:1")
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    assert lab.main([command, "two-sites"]) == 1
    err = capsys.readouterr().err
    assert err.strip() == "Docker is not answering. Start Docker and try again."


def test_a_command_that_hangs_is_given_up_on():
    began = time.monotonic()
    with pytest.raises(lab.LabError, match="No answer after 2 s"):
        lab.Lab("two-sites").compose("events", timeout=2)
    assert time.monotonic() - began < 15
