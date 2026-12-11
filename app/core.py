"""Modèle de document : ouverture, annulation/rétablissement, sauvegarde."""
import os
import sys
import pymupdf

APP_NAME = "PDF Studio"
APP_VERSION = "1.0.0"


def resource_path(*parts):
    """Chemin d'une ressource, en dev comme dans l'exe PyInstaller."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, *parts)


def data_dir():
    d = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "PDFStudio")
    os.makedirs(d, exist_ok=True)
    return d


# OCR intégré à MuPDF : il lui suffit des fichiers de langue
os.environ.setdefault("TESSDATA_PREFIX", resource_path("tessdata"))


class PdfDoc:
    MAX_UNDO = 25

    def __init__(self, path=None, data=None, password=None, title=None):
        self.path = path
        self.password = password
        if data is None and path:
            with open(path, "rb") as f:
                data = f.read()
        if data is None:
            self.doc = pymupdf.open()
        else:
            self.doc = self._open_bytes(data, path)
        self.title = title or (os.path.basename(path) if path else "Sans titre.pdf")
        self.modified = False
        self._undo = []
        self._redo = []

    def _open_bytes(self, data, path=None):
        ext = os.path.splitext(path or "")[1].lower().lstrip(".")
        if ext and ext != "pdf":
            src = pymupdf.open(stream=data, filetype=ext)
            if src.is_pdf:
                return src
            # images, XPS, EPUB, CBZ… convertis en PDF
            pdf = pymupdf.open("pdf", src.convert_to_pdf())
            src.close()
            self.path = None
            return pdf
        doc = pymupdf.open(stream=data, filetype="pdf")
        if doc.needs_pass and self.password:
            doc.authenticate(self.password)
        return doc

    @property
    def needs_pass(self):
        return self.doc.needs_pass

    def authenticate(self, pwd):
        ok = self.doc.authenticate(pwd)
        if ok:
            self.password = pwd
        return ok

    def page_count(self):
        return self.doc.page_count

    # ---------- annulation ----------
    def snapshot(self):
        """À appeler AVANT chaque modification."""
        self._undo.append(self.doc.tobytes())
        if len(self._undo) > self.MAX_UNDO:
            self._undo.pop(0)
        self._redo.clear()
        self.modified = True

    def _restore(self, data):
        self.doc.close()
        self.doc = pymupdf.open(stream=data, filetype="pdf")
        if self.doc.needs_pass and self.password:
            self.doc.authenticate(self.password)

    def can_undo(self):
        return bool(self._undo)

    def can_redo(self):
        return bool(self._redo)

    def undo(self):
        if not self._undo:
            return False
        self._redo.append(self.doc.tobytes())
        self._restore(self._undo.pop())
        self.modified = True
        return True

    def redo(self):
        if not self._redo:
            return False
        self._undo.append(self.doc.tobytes())
        self._restore(self._redo.pop())
        self.modified = True
        return True

    def replace_doc(self, newdoc):
        """Remplace le document entier (après une opération globale)."""
        self.snapshot()
        data = newdoc.tobytes(garbage=3, deflate=True)
        newdoc.close()
        self._restore(data)

    # ---------- sauvegarde ----------
    def save(self, path=None, **kw):
        path = path or self.path
        opts = dict(garbage=3, deflate=True)
        opts.update(kw)
        tmp = path + ".tmp~"
        self.doc.save(tmp, **opts)
        os.replace(tmp, path)
        self.path = path
        self.title = os.path.basename(path)
        self.modified = False


def to_pdf_point(page, x, y):
    """Point affiché (page pivotée) -> coordonnées PDF non pivotées."""
    return pymupdf.Point(x, y) * page.derotation_matrix


def to_pdf_rect(page, r):
    return (pymupdf.Rect(r) * page.derotation_matrix).normalize()


def to_view_rect(page, r):
    return (pymupdf.Rect(r) * page.rotation_matrix).normalize()


def hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def rgb_to_hex(c):
    if not c:
        return "#000000"
    return "#%02x%02x%02x" % tuple(int(v * 255) for v in c[:3])


def parse_ranges(text, n):
    """'1-3,5,8-' -> liste d'indices 0-based ; lève ValueError si invalide."""
    out = []
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            a = int(a) if a else 1
            b = int(b) if b else n
        else:
            a = b = int(part)
        if a < 1 or b > n or a > b:
            raise ValueError(f"Plage invalide : {part} (document de {n} pages)")
        out.extend(range(a - 1, b))
    return out
