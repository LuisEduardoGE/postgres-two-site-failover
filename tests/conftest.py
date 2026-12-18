import re

import pytest

from lab import Lab


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    item.failed = getattr(item, "failed", False) or report.failed
    return report


@pytest.fixture
def start(request):
    """Start a layout in its own Compose project, so tests can run side by side."""
    labs = []

    def _start(layout: str) -> Lab:
        name = re.sub(r"[^a-z0-9]+", "-", f"tsf-{request.node.name}".lower()).strip("-")
        lab = Lab(layout, project=name)
        labs.append(lab)
        lab.up()
        return lab

    yield _start
    for lab in labs:
        if getattr(request.node, "failed", False):
            print(lab.compose("logs", "--no-color", "--tail", "60", "pg1", "pg2"))
        lab.down()
