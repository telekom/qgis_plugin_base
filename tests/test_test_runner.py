# SPDX-FileCopyrightText: 2026 Deutsche Telekom Technik GmbH
# SPDX-License-Identifier: GPL-3.0-only

""" Tests for the standalone QGIS pytest runner. """

import runpy
import shutil
import sys

from pathlib import Path
from types import ModuleType
from typing import List

import pytest


@pytest.mark.parametrize("exit_code", [0, 1])
def test_standalone_runner(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, exit_code: int):
    """ Verify QGIS setup, test selection, import paths, exit status and result cleanup.

        :param monkeypatch: fixture for isolating the runner
        :param tmp_path: temporary folder for the runner copy
        :param exit_code: pytest status to propagate
    """
    # A copy prevents the runner from removing results of the active test run.
    root = tmp_path.resolve() / f"runner_base_{exit_code}"
    root.mkdir()
    for file in Path(__file__).resolve().parent.parent.glob("*.py"):
        shutil.copy(file, root)

    old_result = root / "tests" / ".test-results-old" / "plot.pdf"
    old_result.parent.mkdir(parents=True)
    old_result.touch()
    new_result = root / "tests" / ".test-results-new" / "plot.pdf"

    qgis_env = ModuleType(f"{root.name}.qgis.qgis_env")
    calls = []

    def setup_qgis():
        """ Record QGIS initialization. """
        calls.append("setup")
        return object()

    def run_pytest(args: List[str]) -> int:
        """ Record the test run and return the selected status.

            :param args: pytest arguments
        """
        assert args == [f"--rootdir={root}", f"--confcutdir={root}", str(root / "tests")]
        assert sys.path[0] == str(root.parent)
        assert all(Path(path).resolve() != root for path in sys.path)
        assert not old_result.parent.exists()
        new_result.parent.mkdir()
        new_result.touch()
        calls.append("pytest")
        return exit_code

    setattr(qgis_env, "setup_qgis", setup_qgis)
    monkeypatch.setitem(sys.modules, qgis_env.__name__, qgis_env)
    monkeypatch.setattr(pytest, "main", run_pytest)
    monkeypatch.setattr(sys, "path", [str(root), *sys.path])
    monkeypatch.chdir(root)

    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(root / "test.py"), run_name="__main__")

    assert result.value.code == exit_code
    assert calls == ["setup", "pytest"]
    assert new_result.is_file()
