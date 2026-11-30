from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QMainWindow, QPushButton,
    QVBoxLayout, QWidget,
)
from app.ui.views.simulation_window.simulation_window import SimulationWindow
from app.ui.resources import TEXT_DIR, read_text
from app.ui.themes import primary_button_style
from app.ui.widgets.scaled_image_label import ScaledImageLabel
from app.core.config import Config
from app.ui.window_manager import WindowManager
from app.core.constants import HomeWindowConsts

ACCENT = "#2E9E5B"

HOME_STYLE = f"""
    QLabel {{ background: transparent; }}
    #kicker {{ color: {ACCENT}; font-size: 12px; font-weight: bold; letter-spacing: 2px; }}
    #title {{ font-size: 46px; font-weight: bold; }}
    #subtitle {{ font-size: 18px; color: {ACCENT}; }}
    #intro {{ font-size: 14px; line-height: 150%; }}
    #featureCard {{
        background-color: rgba(127, 127, 127, 28);
        border: 1px solid rgba(127, 127, 127, 70);
        border-left: 4px solid {ACCENT};
        border-radius: 10px;
    }}
    #cardHeading {{ font-size: 14px; font-weight: bold; }}
    #cardBody {{ font-size: 12px; color: rgba(127, 127, 127, 255); }}
    #chip {{
        background-color: rgba(46, 158, 91, 40);
        border: 1px solid rgba(46, 158, 91, 120);
        border-radius: 12px;
        padding: 4px 12px;
        font-size: 12px;
    }}
"""


class HomeWindow(QMainWindow):
    """
    The main landing screen of the application.
    Shows an introduction to the app on the left, an illustration on the
    right, and a 'Start Simulation' button.
    """
    def __init__(self):
        super().__init__()
        self._build_ui()
        self.load_image()

        self.start_simulation_btn.clicked.connect(self.start_simulation)

        # Load persistent window state
        WindowManager.load_window_state(self)

    def _build_ui(self):
        self.setWindowTitle("LandEvolve")
        self.setMinimumSize(900, 640)

        central = QWidget(self)
        central.setObjectName("homeRoot")
        # Colours that work on both themes: the cards and chips are a faint
        # tint of whatever the text colour is, so no theme needs its own.
        central.setStyleSheet(HOME_STYLE)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(56, 48, 56, 48)
        layout.setSpacing(56)
        # Intro on the left slightly wider than the picture on the right.
        layout.addWidget(self._build_intro_panel(), 11)
        layout.addWidget(self._build_image_panel(), 9)
        self.setCentralWidget(central)

    def _build_intro_panel(self):
        """Heading, intro text, feature cards and the Start Simulation button."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addStretch(1)

        kicker = QLabel(HomeWindowConsts.LBL_KICKER)
        kicker.setObjectName("kicker")
        layout.addWidget(kicker)
        layout.addSpacing(6)

        title = QLabel("LandEvolve")
        title.setObjectName("title")
        layout.addWidget(title)

        subtitle = QLabel(HomeWindowConsts.LBL_SUBTITLE)
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)
        layout.addSpacing(18)

        description = QLabel(read_text(TEXT_DIR / "home_about.html"))
        # Set explicitly: Qt's automatic rich-text detection misses HTML that
        # starts with a comment and would show the raw tags.
        description.setTextFormat(Qt.TextFormat.RichText)
        description.setObjectName("intro")
        description.setWordWrap(True)
        description.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addWidget(description)
        layout.addSpacing(22)

        layout.addLayout(self._build_feature_grid())
        layout.addSpacing(30)
        layout.addLayout(self._build_start_row())
        layout.addStretch(1)
        return panel

    def _build_feature_grid(self):
        grid = QGridLayout()
        grid.setSpacing(14)
        for index, (heading, text) in enumerate(HomeWindowConsts.FEATURES):
            grid.addWidget(self._feature_card(heading, text), index // 2, index % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        return grid

    def _feature_card(self, heading, text):
        card = QFrame()
        card.setObjectName("featureCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 12, 14, 14)
        layout.setSpacing(4)
        head = QLabel(heading)
        head.setObjectName("cardHeading")
        body = QLabel(text)
        body.setObjectName("cardBody")
        body.setWordWrap(True)
        layout.addWidget(head)
        layout.addWidget(body)
        layout.addStretch(1)
        return card

    def _build_start_row(self):
        row = QHBoxLayout()
        row.setSpacing(18)
        self.start_simulation_btn = QPushButton("Start Simulation  →")
        self.start_simulation_btn.setMinimumSize(230, 54)
        self.start_simulation_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_simulation_btn.setStyleSheet(primary_button_style(16, "12px 24px"))
        row.addWidget(self.start_simulation_btn)
        hint = QLabel(HomeWindowConsts.LBL_START_HINT)
        hint.setObjectName("cardBody")
        hint.setWordWrap(True)
        row.addWidget(hint, 1)
        return row

    def _build_image_panel(self):
        """Holds the illustration (set by load_image()) and a row of chips."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        # Scales the picture to fill the panel while keeping its proportions.
        self.image_label = ScaledImageLabel(corner_radius=18)
        self.image_label.setMinimumHeight(300)
        self.image_label.setStyleSheet("QLabel { border: none; background-color: transparent; }")
        # Stretches above and below keep the picture and chips centred together.
        layout.addStretch(1)
        layout.addWidget(self.image_label, 4)

        chips = QHBoxLayout()
        chips.setSpacing(8)
        chips.addStretch(1)
        for text in HomeWindowConsts.CHIPS:
            chip = QLabel(text)
            chip.setObjectName("chip")
            chips.addWidget(chip)
        chips.addStretch(1)
        layout.addLayout(chips)
        layout.addStretch(1)
        return panel

    def closeEvent(self, event):
        """Save window state on close"""
        WindowManager.save_window_state(self)
        super().closeEvent(event)

    def load_image(self):
        """Load and display the about image from resources directory."""
        try:
            # Use Config constant for proper resource path resolution
            image_path = str(Config.RESOURCES_DIR / HomeWindowConsts.IMG_ABOUT_FILENAME)
            pixmap = QPixmap(image_path)
            if not pixmap.isNull():
                self.image_label.set_source_pixmap(pixmap)
            else:
                self.image_label.setText(HomeWindowConsts.LBL_TITLE_FALLBACK)
        except Exception:
            self.image_label.setText(HomeWindowConsts.LBL_IMG_UNAVAILABLE)

    def start_simulation(self):
        # We don't save here because simple closeEvent might handle it,
        # but since we are closing explicitly:
        WindowManager.save_window_state(self)

        self.simulation_ui = SimulationWindow()
        self.simulation_ui.show()
        self.close()
