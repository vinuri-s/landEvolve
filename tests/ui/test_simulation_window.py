import os

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QFileDialog, QPushButton

from app.ui.views.dialogs import add_component
from app.ui.views.simulation_window.simulation_window import SimulationWindow


@pytest.fixture
def window(qtbot):
    w = SimulationWindow()
    qtbot.addWidget(w)
    yield w
    w.close()


@pytest.fixture
def auto_accept_dialogs(monkeypatch):
    """Makes the add/edit dialog press Add by itself instead of waiting."""
    def exec_and_add(dialog):
        dialog.add_btn.click()
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(add_component.AddComponentDlg, "exec", exec_and_add)


def click_browse(qtbot, field):
    qtbot.mouseClick(field.findChild(QPushButton), Qt.MouseButton.LeftButton)


def test_starts_with_defaults(window):
    assert window.windowTitle() == "Simulation Setup"
    assert window.period_edit.text()
    assert window.time_step_edit.text()
    assert window.output_folder_field.path()


def test_sites_are_optional_a_file_is_all_it_takes(window, monkeypatch):
    """No tick: choosing a sites file turns the assessment on, its ✕ off."""
    form = window.input_form
    field = window.feature_shapefile_field
    monkeypatch.setattr(window.controller, "load_sites_as_geojson",
                        lambda path, dem: '{"type": "FeatureCollection", "features": []}')
    assert form.isRowVisible(field.parentWidget())       # always offered
    assert not form.isRowVisible(window.first_effect_threshold_edit)
    assert field.clear_btn.isHidden()

    field.set_path("sites.kml")
    window._show_sites_overlay(fit=False)
    assert form.isRowVisible(window.first_effect_threshold_edit)
    assert not field.clear_btn.isHidden()

    window.first_effect_threshold_edit.setText("0.5")
    field.clear_btn.click()
    assert field.path() == "" and window.first_effect_threshold_edit.text() == ""
    assert not form.isRowVisible(window.first_effect_threshold_edit)
    assert window.show_sites_checkbox.isHidden()


def test_browsing_for_dem_and_output_folder(qtbot, window, monkeypatch, dem_path, tmp_path):
    out_dir = str(tmp_path / "out")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (dem_path, "")))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: out_dir))

    click_browse(qtbot, window.input_dem_field)
    assert window.input_dem_field.path() == dem_path
    assert window.input_tiff_path == dem_path
    assert not window.dem_info_label.isHidden()

    click_browse(qtbot, window.output_folder_field)
    assert window.output_folder_field.path() == out_dir


def test_run_without_processes_warns(qtbot, window, warnings_shown):
    qtbot.mouseClick(window.run_simulation_btn, Qt.MouseButton.LeftButton)
    assert warnings_shown and warnings_shown[0][0] == "No Processes Selected"


def test_add_every_process_then_add_button_disables(window, auto_accept_dialogs):
    components = window._remaining_component_types()
    for component in components:
        window._open_add_dialog(component)
    assert window.component_table.rowCount() == len(components)
    assert not window.add_component_btn.isEnabled()

    window.edit_component_at_index(0)
    assert window.component_table.rowCount() == len(components)


def test_add_dialog_is_parented_to_the_window(window, monkeypatch):
    parents = []

    def exec_and_record(dialog):
        parents.append(dialog.parent())
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(add_component.AddComponentDlg, "exec", exec_and_record)
    window._open_add_dialog(window._remaining_component_types()[0])
    assert parents == [window]


def test_collects_a_valid_run(window, monkeypatch, auto_accept_dialogs, dem_path, tmp_path, warnings_shown):
    window.input_tiff_path = dem_path
    window.output_folder_field.set_path(str(tmp_path / "out"))
    for component in window._remaining_component_types():
        window._open_add_dialog(component)

    params = window.collect_simulation_params()
    assert params is not None, warnings_shown
    assert os.path.isdir(tmp_path / "out")


def test_unusable_output_folder_warns(window, auto_accept_dialogs, dem_path, tmp_path,
                                      monkeypatch, warnings_shown):
    window.input_tiff_path = dem_path
    window.output_folder_field.set_path(str(tmp_path / "out"))
    window._open_add_dialog(window._remaining_component_types()[0])

    def refuse(path):
        raise PermissionError("access denied")
    monkeypatch.setattr(window.controller, "prepare_output_folder", refuse)

    assert window.collect_simulation_params() is None
    assert [w[0] for w in warnings_shown] == ["Invalid Output Folder"]


def test_dem_without_a_crs_says_its_location_is_unknown(window, tmp_path, monkeypatch):
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from app.core.constants import SimulationWindowConsts

    path = str(tmp_path / "nocrs.tif")
    with rasterio.open(path, "w", driver="GTiff", height=10, width=10, count=1,
                       dtype="float32", transform=from_origin(0, 10, 1, 1)) as ds:
        ds.write(np.ones((10, 10), dtype="float32"), 1)
    loaded = []
    monkeypatch.setattr(window.map_widget, "load_map", lambda *a: loaded.append(a))

    window.input_tiff_path = path
    window._load_input_preview()
    assert loaded == []  # the map isn't recentred anywhere
    assert SimulationWindowConsts.DEM_LOCATION_UNKNOWN in window.dem_info_label.text()


def test_dem_preview_labels_resolution_in_crs_units(window, dem_path):
    window.input_tiff_path = dem_path
    window._show_dem_info(dem_path)
    assert "Resolution: 10.0 m" in window.dem_info_label.text()


# --- Runs open as tabs beside Setup -------------------------------------

from PyQt6.QtCore import pyqtSignal  # noqa: E402
from PyQt6.QtWidgets import QMessageBox, QWidget  # noqa: E402

from app.ui.views.simulation_window import simulation_window as sw_module  # noqa: E402


class FakeRunView(QWidget):
    """Stands in for a real run: no simulation, state set by the test."""
    RUNNING, FINISHED, FAILED = "running", "finished", "failed"
    state_changed = pyqtSignal(str)
    close_requested = pyqtSignal()

    def __init__(self, sim_params, controller, parent=None):
        super().__init__(parent)
        self.state = self.RUNNING
        self.running = True
        self.detached = False

    def is_running(self):
        return self.running

    def detach(self):
        self.detached = True

    def finish(self):
        self.running = False
        self.state = self.FINISHED
        self.state_changed.emit(self.state)


@pytest.fixture
def fake_runs(monkeypatch):
    monkeypatch.setattr(sw_module, "SimulationRunView", FakeRunView)


def answer(monkeypatch, button):
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or button)
    return asked


def start_run(window, dem="C:/data/castle_hill.tif"):
    window.show_simulation_results({"input_tiff_path": dem})
    return window.tabs.currentWidget()


def test_setup_is_a_tab_that_cannot_be_closed(window):
    assert window.tabs.count() == 1
    assert window.tabs.tabText(0) == "Setup"
    assert window.tabs.tabBar().tabButton(0, sw_module.QTabBar.ButtonPosition.RightSide) is None


def test_a_run_opens_in_its_own_tab_and_setup_stays(window, fake_runs):
    view = start_run(window)
    assert window.tabs.count() == 2
    assert window.tabs.currentIndex() == 1
    assert window.tabs.tabText(1) == "Run 1 · castle_hill (running…)"
    assert window.windowTitle() == "Simulation Results · Run 1"

    view.finish()
    assert window.tabs.tabText(1) == "Run 1 · castle_hill"

    window.tabs.setCurrentIndex(0)
    assert window.windowTitle() == "Simulation Setup"

    second = start_run(window, "C:/data/other.tif")
    assert window.tabs.tabText(2) == "Run 2 · other (running…)"
    second.finish()  # a run left going would make closing the window ask


def test_closing_a_finished_run_needs_no_question(window, fake_runs, monkeypatch):
    asked = answer(monkeypatch, QMessageBox.StandardButton.Yes)
    view = start_run(window)
    view.finish()
    view.close_requested.emit()
    assert window.tabs.count() == 1
    assert not asked


def test_closing_a_running_run_asks_first(window, fake_runs, monkeypatch):
    view = start_run(window)

    answer(monkeypatch, QMessageBox.StandardButton.No)
    window.tabs.tabCloseRequested.emit(1)
    assert window.tabs.count() == 2 and not view.detached

    answer(monkeypatch, QMessageBox.StandardButton.Yes)
    window.tabs.tabCloseRequested.emit(1)
    assert window.tabs.count() == 1
    # Kept alive until it finishes, then let go.
    assert view.detached and view in window._detached_runs
    view.finish()
    window._release_finished_runs()
    assert not window._detached_runs


def test_quitting_with_a_run_going_can_be_cancelled(window, fake_runs, monkeypatch):
    start_run(window)
    asked = answer(monkeypatch, QMessageBox.StandardButton.No)
    window.show()
    window.close()
    assert asked and window.isVisible()
    window.tabs.currentWidget().finish()


# --- Does "Water Leaves Through" fit the DEM? ----------------------------

def checked(window, share, holes=0, inflows=0):
    """Pretend the background drainage check finished for the current DEM."""
    window.input_tiff_path = "C:/data/area.tif"
    window._on_drainage_checked(window.input_tiff_path, {
        "share": share, "fits_one_outlet": share >= 0.75, "interior_holes": holes,
        "exits": [{"lon": 171.8, "lat": -43.2, "share": share},
                  {"lon": 171.9, "lat": -43.3, "share": 0.1}],
        "inflows": [{"lon": 171.7, "lat": -43.1, "depth_m": 120.0}] * inflows})


@pytest.fixture
def markers(window, monkeypatch):
    """The drainage markers last sent to the map."""
    sent = {}
    monkeypatch.setattr(window.map_widget, "set_markers",
                        lambda m, fit=None: sent.update(markers=m, fit=fit))
    return sent


def test_a_catchment_gets_one_outlet_automatically(window, markers):
    window.drainage_combo.setCurrentIndex(1)
    checked(window, 0.98)
    assert window.drainage_combo.currentData() is False
    text = window.drainage_hint.text()
    assert "Set automatically: 98% of this area drains to one outlet" in text
    assert "marked on the map" in text
    assert [m["kind"] for m in markers["markers"]] == ["outlet"]
    assert markers["markers"][0]["label"] == "Water leaves here (98%)"


def test_a_cone_gets_every_edge_automatically_with_its_exits(window, markers):
    checked(window, 0.22, holes=2)
    assert window.drainage_combo.currentData() is True
    text = window.drainage_hint.text()
    assert "Set automatically: water leaves this area in many places" in text
    assert "2 NoData gap(s)" in text
    assert [m["kind"] for m in markers["markers"]] == ["exit", "exit"]


def test_switching_a_cone_to_one_outlet_warns_and_the_link_switches_back(window, markers):
    checked(window, 0.22)
    window.drainage_combo.setCurrentIndex(0)
    text = window.drainage_hint.text()
    assert "Only 22%" in text and "Every edge" in text
    assert [m["kind"] for m in markers["markers"]] == ["outlet"]
    window.drainage_hint.linkActivated.emit("open")
    assert window.drainage_combo.currentData() is True
    assert "Set automatically" in window.drainage_hint.text()


def test_rivers_flowing_in_are_warned_about_and_marked(window, markers):
    checked(window, 0.6, inflows=2)
    text = window.drainage_hint.text()
    assert "2 river(s) or stream(s) flow into this area from outside" in text
    assert "on the map" in text
    assert [m["kind"] for m in markers["markers"]].count("inflow") == 2


def test_outlet_tick_is_on_by_default_and_hides_only_the_outlet(window, markers):
    tick = window.show_outlet_checkbox
    assert tick.isHidden()                       # nothing found yet
    checked(window, 0.98, inflows=1)
    assert not tick.isHidden() and tick.isChecked()
    assert [m["kind"] for m in markers["markers"]] == ["outlet", "inflow"]
    tick.setChecked(False)
    assert [m["kind"] for m in markers["markers"]] == ["inflow"]   # warnings stay
    tick.setChecked(True)
    assert [m["kind"] for m in markers["markers"]] == ["outlet", "inflow"]


def test_drainage_hint_hidden_when_the_check_fails(window):
    window.input_tiff_path = "C:/data/area.tif"
    window._on_drainage_checked(window.input_tiff_path, None)
    assert not window.input_form.isRowVisible(window.drainage_hint)


def test_a_late_result_for_an_old_dem_is_ignored(window):
    window.input_tiff_path = "C:/data/new.tif"
    window._on_drainage_checked("C:/data/old.tif", {"share": 0.1, "fits_one_outlet": False,
                                                    "interior_holes": 0})
    assert window._drainage is None


def choose(monkeypatch, label):
    """Makes the drainage question answer itself by pressing `label`."""
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    monkeypatch.setattr(QMessageBox, "clickedButton",
                        lambda self: next(b for b in self.buttons() if label in b.text()))


def test_running_one_outlet_on_a_cone_asks_first(window, monkeypatch):
    checked(window, 0.22)
    window.drainage_combo.setCurrentIndex(0)  # the user overrides the automatic choice
    choose(monkeypatch, "Cancel")
    assert not window._confirm_drainage_mode()
    choose(monkeypatch, "Run with")
    assert window._confirm_drainage_mode() and window.drainage_combo.currentData() is False
    choose(monkeypatch, "and Run")
    assert window._confirm_drainage_mode() and window.drainage_combo.currentData() is True


def test_no_question_when_the_mode_fits(window, monkeypatch):
    checked(window, 0.95)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: pytest.fail("should not ask"))
    assert window._confirm_drainage_mode()


def test_dem_boundary_is_shown_by_default(window):
    assert window.show_dem_boundary_checkbox.isChecked()


def test_sites_show_their_names_and_a_tick_to_hide_them(window, monkeypatch):
    import json
    geojson = json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": None,
         "properties": {"name": "Lake Pearson", "label_lng": 171.77, "label_lat": -43.11}}]})
    monkeypatch.setattr(window.controller, "load_sites_as_geojson", lambda path, dem: geojson)
    labels = []
    monkeypatch.setattr(window.map_widget, "set_site_labels", labels.append)
    window.feature_shapefile_field.set_path("sites.kml")
    tick = window.show_sites_checkbox
    assert tick.isHidden()

    window._show_sites_overlay(fit=False)
    assert labels[-1] == [{"lng": 171.77, "lat": -43.11, "name": "Lake Pearson"}]
    assert not tick.isHidden() and tick.isChecked()

    tick.setChecked(False)              # hidden from the map, still tracked
    assert labels[-1] == []
    assert window.feature_shapefile_field.path()     # still assessed
    tick.setChecked(True)
    assert labels[-1][0]["name"] == "Lake Pearson"

    window.feature_shapefile_field.clear_btn.click()
    assert labels[-1] == []
    assert tick.isHidden()
