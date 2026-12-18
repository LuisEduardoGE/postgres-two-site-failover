from lab import Lab


def test_only_one_vote_moves_between_the_layouts():
    two, three = Lab("two-sites"), Lab("three-sites")

    assert two.sites() == {
        "site1": ["etcd1", "etcd2", "pg1"],
        "site2": ["etcd3", "pg2"],
    }
    assert three.sites() == {
        "site1": ["etcd1", "pg1"],
        "site2": ["etcd3", "pg2"],
        "site3": ["etcd2"],
    }
