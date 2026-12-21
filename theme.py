"""
theme.py - App identity, colors and fonts for LiveDesk, in one place.

Every color and font the UI uses comes from here (never inline literals in
ui.py), same rule as Kevin's other apps. LiveDesk is built on PySide6 rather
than customtkinter (see DECISIONS.md D1), so instead of ctk (light, dark)
tuples this module builds one Qt stylesheet per appearance mode from a
palette dict.
"""

APP_NAME = "LiveDesk"
APP_VERSION = "1.4.3"
APP_ID = "LiveDesk"                      # registry / mutex / window-message names
ORG_NAME = "Beeran Rampersad"            # copyright holder (license, installer)

# --------------------------------------------------------------- fonts ---
FONT_FAMILY = "Segoe UI"
FONT_H1 = 20
FONT_H2 = 14
FONT_LABEL = 10
FONT_SMALL = 9

SIDEBAR_WIDTH = 210
CARD_W = 228                              # library tile size (px, logical)
CARD_H = 196
THUMB_W = 212
THUMB_H = 120

# -------------------------------------------------------------- colors ---
ACCENT = "#6C5CE7"                       # violet - the LiveDesk mark color
ACCENT_HOVER = "#7D6FF0"
ACCENT_2 = "#00B8D9"                     # cyan - second stop of the logo gradient
DANGER = "#D64545"

PALETTES = {
    "dark": {
        "window": "#15151F",
        "sidebar": "#1B1B2A",
        "card": "#222234",
        "card_hover": "#2A2A40",
        "card_border": "#2F2F48",
        "card_active": "#3A3270",
        "text": "#F2F2F7",
        "muted": "#A0A3B5",
        "faint": "#6E7187",
        "input": "#1E1E2E",
        "nav_hover": "#26263A",
        "nav_selected": "#2E2A55",
    },
    "light": {
        "window": "#F3F4F9",
        "sidebar": "#E7E8F2",
        "card": "#FFFFFF",
        "card_hover": "#F6F5FF",
        "card_border": "#D9DBE8",
        "card_active": "#E4E0FF",
        "text": "#1C1C28",
        "muted": "#5A5E72",
        "faint": "#8A8EA3",
        "input": "#FFFFFF",
        "nav_hover": "#DCDDF0",
        "nav_selected": "#D6D1FF",
    },
}


def _check_icon() -> str:
    """Writes the white check mark used inside checked checkboxes (Qt
    stylesheets need an image file) and returns its path."""
    import os
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "livedesk_check.svg")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
                     '<path d="M3.5 8.5l3 3 6-7" fill="none" stroke="white" stroke-width="2.2" '
                     'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    return path.replace("\\", "/")


def stylesheet(mode: str) -> str:
    p = PALETTES.get(mode, PALETTES["dark"])
    return _stylesheet(p).replace("%CHECK%", _check_icon())


def _stylesheet(p: dict) -> str:
    return f"""
    QWidget {{ color: {p['text']}; font-family: '{FONT_FAMILY}'; font-size: {FONT_LABEL}pt; }}
    QMainWindow, #Content, QDialog, QMessageBox, QInputDialog {{ background: {p['window']}; }}
    #Sidebar {{ background: {p['sidebar']}; }}
    #AppTitle {{ font-size: 15pt; font-weight: 700; }}
    #AppVersion, #Muted {{ color: {p['muted']}; }}
    #Faint {{ color: {p['faint']}; font-size: {FONT_SMALL}pt; }}
    #H1 {{ font-size: {FONT_H1}pt; font-weight: 700; }}
    #H2 {{ font-size: {FONT_H2}pt; font-weight: 600; }}
    QPushButton#Nav {{
        text-align: left; padding: 10px 14px; border: none; border-radius: 8px;
        background: transparent; font-size: 11pt;
    }}
    QPushButton#Nav:hover {{ background: {p['nav_hover']}; }}
    QPushButton#Nav:checked {{ background: {p['nav_selected']}; font-weight: 600; }}
    QPushButton {{
        background: {p['card']}; border: 1px solid {p['card_border']};
        border-radius: 8px; padding: 7px 14px;
    }}
    QPushButton:hover {{ background: {p['card_hover']}; }}
    QPushButton:disabled {{ color: {p['faint']}; }}
    QPushButton#Primary {{ background: {ACCENT}; border: none; color: white; font-weight: 600; }}
    QPushButton#Primary:hover {{ background: {ACCENT_HOVER}; }}
    QPushButton#Danger {{ color: {DANGER}; }}
    #Card {{
        background: {p['card']}; border: 1px solid {p['card_border']}; border-radius: 12px;
    }}
    #Card:hover {{ background: {p['card_hover']}; }}
    #Card[active="true"] {{ border: 2px solid {ACCENT}; background: {p['card_active']}; }}
    #Badge {{
        background: {ACCENT}; color: white; border-radius: 6px; padding: 1px 6px;
        font-size: 8pt; font-weight: 600;
    }}
    #TypeBadge {{
        background: rgba(0,0,0,0.55); color: white; border-radius: 6px; padding: 1px 6px;
        font-size: 8pt;
    }}
    #Panel {{ background: {p['card']}; border: 1px solid {p['card_border']}; border-radius: 12px; }}
    QComboBox, QLineEdit, QSpinBox {{
        background: {p['input']}; border: 1px solid {p['card_border']}; border-radius: 6px;
        padding: 5px 8px;
    }}
    QComboBox QAbstractItemView {{ background: {p['input']}; selection-background-color: {ACCENT}; }}
    QCheckBox {{ spacing: 8px; background: transparent; }}
    QCheckBox::indicator {{
        width: 16px; height: 16px; border-radius: 4px;
        border: 1px solid {p['faint']}; background: {p['input']};
    }}
    QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
    QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url(%CHECK%); }}
    QRadioButton {{ spacing: 8px; background: transparent; }}
    QRadioButton::indicator {{
        width: 14px; height: 14px; border-radius: 8px;
        border: 1px solid {p['faint']}; background: {p['input']};
    }}
    QRadioButton::indicator:hover {{ border-color: {ACCENT}; }}
    QRadioButton::indicator:checked {{
        border-color: {ACCENT};
        background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
                                    stop:0 {ACCENT}, stop:0.45 {ACCENT}, stop:0.55 {p['input']}, stop:1 {p['input']});
    }}
    #RowName {{ font-weight: 600; }}
    QLabel {{ background: transparent; }}
    QSlider::groove:horizontal {{ height: 4px; background: {p['card_border']}; border-radius: 2px; }}
    QSlider::handle:horizontal {{ background: {ACCENT}; width: 14px; margin: -6px 0; border-radius: 7px; }}
    QScrollArea {{ border: none; background: transparent; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; }}
    QScrollBar::handle:vertical {{ background: {p['card_border']}; border-radius: 5px; min-height: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    QTextBrowser {{ background: {p['card']}; border: 1px solid {p['card_border']}; border-radius: 10px; padding: 8px; }}
    QMenu {{ background: {p['card']}; border: 1px solid {p['card_border']}; padding: 4px; }}
    QMenu::item {{ padding: 6px 22px; border-radius: 4px; }}
    QMenu::item:selected {{ background: {p['nav_selected']}; }}
    """
