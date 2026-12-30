"""All colours and sizes live here. Change a theme by editing this file only."""
THEMES = {
    "dark": dict(bg="#24292e", panel="#1a1f23", border="#56636c", text="#dbe2e5", muted="#8e9ba3",
                 accent="#e89a2c", accent_text="#1a1206", field="#13171a",
                 ok="#7fd1c4", warn="#e89a2c", error="#e0533d"),
    "light": dict(bg="#c9cfd3", panel="#eef1f2", border="#6d7a83", text="#161b1f", muted="#49555d",
                  accent="#a85d00", accent_text="#ffffff", field="#ffffff",
                  ok="#0b6b5d", warn="#8a4b00", error="#b3261e"),
}
current = dict(THEMES["dark"])  # read by the custom-painted widgets

QSS = """
QWidget {{ color: {text}; font-family: "Bahnschrift", "Leelawadee UI"; font-size: 14px; }}
QWidget#root, QDialog {{ background: {bg}; }}
QLabel {{ background: transparent; }}
QLabel#title {{ font-size: 21px; font-weight: 700; }}
QLabel#big {{ font-size: 26px; font-weight: 700; }}
QLabel#heading {{ color: {muted}; }}
QLabel#muted {{ color: {muted}; font-size: 12px; }}
QLabel#state[level="idle"] {{ color: {muted}; }}
QLabel#state[level="ok"] {{ color: {ok}; }}
QLabel#state[level="warn"] {{ color: {warn}; }}
QLabel#state[level="error"] {{ color: {error}; }}
QLineEdit, QListWidget {{ background: {field}; border: 1px solid {border}; padding: 5px; }}
QLineEdit:focus, QListWidget:focus {{ border: 1px solid {accent}; }}
QListWidget::item {{ padding: 2px 4px; }}
QListWidget::item:selected {{ background: {accent}; color: {accent_text}; }}
QListWidget#log {{ border: none; font-family: "Consolas", "Leelawadee UI"; font-size: 12px; color: {accent}; }}
"""


def stylesheet(name):
    current.update(THEMES[name])
    return QSS.format(**current)
