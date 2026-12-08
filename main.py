import sys
import os
import faulthandler
import matplotlib
matplotlib.use('Agg')
# Engine messages contain characters such as "≥" and "→". A Windows console
# (cp1252) can't encode them, and the resulting UnicodeEncodeError used to
# kill a run at its last step. Replace what the console can't show instead.
for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        _stream.reconfigure(errors="replace")
# QtWebEngine (Chromium) flags, which must be set before Qt loads. The list,
# and why each flag is there, is in app/core/web_engine_flags.py; one flag is
# only added in remote desktop sessions. Setting QTWEBENGINE_CHROMIUM_FLAGS
# yourself before launching overrides them (setdefault), e.g. for testing.
from app.core.web_engine_flags import chromium_flags
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", chromium_flags())

# ---------------------------------------------------------------------------
# Windows / conda DLL-shadowing workaround.
# Conda injects <env>\Library\bin into the DLL search path, and DLLs in there
# (shipped by GDAL/PROJ/etc.) can shadow same-named dependencies of the Qt6
# DLLs bundled with pip's PyQt6, producing:
#   ImportError: DLL load failed while importing QtCore:
#   The specified procedure could not be found.
# Pre-loading the Qt DLLs with an isolated search path (their own folder plus
# System32 only) resolves their dependencies correctly; every later import of
# PyQt6 then binds to these already-loaded copies by name. Harmless when run
# outside conda or on non-Windows platforms.
# This MUST run before the first PyQt6 import anywhere in the process.
if sys.platform == "win32":
    import ctypes
    import PyQt6

    _qt_bin = os.path.join(os.path.dirname(PyQt6.__file__), "Qt6", "bin")
    # LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR (0x100) | LOAD_LIBRARY_SEARCH_SYSTEM32 (0x800)
    _WINMODE = 0x00000100 | 0x00000800
    for _dll in (
        "Qt6Core.dll",
        "Qt6Gui.dll",
        "Qt6Widgets.dll",
        "Qt6Network.dll",
        "Qt6WebChannel.dll",
        "Qt6WebEngineCore.dll",
        "Qt6WebEngineWidgets.dll",
    ):
        _path = os.path.join(_qt_bin, _dll)
        if os.path.exists(_path):
            try:
                ctypes.WinDLL(_path, winmode=_WINMODE)
            except OSError:
                # Fall through: the normal import will surface a clearer error.
                pass
# ---------------------------------------------------------------------------

from PyQt6.QtWidgets import QApplication
from app.ui.views.home_window import HomeWindow
from app.ui.themes import ThemeManager
from app.core.config import Config
from app.data.database import db_manager

from app.core.logging import LogManager

# Module-level so the open file object outlives main()'s local scope for the
# whole process lifetime instead of being eligible for garbage collection.
_crash_log_file = None

def main():
    """Start the application, initialize theme, and show the main window."""
    LogManager.setup()
    Config.init_directories()

    # A native crash (segfault / access violation in a C extension such as
    # GDAL, rasterio, or matplotlib's Agg backend) kills the whole process
    # instantly -- no Python exception, no traceback, every window just
    # vanishes. That bypasses normal exception handling, so there's nothing
    # for a try/except to catch. faulthandler installs a low-level signal
    # handler that writes the Python frame (on every thread, including the
    # simulation's background QThread) that was executing at the moment of
    # the fault to this file just before the process dies -- diagnosable
    # without Event Viewer or admin rights. dump_traceback_later is a
    # heartbeat that periodically dumps all thread stacks too, so a genuine
    # hang (not a crash) leaves the same kind of evidence behind.
    # The file is opened fresh each launch (the heartbeat would otherwise grow
    # it forever), so keep the last session's copy: after a crash, the
    # evidence is in crash.previous.log once the app is reopened.
    global _crash_log_file
    crash_log = Config.LOGS_DIR / "crash.log"
    if crash_log.exists() and crash_log.stat().st_size > 0:
        try:
            os.replace(crash_log, Config.LOGS_DIR / "crash.previous.log")
        except OSError:
            pass  # another instance holds it open; overwrite as before
    _crash_log_file = open(crash_log, "w", buffering=1, encoding="utf-8")
    faulthandler.enable(file=_crash_log_file)
    faulthandler.dump_traceback_later(300, repeat=True, file=_crash_log_file)

    # Initialize database: create the schema, then seed the reference data
    # (locations, DEMs, components, lithologies, vegetation classes) if the
    # tables are empty. This regenerates a working DB from source, so the
    # SQLite binary does not need to be committed.
    db_manager.create_tables()
    from app.data.seed import seed_database, backfill_component_metadata
    session = db_manager.get_session()
    try:
        seed_database(session)
        # Fills in columns added by a schema migration (e.g. display_name)
        # for a database seeded by an older version of the app.
        backfill_component_metadata(session)
    finally:
        session.close()

    app = QApplication(sys.argv)

    # Initialize theme manager
    theme_manager = ThemeManager()
    theme_manager.set_theme(ThemeManager.DARK)

    # Create and show the main application window
    # This is the starting point of the User Interface
    main_window = HomeWindow()
    main_window.show()

    sys.exit(app.exec())

if __name__ == "__main__":
    main()
