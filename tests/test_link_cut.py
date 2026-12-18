import time

import pytest

from lab import HOLD_SECONDS, LabError


def test_a_healthy_primary_steps_down_when_it_cannot_see_the_majority(start):
    lab = start("two-sites")
    lab.switchover("pg2")
    lab.save("pg2", "paid before the cut")

    lab.cut_link()

    cut = time.monotonic()
    while not lab.is_primary("pg1"):
        assert time.monotonic() - cut < HOLD_SECONDS, "pg1 never took over"
        time.sleep(0.5)
    # By the time the other site takes over, pg2 has already stopped taking writes.
    with pytest.raises(LabError):
        lab.save("pg2", "paid in site 2 during the cut")

    # It shuts down first, then comes back as a read-only server.
    assert lab.running() == ["etcd1", "etcd2", "etcd3", "pg1", "pg2"]
    lab.wait_until("pg2 to come back", lambda: lab.state("pg2") == "read-only", 120)
    with pytest.raises(LabError, match="read-only transaction"):
        lab.save("pg2", "paid in site 2 during the cut")
    lab.save("pg1", "paid in site 1 during the cut")
    assert lab.notes("pg1") == ["paid before the cut", "paid in site 1 during the cut"]
