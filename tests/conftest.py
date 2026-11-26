"""Setup shared by every test.

Tests are split by kind, each in its own folder:
  tests/unit/  fast checks of plain logic, no windows or database
  tests/ui/    windows and widgets, run without a visible screen

Each test is labelled with its folder's name, so one kind can be run on its own:
  python -m pytest -m unit
  python -m pytest -m ui
"""
from pathlib import Path

import pytest
from PyQt6.QtWidgets import QMessageBox

TESTS_DIR = Path(__file__).resolve().parent
KINDS = ("unit", "ui")


def pytest_collection_modifyitems(items):
    for item in items:
        kind = Path(item.fspath).resolve().relative_to(TESTS_DIR).parts[0]
        if kind in KINDS:
            item.add_marker(getattr(pytest.mark, kind))


@pytest.fixture
def warnings_shown(monkeypatch):
    """Records QMessageBox.warning calls instead of showing a blocking box."""
    shown = []
    monkeypatch.setattr(
        QMessageBox, "warning",
        staticmethod(lambda parent, title, text, *a, **k: shown.append((title, text))),
    )
    return shown
