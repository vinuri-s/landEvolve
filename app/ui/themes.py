from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QApplication


def primary_button_style(font_size_px: int, padding: str) -> str:
    """Stylesheet for the app's main call-to-action buttons (the dark green
    "Start Simulation" and "Run Simulation" buttons). Only the text size and
    padding differ between screens; the colours are shared."""
    return f"""
        QPushButton {{
            font-size: {font_size_px}px;
            font-weight: bold;
            padding: {padding};
            background-color: {ACCENT_GREEN};
            color: white;
            border-radius: 5px;
        }}
        QPushButton:hover {{
            background-color: {ACCENT_GREEN_HOVER};
        }}
        QPushButton:pressed {{
            background-color: {ACCENT_GREEN_PRESSED};
        }}
    """


# The app's green accent (selected tab, primary buttons).
ACCENT_GREEN = "#006400"
ACCENT_GREEN_HOVER = "#008000"
ACCENT_GREEN_PRESSED = "#004d00"


def palette_color(role, group=QPalette.ColorGroup.Active) -> QColor:
    """A colour from the current theme's palette (see ThemeManager)."""
    return QApplication.palette().color(group, role)


def shade(color: QColor, percent: int = 115) -> QColor:
    """`color` moved away from itself by `percent`: darker on a light theme
    colour, lighter on a dark one. For borders, hover and highlight shades
    that need to stand out from the background in either theme."""
    return color.darker(percent) if color.lightness() > 127 else color.lighter(percent + 35)


def results_tab_bar_style() -> str:
    """Stylesheet for a run's result tabs: equal-width tabs, the
    selected one in the app's green, the others in the theme's own button
    colours so they read in both light and dark mode."""
    button = palette_color(QPalette.ColorRole.Button)
    text = palette_color(QPalette.ColorRole.ButtonText).name()
    return f"""
        QTabBar::tab {{
            width: 140px;
            height: 28px;
            font-size: 12px;
            font-weight: bold;
            background-color: {shade(button).name()};
            color: {text};
            border: 1px solid {shade(button, 140).name()};
            border-bottom: none;
            padding: 3px 8px;
        }}
        QTabBar::tab:selected {{
            background-color: {ACCENT_GREEN};
            color: #ffffff;
            border-color: {ACCENT_GREEN_PRESSED};
            border-bottom: 2px solid {ACCENT_GREEN};
        }}
        QTabBar::tab:hover:!selected {{
            background-color: {ACCENT_GREEN_HOVER};
            color: #ffffff;
        }}
    """


def card_list_style() -> str:
    """Stylesheet for a list of clickable "card" rows (the process picker):
    border, row dividers and hover derived from the theme's window colour,
    selection in the theme's highlight colour."""
    window = palette_color(QPalette.ColorRole.Window)
    highlight = palette_color(QPalette.ColorRole.Highlight).name()
    return (
        f"QListWidget {{ border: 1px solid {shade(window, 140).name()}; border-radius: 6px; }}"
        f"QListWidget::item {{ border-bottom: 1px solid {shade(window, 125).name()}; }}"
        f"QListWidget::item:hover {{ background: {shade(window, 110).name()}; }}"
        f"QListWidget::item:selected {{ background: {highlight}; }}"
    )


def mark_secondary_text(label):
    """Shows `label` in the theme's dimmer "secondary text" colour (for hints,
    descriptions and stats). The colour itself lives in the theme stylesheets
    below, so the text stays readable in both the dark and light themes
    instead of being a fixed grey that only suits one of them."""
    label.setProperty("secondary", True)
    # Re-apply the stylesheet so the new property takes effect immediately.
    label.style().unpolish(label)
    label.style().polish(label)


class ThemeManager:
    LIGHT = "light"
    DARK = "dark"

    def set_theme(self, theme_name):
        app = QApplication.instance()

        if theme_name == self.DARK:
            palette = QPalette()
            palette.setColor(QPalette.ColorRole.Window, QColor(53, 53, 53))
            palette.setColor(QPalette.ColorRole.WindowText, QColor(255, 255, 255))
            palette.setColor(QPalette.ColorRole.Base, QColor(35, 35, 35))
            palette.setColor(QPalette.ColorRole.AlternateBase, QColor(53, 53, 53))
            palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(25, 25, 25))
            palette.setColor(QPalette.ColorRole.ToolTipText, QColor(255, 255, 255))
            palette.setColor(QPalette.ColorRole.Text, QColor(255, 255, 255))
            palette.setColor(QPalette.ColorRole.Button, QColor(53, 53, 53))
            palette.setColor(QPalette.ColorRole.ButtonText, QColor(255, 255, 255))
            palette.setColor(QPalette.ColorRole.BrightText, QColor(255, 0, 0))
            palette.setColor(QPalette.ColorRole.Highlight, QColor(42, 130, 218))
            palette.setColor(QPalette.ColorRole.HighlightedText, QColor(255, 255, 255))
            palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(127, 127, 127))
            palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(127, 127, 127))
            palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(127, 127, 127))

            app.setPalette(palette)
            app.setStyleSheet(self.dark_stylesheet())
        else:
            app.setPalette(app.style().standardPalette())
            app.setStyleSheet(self.light_stylesheet())

    def dark_stylesheet(self):
        return """
        QWidget { background-color: #353535; color: #FFFFFF; }
        QGroupBox { border: 1px solid #555555; border-radius: 6px; margin-top: 20px; padding: 10px; }
        QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; padding: 0 5px; background-color: #353535; }
        QPushButton { background-color: #555555; border: 1px solid #666666; border-radius: 4px; padding: 5px; }
        QPushButton:hover { background-color: #666666; }
        QLineEdit, QComboBox, QTextEdit { background-color: #252525; border: 1px solid #555555; border-radius: 4px; padding: 5px; color: #FFFFFF; }
        QTableWidget { gridline-color: #555555; background-color: #252525; }
        QHeaderView::section { background-color: #454545; color: white; padding: 4px; }
        QLabel[secondary="true"] { color: #B5B5B5; }
        """

    def light_stylesheet(self):
        return """
        QWidget { background-color: #F0F0F0; color: #000000; }
        QGroupBox { border: 1px solid #CCCCCC; border-radius: 6px; margin-top: 20px; padding: 10px; }
        QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; padding: 0 5px; background-color: #F0F0F0; }
        QPushButton { background-color: #E0E0E0; border: 1px solid #CCCCCC; border-radius: 4px; padding: 5px; }
        QPushButton:hover { background-color: #D0D0D0; }
        QLineEdit, QComboBox, QTextEdit { background-color: #FFFFFF; border: 1px solid #CCCCCC; border-radius: 4px; padding: 5px; color: #000000; }
        QTableWidget { gridline-color: #CCCCCC; background-color: #FFFFFF; }
        QHeaderView::section { background-color: #E0E0E0; color: black; padding: 4px; }
        QLabel[secondary="true"] { color: #555555; }
        """


def run_tab_bar_style() -> str:
    """Stylesheet for the main window's top tabs (Setup, Run 1, Run 2 ...):
    larger than the result tabs inside a run, with the open tab joined to
    the page below and marked by a green line, so the two tab levels read
    as "which run" above "which view". Colours follow the theme."""
    window = palette_color(QPalette.ColorRole.Window)
    base = shade(window, 108)
    border = shade(window, 135).name()
    text = palette_color(QPalette.ColorRole.WindowText)
    muted = QColor(text)
    muted.setAlphaF(0.7)
    return f"""
        QTabBar::tab {{
            min-width: 110px;
            height: 34px;
            padding: 0px 10px 0px 16px;
            margin-right: 3px;
            font-size: 13px;
            font-weight: 600;
            color: {muted.name(QColor.NameFormat.HexArgb)};
            background-color: {base.name()};
            border: 1px solid {border};
            border-bottom: none;
            border-top-left-radius: 6px;
            border-top-right-radius: 6px;
        }}
        QTabBar::tab:selected {{
            color: {text.name()};
            background-color: {window.name()};
            border-top: 3px solid {ACCENT_GREEN_HOVER};
        }}
        QTabBar::tab:hover:!selected {{
            color: {text.name()};
            background-color: {shade(window, 118).name()};
        }}
    """
