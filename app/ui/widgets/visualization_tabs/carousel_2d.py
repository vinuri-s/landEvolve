from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QDoubleSpinBox, QCheckBox
from PyQt6.QtCore import Qt
from app.core.constants import SimulationResultKeys, Carousel2DWidgetConsts
from app.ui.widgets.zoomable_image_view import ZoomableImageView, ZoomControls

class Carousel2DWidget(QWidget):
    """
    Responsibility: Manages the '2D Visualization' tab UI.
    Shows the run's Input/Final/Difference map images and the difference
    map's scale controls; redrawing the difference map goes through the
    controller.
    """
    def __init__(self, image_paths: dict, controller=None, parent=None):
        super().__init__(parent)
        self.image_paths = image_paths
        self.controller = controller

        self.setup_ui()
        
    def setup_ui(self):
        layout = QVBoxLayout(self)

        # Image Display Area -- fits the panel by default; Ctrl+wheel zooms in
        # to native resolution and click-drag pans, so a viewer isn't stuck
        # only ever seeing the plot downsampled to the panel size.
        self.lbl_image = ZoomableImageView()

        # Controls sit above the map, as in the 3D tab: the map choice on the
        # left and the zoom icons on the right, then (for the Difference Map
        # only) the scale controls on their own row. Each map image carries
        # its own title, and the checked button shows which one is open.
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)

        self.btn_input = QPushButton(Carousel2DWidgetConsts.BTN_INPUT)
        self.btn_input.setCheckable(True)
        self.btn_input.clicked.connect(self.show_input)
        toolbar.addWidget(self.btn_input)

        self.btn_final = QPushButton(Carousel2DWidgetConsts.BTN_FINAL)
        self.btn_final.setCheckable(True)
        self.btn_final.clicked.connect(self.show_final)
        toolbar.addWidget(self.btn_final)

        self.btn_diff = QPushButton(Carousel2DWidgetConsts.BTN_DIFF)
        self.btn_diff.setCheckable(True)
        self.btn_diff.clicked.connect(self.show_diff)
        toolbar.addWidget(self.btn_diff)

        self.button_group = [self.btn_input, self.btn_final, self.btn_diff]

        toolbar.addStretch()
        toolbar.addWidget(ZoomControls(self.lbl_image))
        layout.addLayout(toolbar)

        # Scale Controls (Hidden by default, shown for Difference Map)
        self.scale_controls = QWidget()
        scale_layout = QHBoxLayout(self.scale_controls)
        scale_layout.setContentsMargins(0, 2, 0, 2)

        self.lbl_scale = QLabel(Carousel2DWidgetConsts.LBL_SCALE_RANGE)
        scale_layout.addWidget(self.lbl_scale)
        self.lbl_scale.setToolTip(Carousel2DWidgetConsts.TT_SCALE_RANGE)

        diff_max = self.image_paths.get(SimulationResultKeys.DIFF_MAX, 1.0)

        self.spin_scale = QDoubleSpinBox()
        self.spin_scale.setRange(0.01, 10000.0)
        self.spin_scale.setDecimals(2)
        self.spin_scale.setValue(float(diff_max))
        self.spin_scale.setSingleStep(0.1)
        self.spin_scale.setToolTip(Carousel2DWidgetConsts.TT_SCALE_RANGE)
        scale_layout.addWidget(self.spin_scale)

        self.btn_apply_scale = QPushButton(Carousel2DWidgetConsts.BTN_APPLY_SCALE)
        self.btn_apply_scale.clicked.connect(self.apply_custom_scale)
        scale_layout.addWidget(self.btn_apply_scale)

        self.btn_reset_scale = QPushButton(Carousel2DWidgetConsts.BTN_RESET_SCALE)
        self.btn_reset_scale.clicked.connect(self.reset_scale)
        scale_layout.addWidget(self.btn_reset_scale)

        self.chk_symlog = QCheckBox(Carousel2DWidgetConsts.CHK_SYMLOG)
        self.chk_symlog.setToolTip(Carousel2DWidgetConsts.TT_SYMLOG)
        self.chk_symlog.toggled.connect(self.on_symlog_toggled)
        scale_layout.addWidget(self.chk_symlog)

        # Tectonic-uplift removal: only meaningful when a geomorphic (uplift-
        # removed) difference map was produced (i.e. a Tectonics run). Default on
        # so the erosion signal is visible instead of the uniform uplift.
        self._has_geomorphic = bool(self.image_paths.get(SimulationResultKeys.GEOMORPHIC_CHANGE_PLOT))
        self.chk_remove_uplift = QCheckBox(Carousel2DWidgetConsts.CHK_REMOVE_UPLIFT)
        self.chk_remove_uplift.setToolTip(Carousel2DWidgetConsts.TT_REMOVE_UPLIFT)
        self.chk_remove_uplift.setChecked(self._has_geomorphic)
        self.chk_remove_uplift.setVisible(self._has_geomorphic)
        self.chk_remove_uplift.toggled.connect(self.on_remove_uplift_toggled)
        scale_layout.addWidget(self.chk_remove_uplift)

        # The run's sites on the difference map: shown by default; unticking
        # redraws a copy without them (the saved map keeps them).
        import os
        from app.engine.io import SITE_OUTLINES_FILE
        out_dir = self.image_paths.get(SimulationResultKeys.OUTPUT_DIR)
        self._has_sites = bool(out_dir) and os.path.exists(os.path.join(out_dir, SITE_OUTLINES_FILE))
        self.chk_sites = QCheckBox(Carousel2DWidgetConsts.CHK_SHOW_SITES)
        self.chk_sites.setToolTip(Carousel2DWidgetConsts.TT_SHOW_SITES)
        self.chk_sites.setChecked(True)
        self.chk_sites.setVisible(self._has_sites)
        self.chk_sites.toggled.connect(self.on_symlog_toggled)
        scale_layout.addWidget(self.chk_sites)
        scale_layout.addStretch()

        self.scale_controls.hide()
        layout.addWidget(self.scale_controls)
        # True once the user applies their own scale range; Reset to Auto
        # (or switching uplift removal) goes back to the automatic one.
        self._custom_scale = False

        self.lbl_image.set_placeholder(Carousel2DWidgetConsts.LBL_LOADING)
        self.lbl_image.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.lbl_image.setMinimumSize(400, 300)
        layout.addWidget(self.lbl_image, 1)

    def _uplift_removed(self):
        """True when the uplift-removed (geomorphic) difference map is shown."""
        return self._has_geomorphic and self.chk_remove_uplift.isChecked()

    def _active_diff_key(self):
        """Result key for the difference image to show, honouring uplift removal."""
        if self._uplift_removed():
            return SimulationResultKeys.GEOMORPHIC_CHANGE_PLOT
        return SimulationResultKeys.CHANGE_PLOT

    def on_remove_uplift_toggled(self):
        # Reload the matching precomputed difference image at auto scale.
        self._custom_scale = False
        self.chk_symlog.setChecked(False)
        self.show_diff()
        if self._has_sites and not self.chk_sites.isChecked():
            self._regenerate_diff_map(vmin=None, vmax=None)

    def apply_custom_scale(self):
        self._custom_scale = True
        val = self.spin_scale.value()
        self._regenerate_diff_map(vmin=-val, vmax=val)

    def reset_scale(self):
        self._custom_scale = False
        self._regenerate_diff_map(vmin=None, vmax=None)

    def on_symlog_toggled(self):
        # Re-render with the new scaling mode, keeping the range: the user's
        # own value if they applied one, otherwise the automatic one (so the
        # map's caption doesn't call the automatic value "set by you").
        if self._custom_scale:
            val = self.spin_scale.value()
            self._regenerate_diff_map(vmin=-val, vmax=val)
        else:
            self._regenerate_diff_map(vmin=None, vmax=None)

    def _regenerate_diff_map(self, vmin, vmax):
        if not self.controller:
            return

        output_dir = self.image_paths.get(SimulationResultKeys.OUTPUT_DIR)
        if not output_dir:
            return

        diff_png = self.image_paths.get(self._active_diff_key())
        if not diff_png:
            return
        scaling = "symlog" if self.chk_symlog.isChecked() else "linear"
        show_sites = self.chk_sites.isChecked()
        if self._has_sites and not show_sites:
            from app.engine.io import nosites_path
            diff_png = nosites_path(diff_png)

        result = self.controller.regenerate_run_difference_map(
            output_dir, diff_png, geomorphic=self._uplift_removed(),
            vmin=vmin, vmax=vmax, scaling=scaling, show_sites=show_sites)
        if result is not False:
            # Reload the image to show updated scale
            self.lbl_image.load(diff_png)

            # Update spinbox if it was an auto-reset and we got a valid number back
            if vmin is None and vmax is None and isinstance(result, (int, float)):
                self.spin_scale.blockSignals(True)
                self.spin_scale.setValue(float(result))
                self.spin_scale.blockSignals(False)

    def _update_2d_display(self, result_key: str, active_btn: QPushButton):
        """Helper to switch the currently displayed 2D map."""
        for btn in self.button_group:
            btn.setChecked(btn == active_btn)

        if active_btn == self.btn_diff:
            self.scale_controls.show()
        else:
            self.scale_controls.hide()
            
        image_path = self.image_paths.get(result_key)
        self.lbl_image.load(image_path)

    def show_input(self):
        self._update_2d_display(SimulationResultKeys.INITIAL_PLOT, self.btn_input)

    def show_final(self):
        self._update_2d_display(SimulationResultKeys.FINAL_PLOT, self.btn_final)

    def show_diff(self):
        self._update_2d_display(self._active_diff_key(), self.btn_diff)
