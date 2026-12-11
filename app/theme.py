"""Thèmes clair / nuit : la feuille de style claire est déclinée en sombre par substitution de couleurs."""
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette, QColor

DARK_MAP = {
    "#ffffff": "#25272b", "#f5f6f8": "#1b1c1f", "#fbfbfc": "#202225", "#1f1f1f": "#e6e8eb",
    "#2b2d31": "#dcdfe3", "#505459": "#b4b8be", "#5f6368": "#a7abb1", "#6b6f75": "#999ea5",
    "#e3e5e8": "#35383d", "#d3d6db": "#474a50", "#d6d9de": "#474a50", "#dfe2e6": "#3d4046",
    "#f0f2f5": "#2f3236", "#e6e8ec": "#3b3e43", "#e6e9ee": "#363a3f", "#e8f0fb": "#26384f",
    "#bcd3f1": "#3f5b82", "#0f4c96": "#a9c8f5", "#f7f8fa": "#282a2e", "#f3f5f8": "#2c2f33",
    "#e8ebef": "#33363a", "#eceef1": "#2c2f33", "#eef1f5": "#2f3236", "#fffafa": "#2e2424",
    "#c4c8ce": "#55595f", "#a3a8b0": "#71767d", "#a6a9ad": "#6c7077", "#0f6cbd": "#4c9be8",
}

VIEW_BG = {False: "#e9ebee", True: "#141517"}
ICON_COLOR = {False: "#2b2b2b", True: "#dcdfe3"}


def stylesheet(base, dark):
    if not dark:
        return base
    return re.sub(r"#[0-9a-fA-F]{6}", lambda m: DARK_MAP.get(m.group().lower(), m.group()), base)


def palette(dark):
    if dark:
        c = dict(win="#1b1c1f", text="#e6e8eb", base="#25272b", alt="#2c2f33", btn="#2c2f33",
                 tip="#2c2f33", ph="#8a8f96", dis="#6c7077")
    else:
        c = dict(win="#f3f3f3", text="#1f1f1f", base="#ffffff", alt="#f5f5f5", btn="#f7f7f7",
                 tip="#ffffe1", ph="#8a8a8a", dis="#a0a0a0")
    p = QPalette()
    p.setColor(QPalette.Window, QColor(c["win"]))
    p.setColor(QPalette.WindowText, QColor(c["text"]))
    p.setColor(QPalette.Base, QColor(c["base"]))
    p.setColor(QPalette.AlternateBase, QColor(c["alt"]))
    p.setColor(QPalette.ToolTipBase, QColor(c["tip"]))
    p.setColor(QPalette.ToolTipText, QColor(c["text"]))
    p.setColor(QPalette.Text, QColor(c["text"]))
    p.setColor(QPalette.PlaceholderText, QColor(c["ph"]))
    p.setColor(QPalette.Button, QColor(c["btn"]))
    p.setColor(QPalette.ButtonText, QColor(c["text"]))
    p.setColor(QPalette.BrightText, QColor("#e5534b"))
    p.setColor(QPalette.Highlight, QColor("#0f6cbd" if not dark else "#3a7bd5"))
    p.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    p.setColor(QPalette.Link, QColor("#0063b1" if not dark else "#7fb2f0"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(c["dis"]))
    return p


def apply(app, base_style, dark):
    try:
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
    except Exception:
        pass
    app.setPalette(palette(dark))
    app.setStyleSheet(stylesheet(base_style, dark))
