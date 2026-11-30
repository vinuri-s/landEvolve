"""Start-up settings for Qt's built-in browser (QtWebEngine, i.e. Chromium),
which draws the map preview and the Plotly 3D / timeline views.

main.py puts these in QTWEBENGINE_CHROMIUM_FLAGS before Qt starts. This
module must not import Qt itself, because the flags only count if they are
set before Qt loads.
"""
import sys

# Used on every computer.
BASE_FLAGS = [
    # Silence DirectComposition warnings.
    "--log-level=3",
    # The next three keep the embedded browser drawing on locked-down
    # machines (university/VDI/remote desktop) where the GPU process is
    # blocked or sandboxed. Without them, every QWebEngineView -- the map and
    # the Plotly 3D / sediment-timeline plots -- renders blank even though
    # the HTML is generated correctly and opens fine in a normal browser.
    "--ignore-gpu-blocklist",       # don't refuse the GPU just because it's blocklisted
    "--enable-unsafe-swiftshader",  # allow software WebGL, which Plotly 3D and MapLibre need
    "--disable-gpu-sandbox",        # the GPU sandbox is the usual thing locked down
]

# Added only in a remote desktop session. The GPU still does the heavy
# drawing (e.g. WebGL for the 3D surface), but the finished page is put
# together on the CPU. On virtual GPUs over remote desktop, GPU compositing
# tore the constantly-redrawing Plotly views (e.g. the Erosion Timeline) into
# moving black stripes. Normal computers skip this and keep full GPU speed.
REMOTE_SESSION_FLAGS = [
    "--disable-gpu-compositing",
]


def is_remote_desktop_session() -> bool:
    """True when running in a Windows Remote Desktop session (including a
    remote virtual PC reached over RDP). Always False on other systems, or
    if Windows can't be asked."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        SM_REMOTESESSION = 0x1000
        return bool(ctypes.windll.user32.GetSystemMetrics(SM_REMOTESESSION))
    except Exception:
        return False


def chromium_flags(remote_session: bool = None) -> str:
    """The flags for this computer, as one string for QTWEBENGINE_CHROMIUM_FLAGS.
    `remote_session` defaults to checking the current session."""
    if remote_session is None:
        remote_session = is_remote_desktop_session()
    flags = BASE_FLAGS + (REMOTE_SESSION_FLAGS if remote_session else [])
    return " ".join(flags)
