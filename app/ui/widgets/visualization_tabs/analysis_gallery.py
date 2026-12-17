from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QSplitter, QSizePolicy, QToolButton, QCheckBox
)
import os
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtCore import Qt
from app.core.constants import AnalysisGalleryConsts, SimulationResultsWindowConsts
from app.ui.themes import mark_secondary_text
from app.ui.widgets.zoomable_image_view import ZoomableImageView, ZoomControls


class AnalysisGalleryWidget(QWidget):
    """Scientific analysis plots in a list + viewer layout, like most analysis
    tools: a list of the available plots on the left, and the selected plot
    on the right with a one-line explanation of what it shows and a small
    toolbar (zoom in, zoom out, fit to view).

    Entries without an image path are skipped; the caller passes only plots
    the run produced. Up/Down (in the list) and Left/Right (anywhere in the
    tab) move between plots.
    """

    def __init__(self, plots, parent=None):
        """plots: list of (title, image_path) or (title, image_path,
        description) tuples."""
        super().__init__(parent)
        self.items = []
        for entry in plots:
            title, path = entry[0], entry[1]
            desc = entry[2] if len(entry) > 2 else ""
            if path:
                self.items.append((title, path, desc))
        self.index = 0
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)

        if not self.items:
            lbl = QLabel(SimulationResultsWindowConsts.LBL_ANALYSIS_NOT_AVAILABLE)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(lbl)
            return

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        # ---- Left: list of plots ------------------------------------------
        side = QWidget()
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(0, 0, 6, 0)
        heading = QLabel(AnalysisGalleryConsts.LBL_HEADING)
        heading.setStyleSheet("font-size: 13px; font-weight: bold;")
        side_lay.addWidget(heading)

        self.list = QListWidget()
        self.list.setSpacing(2)
        self.list.setWordWrap(True)
        self.list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.list.setStyleSheet("QListWidget { font-size: 13px; } "
                                "QListWidget::item { padding: 7px 6px; }")
        for title, _, desc in self.items:
            item = QListWidgetItem(title)
            if desc:
                item.setToolTip(desc)
            self.list.addItem(item)
        self.list.currentRowChanged.connect(self.jump_to)
        side_lay.addWidget(self.list, 1)
        side.setMinimumWidth(220)
        side.setMaximumWidth(380)
        splitter.addWidget(side)
        self.side = side

        # ---- Right: header + toolbar + viewer ------------------------------
        main = QWidget()
        main_lay = QVBoxLayout(main)
        main_lay.setContentsMargins(6, 0, 0, 0)
        main_lay.setSpacing(4)

        header = QHBoxLayout()
        # Folds the list away so the plot gets the whole width; Left/Right
        # still move between plots while it is hidden.
        self.toggle_list_btn = QToolButton()
        self.toggle_list_btn.setAutoRaise(True)
        self.toggle_list_btn.clicked.connect(lambda: self.set_list_visible(self.side.isHidden()))
        header.addWidget(self.toggle_list_btn, 0, Qt.AlignmentFlag.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.lbl_title = QLabel()
        self.lbl_title.setStyleSheet("font-size: 15px; font-weight: bold;")
        titles.addWidget(self.lbl_title)
        self.lbl_desc = QLabel()
        self.lbl_desc.setWordWrap(True)
        mark_secondary_text(self.lbl_desc)
        titles.addWidget(self.lbl_desc)
        header.addLayout(titles, 1)

        # Fits the panel by default; Ctrl+wheel zooms to native resolution
        # and click-drag pans. Small zoom in / zoom out / fit icons sit at the
        # right of the header.
        self.lbl_image = ZoomableImageView()
        # For maps saved with the run's sites on them (and a copy without).
        self.chk_sites = QCheckBox(AnalysisGalleryConsts.CHK_SHOW_SITES)
        self.chk_sites.setToolTip(AnalysisGalleryConsts.TT_SHOW_SITES)
        self.chk_sites.setChecked(True)
        self.chk_sites.toggled.connect(lambda _: self._load_current())
        header.addWidget(self.chk_sites, 0, Qt.AlignmentFlag.AlignTop)
        header.addWidget(ZoomControls(self.lbl_image), 0, Qt.AlignmentFlag.AlignTop)
        main_lay.addLayout(header)
        self.lbl_image.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.lbl_image.setMinimumSize(400, 300)
        main_lay.addWidget(self.lbl_image, 1)

        hint = QLabel(AnalysisGalleryConsts.LBL_HINT)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark_secondary_text(hint)
        main_lay.addWidget(hint)

        splitter.addWidget(main)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([290, 1000])
        layout.addWidget(splitter)

        QShortcut(QKeySequence(Qt.Key.Key_Left), self, activated=self.show_prev)
        QShortcut(QKeySequence(Qt.Key.Key_Right), self, activated=self.show_next)

        self.list.setCurrentRow(0)
        self.set_list_visible(True)
        self._load_current()

    def set_list_visible(self, visible):
        """Shows or folds away the list of plots."""
        self.side.setVisible(visible)
        c = AnalysisGalleryConsts
        self.toggle_list_btn.setText(c.BTN_HIDE_LIST if visible else c.BTN_SHOW_LIST)
        self.toggle_list_btn.setToolTip(c.TT_HIDE_LIST if visible else c.TT_SHOW_LIST)

    def _load_current(self):
        title, path, desc = self.items[self.index]
        self.lbl_title.setText(title)
        self.lbl_desc.setText(desc)
        self.lbl_desc.setVisible(bool(desc))
        from app.engine.io import nosites_path
        without = nosites_path(path)
        has_sites = os.path.exists(without)
        self.chk_sites.setVisible(has_sites)
        self.lbl_image.load(without if has_sites and not self.chk_sites.isChecked() else path)

        # Keep the list in sync without re-triggering jump_to.
        self.list.blockSignals(True)
        self.list.setCurrentRow(self.index)
        self.list.blockSignals(False)

    def show_prev(self):
        if self.index > 0:
            self.index -= 1
            self._load_current()

    def show_next(self):
        if self.index < len(self.items) - 1:
            self.index += 1
            self._load_current()

    def jump_to(self, idx):
        if 0 <= idx < len(self.items) and idx != self.index:
            self.index = idx
            self._load_current()
