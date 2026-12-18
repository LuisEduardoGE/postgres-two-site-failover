import lab


def test_flood_without_a_cluster_says_what_to_run(capsys, monkeypatch):
    monkeypatch.setattr(lab.Lab, "running", lambda self: [])
    assert lab.main(["flood", "two-sites"]) == 1
    assert "Run: python lab.py up two-sites" in capsys.readouterr().err


def test_docker_not_running_is_one_sentence(capsys, monkeypatch):
    monkeypatch.setenv("DOCKER_HOST", "tcp://127.0.0.1:1")
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    assert lab.main(["up", "two-sites"]) == 1
    err = capsys.readouterr().err
    assert err.strip() == "Docker is not answering. Start Docker and try again."
