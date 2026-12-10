from PyQt6.QtWidgets import QVBoxLayout, QHBoxLayout, QWidget, QLabel, QDoubleSpinBox, QPushButton, QCheckBox
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebEngineCore import QWebEngineSettings
from PyQt6.QtCore import QUrl
from app.core.constants import Carousel2DWidgetConsts, ThreeDViewConsts
from app.core.logging.manager import LogManager

logger = LogManager.get_logger("ui")

class ThreeDView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        
        # Scale Controls (similar to 2D view)
        self.scale_controls = QWidget()
        scale_layout = QHBoxLayout(self.scale_controls)
        
        self.lbl_scale = QLabel(Carousel2DWidgetConsts.LBL_SCALE_RANGE)
        scale_layout.addWidget(self.lbl_scale)
        self.lbl_scale.setToolTip(Carousel2DWidgetConsts.TT_SCALE_RANGE)
        
        self.spin_scale = QDoubleSpinBox()
        self.spin_scale.setRange(0.01, 10000.0)
        self.spin_scale.setDecimals(2)
        self.spin_scale.setValue(1.0)
        self.spin_scale.setSingleStep(0.1)
        self.spin_scale.setToolTip(Carousel2DWidgetConsts.TT_SCALE_RANGE)
        scale_layout.addWidget(self.spin_scale)
        
        self.btn_apply_scale = QPushButton(Carousel2DWidgetConsts.BTN_APPLY_SCALE)
        self.btn_apply_scale.clicked.connect(self.apply_custom_scale)
        scale_layout.addWidget(self.btn_apply_scale)
        
        self.btn_reset_scale = QPushButton(Carousel2DWidgetConsts.BTN_RESET_SCALE)
        self.btn_reset_scale.clicked.connect(self.reset_scale)
        scale_layout.addWidget(self.btn_reset_scale)

        # Tectonic-uplift removal for the difference surface (only shown when a
        # Tectonics run produced an uplift raster). Default on.
        self._uplift_available = False
        self.chk_remove_uplift = QCheckBox(Carousel2DWidgetConsts.CHK_REMOVE_UPLIFT)
        self.chk_remove_uplift.setToolTip(ThreeDViewConsts.TT_REMOVE_UPLIFT)
        self.chk_remove_uplift.setChecked(True)
        self.chk_remove_uplift.setVisible(False)
        self.chk_remove_uplift.toggled.connect(self.on_remove_uplift_toggled)
        scale_layout.addWidget(self.chk_remove_uplift)

        from PyQt6.QtWidgets import QSizePolicy
        self.scale_controls.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        
        self.scale_controls.hide()
        
        scale_layout.addStretch()
        self.layout.addWidget(self.scale_controls, stretch=0)
        
        # Web View
        self.web_view = QWebEngineView()
        settings = self.web_view.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        
        self.web_view.titleChanged.connect(self.on_title_changed)
        self.web_view.loadFinished.connect(self.on_load_finished)
        
        self.web_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.layout.addWidget(self.web_view, stretch=1)
        
        # The finished run this view shows, and the background build (if any).
        self._output_dir = None
        self._controller = None
        self._worker = None
        self._pending_auto_scale = False

    def apply_custom_scale(self):
        val = self.spin_scale.value()
        self._regenerate_and_reload(vmin=-val, vmax=val)
        
    def reset_scale(self):
        self._regenerate_and_reload(vmin=None, vmax=None, force_diff_mode=True)

    def on_remove_uplift_toggled(self):
        # Rebuild the difference surface with/without uplift and show it.
        self._regenerate_and_reload(vmin=None, vmax=None, force_diff_mode=True)
        
    def _regenerate_and_reload(self, vmin, vmax, force_diff_mode=False):
        if not (self._output_dir and self._controller):
            return
        if vmin is not None or vmax is not None or force_diff_mode:
            self.scale_controls.show()
        else:
            self.scale_controls.hide()
        self._start_build(vmin, vmax, force_diff_mode)

    def on_title_changed(self, title):
        if title == "SHOW_SCALE_CONTROLS":
            self.scale_controls.show()
        elif title == "HIDE_SCALE_CONTROLS":
            self.scale_controls.hide()

    def on_load_finished(self, ok):
        if not ok:
            return
        # Plotly renders each updatemenu button as an SVG group containing a
        # background <rect> plus a <text>/<tspan> label. Most of a button's
        # clickable area is the (text-less) rect, so matching only the exact
        # click target's textContent misses clicks that land there -- that's
        # why this used to need two clicks (the first click that happened to
        # hit the rect did nothing). Walk up a few ancestor levels from the
        # click target instead, so the button's group -- not just its text
        # node -- is what gets matched.
        js = """
        document.addEventListener('click', function(e) {
            var el = e.target;
            for (var i = 0; el && i < 5; i++, el = el.parentElement) {
                var text = (el.textContent || '').trim();
                if (text === 'Difference Map') {
                    window.document.title = 'SHOW_SCALE_CONTROLS';
                    return;
                }
                if (text === 'Output Elevation' || text === 'Input Elevation') {
                    window.document.title = 'HIDE_SCALE_CONTROLS';
                    return;
                }
            }
        });
        """
        self.web_view.page().runJavaScript(js)
        
    def load_plot(self, html_path):
        if not html_path:
            logger.error(ThreeDViewConsts.LOG_FILE_NOT_FOUND.format(html_path))
            return
            
        self.web_view.setUrl(QUrl.fromLocalFile(html_path))

    def generate_and_load(self, output_dir, controller):
        """Build the 3D before/after view for a finished run in the
        background and load it when ready, so the window stays responsive
        on large grids."""
        self._output_dir = output_dir
        self._controller = controller
        if not output_dir:
            return
        # Tectonic uplift available? Show the toggle and honour its state.
        self._uplift_available = controller.run_has_uplift(output_dir)
        self.chk_remove_uplift.setVisible(self._uplift_available)
        self._start_build(None, None, False)

    def is_busy(self) -> bool:
        """True while a 3D view is being built in the background."""
        return self._worker is not None and self._worker.isRunning()

    def _start_build(self, vmin, vmax, force_diff_mode):
        if self.is_busy():
            return  # controls are disabled while building; ignore stray calls
        from app.ui.workers import TaskWorker
        remove_uplift = self._uplift_available and self.chk_remove_uplift.isChecked()
        self._pending_auto_scale = vmin is None and vmax is None
        self._set_controls_enabled(False)
        self.web_view.setHtml(f"<p style='font-family:sans-serif;color:#888;"
                              f"text-align:center;margin-top:20%'>{ThreeDViewConsts.LBL_BUILDING}</p>")
        self._worker = TaskWorker(self._controller.generate_3d_for_run, self._output_dir,
                                  vmin=vmin, vmax=vmax, force_diff_mode=force_diff_mode,
                                  remove_uplift=remove_uplift)
        self._worker.done.connect(self._on_build_done)
        self._worker.failed.connect(self._on_build_failed)
        self._worker.start()

    def _set_controls_enabled(self, enabled):
        for w in (self.spin_scale, self.btn_apply_scale, self.btn_reset_scale, self.chk_remove_uplift):
            w.setEnabled(enabled)

    def _on_build_done(self, outcome):
        self._set_controls_enabled(True)
        result, html_path = outcome
        if result is False or not result:
            self._on_build_failed(ThreeDViewConsts.LOG_GENERATION_FAILED)
            return
        self.load_plot(html_path)
        # After an auto scale, show the computed range in the spin box.
        if self._pending_auto_scale and isinstance(result, float):
            self.spin_scale.blockSignals(True)
            self.spin_scale.setValue(result)
            self.spin_scale.blockSignals(False)

    def _on_build_failed(self, message):
        self._set_controls_enabled(True)
        self.web_view.setHtml(f"<p style='font-family:sans-serif;color:#888;"
                              f"text-align:center;margin-top:20%'>{ThreeDViewConsts.LBL_FAILED}</p>")
        logger.error(f"{ThreeDViewConsts.LOG_GENERATION_FAILED}: {message}")
