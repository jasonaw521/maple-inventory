"""
Theme for MIMS (MapleStory Inventory Management System): dark wood, parchment text,
gold trim and maple-leaf orange, picked from the MIMS logo (assets/mims_logo.png).
One Qt style sheet plus the colours, so every window looks the same.
"""

from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets"
LOGO = ASSETS / "mims_logo.png"            # full badge, transparent
LOGO_SMALL = ASSETS / "mims_logo_96.png"   # header
ICON = ASSETS / "mims_icon.ico"            # window / taskbar (chest at small sizes)
CHEST = ASSETS / "chest.png"               # round medallions cut from the logo
BAG = ASSETS / "bag.png"

APP_NAME = "MIMS"
APP_FULL_NAME = "MapleStory Inventory Management System"

BG = "#1a120c"          # window background: dark stained wood
PANEL = "#261a11"       # cards, tables: wood plank
PANEL_2 = "#33241a"     # alternate rows, hover, buttons
PANEL_TOP = "#3b2a1c"   # top of a plank (gradients)
BORDER = "#5c4128"      # plank edges
HAIRLINE = "#30221a"    # row separators
GOLD = "#e9b949"        # gold trim (logo letters)
GOLD_DARK = "#a8781f"
SCROLL_HANDLE = "#7a5a3a"     # scrollbar handle at rest: lighter than BORDER, visible
TEXT = "#f2e4c4"        # parchment
MUTED = "#b09878"       # faded ink
ACCENT = "#e9b949"      # gold: primary actions, highlights
MAPLE = "#d9622b"       # maple-leaf orange
GOOD = "#8bcf5a"        # slime green: read / in the list / profit
WARN = "#f0a63a"        # amber: not in the list / needs typing
BAD = "#e0503c"         # crimson: refused / loss
UNTRADABLE = "#ffaa00"  # same orange as the game's "Untradable" line
ACCENT_TINT = "#4a3318" # selected rows, checked toggles
FONT = "Segoe UI"
TITLE_FONT = "Georgia"  # storybook serif for titles and tabs
NUMBER_FONT = "Cambria" # serif with even-height digits for the big numbers

QSS = f"""
* {{ font-family: "{FONT}"; font-size: 10pt; color: {TEXT}; }}
QMainWindow, QDialog, QWidget#page {{ background: {BG}; }}
QToolTip {{ background: {PANEL_2}; color: {TEXT}; border: 1px solid {GOLD_DARK}; padding: 5px;
           border-radius: 4px; }}

QTabWidget::pane {{ border: none; background: {BG}; top: 6px; }}
QTabBar {{ qproperty-drawBase: 0; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 7px 16px; margin-right: 4px;
               border: 1px solid transparent; border-radius: 8px; font-weight: 600;
               font-family: "{TITLE_FONT}"; font-size: 10.5pt; }}
QTabBar::tab:selected {{ color: {GOLD};
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {PANEL_TOP}, stop:1 {PANEL});
    border-color: {GOLD_DARK}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT}; background: {PANEL}; }}

QPushButton {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {PANEL_TOP},
                                           stop:1 {PANEL_2});
              border: 1px solid {BORDER}; border-radius: 6px; padding: 6px 12px; }}
QPushButton:hover {{ border-color: {GOLD}; }}
QPushButton:pressed {{ background: {PANEL}; }}
QPushButton#primary {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #f6d27a,
                                                   stop:1 {GOLD});
                      color: #2a1606; border: 1px solid {GOLD_DARK}; font-weight: 700; }}
QPushButton#primary:hover {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                                         stop:0 #fbe3a2, stop:1 #f1c75e); }}
QPushButton#danger {{ color: {BAD}; }}
QPushButton#danger:hover {{ border-color: {BAD}; }}
QPushButton#ghost {{ background: transparent; border: 1px solid transparent; color: {MUTED}; }}
QPushButton#ghost:hover {{ color: {TEXT}; background: {PANEL}; border-color: {BORDER}; }}
QPushButton#toggle {{ background: transparent; border: 1px solid {BORDER}; border-radius: 14px;
                     padding: 5px 12px; color: {MUTED}; }}
QPushButton#toggle:hover {{ color: {TEXT}; }}
QPushButton#toggle:checked {{ background: {ACCENT_TINT}; border-color: {GOLD}; color: {GOLD}; }}
QPushButton::menu-indicator {{ image: none; width: 0; }}
QPushButton:disabled {{ color: {MUTED}; border-color: {PANEL_2}; }}

QMenu {{ background: {PANEL}; border: 1px solid {GOLD_DARK}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {ACCENT_TINT}; color: {GOLD}; }}
QMenu::item:disabled {{ color: {MUTED}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}
QMenu::indicator {{ width: 14px; height: 14px; margin-left: 4px; }}

QSlider::groove:horizontal {{ height: 4px; background: {BORDER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {GOLD}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {TEXT}; border: 1px solid {GOLD_DARK}; width: 14px;
                             height: 14px; margin: -6px 0; border-radius: 8px; }}

QLineEdit, QComboBox, QTextEdit, QListWidget {{
    background: #1f150e; border: 1px solid {BORDER}; border-radius: 6px; padding: 5px 8px;
    selection-background-color: {GOLD}; selection-color: #2a1606; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {GOLD}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{ background: {PANEL}; border: 1px solid {GOLD_DARK};
                              selection-background-color: {ACCENT_TINT}; selection-color: {GOLD}; }}

QCheckBox {{ spacing: 6px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {BORDER};
                       background: #1f150e; }}
QCheckBox::indicator:checked {{ background: {GOLD}; border-color: {GOLD_DARK}; }}

QGroupBox {{ border: 1px solid {BORDER}; border-radius: 8px; margin-top: 14px; padding: 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {GOLD};
                   font-family: "{TITLE_FONT}"; }}

QTableWidget {{ background: {PANEL}; alternate-background-color: #2b1e14;
               border: 1px solid {BORDER}; border-radius: 10px; gridline-color: transparent;
               outline: 0; selection-background-color: {ACCENT_TINT}; selection-color: {TEXT}; }}
QTableWidget::item {{ padding: 0 6px; border-bottom: 1px solid {HAIRLINE}; }}
QTableWidget::item:selected {{ background: {ACCENT_TINT}; }}
QHeaderView {{ background: {PANEL_TOP}; border: none; border-top-left-radius: 10px;
              border-top-right-radius: 10px; }}
QHeaderView::section {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {PANEL_TOP},
                                                    stop:1 {PANEL_2});
                       color: {GOLD}; border: none; border-bottom: 1px solid {GOLD_DARK};
                       padding: 8px 8px; font-size: 9pt; font-weight: 600; }}
QHeaderView::section:hover {{ color: {TEXT}; }}
QTableCornerButton::section {{ background: {PANEL_TOP}; border: none; }}

/* Scrollbars: a visible groove and a clearly visible handle at rest, gold on hover, and
   bright gold with a light outline while dragged, so it's clear the bar is grabbed. */
QScrollBar:vertical {{ background: {PANEL_2}; width: 14px; margin: 0; border-left: 1px solid {HAIRLINE}; }}
QScrollBar::handle:vertical {{ background: {SCROLL_HANDLE}; border-radius: 5px; min-height: 36px;
    margin: 2px; border: 1px solid {BORDER}; }}
QScrollBar::handle:vertical:hover {{ background: {GOLD_DARK}; border: 1px solid {GOLD}; }}
QScrollBar::handle:vertical:pressed {{ background: {GOLD}; border: 2px solid {TEXT}; }}
QScrollBar:horizontal {{ background: {PANEL_2}; height: 14px; margin: 0; border-top: 1px solid {HAIRLINE}; }}
QScrollBar::handle:horizontal {{ background: {SCROLL_HANDLE}; border-radius: 5px; min-width: 48px;
    margin: 2px; border: 1px solid {BORDER}; }}
QScrollBar::handle:horizontal:hover {{ background: {GOLD_DARK}; border: 1px solid {GOLD}; }}
QScrollBar::handle:horizontal:pressed {{ background: {GOLD}; border: 2px solid {TEXT}; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollArea {{ border: none; background: transparent; }}

QLabel#status {{ font-size: 10pt; color: {TEXT}; background: {PANEL}; border: 1px solid {BORDER};
                 border-radius: 8px; padding: 6px 12px; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#title {{ font-family: "{TITLE_FONT}"; font-size: 20pt; font-weight: 700; color: {GOLD}; }}
QLabel#subtitle {{ color: {MUTED}; font-size: 10pt; }}
QLabel#section {{ color: {GOLD}; font-size: 9pt; font-weight: 600; padding-top: 2px;
                 letter-spacing: 1px; }}
QFrame#card {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {PANEL_TOP},
                                           stop:1 {PANEL});
              border: 1px solid {BORDER}; border-top-color: {GOLD_DARK}; border-radius: 10px; }}
QFrame#card QLabel {{ background: transparent; border: none; }}
QLabel#statValue {{ font-family: "{NUMBER_FONT}"; font-size: 17pt; font-weight: 700; }}
QLabel#statLabel {{ color: {MUTED}; font-size: 9pt; }}
QLabel#statNote {{ color: {MUTED}; font-size: 8.5pt; }}
QLabel#note {{ color: {MUTED}; background: {PANEL}; border-left: 3px solid {WARN};
               border-radius: 4px; padding: 6px 10px; }}
QLabel#chip {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 12px;
              padding: 4px 12px; }}
QMessageBox, QInputDialog {{ background: {BG}; }}
"""

# The overlay: a translucent dark-wood card (its own window, so its own sheet).
OVERLAY_QSS = f"""
* {{ font-family: "{FONT}"; color: {TEXT}; }}
QFrame#card {{ background: rgba(30, 20, 13, 238); border: 1px solid {GOLD_DARK};
              border-radius: 10px; }}
QLabel#state {{ font-size: 9pt; font-weight: 700; letter-spacing: 1px; }}
QLabel#count {{ font-size: 9pt; color: {MUTED}; }}
QLabel#name {{ font-family: "{TITLE_FONT}"; font-size: 12pt; font-weight: 700; }}
QLabel#detail {{ font-size: 9pt; color: {MUTED}; }}
QLabel#previous {{ font-size: 8pt; color: {MUTED}; }}
QLabel#tag {{ font-size: 8pt; font-weight: 700; color: #1a1205; background: {UNTRADABLE};
             border-radius: 4px; padding: 1px 6px; }}
QLabel#icon {{ background: rgba(242, 228, 196, 22); border-radius: 8px; }}
QPushButton#grip {{ background: transparent; border: none; color: {MUTED}; font-size: 11pt;
                   padding: 0 2px; }}
QPushButton#grip:hover {{ color: {TEXT}; }}
QFrame#line {{ background: {BORDER}; max-height: 1px; border: none; }}
"""


def apply(app):
    """Style sheet plus the MIMS window icon for every window the app opens."""
    app.setStyleSheet(QSS)
    from PySide6.QtGui import QColor, QPalette
    palette = app.palette()
    palette.setColor(QPalette.Link, QColor(GOLD))             # links in rich text
    palette.setColor(QPalette.LinkVisited, QColor(GOLD_DARK))
    app.setPalette(palette)
    if ICON.exists():
        from PySide6.QtGui import QIcon
        app.setWindowIcon(QIcon(str(ICON)))
