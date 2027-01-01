"""Design tokens: every colour and type rule lives here.

Graphite and silver carry the interface; amber marks only what is active (current module, primary action,
followed target, focus). Straight edges and 1 px rules, no rounding.
"""
THEMES = {
    "dark": dict(bg="#101214", panel="#17191c", raised="#1f2226", line="#32373d", edge="#565d65",
                 text="#e6e4de", muted="#8d949c", accent="#e8912d", accent_text="#160e03",
                 field="#0c0e10", ok="#8fc7a8", warn="#e3b341", error="#e5604d"),
    "light": dict(bg="#d6d7d5", panel="#ecece9", raised="#e0e0dc", line="#b9bbb7", edge="#80847f",
                  text="#17191b", muted="#4e545a", accent="#9a5200", accent_text="#ffffff",
                  field="#f8f8f6", ok="#1e6a45", warn="#765800", error="#a82a1c"),
}
current = dict(THEMES["dark"])  # read by the custom-painted widgets

UI_FONT = '"Bahnschrift", "Leelawadee UI", "Segoe UI"'
MONO_FONT = '"Consolas", "Leelawadee UI", monospace'

QSS = """
QWidget {{ color: {text}; font-family: {ui}; font-size: 13px; }}
QWidget#root {{ background: {bg}; }}
QLabel, QCheckBox {{ background: transparent; }}
QToolTip {{ background: {raised}; border: 1px solid {edge}; }}

QFrame#bar {{ background: {panel}; border: none; border-bottom: 1px solid {line}; }}
QFrame#panel {{ background: {panel}; border: 1px solid {line}; }}
QFrame#rule {{ background: {line}; border: none; max-height: 1px; min-height: 1px; }}

QLabel#brand {{ font-size: 17px; font-weight: 700; }}
QLabel#heading {{ color: {muted}; font-size: 12px; font-weight: 600; }}
QLabel#title {{ font-family: {mono}; font-size: 34px; font-weight: 700; }}
QLabel#muted {{ color: {muted}; font-size: 12px; }}
QLabel#value {{ font-family: {mono}; font-size: 15px; }}
QLabel#figure {{ font-family: {mono}; font-size: 24px; }}
QLabel[level="idle"], QLabel#muted[level="idle"] {{ color: {muted}; }}
QLabel[level="ok"], QLabel#muted[level="ok"] {{ color: {ok}; }}
QLabel[level="warn"], QLabel#muted[level="warn"] {{ color: {warn}; }}
QLabel[level="error"], QLabel#muted[level="error"] {{ color: {error}; }}

QScrollBar:vertical {{ background: {bg}; width: 8px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {edge}; min-height: 24px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}

QPushButton {{ background: {raised}; border: 1px solid {edge}; padding: 6px 14px; min-height: 18px; }}
QPushButton:hover {{ border-color: {text}; }}
QPushButton:focus {{ border-color: {accent}; }}
QPushButton:disabled {{ background: transparent; color: {muted}; border-color: {line}; }}
QPushButton[primary="true"]:enabled {{ background: {accent}; color: {accent_text}; border-color: {accent}; }}
QPushButton#tab {{ background: transparent; border: none; border-bottom: 2px solid transparent;
                   color: {muted}; font-weight: 600; padding: 10px 9px 8px 9px; }}
QPushButton#tab:hover:enabled, QPushButton#tab:focus {{ color: {text}; }}
QPushButton#tab:checked {{ color: {text}; border-bottom-color: {accent}; }}
QPushButton#tab:disabled {{ color: {edge}; }}
QPushButton#drawer {{ background: transparent; border: none; text-align: left; font-weight: 600; }}

QLineEdit, QListWidget {{ background: {field}; border: 1px solid {line}; padding: 5px;
                          selection-background-color: {accent}; selection-color: {accent_text}; }}
QLineEdit:focus, QListWidget:focus {{ border-color: {accent}; }}
QLineEdit#cockpit {{ font-family: {mono}; font-size: 16px; padding: 9px 10px; border-left: 3px solid {edge}; }}
QLineEdit#cockpit:focus {{ border-color: {accent}; }}
QPushButton#engage {{ font-size: 17px; font-weight: 700; min-height: 34px; }}
QListWidget::item {{ padding: 2px 4px; }}
QListWidget::item:selected {{ background: {raised}; color: {text}; border-left: 2px solid {accent}; }}
QListWidget#log {{ font-family: {mono}; font-size: 12px; }}
QScrollArea, QScrollArea > QWidget > QWidget#scrolled {{ background: transparent; border: none; }}
QCheckBox::indicator {{ width: 11px; height: 11px; border: 1px solid {edge}; background: {field}; }}
QCheckBox::indicator:checked {{ background: {accent}; border-color: {accent}; }}
QCheckBox:disabled {{ color: {muted}; }}
"""


def stylesheet(name):
    current.update(THEMES[name])
    return QSS.format(ui=UI_FONT, mono=MONO_FONT, **current)
