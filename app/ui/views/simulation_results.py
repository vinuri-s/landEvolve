from PyQt6.QtWidgets import (
    QMainWindow, QVBoxLayout, QHBoxLayout, QPushButton,
    QWidget, QTabWidget, QMessageBox, QLabel, QSizePolicy
)
from PyQt6.QtCore import QTimer, Qt
from app.ui.themes import results_tab_bar_style
from app.ui.window_manager import WindowManager
from app.core.constants import (
    SimulationResultsWindowConsts, SimulationResultKeys
)
from app.core.logging.simulation_log import SimulationLogger
from app.ui.views.dialogs.simulation_stats_dialog import SimulationStatsDialog
from app.ui.widgets.progress_tracker import ProgressTrackerWidget
from app.ui.widgets.visualization_tabs.carousel_2d import Carousel2DWidget
from app.ui.widgets.visualization_tabs.three_d_window import ThreeDView

class SimulationResultsWindow(QMainWindow):
    """
    Displays simulation results in a unified window with 2D (Carousel) and 3D (Interactive) views.
    Runs the simulation first, then displays results.
    """
    def __init__(self, sim_params, controller, parent=None):
        super().__init__(parent)
        self.setWindowTitle(SimulationResultsWindowConsts.WINDOW_TITLE_PROGRESS)
        
        WindowManager.load_window_state(self)
        self.sim_params = sim_params
        self.simulation_controller = controller
        self.output_data = None
        self.image_paths = {} # To support legacy accessor if any
        self.final_stats_data = {}
        
        # Setup Initial UI (Progress)
        self.progress_tracker = ProgressTrackerWidget()
        self.setCentralWidget(self.progress_tracker)
        
        # Start Simulation
        self.simulation_worker = None
        self.start_real_simulation()

    def start_real_simulation(self):
        self.progress_tracker.start_tracking()
        
        from app.ui.workers import SimulationWorker
        self.simulation_worker = SimulationWorker(self.sim_params, self.simulation_controller)
        self.simulation_worker.progress_updated.connect(self.progress_tracker.handle_progress_message)
        self.simulation_worker.finished.connect(self.on_simulation_finished)
        self.simulation_worker.error_occurred.connect(self.on_simulation_error)
        self.simulation_worker.start()

    def is_running(self) -> bool:
        """True while this window's simulation or 3D build is still working."""
        if self.simulation_worker is not None and self.simulation_worker.isRunning():
            return True
        view_3d = getattr(self, "view_3d", None)
        return view_3d is not None and view_3d.is_busy()

    def on_simulation_finished(self, result):
        self.progress_tracker.stop_tracking()
        self.final_stats_data, log_messages = self.progress_tracker.get_stats_data()
            
        self.output_data = result
        self.image_paths = result
        self.setWindowTitle(SimulationResultsWindowConsts.WINDOW_TITLE_RESULTS)
        
        # Save full log file using our central writer class
        SimulationLogger.save_log_file(self.output_data, self.sim_params, self.final_stats_data, log_messages)
        
        # Switch to Results UI
        self.init_results_ui()
        
        # Build the 3D view in the background; it loads when ready.
        self.view_3d.generate_and_load(
            self.output_data.get(SimulationResultKeys.OUTPUT_DIR), self.simulation_controller)

    def on_simulation_error(self, error):
        self.progress_tracker.set_error_state(str(error))
        QMessageBox.critical(self, SimulationResultsWindowConsts.TITLE_SIMULATION_FAILED, str(error))

    def init_results_ui(self):
        """Builds the Tabbed UI."""
        # Create new central widget
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)

        # Tabs
        self.tabs = QTabWidget()
        # Equal-width tabs; selected in green, the rest in theme colours.
        self.tabs.setStyleSheet(results_tab_bar_style())
        # Run details (settings used, run time, memory) as a small info button
        # at the right end of the tab row: reads as "information", not as
        # navigation, and takes no height from the maps.
        self.btn_stats = QPushButton(SimulationResultsWindowConsts.BTN_SHOW_STATS)
        self.btn_stats.setToolTip(SimulationResultsWindowConsts.TT_SHOW_STATS)
        self.btn_stats.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stats.clicked.connect(self.show_stats_dialog)
        corner = QWidget()
        corner_layout = QHBoxLayout(corner)
        corner_layout.setContentsMargins(0, 0, 2, 2)
        corner_layout.addWidget(self.btn_stats)
        self.tabs.setCornerWidget(corner, Qt.Corner.TopRightCorner)
        main_layout.addWidget(self.tabs)

        # --- Tab 1: 2D Visualization (Carousel) ---
        self.tab_2d = Carousel2DWidget(self.image_paths, self.simulation_controller)
        self.tabs.addTab(self.tab_2d, SimulationResultsWindowConsts.TAB_2D_VISUALIZATION)
        
        # --- Tab 2: 3D Visualization (Interactive) ---
        self.view_3d = ThreeDView()
        self.tabs.addTab(self.view_3d, SimulationResultsWindowConsts.TAB_3D_VISUALIZATION)

        # --- Tab 3: Terrain Evolution (Interactive Plotly slider) ---
        self._add_terrain_timeline_tab()

        # --- Tab 4: Erosion Timeline (Interactive Plotly slider) ---
        self._add_timeline_tab()

        # --- Tab 5: Feature Tracking Map (interactive, only when a feature was tracked) ---
        self._add_feature_tracking_map_tab()

        # --- Tab 6: Analysis Plots (last) ---
        self._add_analysis_tab()

        # Bottom Button Area
        button_layout = QHBoxLayout()
        self.btn_close = QPushButton(SimulationResultsWindowConsts.BTN_CLOSE)
        self.btn_close.clicked.connect(self.close)

        # Headline numbers ("how much changed?") as one slim line, centred in
        # the window: always visible, but taking no height from the maps. A
        # spacer as wide as Close balances the bar so the line sits mid-window.
        summary = (self.output_data or {}).get(SimulationResultKeys.SUMMARY)
        if summary:
            from app.ui.widgets.summary_banner import SummaryBanner
            button_layout.addSpacing(self.btn_close.sizeHint().width())
            button_layout.addWidget(SummaryBanner(summary), 1)
        else:
            button_layout.addStretch()
        button_layout.addWidget(self.btn_close)
        
        main_layout.addLayout(button_layout)
        
        # Set default view using QTimer to ensure layout is ready
        QTimer.singleShot(0, self.tab_2d.show_final)

    def _add_timeline_tab(self):
        """Adds the interactive sediment-flow timeline (Plotly slider) tab."""
        from PyQt6.QtWebEngineWidgets import QWebEngineView
        from PyQt6.QtCore import QUrl

        timeline_html = self.image_paths.get(SimulationResultKeys.TIMELINE_HTML)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)

        if self.simulation_controller.result_file_exists(timeline_html):
            web_view = QWebEngineView()
            web_view.setUrl(QUrl.fromLocalFile(timeline_html))
            layout.addWidget(web_view)
        else:
            lbl = QLabel(SimulationResultsWindowConsts.LBL_TIMELINE_NOT_AVAILABLE)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(lbl)

        self.tabs.addTab(container, SimulationResultsWindowConsts.TAB_TIMELINE)

    def _add_terrain_timeline_tab(self):
        """Adds the interactive terrain-elevation evolution (Plotly slider) tab."""
        from PyQt6.QtWebEngineWidgets import QWebEngineView
        from PyQt6.QtCore import QUrl

        terrain_timeline_html = self.image_paths.get(SimulationResultKeys.TERRAIN_TIMELINE_HTML)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)

        if self.simulation_controller.result_file_exists(terrain_timeline_html):
            web_view = QWebEngineView()
            web_view.setUrl(QUrl.fromLocalFile(terrain_timeline_html))
            layout.addWidget(web_view)
        else:
            lbl = QLabel(SimulationResultsWindowConsts.LBL_TERRAIN_TIMELINE_NOT_AVAILABLE)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(lbl)

        self.tabs.addTab(container, SimulationResultsWindowConsts.TAB_TERRAIN_TIMELINE)

    def _add_feature_tracking_map_tab(self):
        """Adds the interactive tracked-feature erosion/deposition map
        (Plotly slider), cropped to just the polygon. Only called when a
        feature was actually tracked, so this tab never appears otherwise."""
        from PyQt6.QtWebEngineWidgets import QWebEngineView
        from PyQt6.QtCore import QUrl

        tracker_timeline_html = self.image_paths.get(SimulationResultKeys.TRACKER_TIMELINE_HTML)
        if not self.simulation_controller.result_file_exists(tracker_timeline_html):
            return

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)

        # First-effect and max-change are now shown as markers/legend on the
        # map itself (see generate_feature_tracking_timeline_html), so the
        # web view is the only thing in this tab and gets the full canvas.
        web_view = QWebEngineView()
        web_view.setUrl(QUrl.fromLocalFile(tracker_timeline_html))
        web_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(web_view)

        self.tabs.addTab(container, SimulationResultsWindowConsts.TAB_FEATURE_TRACKING_MAP)

    def _add_analysis_tab(self):
        """Adds the scientific-analysis gallery tab."""
        from app.ui.widgets.visualization_tabs.analysis_gallery import AnalysisGalleryWidget

        # Only the plots this run actually produced.
        plots = []
        for key, title, description in SimulationResultsWindowConsts.ANALYSIS_PLOTS:
            path = self.image_paths.get(key)
            if self.simulation_controller.result_file_exists(path):
                plots.append((title, path, description))

        gallery = AnalysisGalleryWidget(plots)
        self.tabs.addTab(gallery, SimulationResultsWindowConsts.TAB_ANALYSIS)

    def show_stats_dialog(self):
        """Calculates stats and shows the dialog."""
        dlg = SimulationStatsDialog(self.final_stats_data, self.sim_params, self.output_data, self)
        dlg.exec()

    def closeEvent(self, event):
        WindowManager.save_window_state(self)
        super().closeEvent(event)
