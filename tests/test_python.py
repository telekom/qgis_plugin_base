# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2025 Deutsche Telekom Technik GmbH <f.vonstudsinske@telekom.de>
# SPDX-License-Identifier: GPL-3.0-only

"""
Small tests to test the expected behavior from Python in QGIS e.g., test the set "sys.path" path order
"""

import site
import sys

from pathlib import Path

import pytest

from .markers import skipif_no_win32


@skipif_no_win32
def test_sys_path():
    """ Prefer user packages over base Python packages when both are available. """
    if not site.ENABLE_USER_SITE:
        pytest.skip("User site-packages are disabled")

    user_site = Path(site.getusersitepackages()).resolve()
    if not user_site.is_dir():
        pytest.skip("User site-packages directory does not exist")

    base_sites = [
        Path(path).resolve()
        for path in site.getsitepackages([sys.base_prefix])
        if Path(path).name.lower() == "site-packages"
    ]
    assert base_sites, "Base Python site-packages not found"
    base_site = base_sites[0]
    active_sites = [Path(path).resolve() for path in site.getsitepackages()]
    if base_site not in active_sites or not base_site.is_dir():
        pytest.skip("Base Python site-packages are not available")

    paths = [Path(path).resolve() for path in sys.path]
    assert user_site in paths, f"User site-packages missing from sys.path: {user_site}"
    assert base_site in paths, f"Base Python site-packages missing from sys.path: {base_site}"
    assert paths.index(user_site) < paths.index(base_site), (
        "User site-packages must precede base Python site-packages"
    )


@pytest.mark.parametrize(
    "user_enabled,user_exists,base_enabled,path_order,expected",
    [
        (False, True, True, ("venv", "base"), "skip"),
        (True, False, True, ("venv", "base"), "skip"),
        (True, True, False, ("venv", "user"), "skip"),
        (True, True, True, ("venv", "user", "base"), "pass"),
        (True, True, True, ("user", "base"), "pass"),
        (True, True, True, ("venv", "base", "user"), "fail"),
        (True, True, True, ("venv", "base"), "fail"),
        (True, True, True, ("venv", "user"), "fail"),
    ],
)
def test_sys_path_configurations(monkeypatch, tmp_path, user_enabled, user_exists, base_enabled, path_order, expected):
    """ Check ordering and missing paths in representative Python environments. """
    user_site = tmp_path / "user" / "site-packages"
    base_site = tmp_path / "base" / "site-packages"
    venv_site = tmp_path / "venv" / "site-packages"
    base_site.mkdir(parents=True)
    if user_exists:
        user_site.mkdir(parents=True)
    sites = {"user": user_site, "base": base_site, "venv": venv_site}
    monkeypatch.setattr(site, "ENABLE_USER_SITE", user_enabled)
    monkeypatch.setattr(site, "getusersitepackages", lambda: str(user_site))
    monkeypatch.setattr(
        site,
        "getsitepackages",
        lambda prefixes=None: (
            [str(base_site)] if prefixes is not None
            else [str(venv_site), *([str(base_site)] if base_enabled else [])]
        ),
    )
    monkeypatch.setattr(sys, "path", [*(str(sites[name]) for name in path_order), *sys.path])

    if expected == "skip":
        with pytest.raises(pytest.skip.Exception):
            test_sys_path()
    elif expected == "fail":
        with pytest.raises(AssertionError):
            test_sys_path()
    else:
        test_sys_path()
