"""Analysis Plots: the list can be folded away, and maps saved with the
run's sites get a tick to hide them."""
from PIL import Image

from app.ui.widgets.visualization_tabs.analysis_gallery import AnalysisGalleryWidget


def png(path):
    Image.new("RGB", (20, 20)).save(path)
    return str(path)


def test_the_list_can_be_hidden_and_shown(qtbot, tmp_path):
    gallery = AnalysisGalleryWidget([("A", png(tmp_path / "a.png")), ("B", png(tmp_path / "b.png"))])
    qtbot.addWidget(gallery)
    assert not gallery.side.isHidden()
    gallery.toggle_list_btn.click()
    assert gallery.side.isHidden()
    gallery.show_next()                     # still moves between plots
    assert gallery.lbl_title.text() == "B"
    gallery.toggle_list_btn.click()
    assert not gallery.side.isHidden()


def test_sites_tick_only_for_maps_with_a_copy_without_sites(qtbot, tmp_path, monkeypatch):
    with_sites = png(tmp_path / "mask.png")
    without = png(tmp_path / "mask_nosites.png")
    gallery = AnalysisGalleryWidget([("Map", with_sites), ("Chart", png(tmp_path / "c.png"))])
    qtbot.addWidget(gallery)
    loaded = []
    monkeypatch.setattr(gallery.lbl_image, "load", loaded.append)

    assert not gallery.chk_sites.isHidden()
    gallery.chk_sites.setChecked(False)
    assert loaded[-1] == without
    gallery.chk_sites.setChecked(True)
    assert loaded[-1] == with_sites
    gallery.show_next()
    assert gallery.chk_sites.isHidden()
