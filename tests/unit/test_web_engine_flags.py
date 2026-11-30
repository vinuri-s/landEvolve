"""Which built-in browser flags each kind of computer gets."""
import sys

from app.core import web_engine_flags as flags_module
from app.core.web_engine_flags import BASE_FLAGS, chromium_flags, is_remote_desktop_session

COMPOSITING = "--disable-gpu-compositing"


def test_normal_computer_keeps_gpu_compositing():
    flags = chromium_flags(remote_session=False).split()
    assert flags == BASE_FLAGS
    assert COMPOSITING not in flags


def test_remote_session_adds_cpu_compositing():
    flags = chromium_flags(remote_session=True).split()
    assert flags[:len(BASE_FLAGS)] == BASE_FLAGS
    assert COMPOSITING in flags


def test_defaults_to_checking_the_current_session(monkeypatch):
    monkeypatch.setattr(flags_module, "is_remote_desktop_session", lambda: True)
    assert COMPOSITING in chromium_flags().split()
    monkeypatch.setattr(flags_module, "is_remote_desktop_session", lambda: False)
    assert COMPOSITING not in chromium_flags().split()


def test_never_remote_on_mac_or_linux(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert is_remote_desktop_session() is False


def test_does_not_import_qt():
    """The flags only count if set before Qt loads, so this module mustn't load it."""
    source = open(flags_module.__file__, encoding="utf-8").read()
    assert "PyQt6" not in source
