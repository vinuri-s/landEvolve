"""Loads the HTML/CSS/JS files the UI shows, from the resources folder.

Markup lives in its own files rather than in Python strings, so it can be
edited (and syntax-highlighted) as HTML, CSS and JS. Pages with blanks to fill
in use `$name` placeholders (Python's string.Template); the values are
HTML-escaped first, so text such as "<" or "&" shows up as typed.
"""
from html import escape
from pathlib import Path
from string import Template

from PyQt6.QtCore import QUrl

from app.core.config import Config

WEB_DIR = Config.RESOURCES_DIR / "web"
TEXT_DIR = Config.RESOURCES_DIR / "text"


def read_text(path: Path) -> str:
    """The file's contents, as text."""
    return path.read_text(encoding="utf-8")


def render_template(path: Path, **values) -> str:
    """The file's contents with each `$name` replaced by the HTML-escaped
    `values[name]`. A placeholder with no value raises KeyError."""
    escaped = {name: escape(str(value)) for name, value in values.items()}
    return Template(read_text(path)).substitute(escaped)


def base_url(path: Path) -> QUrl:
    """The folder holding `path`, as a URL. Pass it to setHtml() so the
    page's relative links (e.g. href="map.css") load from that folder."""
    return QUrl.fromLocalFile(path.parent.as_posix() + "/")
