"""The HTML/CSS/JS files the UI loads, and the helpers that load them."""
import re
from pathlib import Path

import pytest

from app.ui.resources import TEXT_DIR, WEB_DIR, base_url, read_text, render_template

ROOT = Path(__file__).resolve().parents[2]
PAGES = sorted(WEB_DIR.rglob("*.html"))


class TestRenderTemplate:
    def test_fills_in_and_escapes_values(self, tmp_path):
        page = tmp_path / "page.html"
        page.write_text("<p>$message</p>", encoding="utf-8")
        assert render_template(page, message="Rivers & <ridges>") == "<p>Rivers &amp; &lt;ridges&gt;</p>"

    def test_missing_value_is_an_error(self, tmp_path):
        page = tmp_path / "page.html"
        page.write_text("<p>$message</p>", encoding="utf-8")
        with pytest.raises(KeyError):
            render_template(page)


def test_base_url_points_at_the_page_folder():
    url = base_url(WEB_DIR / "map" / "map.html")
    assert url.isLocalFile()
    assert url.toLocalFile().rstrip("/").endswith("web/map")


def test_there_are_pages():
    assert PAGES


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_page_links_to_files_that_exist(page):
    """Every relative href/src (e.g. "map.css") must sit beside the page."""
    links = re.findall(r'(?:href|src)="([^"]+)"', read_text(page))
    local = [link for link in links if "://" not in link]
    missing = [link for link in local if not (page.parent / link).is_file()]
    assert not missing


def test_map_page_renders_with_coordinates():
    html = render_template(WEB_DIR / "map" / "map.html", latitude=-43.5, longitude=172.6)
    assert 'data-latitude="-43.5"' in html
    assert 'data-longitude="172.6"' in html


def test_placeholder_page_renders():
    html = render_template(WEB_DIR / "placeholder" / "placeholder.html",
                           icon="!", message="No DEM <yet>", subtitle="")
    assert "No DEM &lt;yet&gt;" in html


def test_home_intro_exists():
    assert "landscape evolution model" in read_text(TEXT_DIR / "home_about.html")


@pytest.mark.parametrize("build_file", ["LandEvolve.spec", "build_executable.py"])
@pytest.mark.parametrize("folder", ["resources/web", "resources/text"])
def test_resource_folders_are_bundled_in_the_app(build_file, folder):
    """The packaged app can only load files its build config includes."""
    assert folder in (ROOT / build_file).read_text(encoding="utf-8")
