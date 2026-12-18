import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from lab import HOLD_SECONDS, LabError


def test_a_healthy_primary_steps_down_when_it_cannot_see_the_majority(start):
    lab = start("two-sites")
    lab.switchover("pg2")
    lab.save("pg2", "paid before the cut")

    lab.cut_link()
    cut = time.monotonic()

    with ThreadPoolExecutor() as pool:
        insert = pool.submit(lab.save, "pg2", "paid in site 2 during the cut")
        while True:
            # pg1 first: if it is primary now and pg2 still is a moment later, they overlap.
            states = lab.state("pg1"), lab.state("pg2")
            assert states != ("primary", "primary"), "two primaries at once"
            if states[0] == "primary":
                break
            assert time.monotonic() - cut < HOLD_SECONDS, "pg1 never took over"
            time.sleep(0.5)
        # The replica it must wait for is on the other side of the cut.
        assert isinstance(insert.exception(), LabError), "pg2 confirmed a write on its own"

    # pg2 shuts down first, then comes back as a read-only server.
    assert lab.running() == ["etcd1", "etcd2", "etcd3", "pg1", "pg2"]
    lab.wait_until("pg2 to come back", lambda: lab.state("pg2") == "read-only", 120)
    with pytest.raises(LabError, match="read-only transaction"):
        lab.save("pg2", "paid in site 2 after the cut")
    lab.save("pg1", "paid in site 1 during the cut")
    assert lab.notes("pg1") == ["paid before the cut", "paid in site 1 during the cut"]
