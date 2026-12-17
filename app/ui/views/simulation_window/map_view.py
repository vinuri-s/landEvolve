from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebEngineCore import QWebEngineSettings

from app.core.logging.manager import LogManager
from app.ui.resources import WEB_DIR, base_url, render_template

logger = LogManager.get_logger("ui")

MAP_PAGE = WEB_DIR / "map" / "map.html"
PLACEHOLDER_PAGE = WEB_DIR / "placeholder" / "placeholder.html"


class MapViewWidget:
    """
    Responsibility: Manages the QWebEngineView for rendering the MapLibre location map.
    Handles browser security configurations, loading the map pages, and JS console logging.
    """
    
    def __init__(self, web_view: QWebEngineView):
        self.web_view = web_view
        self.configure_web_engine()
        
    def configure_web_engine(self):
        settings = self.web_view.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.AllowRunningInsecureContent, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.AllowGeolocationOnInsecureOrigins, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        # The pages are loaded with a local-folder base URL (so they can link
        # their own .css/.js files); this lets them still fetch the map
        # library, icons and map tiles from the internet.
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        
        self.web_view.page().javaScriptConsoleMessage = self.on_js_console_message
        
    def on_js_console_message(self, level, message, line, source):
        # We route Javascript errors straight into the Python Logging Architecture
        logger.debug(f"JS {level.name}: {message} (Line {line} in {source})")
        
    def load_map(self, latitude: float, longitude: float):
        """Renders the interactive MapLibre map centred on the given point
        (page: resources/web/map/)."""
        page = MAP_PAGE
        html = render_template(page, latitude=latitude, longitude=longitude)
        self.web_view.setHtml(html, base_url(page))

    def set_overlay(self, layer_id: str, geojson_str: str, line_color: str, fill_color: str = None, fill_opacity: float = 0.0, fit_bounds: bool = False):
        """Adds or updates a GeoJSON overlay on the map.

        When `fit_bounds` is True the map pans/zooms to the overlay's extent so
        the user can see where it landed (used when a feature shapefile is first
        selected).
        """
        if fill_color is None:
            fill_color = line_color
        fit = "true" if fit_bounds else "false"
        script = f"if (typeof setGeoJsonLayer !== 'undefined') setGeoJsonLayer('{layer_id}', {geojson_str}, '{line_color}', '{fill_color}', {fill_opacity}, {fit});"
        self.web_view.page().runJavaScript(script)

    def set_site_labels(self, labels: list):
        """Shows each site's name on the map: a list of dicts with lng, lat
        and name. An empty list removes them."""
        import json
        script = (f"if (typeof setSiteLabels !== 'undefined') "
                  f"setSiteLabels({json.dumps(labels)});")
        self.web_view.page().runJavaScript(script)

    def set_markers(self, markers: list, fit_bounds: dict = None):
        """Replaces the drainage markers on the map: each a dict with lng,
        lat, kind ("outlet", "exit" or "inflow") and a short label. With
        `fit_bounds` (south/west/north/east) the map zooms to show it all."""
        import json
        fit = json.dumps(fit_bounds) if fit_bounds else "null"
        script = (f"if (typeof setDrainageMarkers !== 'undefined') "
                  f"setDrainageMarkers({json.dumps(markers)}, {fit});")
        self.web_view.page().runJavaScript(script)

    def remove_overlay(self, layer_id: str):
        """Removes a specific GeoJSON overlay from the map."""
        script = f"if (typeof removeGeoJsonLayer !== 'undefined') removeGeoJsonLayer('{layer_id}');"
        self.web_view.page().runJavaScript(script)

    def show_placeholder(self, message: str, subtitle: str = "", is_error: bool = False):
        """Renders a friendly empty/error state instead of a blank page --
        shown before a DEM is selected, or if the selected one fails to
        preview (page: resources/web/placeholder/)."""
        page = PLACEHOLDER_PAGE
        html = render_template(
            page,
            icon="⚠️" if is_error else "🗺️",
            message=message,
            subtitle=subtitle,
        )
        self.web_view.setHtml(html, base_url(page))
