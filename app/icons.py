"""Icônes dessinées à partir de la police Segoe Fluent Icons / MDL2 de Windows."""
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QIcon, QPixmap, QPainter, QFont, QColor, QFontDatabase

GLYPHS = {
    "open": "", "save": "", "saveas": "", "print": "",
    "zoomin": "", "zoomout": "", "undo": "", "redo": "",
    "edit": "", "highlight": "", "text": "", "image": "",
    "delete": "", "rotate": "", "rotateleft": "", "add": "",
    "search": "", "page": "", "lock": "", "unlock": "",
    "cut": "", "copy": "", "doc": "", "ink": "",
    "rect": "", "circle": "", "line": "", "arrow": "",
    "note": "", "stamp": "", "link": "", "hand": "",
    "select": "", "crop": "", "merge": "", "split": "",
    "bookmark": "", "fitpage": "", "fitwidth": "",
    "check": "", "cross": "", "ocr": "", "convert": "",
    "settings": "", "info": "", "date": "", "eraser": "",
    "whiteout": "", "redact": "", "signature": "",
    "underline": "", "strike": "", "field": "",
    "checkbox": "", "watermark": "", "numbers": "",
    "compress": "", "word": "", "export": "", "import": "",
    "flatten": "", "textselect": "", "prev": "", "next": "",
    "first": "", "last": "", "properties": "", "close": "",
    "duplicate": "", "insert": "", "extract": "",
}

GLYPHS.update({"moon": "\uE708", "contrast": "\uE793", "sync": "\uE895", "folder": "\uE838",
               "history": "\uE81C", "windows": "\uE782", "help": "\uE897"})

_font_family = None
CURRENT = {"color": "#2b2b2b"}   # couleur des icônes selon le thème
_cache = {}


def _family():
    global _font_family
    if _font_family is None:
        fams = set(QFontDatabase.families())
        for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets"):
            if f in fams:
                _font_family = f
                break
        else:
            _font_family = ""
    return _font_family


def icon(name, color=None, size=32):
    color = color or CURRENT["color"]
    key = (name, color, size)
    if key in _cache:
        return _cache[key]
    glyph = GLYPHS.get(name)
    fam = _family()
    if not glyph or not fam:
        ic = QIcon()
    else:
        ic = QIcon()
        for c, mode in ((color, QIcon.Normal), ("#a0a0a0", QIcon.Disabled)):
            pm = QPixmap(size, size)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.TextAntialiasing)
            f = QFont(fam)
            f.setPixelSize(int(size * 0.72))
            p.setFont(f)
            p.setPen(QColor(c))
            p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, glyph)
            p.end()
            ic.addPixmap(pm, mode)
    _cache[key] = ic
    return ic


def app_icon():
    """Icône de l'application : feuille rouge « PDF »."""
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(s, s)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor("#c62828"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(s * 0.08, s * 0.04, s * 0.84, s * 0.92), s * 0.12, s * 0.12)
        p.setPen(QColor("white"))
        f = QFont("Segoe UI", max(4, int(s * 0.26)))
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(0, 0, s, s), Qt.AlignCenter, "PDF")
        p.end()
        ic.addPixmap(pm)
    return ic
