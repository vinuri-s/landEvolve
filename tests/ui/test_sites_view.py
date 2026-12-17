"""The Sites tab of a run: one row per site, coloured status, and a note
saying what the change that counts was and where the GIS files are."""
from app.engine.feature_tracker import STATUS_COLOURS
from app.ui.widgets.visualization_tabs.sites_view import SitesView


def site(name, status, first, low, high, lost, laid, pct):
    return {"site": name, "kind": "area", "status": status, "first_affected_years": first,
            "max_lowered_m": low, "max_raised_m": high, "mean_change_m": 0.0,
            "volume_lost_m3": lost, "volume_deposited_m3": laid,
            "area_changed_pct": pct, "area_m2": 100.0}


def test_one_row_per_site_with_plain_numbers(qtbot):
    view = SitesView({"threshold": 0.1, "automatic": True, "skipped": ["Far away"],
                      "sites": [site("Mid slope", "Major change", 5.42, -1.878, 0.954, 2365.5, 192.4, 81.1),
                                site("Hut", "Stable", None, -0.004, 0.0, 0.2, 0.0, 0.0)]})
    qtbot.addWidget(view)
    t = view.table
    row = [t.item(0, c).text() for c in range(t.columnCount())]
    assert row == ["1. Mid slope", "Major change", "after ~5.4 years", "-1.88 m", "0.95 m",
                   "2,366 m³", "192 m³", "81%"]
    assert t.item(1, 2).text() == "Not within the run"
    assert t.item(1, 3).text() == "-4.0 mm"
    assert t.item(0, 1).background().color().name() == STATUS_COLOURS["Major change"]
    assert "0.1 m (automatic" in view.note.text()
    assert "sites.gpkg" in view.note.text() and "Far away" in view.note.text()


def live_view(qtbot, tmp_path):
    import json
    import numpy as np
    from app.engine.feature_tracker import SITES_MAP_DATA
    from app.engine.io import SITE_OUTLINES_FILE
    change = np.zeros((40, 40))
    change[10:15, 10:15] = -1.0          # the site lost soil in its middle
    change[12, 12] = -2.0
    np.savez_compressed(tmp_path / SITES_MAP_DATA, change=change,
                        hillshade=np.full((40, 40), 100.0), cell_size=np.array([3.0]))
    ring = [[8.5, 16.5, 16.5, 8.5, 8.5], [8.5, 8.5, 16.5, 16.5, 8.5]]
    (tmp_path / SITE_OUTLINES_FILE).write_text(
        json.dumps([{"n": 1, "name": "Mid slope", "rings": [ring]}]), encoding="utf-8")
    s = site("Mid slope", "Major change", 5.4, -2.0, 0.0, 30.0, 0.0, 39.0)
    s["spots"] = {"deepest": [12, 12], "highest": None, "first": [12, 12]}
    view = SitesView({"threshold": 0.1, "sites": [s],
                      "map_data": str(tmp_path / SITES_MAP_DATA)})
    qtbot.addWidget(view)
    return view


def test_the_map_is_live_and_answers_the_table(qtbot, tmp_path):
    view = live_view(qtbot, tmp_path)
    m = view.live_map
    assert m is not None and view.map_view is None
    whole = m.ax.get_xlim()

    view.on_cell_clicked(0, 0)                       # the site: zoom + flash
    assert m.ax.get_xlim() != whole and m._highlight and m._timer.isActive()

    view.on_cell_clicked(0, 3)                       # deepest lowering: its spot
    texts = [a.get_text() for a in m._highlight if hasattr(a, "get_text")]
    assert texts == ["Deepest lowering: -2.00 m"]

    view.on_cell_clicked(0, 4)                       # no raising: says so
    texts = [a.get_text() for a in m._highlight if hasattr(a, "get_text")]
    assert texts[0].startswith("Nothing to show")

    view.on_cell_clicked(0, 5)                       # soil lost: those cells
    images = [a for a in m._highlight if hasattr(a, "get_array") and a.get_array().ndim == 3]
    assert images and int((images[0].get_array()[..., 3] > 0).sum()) == 25

    m.btn_whole.click()
    assert m.ax.get_xlim() == whole and not m._highlight


def test_sites_can_be_hidden_on_the_live_map(qtbot, tmp_path):
    view = live_view(qtbot, tmp_path)
    m = view.live_map
    m.chk_sites.setChecked(False)
    assert m.site_artists and not any(a.get_visible() for a in m.site_artists)
    m.chk_sites.setChecked(True)
    assert all(a.get_visible() for a in m.site_artists)


def test_older_runs_show_the_saved_picture(qtbot):
    view = SitesView({"threshold": 0.1, "sites": [site("Hut", "Stable", None, 0, 0, 0, 0, 0)]})
    qtbot.addWidget(view)
    assert view.live_map is None and view.map_view is not None
