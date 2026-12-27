# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 Deutsche Telekom Technik GmbH
# SPDX-License-Identifier: GPL-3.0-only
""" Regression tests for UI file validation. """

from pathlib import Path

import pytest

from ..ui.validate_ui_file import validate_file


IGNORE_NAME_PROPERTY = (
    '<property name="ignore_ui_file_validation_object_name" stdset="0"><string/></property>'
)
NESTED_IGNORE_NAME_PROPERTY = (
    '<layout class="QVBoxLayout" name="verticalLayout"><item>'
    '<widget class="QLineEdit" name="LineEdit">'
    f"{IGNORE_NAME_PROPERTY}"
    "</widget></item></layout>"
)


@pytest.mark.parametrize(
    ("widget_contents", "has_validation_error"),
    [
        (IGNORE_NAME_PROPERTY, False),
        (NESTED_IGNORE_NAME_PROPERTY, True),
        ("", True),
    ],
    ids=["direct-property", "nested-property", "missing-property"],
)
def test_validate_file_ignore_name_property_is_direct_only(
        tmp_path: Path, widget_contents: str, has_validation_error: bool):
    """ Only a widget's own ignore property bypasses its object-name validation.

        :param tmp_path: temporary directory for the UI and result files
        :param widget_contents: widget XML containing a direct, nested or no ignore property
        :param has_validation_error: whether the invalid root widget name should be reported
    """
    ui_file = tmp_path / "test.ui"
    ui_file.write_text(
        '<ui version="4.0"><class>Widget</class>'
        f'<widget class="QWidget" name="customWidget">{widget_contents}</widget>'
        "<resources/><connections/></ui>",
        encoding="utf-8",
    )
    result_file = tmp_path / "validation.md"

    result = validate_file(ui_file, result_file)

    if has_validation_error:
        assert result == result_file
        assert "customWidget is not valid" in result_file.read_text(encoding="utf-8")
    else:
        assert result is None
        assert not result_file.exists()
