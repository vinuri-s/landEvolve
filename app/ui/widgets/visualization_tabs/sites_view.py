"""The Site Impact tab of a run: one row of numbers per site, the sites on
the whole change map (live: clicking the table points things out on it), and
a chart of their change over time."""
import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QSplitter,
                             QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from app.core.constants import SimulationResultsWindowConsts as C
from app.core.logging.manager import LogManager
from app.engine.feature_tracker import STATUS_COLOURS
from app.ui.themes import mark_secondary_text
from app.ui.widgets.zoomable_image_view import ZoomableImageView, ZoomControls

logger = LogManager.get_logger(__name__)


def _metres(v):
    return f"{v:.2f} m" if abs(v) >= 0.01 or v == 0 else f"{v * 1000:.1f} mm"


def _volume(v):
    return f"{v:,.0f} m³" if v >= 1 else f"{v:.2f} m³"


class SitesView(QWidget):
    """`sites` is the dict SiteTracker.export returned for the run."""

    def __init__(self, sites: dict, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)

        rows = sites.get("sites", [])
        self.table = QTableWidget(len(rows), len(C.SITES_COLUMNS))
        self.table.setHorizontalHeaderLabels(C.SITES_COLUMNS)
        self.table.horizontalHeaderItem(1).setToolTip(C.TT_SITES_STATUS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSortingEnabled(False)
        for r, s in enumerate(rows):
            first = s.get("first_affected_years")
            cells = (
                f"{r + 1}. {s['site']}",   # the number on the map and chart
                s["status"],
                C.SITES_YEARS.format(round(first, 1)) if first is not None else C.SITES_NEVER,
                _metres(s["max_lowered_m"]),
                _metres(s["max_raised_m"]),
                _volume(s["volume_lost_m3"]),
                _volume(s["volume_deposited_m3"]),
                f"{s['area_changed_pct']:.0f}%",
            )
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if c > 1:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 1:
                    item.setBackground(QColor(STATUS_COLOURS.get(text, "#888888")))
                    item.setForeground(QColor("white"))
                    item.setToolTip(C.TT_SITES_STATUS)
                self.table.setItem(r, c, item)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        # Show every row without scrolling when there are only a few sites.
        visible = min(len(rows), 8)
        self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height()
                                  + visible * self.table.verticalHeader().defaultSectionSize() + 4)

        note = C.SITES_NOTE.format(threshold=sites.get("threshold", 0.0),
                                   auto=C.SITES_NOTE_AUTO if sites.get("automatic") else "")
        if sites.get("skipped"):
            note += C.SITES_SKIPPED.format(names=", ".join(sites["skipped"]))
        self.note = QLabel(note)
        self.note.setWordWrap(True)
        mark_secondary_text(self.note)

        # The sites map (live, so the table can point things out on it; a
        # picture for runs saved before that) and the change chart.
        self.rows = rows
        self.threshold = float(sites.get("threshold", 0.0))
        self.live_map = self._make_live_map(sites)
        self.map_view = None if self.live_map else ZoomableImageView()
        self.chart_view = ZoomableImageView()
        splitter = QSplitter(Qt.Orientation.Horizontal)
        if self.live_map:
            splitter.addWidget(self.live_map)
            hint = QLabel(C.SITES_HINT)
            hint.setWordWrap(True)
            mark_secondary_text(hint)
            layout.addWidget(hint)
            self.table.cellClicked.connect(self.on_cell_clicked)
            self.table.setCursor(Qt.CursorShape.PointingHandCursor)
        panes = ((self.chart_view, sites.get("change_png")),)
        if self.map_view:
            panes = ((self.map_view, sites.get("map_png")),) + panes
        for view, path in panes:
            pane = QWidget()
            pane_layout = QVBoxLayout(pane)
            pane_layout.setContentsMargins(0, 0, 0, 0)
            bar = QHBoxLayout()
            bar.addStretch()
            bar.addWidget(ZoomControls(view))
            pane_layout.addLayout(bar)
            pane_layout.addWidget(view, 1)
            if path:
                view.load(path)
            splitter.addWidget(pane)
        splitter.setSizes([600, 500])

        layout.insertWidget(0, self.table)
        layout.insertWidget(1, self.note)
        layout.addWidget(splitter, 1)

    def _make_live_map(self, sites):
        """The live map, from the data the run saved; None when there is
        none (an older run, or no change map) or it can't be read."""
        import os
        path = sites.get("map_data")
        if not path or not os.path.exists(path):
            return None
        try:
            from app.engine.io import load_site_outlines
            from app.ui.widgets.visualization_tabs.site_map import SiteMapView
            data = np.load(path)
            cell = data["cell_size"]
            cell_size = None if not cell.size or not cell.any() else (
                float(cell[0]) if cell.size == 1 else tuple(float(v) for v in cell))
            hill = data["hillshade"] if data["hillshade"].size else None
            outlines = load_site_outlines(os.path.dirname(path)) or []
            return SiteMapView(data["change"], hill, cell_size, outlines, self.threshold)
        except Exception as e:
            logger.warning(f"Site Impact: showing the saved picture instead of the live map ({e}).")
            return None

    def on_cell_clicked(self, row, col):
        """Points out on the map what the clicked cell is about."""
        if not self.live_map or not (0 <= row < len(self.rows)):
            return
        s = self.rows[row]
        spots = s.get("spots") or {}
        t = self.threshold
        m = self.live_map
        if col == 2:
            first = s.get("first_affected_years")
            label = C.SPOT_FIRST.format(round(first, 1)) if first is not None else C.SITES_NEVER
            m.mark_spot(row, spots.get("first"), label)
        elif col == 3:
            m.mark_spot(row, spots.get("deepest"), C.SPOT_DEEPEST.format(_metres(s["max_lowered_m"])))
        elif col == 4:
            m.mark_spot(row, spots.get("highest"), C.SPOT_HIGHEST.format(_metres(s["max_raised_m"])))
        elif col == 5:
            m.mark_cells(row, "lost", C.CELLS_LOST.format(t))
        elif col == 6:
            m.mark_cells(row, "laid", C.CELLS_LAID.format(t))
        elif col == 7:
            m.mark_cells(row, "changed", C.CELLS_CHANGED.format(t))
        else:
            m.show_site(row)
