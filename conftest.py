"""Set up disposable folders for each pytest process."""

import os

import pytest
from backend.tests.isolated_folders import temporary_directory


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
