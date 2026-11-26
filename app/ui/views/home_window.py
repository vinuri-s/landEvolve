from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QPixmap
from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QMainWindow, QPushButton, QVBoxLayout, QWidget,
)
from app.ui.views.simulation_window.simulation_window import SimulationWindow
from app.ui.themes import primary_button_style
from app.core.config import Config
from app.ui.window_manager import WindowManager
from app.core.constants import HomeWindowConsts

ABOUT_HTML = (
    "<h2>About LandEvolve</h2>"
    "<p>LandEvolve is a desktop landscape evolution model built on the Landlab framework. "
    "It runs physics-based simulations on real elevation data (DEMs) to show how terrain reshapes "
    "over decades to millennia under river erosion, hillslope soil creep, climate, vegetation, "
    "rock type, and tectonic uplift.</p>"
    "<p>What you can do:</p>"
    "<ul>"
    "<li>Assemble a simulation from interchangeable earth surface processes</li>"
    "<li>Drive erosion with precipitation, vegetation, lithology, and uplift scenarios</li>"
    "<li>Explore results as 2D maps, an interactive 3D surface, and a scrubbable erosion timeline</li>"
    "<li>Analyze erosion/deposition patterns, drainage networks, soil thickness, and sediment budgets</li>"
    "<li>Track a chosen landscape feature and export GeoTIFFs for further research</li>"
    "</ul>"
    "<p>Click <b>Start Simulation</b> to configure and run your first model.</p>"
)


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
        self.setMinimumSize(800, 600)

        central = QWidget(self)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(40, 40, 40, 40)
        layout.setSpacing(40)
        # Equal stretch: the intro and the image each take half the width.
        layout.addWidget(self._build_intro_panel(), 1)
        layout.addWidget(self._build_image_panel(), 1)
        self.setCentralWidget(central)

    def _build_intro_panel(self):
        """Title, the 'About' text, and the Start Simulation button."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(30)

        title = QLabel("LandEvolve")
        title.setAlignment(Qt.AlignmentFlag.AlignLeft)
        title_font = QFont()
        title_font.setPointSize(36)
        title_font.setBold(True)
        title.setFont(title_font)
        layout.addWidget(title)

        description = QLabel(ABOUT_HTML)
        description.setWordWrap(True)
        description.setAlignment(Qt.AlignmentFlag.AlignTop)
        description.setStyleSheet("QLabel { font-size: 14px; }")
        layout.addWidget(description, 1)

        self.start_simulation_btn = QPushButton("Start Simulation")
        self.start_simulation_btn.setMinimumSize(220, 55)
        self.start_simulation_btn.setStyleSheet(primary_button_style(16, "12px 24px"))

        # Stretches on both sides keep the button centred under the text.
        button_row = QWidget()
        button_layout = QHBoxLayout(button_row)
        button_layout.setContentsMargins(0, 0, 0, 0)
        button_layout.addStretch()
        button_layout.addWidget(self.start_simulation_btn)
        button_layout.addStretch()
        layout.addWidget(button_row)

        return panel

    def _build_image_panel(self):
        """Holds the illustration; the picture itself is set by load_image()."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)

        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setStyleSheet("""
            QLabel {
                border: none;
                background-color: transparent;
                min-height: 400px;
            }
        """)
        self.image_label.setScaledContents(True)
        layout.addWidget(self.image_label)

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
                self.image_label.setPixmap(pixmap.scaled(
                    HomeWindowConsts.IMG_SCALED_WIDTH, HomeWindowConsts.IMG_SCALED_HEIGHT,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation
                ))
            else:
                self.image_label.setText(HomeWindowConsts.LBL_TITLE_FALLBACK)
                self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        except Exception:
            self.image_label.setText(HomeWindowConsts.LBL_IMG_UNAVAILABLE)
            self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def start_simulation(self):
        # We don't save here because simple closeEvent might handle it,
        # but since we are closing explicitly:
        WindowManager.save_window_state(self)

        self.simulation_ui = SimulationWindow()
        self.simulation_ui.show()
        self.close()
