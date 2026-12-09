import os

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMainWindow, QMessageBox, QPushButton, QSplitter, QTabBar, QTableWidget,
    QTabWidget,
    QVBoxLayout, QWidget,
)
from app.controllers.simulation_controller import SimulationController
from app.controllers.component_controller import ComponentController
from app.ui.views.dialogs.add_component import AddComponentDlg
from app.ui.views.dialogs.component_picker import ComponentTypePickerDialog
from app.ui.views.simulation_results import SimulationRunView
from app.core.logging import log_action
from app.core.logging.manager import LogManager
from app.ui.views.simulation_window.map_view import MapViewWidget
from app.ui.themes import mark_secondary_text, primary_button_style, run_tab_bar_style
from app.ui.widgets.component_table import ComponentTableManager
from app.ui.widgets.file_browse_field import FileBrowseField
from app.ui.widgets.info_icon import make_info_icon, make_label_with_info
from app.ui.window_manager import WindowManager
from app.ui.validators.simulation_validator import SimulationValidator
from app.core.constants import (
    ComponentDataKeys, SimulationDefaults, SimulationParamKeys, SimulationValidatorConsts, SimulationWindowConsts,
)
from app.core.config import Config

logger = LogManager.get_logger("ui")


def _new_form_layout(parent):
    """A form with right-aligned labels whose fields fill the available width."""
    form = QFormLayout(parent)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
    return form


class SimulationWindow(QMainWindow):
    """
    The app's main window. Its first tab is Setup, where users set up the
    simulation:
    - Input DEM selection (browsed from the user's filesystem, with map preview)
    - Component selection (Erosion, Diffusion, etc.)
    - Simulation parameters (Time steps, period)

    Each run then opens in its own closable tab beside Setup (progress first,
    then results), so the setup is always one click away and runs can be
    compared side by side without juggling separate windows.
    """

    def __init__(self):
        super().__init__()
        self._build_ui()

        self.controller = SimulationController()
        self.component_controller = ComponentController()
        # Absolute path to the GeoTIFF DEM the user browsed for (None until chosen).
        self.input_tiff_path = None
        # Runs whose tab was closed while they were still going: kept alive
        # (dropping them would destroy a running QThread and crash the app)
        # until they finish, then released.
        self._detached_runs = []
        self._run_count = 0
        self._release_timer = QTimer(self)
        self._release_timer.setInterval(2000)
        self._release_timer.timeout.connect(self._release_finished_runs)

        self.map_widget = MapViewWidget(self.web_view)
        self.table_manager = ComponentTableManager(
            self.component_table,
            on_edit_requested=self.edit_component_at_index,
            on_change=self._update_add_button_state,
        )
        self.load_initial_data()
        self.setup_connections()
        self._update_add_button_state()

        WindowManager.load_window_state(self)

    # ------------------------------------------------------------------
    # Building the window
    # ------------------------------------------------------------------

    def _build_ui(self):
        """Setup steps on the left, the map preview on the right, with a
        draggable divider between them."""
        self.setWindowTitle(SimulationWindowConsts.WINDOW_TITLE)
        self.setMinimumSize(800, 600)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_setup_panel())
        splitter.addWidget(self._build_map_panel())
        splitter.setSizes([300, 500])
        layout.addWidget(splitter, 1)

        # Setup is the first tab and can't be closed; runs are added after it.
        self.tabs = QTabWidget(self)
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(False)
        self.tabs.tabBar().setStyleSheet(run_tab_bar_style())
        self.tabs.addTab(central, SimulationWindowConsts.TAB_SETUP)
        self.tabs.tabBar().setTabButton(0, QTabBar.ButtonPosition.RightSide, None)
        self.tabs.tabBar().setTabButton(0, QTabBar.ButtonPosition.LeftSide, None)
        self.tabs.tabCloseRequested.connect(self._close_run_tab_at)
        self.tabs.currentChanged.connect(self._update_window_title)
        self.setCentralWidget(self.tabs)

    def _build_setup_panel(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        layout.addWidget(self._build_input_group())
        # The processes table absorbs any extra height.
        layout.addWidget(self._build_processes_group(), 1)
        layout.addWidget(self._build_output_group())

        self.run_simulation_btn = QPushButton("Run Simulation")
        self.run_simulation_btn.setMinimumHeight(40)
        self.run_simulation_btn.setStyleSheet(primary_button_style(14, "10px 20px"))
        layout.addWidget(self.run_simulation_btn)

        return panel

    def _build_input_group(self):
        """Input DEM, run length, and optional feature tracking."""
        group = QGroupBox("Input Setup")
        self.input_form = _new_form_layout(group)

        # Input DEM: browsed from the user's own filesystem.
        self.input_dem_field = FileBrowseField("Select a GeoTIFF DEM (.tif)")
        self.input_form.addRow(
            make_label_with_info(
                "Input DEM:",
                "Browse for a GeoTIFF (.tif) elevation model of the area you want to "
                "simulate. This is the starting terrain the simulation will evolve."
            ),
            self.input_dem_field,
        )

        self.period_edit = QLineEdit()
        self.input_form.addRow(
            make_label_with_info(
                "Total Duration:",
                "How long the simulation should run, in years. This is the total "
                "simulated time span, from start to finish."
            ),
            self.period_edit,
        )

        self.time_step_edit = QLineEdit()
        self.input_form.addRow(
            make_label_with_info(
                "Time Step:",
                "The size of each simulation step, in years. Smaller steps are more "
                "accurate but take longer to compute."
            ),
            self.time_step_edit,
        )

        # Boundary mode: a catchment drains through one outlet; a whole
        # mountain or volcano drains off every side, so needs open edges.
        self.drainage_combo = QComboBox()
        self.drainage_combo.addItem(SimulationWindowConsts.DRAINAGE_ONE_OUTLET, False)
        self.drainage_combo.addItem(SimulationWindowConsts.DRAINAGE_EVERY_EDGE, True)
        self.input_form.addRow(
            make_label_with_info(
                "Water Leaves Through:",
                "Where can water and sediment flow out of your area?\n\n"
                "One outlet: pick this when your DEM is a valley, basin or "
                "catchment. Everything drains to a single exit point, the lowest "
                "spot on the edge, like a river leaving its valley.\n\n"
                "Every edge: pick this when your DEM shows a whole mountain or "
                "volcano. Water runs off all sides, so it can leave anywhere "
                "around the edge of the map.\n\n"
                "Tip: with 'Every edge', the map edges don't erode, so leave some "
                "lower ground around the mountain."
            ),
            self.drainage_combo,
        )

        # The checkbox gets its own full-width row, followed by an info icon.
        self.track_feature_checkbox = QCheckBox("Track Interested Landscape Feature")
        track_row = QWidget()
        track_layout = QHBoxLayout(track_row)
        track_layout.setContentsMargins(0, 0, 0, 0)
        track_layout.setSpacing(4)
        track_layout.addWidget(self.track_feature_checkbox)
        track_layout.addWidget(make_info_icon(
            "Enable to monitor a specific feature (e.g. a river, ridge, or "
            "structure) and see when it's first affected by landscape change."
        ))
        track_layout.addStretch()
        self.input_form.addRow(track_row)

        # The next two rows are only shown while feature tracking is ticked
        # (see _toggle_feature_tracking).
        self.feature_shapefile_field = FileBrowseField("Upload shapefile (.shp)")
        self.input_form.addRow(QLabel("Feature Shapefile:"), self.feature_shapefile_field)

        # Change (in metres) at which the tracked feature counts as "first affected".
        self.first_effect_threshold_edit = QLineEdit()
        self.first_effect_threshold_edit.setText(f"{SimulationDefaults.FIRST_EFFECT_THRESHOLD:g}")
        self.first_effect_threshold_edit.setPlaceholderText(SimulationWindowConsts.FIRST_EFFECT_PLACEHOLDER)
        self.first_effect_threshold_edit.setToolTip(
            "Change (in metres) the tracked feature must reach for the app to report\n"
            "its 'first effect' time. Tectonic uplift is excluded from this measure."
        )
        self.input_form.addRow(
            QLabel("First-Effect Threshold (m):"), self.first_effect_threshold_edit
        )

        return group

    def _build_processes_group(self):
        """The table of earth surface processes, with an add button above it."""
        # No native title -- the heading below sits inline with the info icon,
        # which a QGroupBox's built-in title bar can't host.
        group = QGroupBox()
        layout = QVBoxLayout(group)

        header_layout = QHBoxLayout()
        header_layout.setSpacing(4)
        title = QLabel("Select earth surface processes you want to simulate")
        title.setStyleSheet("font-weight: 600; font-size: 13px;")
        header_layout.addWidget(title)
        header_layout.addWidget(make_info_icon(
            "Add the geomorphic processes (e.g. erosion, diffusion) that should "
            "drive this simulation. At least one process is required."
        ))
        header_layout.addStretch()
        layout.addLayout(header_layout)

        # A small labelled "+" button above the table, right-aligned, instead
        # of a full-width button -- the standard "add a row" pattern, with
        # text so its purpose isn't left to guesswork.
        add_btn_layout = QHBoxLayout()
        add_btn_layout.addStretch()
        self.add_component_btn = QPushButton("+ Add Process")
        self.add_component_btn.setStyleSheet("QPushButton { font-weight: 600; padding: 4px 10px; }")
        add_btn_layout.addWidget(self.add_component_btn)
        layout.addLayout(add_btn_layout)

        self.component_table = QTableWidget()
        self.component_table.setColumnCount(3)
        self.component_table.setHorizontalHeaderLabels(["Process", "Description", "Actions"])
        header = self.component_table.horizontalHeader()
        # Process needs room for its name plus the occasional "Required"
        # badge; Description absorbs whatever space is left.
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.component_table.setColumnWidth(0, 215)
        self.component_table.setColumnWidth(2, 130)
        layout.addWidget(self.component_table, 1)

        return group

    def _build_output_group(self):
        """Where results are saved. Kept separate from the inputs above
        because it's about where results land, not the simulation itself."""
        group = QGroupBox("Output")
        form = _new_form_layout(group)

        # Pre-filled in load_initial_data with the last folder the user picked
        # (or the app's default outputs folder); Browse changes it.
        self.output_folder_field = FileBrowseField("Select a folder to store simulation outputs")
        form.addRow(
            make_label_with_info(
                "Output Folder:",
                "Choose where this simulation's results (maps, logs, data) will be "
                "saved. Defaults to the last folder you used."
            ),
            self.output_folder_field,
        )

        return group

    def _build_map_panel(self):
        """Map preview of the chosen DEM, plus a summary line about it."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)

        group = QGroupBox("Location Preview")
        layout.addWidget(group)
        group_layout = QVBoxLayout(group)

        # Stretch factor 1 so the map absorbs all extra vertical space; the
        # toggle and DEM info line then hug directly beneath it.
        self.web_view = QWebEngineView()
        group_layout.addWidget(self.web_view, 1)

        self.show_dem_boundary_checkbox = QCheckBox("Show DEM Boundary (Yellow)")
        group_layout.addWidget(self.show_dem_boundary_checkbox, 0)

        self.dem_info_label = QLabel()
        self.dem_info_label.setWordWrap(True)
        self.dem_info_label.setTextFormat(Qt.TextFormat.RichText)
        self.dem_info_label.setStyleSheet("font-size: 11px; padding: 1px 2px;")
        mark_secondary_text(self.dem_info_label)
        self.dem_info_label.hide()
        group_layout.addWidget(self.dem_info_label, 0)

        return panel

    # ------------------------------------------------------------------
    # Behaviour
    # ------------------------------------------------------------------

    def closeEvent(self, event):
        running = [v for v in self._run_views() + self._detached_runs if v.is_running()]
        if running:
            answer = QMessageBox.question(
                self, SimulationWindowConsts.TITLE_RUN_STILL_GOING,
                SimulationWindowConsts.MSG_QUIT_WITH_RUNS.format(count=len(running)))
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            for view in running:
                view.stop_now()
        WindowManager.save_window_state(self)
        self.component_controller.close()
        super().closeEvent(event)

    def setup_connections(self):
        self.add_component_btn.clicked.connect(self.add_component)
        self.input_dem_field.browse_requested.connect(self._on_browse_input_dem)
        self.output_folder_field.browse_requested.connect(self._on_browse_output_folder)
        self.run_simulation_btn.clicked.connect(self.on_run_simulation_clicked)
        self.show_dem_boundary_checkbox.toggled.connect(self._on_toggle_dem_boundary)
        self.web_view.loadFinished.connect(self._on_map_load_finished)

        self.track_feature_checkbox.toggled.connect(self._toggle_feature_tracking)
        self.feature_shapefile_field.browse_requested.connect(self._on_browse_feature_shapefile)

    def on_run_simulation_clicked(self):
        if not self.table_manager.get_components():
            QMessageBox.warning(self, "No Processes Selected", "Please add at least one earth surface process before running the simulation.")
            return
        
        sim_params = self.collect_simulation_params()
        if not sim_params:
            return
        
        self.show_simulation_results(sim_params)
        
    def show_simulation_results(self, sim_params):
        """Starts the run in a new tab beside Setup and switches to it."""
        self._run_count += 1
        view = SimulationRunView(sim_params, self.controller)
        view.run_number = self._run_count
        dem_path = sim_params.get(SimulationParamKeys.INPUT_TIFF_PATH) or ""
        view.dem_name = os.path.splitext(os.path.basename(dem_path))[0] or "DEM"
        index = self.tabs.addTab(view, "")
        self.tabs.setTabToolTip(index, SimulationWindowConsts.RUN_TAB_TOOLTIP.format(dem_path=dem_path))
        self._label_run_tab(view)
        view.state_changed.connect(lambda _state, v=view: self._label_run_tab(v))
        view.close_requested.connect(lambda v=view: self._close_run_tab(v))
        self.tabs.setCurrentIndex(index)

    # ------------------------------------------------------------------
    # Run tabs
    # ------------------------------------------------------------------

    def _run_views(self):
        """The run tabs currently open (every tab after Setup)."""
        return [self.tabs.widget(i) for i in range(1, self.tabs.count())]

    def _label_run_tab(self, view):
        """Tab text says which run it is and whether it is still going."""
        index = self.tabs.indexOf(view)
        if index < 0:
            return
        template = {
            SimulationRunView.RUNNING: SimulationWindowConsts.RUN_TAB_RUNNING,
            SimulationRunView.FAILED: SimulationWindowConsts.RUN_TAB_FAILED,
        }.get(view.state, SimulationWindowConsts.RUN_TAB)
        self.tabs.setTabText(index, template.format(n=view.run_number, dem=view.dem_name))

    def _update_window_title(self, index):
        view = self.tabs.widget(index)
        if isinstance(view, SimulationRunView):
            self.setWindowTitle(SimulationWindowConsts.WINDOW_TITLE_RUN.format(n=view.run_number))
        else:
            self.setWindowTitle(SimulationWindowConsts.WINDOW_TITLE)

    def _close_run_tab_at(self, index):
        view = self.tabs.widget(index)
        if isinstance(view, SimulationRunView):
            self._close_run_tab(view)

    def _close_run_tab(self, view):
        """Closes a run's tab. A run that is still going is asked about
        first, then left to finish in the background (its files and log are
        still saved); the simulation itself can't be stopped part-way."""
        index = self.tabs.indexOf(view)
        if index < 0:
            return
        if view.is_running():
            answer = QMessageBox.question(self, SimulationWindowConsts.TITLE_RUN_STILL_GOING,
                                          SimulationWindowConsts.MSG_CLOSE_RUNNING_TAB)
            if answer != QMessageBox.StandardButton.Yes:
                return
            view.detach()
            self._detached_runs.append(view)
            self._release_timer.start()
        self.tabs.removeTab(index)
        view.hide()
        if view not in self._detached_runs:
            view.deleteLater()

    def _release_finished_runs(self):
        """Lets go of closed runs once they have finished."""
        for view in [v for v in self._detached_runs if not v.is_running()]:
            self._detached_runs.remove(view)
            view.deleteLater()
        if not self._detached_runs:
            self._release_timer.stop()

    def _on_map_load_finished(self, ok):
        """Re-applies overlays once the asynchronous MapLibre HTML has fully initialized."""
        if ok:
            if self.input_tiff_path and self.show_dem_boundary_checkbox.isChecked():
                self._on_toggle_dem_boundary(True)

            file_path = self.feature_shapefile_field.path()
            if self.track_feature_checkbox.isChecked() and file_path:
                try:
                    results = self.controller.load_shapefiles_as_geojson([file_path])
                    if results and len(results) > 0:
                        _, geojson_str = results[0]
                        self.map_widget.set_overlay('feature-tracker', geojson_str, line_color='white', fill_opacity=0.2)
                except Exception as e:
                    # Already reported to the user when the shapefile was picked.
                    logger.warning(f"Couldn't redraw the feature overlay: {e}")

    def load_initial_data(self):
        self.period_edit.setText(str(SimulationDefaults.PERIOD))
        self.time_step_edit.setText(str(SimulationDefaults.TIME_STEP))

        # Pre-fill with the last folder the user chose, else the app's own
        # default outputs location -- always a valid starting point, but
        # Browse lets them redirect this run's (and future runs') outputs
        # anywhere they like.
        default_output_dir = WindowManager.load_last_output_dir() or str(Config.OUTPUTS_DIR)
        self.output_folder_field.set_path(default_output_dir)

        # Hide the feature shapefile uploader initially
        self._toggle_feature_tracking(False)

        self.show_dem_boundary_checkbox.setChecked(False)
        self.map_widget.show_placeholder(
            "No DEM selected yet",
            "Browse for a GeoTIFF (.tif) above and its location will preview here."
        )

    @log_action("Opened Add Component Window")
    def add_component(self):
        remaining = self._remaining_component_types()
        if not remaining:
            return

        picker = ComponentTypePickerDialog(remaining, parent=self)
        if picker.exec() == QDialog.DialogCode.Accepted and picker.selected_component:
            self._open_add_dialog(picker.selected_component)

    def _open_add_dialog(self, component):
        dlg = AddComponentDlg(component=component, parent=self)
        dlg.component_added.connect(lambda c, params: self.table_manager.add_component(c, params))
        dlg.exec()
        # Parented to this window, so free it now rather than when the window closes.
        dlg.deleteLater()

    def _remaining_component_types(self):
        """Component types not already in the table -- what the picker offers."""
        all_components = self.component_controller.load_components()
        return [c for c in all_components if not self.table_manager.has_component(c.id)]

    def _update_add_button_state(self):
        if self._remaining_component_types():
            self.add_component_btn.setEnabled(True)
            self.add_component_btn.setToolTip("Add Process")
        else:
            self.add_component_btn.setEnabled(False)
            self.add_component_btn.setToolTip("All processes already added")

    def edit_component_at_index(self, index):
        comp_data = self.table_manager.get_component_at_index(index)
        if not comp_data:
            return

        component = comp_data[ComponentDataKeys.COMPONENT]
        params = comp_data[ComponentDataKeys.PARAMS]

        dlg = AddComponentDlg(component=component, initial_params=params, parent=self)

        def update_data(new_comp, new_params):
             self.table_manager.update_component(index, new_comp, new_params)

        # Connect the dialog's signal to our local update function
        dlg.component_added.connect(update_data)

        # Show the dialog
        dlg.exec()
        dlg.deleteLater()


    def _on_browse_input_dem(self):
        """Lets the user pick a GeoTIFF DEM from their own filesystem, then
        previews it: centres the map on the DEM, reads its size, resolution
        and CRS into the details, and draws its boundary."""
        from PyQt6.QtWidgets import QFileDialog
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Input DEM",
            "",
            "GeoTIFF Files (*.tif *.tiff)"
        )
        if not file_path:
            return

        self.input_tiff_path = file_path
        self.input_dem_field.set_path(file_path)
        self._load_input_preview()

    def _on_browse_output_folder(self):
        """Lets the user redirect where this (and future) simulations write
        their results, instead of always using the app's default outputs
        folder. The choice is remembered for next time via WindowManager."""
        from PyQt6.QtWidgets import QFileDialog
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select Output Folder",
            self.output_folder_field.path() or str(Config.OUTPUTS_DIR),
        )
        if not folder:
            return

        self.output_folder_field.set_path(folder)
        WindowManager.save_last_output_dir(folder)

    def _load_input_preview(self):
        """Renders the selected DEM: details panel + map preview centred on it."""
        if not self.input_tiff_path:
            return

        # Populate the resolution/details panel straight away (no map needed).
        self._show_dem_info(self.input_tiff_path)

        # Centre the map on the DEM's footprint. Overlays (boundary) are applied
        # in _on_map_load_finished once the fresh map HTML has initialised.
        try:
            bounds = self.controller.get_geotiff_bounds(self.input_tiff_path)
            if bounds is None:
                # No usable CRS: don't pretend the DEM is somewhere; say so.
                self.map_widget.show_placeholder(
                    SimulationWindowConsts.PLACEHOLDER_LOCATION_UNKNOWN,
                    SimulationWindowConsts.PLACEHOLDER_LOCATION_UNKNOWN_SUB,
                )
                self._append_dem_note(SimulationWindowConsts.DEM_LOCATION_UNKNOWN)
                return
            center_lat = (bounds["south"] + bounds["north"]) / 2
            center_lon = (bounds["west"] + bounds["east"]) / 2
            self.map_widget.load_map(center_lat, center_lon)
        except Exception as e:
            logger.error(f"Failed to preview input DEM: {e}")
            self.map_widget.show_placeholder(
                "Couldn't preview this DEM",
                "Make sure the file is a valid GeoTIFF, then try selecting it again.",
                is_error=True
            )

    def _on_toggle_dem_boundary(self, checked):
        if not checked:
            self.map_widget.remove_overlay('dem-boundary')
            return

        if not self.input_tiff_path:
            return

        try:
            geojson_str = self.controller.get_geotiff_boundary_geojson(self.input_tiff_path)
            if geojson_str:
                self.map_widget.set_overlay('dem-boundary', geojson_str, line_color='yellow', fill_opacity=0.0, fit_bounds=True)
        except Exception as e:
            logger.error(f"Failed to generate DEM boundary: {e}")

    def _show_dem_info(self, tiff_path):
        """Populates the DEM info label with size, resolution, CRS and elevation
        range so the user can sanity-check the input before running."""
        info = self.controller.get_geotiff_info(tiff_path)
        if not info:
            self.dem_info_label.clear()
            self.dem_info_label.hide()
            return

        elev = SimulationWindowConsts.VALUE_NA
        if info.get("min_elev") is not None:
            elev = f"{info['min_elev']}–{info['max_elev']} m"

        # Pixels aren't guaranteed square -- show both dimensions when they
        # differ instead of silently reporting only the X resolution (the
        # simulation itself uses both, so the preview should match). The
        # unit is the CRS's own (m, ft, degrees), not assumed to be metres.
        res_x, res_y = info["resolution"], info.get("resolution_y", info["resolution"])
        unit = info.get("resolution_unit", "")
        sep = "" if unit in ("", "°") else " "
        resolution = f"{res_x}{sep}{unit}" if res_x == res_y else f"{res_x}×{res_y}{sep}{unit}"

        # Compact single line, but each value is labelled so the user knows what
        # it is (e.g. "Resolution: 1.0 m" rather than a bare "1.0 m").
        area_km2 = info.get("area_km2")
        if area_km2 is None:
            area = SimulationWindowConsts.VALUE_NA
        elif area_km2 >= 10:
            area = f"{area_km2:,.0f} km²"
        elif area_km2 >= 1:
            area = f"{area_km2:.1f} km²"
        else:
            area = f"{area_km2:.2f} km²"

        values = dict(width=info["width"], height=info["height"], area=area, resolution=resolution,
                      crs=info["crs"], elev=elev, mean=info.get("mean_elev"))
        self.dem_info_label.setText(SimulationWindowConsts.DEM_INFO_LINE.format(**values))
        self.dem_info_label.setToolTip(SimulationWindowConsts.DEM_INFO_TOOLTIP.format(**values))
        self.dem_info_label.show()

    def _append_dem_note(self, note):
        """Adds a short note on its own line under the DEM details."""
        text = self.dem_info_label.text()
        self.dem_info_label.setText(f"{text}<br>{note}" if text else note)
        self.dem_info_label.show()
            
    def _toggle_feature_tracking(self, checked):
        # Hides or shows the whole form row: the label and its field together.
        self.input_form.setRowVisible(self.feature_shapefile_field, checked)
        self.input_form.setRowVisible(self.first_effect_threshold_edit, checked)
        if not checked:
            self.feature_shapefile_field.clear()
            self.map_widget.remove_overlay('feature-tracker')

    def _on_browse_feature_shapefile(self):
        from PyQt6.QtWidgets import QFileDialog
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Feature Shapefile",
            "",
            "Shapefiles (*.shp)"
        )
        if file_path:
            self.feature_shapefile_field.set_path(file_path)

            # Instantly draw the shapefile on the map and zoom to it.
            try:
                results = self.controller.load_shapefiles_as_geojson([file_path])
                if results and len(results) > 0:
                    _, geojson_str = results[0]
                    # Zoom to the feature so the user sees exactly where it sits.
                    self.map_widget.set_overlay('feature-tracker', geojson_str, line_color='white', fill_opacity=0.2, fit_bounds=True)
            except Exception as e:
                logger.error(f"Failed to generate feature tracking overlay: {e}")
                # Surface an actionable message: the most common cause is a
                # cloud-storage (OneDrive/iCloud/Dropbox) file that is still a
                # placeholder, or a shapefile missing its sidecar files.
                QMessageBox.warning(
                    self,
                    "Couldn't read shapefile",
                    "The selected shapefile couldn't be opened.\n\n"
                    "This usually means the app's process isn't allowed to read the folder, "
                    "which is common for cloud-storage locations (OneDrive/iCloud/Dropbox) on macOS.\n\n"
                    "Try one of these:\n"
                    "• Move/copy the shapefile (with its .shx, .dbf, .prj files) into a normal local "
                    "folder — e.g. Documents or the project's resources folder — and select it there.\n"
                    "• Grant your launcher file access: System Settings → Privacy & Security → "
                    "Full Disk Access → enable Terminal (or your IDE), then relaunch.\n"
                    "• Ensure the .shx, .dbf and .prj companion files sit next to the .shp.\n\n"
                    f"Details: {e}"
                )
            
    def collect_simulation_params(self):
        """Builds the final payload dictionary to pass to the Simulation Engine."""
        output_dir = self.output_folder_field.path()
        sim_params = SimulationValidator.validate_and_collect(
            parent_window=self,
            input_tiff_path=self.input_tiff_path,
            output_dir=output_dir,
            period_text=self.period_edit.text(),
            time_step_text=self.time_step_edit.text(),
            simulation_number=self.controller.get_next_simulation_number(output_dir),
            components_list=self.table_manager.get_components(),
            track_feature=self.track_feature_checkbox.isChecked(),
            open_edges=bool(self.drainage_combo.currentData()),
            feature_shapefile=self.feature_shapefile_field.path(),
            first_effect_threshold_text=self.first_effect_threshold_edit.text()
        )
        if not sim_params:
            return None

        # Inputs are valid; now make sure the output folder exists.
        try:
            self.controller.prepare_output_folder(output_dir)
        except OSError as e:
            QMessageBox.warning(self, SimulationValidatorConsts.TITLE_INVALID_OUTPUT,
                                SimulationValidatorConsts.MSG_OUTPUT_UNUSABLE.format(e))
            return None
        return sim_params
