# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2025 Deutsche Telekom Technik GmbH <f.vonstudsinske@telekom.de>
# SPDX-License-Identifier: GPL-3.0-only

import os
import pytest
import re
import sys
import tempfile

from pathlib import Path
from re import compile

from ..functions import (file_matches_pattern, get_python_site_version_folder_name, get_test_folders, get_uri_mode,
                         remove_test_results)
from ..constants import URI_OS, URI_WEB, URI_ERROR

# use the root dir of the basics module
ROOT_DIR = Path(__file__).parent.parent


def test_python_site():
    site_python_name = get_python_site_version_folder_name()
    assert site_python_name

    assert re.fullmatch(r"^Python\d+$", site_python_name)


@pytest.mark.parametrize("uri,mode", [("https://telekom.de", URI_WEB),
                                      ("www.telekom.de", URI_WEB),
                                      (__file__, URI_OS),
                                      ("error", URI_ERROR)])
def test_get_uri_mode(uri: str, mode: str):
    assert get_uri_mode(uri) == mode


@pytest.mark.parametrize("ends_with, ignore_list, result_count",
                         [
                             (["tests"], [re.compile("^one/tests$")], 3),
                             (["tests"], [re.compile("^(one|two|three)/tests$")], 1),  # only sub/four
                             (["tests"], [], 4),  # only sub/four
                             (["tests"], [re.compile(".*/tests$")], 0),
                             (["tests"], ["one/tests", "two/tests", "three/tests", "sub/four/tests"], 0),
                             (["tests"], [re.compile(".*four.*")], 3),
                             (["tests"], [], 4),
                         ])
def test_get_test_folders(ends_with, ignore_list, result_count):
    with tempfile.TemporaryDirectory() as tempdir:
        temp_dir = Path(tempdir)

        test_1 = temp_dir / "one" / "tests"
        test_1.mkdir(parents=True, exist_ok=True)

        test_2 = temp_dir / "two" / "tests"
        test_2.mkdir(parents=True, exist_ok=True)

        test_3 = temp_dir / "three" / "tests"
        test_3.mkdir(parents=True, exist_ok=True)

        test_4 = temp_dir / "sub" / "four" / "tests"
        test_4.mkdir(parents=True, exist_ok=True)

        assert len(get_test_folders(temp_dir, ends_with=ends_with, ignore_paths=ignore_list)) == result_count, \
            "Returned path count not matches the expected path count"


def test_get_test_folders_ignores_dot_directories():
    with tempfile.TemporaryDirectory() as tempdir:
        temp_dir = Path(tempdir)

        normal_tests = temp_dir / "normal" / "tests"
        normal_tests.mkdir(parents=True)

        hidden_tests = temp_dir / ".venv" / "package" / "tests"
        hidden_tests.mkdir(parents=True)

        assert get_test_folders(temp_dir, ends_with=["tests"]) == [normal_tests.as_posix()]


def test_remove_test_results(tmp_path: Path):
    """ Remove only test results and leave hidden tool folders untouched.

        :param tmp_path: temporary root folder
    """
    removed = [tmp_path / ".test-results1" / "plot.pdf",
               tmp_path / "sub" / "tests" / ".test-results2" / "nested" / "plot.gpkg",
               tmp_path / "sub" / "temp-plugin-test-folder" / "result.txt",
               tmp_path / "sub" / "temp-plugin-test-file.txt"]
    kept = [tmp_path / "sub" / "tests" / "test_plot.py",
            tmp_path / "sub" / "my-temp-plugin-test-notes.txt",
            tmp_path / ".venv" / "temp-plugin-test-package" / "module.py"]
    for file in removed + kept:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()

    assert remove_test_results(tmp_path) == []

    assert sorted(path for path in tmp_path.rglob("*") if path.is_file()) == sorted(kept)
    assert not (tmp_path / ".test-results1").exists()
    assert not (tmp_path / "sub" / "tests" / ".test-results2").exists()
    assert not (tmp_path / "sub" / "temp-plugin-test-folder").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="Creating symbolic links requires extra privileges on Windows")
def test_remove_test_results_keeps_symlink_target(tmp_path: Path):
    """ Remove a matching symbolic link without deleting its target.

        :param tmp_path: temporary folder
    """
    target = tmp_path / "outside" / "data.txt"
    target.parent.mkdir()
    target.touch()
    root = tmp_path / "root"
    root.mkdir()
    link = root / ".test-results-link"
    link.symlink_to(target.parent, target_is_directory=True)

    assert remove_test_results(root) == []

    assert not link.is_symlink()
    assert target.is_file()


@pytest.mark.skipif(sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="Requires POSIX folder permissions that apply to the current user")
def test_remove_test_results_returns_failed_paths(tmp_path: Path):
    """ Return paths that cannot be removed instead of raising an error.

        :param tmp_path: temporary root folder
    """
    locked_folder = tmp_path / "locked"
    result = locked_folder / "temp-plugin-test-file.txt"
    locked_folder.mkdir()
    result.touch()
    locked_folder.chmod(0o500)

    try:
        assert remove_test_results(tmp_path) == [result]
    finally:
        locked_folder.chmod(0o700)


@pytest.mark.parametrize("file,root_dir,input_list,expected_result",
                         [
                             (ROOT_DIR / "basics.py", ROOT_DIR, ["basics.py"], True),
                             (ROOT_DIR / "basics.py", ROOT_DIR, [compile(".*[.]py")], True),
                             (ROOT_DIR / "basics.py", None, ["basics.py"], False),
                             (ROOT_DIR / "basics.py", None, [(ROOT_DIR / "basics.py").as_posix()], True),

                             (ROOT_DIR / "workaround" / "openpyxl.py", ROOT_DIR, [compile("^workaround/openpyxl[.]py$")], True),
                             (ROOT_DIR / "workaround" / "openpyxl.py", None, ["basics.py"], False),
                         ])
def test_file_matches_pattern(file, root_dir, input_list, expected_result):

    assert file_matches_pattern(file, root_dir, input_list) is expected_result
