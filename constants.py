# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2025 Deutsche Telekom Technik GmbH <f.vonstudsinske@telekom.de>
# SPDX-License-Identifier: GPL-3.0-only
""" Shared constants and data classes of the plugin base. """

import re

from dataclasses import dataclass
from typing import Optional
from xml.sax.saxutils import escape

from .version import Version


FILE_ENDINGS_PY_TO_UI = (".py", ".cp312-win_amd64.pyd")
FILE_ENDINGS_RE_PATTERN = "|".join(map(escape, FILE_ENDINGS_PY_TO_UI))
FILE_ENDINGS_RE_COMPILED = re.compile(FILE_ENDINGS_RE_PATTERN)

# name prefixes of files and folders created by tests
TEST_RESULT_PREFIXES = (".test-results", "temp-plugin-test-")

UPDATE_HINT_COMPILED = """
<ol>
<li>QGIS-Erweiterung '{NAME}' in der Erweiterungsliste deaktivieren</li>
<li>Alle QGIS-Fenster schließen</li>
<li>QGIS starten</li>
<li>QGIS-Erweiterungen öffnen<ol>
<li><strong>Nur</strong> die Pluginzeile wählen, <strong>nicht</strong> aktivieren</li>
<li>Plugin aktualisieren</li>
<li>Plugin aktivieren / Haken setzen</li>
</ol>
</li>
</ol>
"""


# geometry handling
# no neighbor
N_NONE = 0
# line2 is a left neighbor of line1 (end point of line2 touches start point of line1)
N_LEFT = 1
# line2 is a right neighbor of line1 (start point of line2 touches end point of line1)
N_RIGHT = 2
# line2.reverse() is a left neighbor of line1 (start point of line2 touches start point of line1)
N_LEFT_REVERSED = 3
# line2.reverse() is a right neighbor of line1 (end point of line2 touches end point of line1)
N_RIGHT_REVERSED = 4

# tolerances
EPSILON = 0.000001  # default
EPSILON_GEOGRAPHIC = 0.00001  # sometimes recommended for EPSG:4326 or other cases
EPSILON_METRES = 0.03  # Angabe in Meter
TO_STRING_PREC = 4  # QgsPointXY.toString(TO_STRING)

# Buffer Radius von Objekten in Meter (Kartesisch)
RADIUS_BUFFER = 4000

# URI Location
URI_OS = 0  # local file or on network drive
URI_WEB = 1  # web url
URI_ERROR = 2  # lol

# REGEX
RE_DATECHANGE = r'\d{1,2}\.\d{1,2}\.\d{1,4}( \d{2}:\d{2})?'  # "12.12.2020" oder "12.12.2020 23:60"

# default processing names needed in most use cases
DEFAULT_ALGORITHM_NAMES = [
    "qgis:snapgeometries",
    "native:selectbylocation",
    "native:multiparttosingleparts",
    "native:fixgeometries",
    "native:simplifygeometries",
    "native:splitwithlines",
    "native:removeduplicatevertices",
    "qgis:extractspecificvertices",
    "native:shortestpathpointtopoint",
]


@dataclass
class VersionInfo:
    """ Version data of a plugin entry in plugins.xml. """

    version: Version
    version_str: str
    commit: str
    qgis_minimum_version: Optional[Version]
    qgis_maximum_version: Optional[Version]


class VersionError(Exception):
    """ Error of the plugin version lookup; the message is available via `error`. """

    def __init__(self, error: str) -> None:
        """ Create the error.

            :param error: error text
        """
        super().__init__(error)
        self.error = error


# pyqt
STYLE_SHEET_ERROR = "font-weight: bold; color: rgb(255, 0, 0);"
STYLE_SHEET_WARNING = "font-weight: bold; color: rgb(162, 89, 0);"
STYLE_SHEET_SUCCESS = "font-weight: bold; color: rgb(0, 125, 0);"
STYLE_SHEET_NEUTRAL = "font-weight: bold; color: rgb(0, 0, 0);"

STYLE_SHEET_LINE_EDIT_ERROR = "QLineEdit { background: rgba(255, 0, 0, 60);}"
STYLE_SHEET_LINE_EDIT_WARNING = "QLineEdit { background: rgba(162, 89, 0, 60);}"
STYLE_SHEET_LINE_EDIT_NEUTRAL = ""

# deprecated
STYLE_SHEET_EDIT_ERROR = STYLE_SHEET_LINE_EDIT_ERROR
STYLE_SHEET_EDIT_WARNING = STYLE_SHEET_LINE_EDIT_WARNING
STYLE_SHEET_EDIT_NEUTRAL = STYLE_SHEET_LINE_EDIT_NEUTRAL

STYLE_SHEET_TEXT_EDIT_ERROR = "QTextEdit { background: rgba(255, 0, 0, 60);}"
STYLE_SHEET_TEXT_EDIT_WARNING = "QTextEdit { background: rgba(162, 89, 0, 60);}"
STYLE_SHEET_TEXT_EDIT_NEUTRAL = ""

STYLE_SHEET_SPIN_ERROR = "QSpinBox { background: rgba(255, 0, 0, 60);}"
STYLE_SHEET_SPIN_NEUTRAL = ""

STYLE_SHEET_COMBO_ERROR = "QComboBox { background: rgba(255, 0, 0, 60);}"
STYLE_SHEET_COMBO_WARNING = "QComboBox { background: rgba(162, 89, 0, 60);}"
STYLE_SHEET_COMBO_NEUTRAL = ""

# accessibility
ACCESSIBILITY_DEFAULT_COLOR = '190,0,90'
