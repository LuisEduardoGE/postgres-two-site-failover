import time

import pytest

from lab import HOLD_SECONDS, LabError


def test_two_sites_the_replica_has_the_data_and_still_refuses(start):
    lab = start("two-sites")
    lab.save("pg1", "paid before the flood")

    lab.flood()
    flooded = time.monotonic()

    assert lab.notes("pg2") == ["paid before the flood"]
    while time.monotonic() - flooded < HOLD_SECONDS:
        assert lab.state("pg2") == "read-only"
        time.sleep(1)
    assert not lab.has_majority("etcd3")
    with pytest.raises(LabError, match="read-only transaction"):
        lab.save("pg2", "paid after the flood")

    # One vote comes back, with no Postgres behind it. Nothing else changes.
    lab.start("etcd1")
    lab.wait_until("pg2 to take over", lambda: lab.is_primary("pg2"), HOLD_SECONDS)
    lab.save("pg2", "paid after the flood")
    assert lab.notes("pg2") == ["paid before the flood", "paid after the flood"]


def test_three_sites_the_replica_takes_over(start):
    lab = start("three-sites")
    lab.save("pg1", "paid before the flood")

    lab.flood()

    # Faster than the time the two-site replica is watched for, or that test proves nothing.
    lab.wait_until("pg2 to take over", lambda: lab.is_primary("pg2"), HOLD_SECONDS)
    lab.save("pg2", "paid after the flood")
    assert lab.notes("pg2") == ["paid before the flood", "paid after the flood"]
