"""PyInstaller runtime hook that pins AURA to its bundled Qt DLLs on Windows."""

from __future__ import annotations

import os
import sys


if sys.platform == "win32" and getattr(sys, "frozen", False):
    _bundle_root = getattr(sys, "_MEIPASS", "")
    _pyside_dir = os.path.join(_bundle_root, "PySide6")
    if os.path.isdir(_pyside_dir):
        # QtCore.pyd is imported by the application. Register its matching Qt
        # DLL directory before that import so an unrelated system Qt install
        # cannot supply an incompatible Qt6Core.dll.
        _dll_directory_handle = os.add_dll_directory(_pyside_dir)
        os.environ["PATH"] = _pyside_dir + os.pathsep + os.environ.get("PATH", "")
