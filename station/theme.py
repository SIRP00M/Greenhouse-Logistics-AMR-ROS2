"""All colours and sizes live here. Change a theme by editing this file only."""
THEMES = {
    "dark": dict(bg="#14181d", panel="#1d232b", border="#303945", text="#e6e9ee", muted="#9aa5b1",
                 accent="#1f6feb", accent_text="#ffffff", field="#12161b",
                 ok="#3fb950", warn="#d29922", error="#f85149"),
    "light": dict(bg="#eef0f3", panel="#ffffff", border="#c9d0d8", text="#1b2128", muted="#56616d",
                  accent="#0b5cc4", accent_text="#ffffff", field="#ffffff",
                  ok="#1a7f37", warn="#8a5a00", error="#c4281c"),
}

QSS = """
QWidget {{ background: {bg}; color: {text}; font-family: "Segoe UI", "Leelawadee UI"; font-size: 14px; }}
QFrame#panel {{ background: {panel}; border: 1px solid {border}; border-radius: 6px; }}
QFrame#panel QLabel {{ background: transparent; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ padding: 6px 16px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ border-bottom-color: {accent}; font-weight: 600; }}
QLabel#title {{ font-size: 20px; font-weight: 600; }}
QLabel#heading {{ font-size: 12px; font-weight: 600; color: {muted}; }}
QLabel#state {{ font-weight: 600; }}
QLabel#state[level="idle"] {{ color: {muted}; }}
QLabel#state[level="ok"] {{ color: {ok}; }}
QLabel#state[level="warn"] {{ color: {warn}; }}
QLabel#state[level="error"] {{ color: {error}; }}
QLineEdit, QListWidget {{ background: {field}; border: 1px solid {border}; border-radius: 4px; padding: 6px; }}
QLineEdit:focus, QListWidget:focus {{ border: 1px solid {accent}; }}
QListWidget::item {{ padding: 6px; }}
QListWidget::item:selected {{ background: {accent}; color: {accent_text}; }}
QPushButton {{ background: {panel}; border: 1px solid {border}; border-radius: 4px; padding: 7px 14px; }}
QPushButton:hover, QPushButton:focus {{ border-color: {accent}; }}
QPushButton#primary {{ background: {accent}; border-color: {accent}; color: {accent_text}; font-weight: 600; }}
QPushButton:disabled, QPushButton#primary:disabled {{ background: {panel}; border-color: {border}; color: {muted}; }}
"""


def stylesheet(name):
    return QSS.format(**THEMES[name])
