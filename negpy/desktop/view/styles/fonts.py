"""The one UI font: Inter, shipped in media/fonts.

Qt gives a family name it cannot find to the alias table, and populating that table walks every
installed font, a visible part of startup. Registering a file rebuilds Qt's font catalogue, which is
as slow on a machine with many fonts, so the bundled files are registered only when the system does
not have Inter. Registration needs a live QApplication, so it must not run at import time.
"""

import glob
import os
import sys
from functools import lru_cache

from PyQt6.QtGui import QFontDatabase, QTextCharFormat, QTextCursor, QTextDocument

from negpy.kernel.system.paths import get_resource_path

UI_FAMILY = "Inter"


def _installed_on_windows(family: str) -> bool:
    """Whether Windows lists a face of `family` in its font registry, per machine or per user."""
    if sys.platform != "win32":
        return False
    import winreg

    prefix = family.casefold() + " "
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            key = winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
        except OSError:
            continue
        with key:
            index = 0
            while True:
                try:
                    name = winreg.EnumValue(key, index)[0]
                except OSError:
                    break
                # "Inter Regular (TrueType)", never a sibling family such as "Inter Display" or "Inter Variable".
                if name.casefold().startswith(prefix) and name.casefold()[len(prefix) :].split(" (")[0] in _FACES:
                    return True
                index += 1
    return False


_FACES = frozenset({"regular", "medium", "semibold", "bold"})


@lru_cache(maxsize=None)
def ui_font_family() -> str:
    """Inter, installed or registered from the bundled files; the system UI font when neither works."""
    if _installed_on_windows(UI_FAMILY):
        return UI_FAMILY
    loaded: set[str] = set()
    for path in sorted(glob.glob(os.path.join(get_resource_path("media/fonts"), "*.ttf"))):
        font_id = QFontDatabase.addApplicationFont(path)
        if font_id >= 0:
            loaded.update(QFontDatabase.applicationFontFamilies(font_id))
    if UI_FAMILY in loaded:
        return UI_FAMILY
    return QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family()


def one_font(document: QTextDocument) -> None:
    """Draw every run of a document in the UI font: Qt's markdown importer gives code spans a fixed-pitch one."""
    fmt = QTextCharFormat()
    fmt.setFontFamilies([ui_font_family()])
    fmt.setFontFixedPitch(False)
    cursor = QTextCursor(document)
    cursor.select(QTextCursor.SelectionType.Document)
    cursor.mergeCharFormat(fmt)
