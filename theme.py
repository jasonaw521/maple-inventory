"""
Dark theme for the MapleStory inventory manager (main window, dialogs, overlay).
One Qt style sheet plus the colours, so every window looks the same.
"""

BG = "#121419"          # window background
PANEL = "#1c1f27"       # cards, tables
PANEL_2 = "#232733"     # alternate rows, hover
BORDER = "#2a2f3b"
HAIRLINE = "#23262f"    # row separators
TEXT = "#e6e8ee"
MUTED = "#8a90a0"
ACCENT = "#ff9b3d"      # maple orange
GOOD = "#4cd08a"        # in the item list / read
WARN = "#f5b942"        # not in the list / needs typing
BAD = "#ff5c6c"         # refused
UNTRADABLE = "#ffaa00"  # same orange as the game's "Untradable" line
ACCENT_TINT = "#3a2a17" # selected rows, checked toggles
FONT = "Segoe UI"

QSS = f"""
* {{ font-family: "{FONT}"; font-size: 10pt; color: {TEXT}; }}
QMainWindow, QDialog, QWidget#page {{ background: {BG}; }}
QToolTip {{ background: {PANEL_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}

QTabWidget::pane {{ border: none; background: {BG}; top: 6px; }}
QTabBar {{ qproperty-drawBase: 0; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 7px 16px; margin-right: 4px;
               border: 1px solid transparent; border-radius: 8px; font-weight: 600; }}
QTabBar::tab:selected {{ color: {TEXT}; background: {PANEL_2}; border-color: {BORDER}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT}; background: {PANEL}; }}

QPushButton {{ background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 6px;
              padding: 6px 12px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton#primary {{ background: {ACCENT}; color: #1a1205; border: none; font-weight: 600; }}
QPushButton#primary:hover {{ background: #ffb066; }}
QPushButton#danger {{ color: {BAD}; }}
QPushButton#danger:hover {{ border-color: {BAD}; }}
QPushButton#ghost {{ background: transparent; border: 1px solid transparent; color: {MUTED}; }}
QPushButton#ghost:hover {{ color: {TEXT}; background: {PANEL}; border-color: {BORDER}; }}
QPushButton#toggle {{ background: transparent; border: 1px solid {BORDER}; border-radius: 14px;
                     padding: 5px 12px; color: {MUTED}; }}
QPushButton#toggle:hover {{ color: {TEXT}; }}
QPushButton#toggle:checked {{ background: {ACCENT_TINT}; border-color: {ACCENT}; color: {TEXT}; }}
QPushButton::menu-indicator {{ image: none; width: 0; }}
QPushButton:disabled {{ color: {MUTED}; border-color: {PANEL_2}; }}

QMenu {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {PANEL_2}; }}
QMenu::item:disabled {{ color: {MUTED}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}
QMenu::indicator {{ width: 14px; height: 14px; margin-left: 4px; }}

QSlider::groove:horizontal {{ height: 4px; background: {BORDER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 14px; height: 14px; margin: -5px 0;
                             border-radius: 7px; }}

QLineEdit, QComboBox, QTextEdit, QListWidget {{
    background: {PANEL}; border: 1px solid {BORDER}; border-radius: 6px; padding: 5px 8px;
    selection-background-color: {ACCENT}; selection-color: #1a1205; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{ background: {PANEL}; border: 1px solid {BORDER};
                              selection-background-color: {PANEL_2}; selection-color: {TEXT}; }}

QCheckBox {{ spacing: 6px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {BORDER};
                       background: {PANEL}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

QGroupBox {{ border: 1px solid {BORDER}; border-radius: 8px; margin-top: 14px; padding: 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {MUTED}; }}

QTableWidget {{ background: {PANEL}; alternate-background-color: #1f222b; border: 1px solid {BORDER};
               border-radius: 10px; gridline-color: transparent; outline: 0;
               selection-background-color: {ACCENT_TINT}; selection-color: {TEXT}; }}
QTableWidget::item {{ padding: 0 6px; border-bottom: 1px solid {HAIRLINE}; }}
QTableWidget::item:selected {{ background: {ACCENT_TINT}; }}
QHeaderView {{ background: {PANEL}; border: none; border-top-left-radius: 10px;
              border-top-right-radius: 10px; }}
QHeaderView::section {{ background: {PANEL}; color: {MUTED}; border: none;
                       border-bottom: 1px solid {BORDER}; padding: 8px 8px; font-size: 9pt;
                       font-weight: 600; }}
QHeaderView::section:hover {{ color: {TEXT}; }}
QTableCornerButton::section {{ background: {PANEL}; border: none; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {MUTED}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollArea {{ border: none; background: transparent; }}

QLabel#status {{ font-size: 10pt; color: {TEXT}; background: {PANEL}; border: 1px solid {BORDER};
                 border-radius: 8px; padding: 6px 12px; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#title {{ font-size: 17pt; font-weight: 700; }}
QLabel#subtitle {{ color: {MUTED}; font-size: 10pt; }}
QLabel#section {{ color: {MUTED}; font-size: 9pt; font-weight: 600; padding-top: 2px; }}
QFrame#card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; }}
QFrame#card QLabel {{ background: transparent; border: none; }}
QLabel#statValue {{ font-size: 16pt; font-weight: 700; }}
QLabel#statLabel {{ color: {MUTED}; font-size: 9pt; }}
QLabel#statNote {{ color: {MUTED}; font-size: 8.5pt; }}
QLabel#note {{ color: {MUTED}; background: {PANEL}; border-left: 3px solid {WARN};
               border-radius: 4px; padding: 6px 10px; }}
QLabel#chip {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 12px;
              padding: 4px 12px; }}
QMessageBox, QInputDialog {{ background: {BG}; }}
"""

# The overlay: a translucent dark card (its own window, so its own sheet).
OVERLAY_QSS = f"""
* {{ font-family: "{FONT}"; color: {TEXT}; }}
QFrame#card {{ background: rgba(20, 22, 28, 235); border: 1px solid {BORDER}; border-radius: 10px; }}
QLabel#state {{ font-size: 9pt; font-weight: 700; letter-spacing: 1px; }}
QLabel#count {{ font-size: 9pt; color: {MUTED}; }}
QLabel#name {{ font-size: 12pt; font-weight: 700; }}
QLabel#detail {{ font-size: 9pt; color: {MUTED}; }}
QLabel#previous {{ font-size: 8pt; color: {MUTED}; }}
QLabel#tag {{ font-size: 8pt; font-weight: 700; color: #1a1205; background: {UNTRADABLE};
             border-radius: 4px; padding: 1px 6px; }}
QLabel#icon {{ background: rgba(255, 255, 255, 18); border-radius: 8px; }}
QPushButton#grip {{ background: transparent; border: none; color: {MUTED}; font-size: 11pt;
                   padding: 0 2px; }}
QPushButton#grip:hover {{ color: {TEXT}; }}
QFrame#line {{ background: {BORDER}; max-height: 1px; border: none; }}
"""


def apply(app):
    app.setStyleSheet(QSS)
