# SPDX-FileCopyrightText: 2026 Deutsche Telekom Technik GmbH
# SPDX-License-Identifier: GPL-3.0-only

""" Run the base repository tests in a QGIS environment. """

import sys

from importlib import import_module
from pathlib import Path


def main() -> int:
    """ Initialize QGIS and return the pytest exit code. """
    root = Path(__file__).resolve().parent

    # The repository's qgis directory must not shadow the installed QGIS package.
    sys.path[:] = [path for path in sys.path if Path(path).resolve() != root]
    sys.path.insert(0, str(root.parent))

    import pytest

    qgis_env = import_module(f"{root.name}.qgis.qgis_env")
    _app = qgis_env.setup_qgis()
    return int(pytest.main([f"--rootdir={root}", f"--confcutdir={root}", str(root / "tests")]))


if __name__ == "__main__":
    raise SystemExit(main())
