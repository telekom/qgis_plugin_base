# SPDX-FileCopyrightText: 2026 Deutsche Telekom Technik GmbH
# SPDX-License-Identifier: GPL-3.0-only

""" Tests for the standalone QGIS pytest runner. """

import runpy
import sys

from pathlib import Path
from types import ModuleType
from typing import List

import pytest


@pytest.mark.parametrize("exit_code", [0, 1])
def test_standalone_runner(monkeypatch: pytest.MonkeyPatch, exit_code: int):
    """ Verify QGIS setup, test selection, import paths and exit status.

        :param monkeypatch: fixture for isolating the runner
        :param exit_code: pytest status to propagate
    """
    root = Path(__file__).resolve().parent.parent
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
