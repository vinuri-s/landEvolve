"""Shared setup for the UI tests (everything under tests/ui).

The tests run without a visible screen (Qt's "offscreen" platform), use the
same database the app creates on first launch, and never touch the user's
real saved settings (window size, last output folder).
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--log-level=3 --disable-gpu")

import matplotlib  # noqa: E402

matplotlib.use("Agg")

# QtWebEngine must be imported before the QApplication exists (main.py does
# the same by importing the windows first).
from PyQt6.QtWebEngineWidgets import QWebEngineView  # noqa: E402,F401
from PyQt6.QtCore import QSettings  # noqa: E402

from app.core.config import Config  # noqa: E402
from app.data.database import db_manager  # noqa: E402
from app.data.seed import backfill_component_metadata, seed_database  # noqa: E402
from app.ui.window_manager import WindowManager  # noqa: E402

# Same start-up steps as main.py: create and seed the database if needed.
Config.init_directories()
db_manager.create_tables()
_session = db_manager.get_session()
try:
    seed_database(_session)
    backfill_component_metadata(_session)
finally:
    _session.close()


_component_controller = None


def load_components():
    """Every process the user can add, as stored in the database.

    The controller stays open for the whole test run, like SimulationWindow
    keeps its own open: the components lazy-load their parameters, which
    fails once the database session behind them is closed.
    """
    global _component_controller
    from app.controllers.component_controller import ComponentController
    if _component_controller is None:
        _component_controller = ComponentController()
    return _component_controller.load_components()


def pytest_generate_tests(metafunc):
    """Any test that takes a `component` argument runs once per process in
    the database, each run labelled with the process's name."""
    if "component" in metafunc.fixturenames:
        components = load_components()
        metafunc.parametrize("component", components, ids=[c.name for c in components])


@pytest.fixture
def first_component():
    """One process, for tests that just need any of them."""
    return load_components()[0]


@pytest.fixture(scope="session", autouse=True)
def dark_theme(qapp):
    """The app always runs in the dark theme, so the tests do too."""
    from app.ui.themes import ThemeManager
    ThemeManager().set_theme(ThemeManager.DARK)


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Points the app's settings at a throwaway file for each test."""
    path = str(tmp_path / "settings.ini")
    monkeypatch.setattr(
        WindowManager, "_settings",
        staticmethod(lambda: QSettings(path, QSettings.Format.IniFormat)),
    )


@pytest.fixture
def dem_path(tmp_path):
    """A small made-up GeoTIFF elevation model (a tilted plane)."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    path = tmp_path / "dem.tif"
    elevation = np.add.outer(np.arange(40), np.arange(50)).astype("float32")
    with rasterio.open(
        path, "w", driver="GTiff", height=40, width=50, count=1, dtype="float32",
        crs="EPSG:2193", transform=from_origin(1570000, 5180000, 10, 10),
    ) as ds:
        ds.write(elevation, 1)
    return str(path)
