"""Set up disposable folders and report test times on request."""

import os
from collections import defaultdict

import pytest
from backend.tests.isolated_folders import temporary_directory

_TIMING_WORKERS = pytest.StashKey[set[str]]()

# These files leave room for the one-time CI checks in part 1. Part 2 takes the rest.
_BACKEND_PART_ONE = (
    "backend/tests/assistant/test_answer.py",
    "backend/tests/assistant/test_cv_run.py",
    "backend/tests/cli/test_chai_start.py",
    "backend/tests/cli/test_match.py",
    "backend/tests/desk/test_chat_run.py",
    "backend/tests/desk/test_chat_web.py",
    "backend/tests/jobs/test_plan_reserve.py",
    "backend/tests/web/test_access.py",
)


def pytest_addoption(parser):
    """Offer backend CI partitioning and a report of test times."""
    parser.addoption(
        "--test-timings", action="store_true", help="Show test times by file and worker"
    )
    parser.addoption("--backend-part", choices=("1", "2"), help="Select one backend CI part")


def pytest_collection_modifyitems(config, items):
    """Partition the normal test selection into two disjoint sets of files."""
    part = config.getoption("--backend-part")
    if part is None:
        return

    part_one = {config.rootpath / path for path in _BACKEND_PART_ONE}
    selected, deselected = [], []
    for item in items:
        if (item.path in part_one) == (part == "1"):
            selected.append(item)
        else:
            deselected.append(item)
    config.hook.pytest_deselected(items=deselected)
    items[:] = selected


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    """Set up the run's folders before pytest creates its temp path factory."""
    directory = temporary_directory("chai-test-")
    config.add_cleanup(directory.cleanup)
    patch = pytest.MonkeyPatch()
    config.add_cleanup(patch.undo)
    patch.setenv("CHAI_HOME", os.path.join(directory.name, "chai"))
    # Some tests use tmp_path for their own CHAI_HOME and run a fake harness there.
    if config.option.basetemp is None:
        patch.setattr(config.option, "basetemp", os.path.join(directory.name, "pytest"))


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node):
    """Record worker names even when a worker receives no tests."""
    if node.config.getoption("--test-timings"):
        node.config.stash.setdefault(_TIMING_WORKERS, set()).add(node.gateway.id)


@pytest.hookimpl(trylast=True)
def pytest_terminal_summary(terminalreporter, config):
    """Sum setup, call and teardown times from the terminal's test reports."""
    if not config.getoption("--test-timings"):
        return

    files = defaultdict(float)
    workers = dict.fromkeys(config.stash.get(_TIMING_WORKERS, ()), 0.0)
    for reports in terminalreporter.stats.values():
        for report in reports:
            if isinstance(report, pytest.TestReport) and report.when in (
                "setup",
                "call",
                "teardown",
            ):
                path = report.nodeid.partition("::")[0] or report.location[0]
                files[path] += report.duration
                if worker := getattr(report, "worker_id", None):
                    workers[worker] += report.duration

    for title, totals in (("Test file times", files), ("Worker times", workers)):
        if totals:
            terminalreporter.write_sep("=", title)
            for name, seconds in sorted(totals.items(), key=lambda entry: (-entry[1], entry[0])):
                terminalreporter.write_line(f"{seconds:.3f}s {name}")
