"""
Dark theme for the MapleStory inventory manager (main window, dialogs, overlay).
One Qt style sheet plus the colours, so every window looks the same.
"""

BG = "#14161c"          # window background
PANEL = "#1c1f27"       # cards, tables
PANEL_2 = "#232733"     # alternate rows, hover
BORDER = "#2c3140"
TEXT = "#e6e8ee"
MUTED = "#8a90a0"
ACCENT = "#ff9b3d"      # maple orange
GOOD = "#4cd08a"        # in the item list / read
WARN = "#f5b942"        # not in the list / needs typing
BAD = "#ff5c6c"         # refused
UNTRADABLE = "#ffaa00"  # same orange as the game's "Untradable" line
FONT = "Segoe UI"

QSS = f"""
* {{ font-family: "{FONT}"; font-size: 10pt; color: {TEXT}; }}
QMainWindow, QDialog, QWidget#page {{ background: {BG}; }}
QToolTip {{ background: {PANEL_2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 8px; background: {BG}; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 8px 16px; margin-right: 2px;
               border: none; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}

QPushButton {{ background: {PANEL_2}; border: 1px solid {BORDER}; border-radius: 6px;
              padding: 6px 12px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton#primary {{ background: {ACCENT}; color: #1a1205; border: none; font-weight: 600; }}
QPushButton#primary:hover {{ background: #ffb066; }}
QPushButton#danger {{ color: {BAD}; }}
QPushButton#danger:hover {{ border-color: {BAD}; }}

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

QTableWidget {{ background: {PANEL}; alternate-background-color: {PANEL_2}; border: 1px solid {BORDER};
               border-radius: 8px; gridline-color: transparent;
               selection-background-color: #3a2a17; selection-color: {TEXT}; }}
QHeaderView {{ background: {BG}; border: none; }}
QHeaderView::section {{ background: {BG}; color: {MUTED}; border: none;
                       border-bottom: 1px solid {BORDER}; padding: 6px 8px; font-weight: 600; }}
QTableCornerButton::section {{ background: {BG}; border: none; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {MUTED}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollArea {{ border: none; background: transparent; }}

QLabel#status {{ font-size: 11pt; font-weight: 600; padding: 4px 2px; }}
QLabel#muted {{ color: {MUTED}; }}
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
