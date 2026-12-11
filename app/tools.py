"""Outils de la zone d'affichage : sélection, annotations, texte, formes, signature…"""
import datetime

import pymupdf
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QPen, QBrush, QImage, QGuiApplication, QCursor
from PySide6.QtWidgets import QInputDialog, QMessageBox, QFileDialog

from .core import to_view_rect, hex_to_rgb, rgb_to_hex

MOVABLE = {pymupdf.PDF_ANNOT_FREE_TEXT, pymupdf.PDF_ANNOT_SQUARE, pymupdf.PDF_ANNOT_CIRCLE,
           pymupdf.PDF_ANNOT_TEXT, pymupdf.PDF_ANNOT_STAMP, pymupdf.PDF_ANNOT_REDACT,
           pymupdf.PDF_ANNOT_FILE_ATTACHMENT}

FREETEXT_FONTS = {"Helvetica": "helv", "Times": "tiro", "Courier": "cour"}


def base14_for(span_font, flags):
    """Police de base la plus proche d'une police de span."""
    f = (span_font or "").lower()
    bold = "bold" in f or "black" in f or "heavy" in f or flags & 16
    ital = "italic" in f or "oblique" in f or flags & 2
    if "times" in f or "serif" in f and "sans" not in f or "georgia" in f or "garamond" in f or flags & 4:
        return {(0, 0): "tiro", (1, 0): "tibo", (0, 1): "tiit", (1, 1): "tibi"}[(bool(bold), bool(ital))]
    if "courier" in f or "mono" in f or flags & 8:
        return {(0, 0): "cour", (1, 0): "cobo", (0, 1): "coit", (1, 1): "cobi"}[(bool(bold), bool(ital))]
    return {(0, 0): "helv", (1, 0): "hebo", (0, 1): "heit", (1, 1): "hebi"}[(bool(bold), bool(ital))]


def page_chars(page):
    """Tous les caractères visibles de la page, avec position exacte et style."""
    out = []
    raw = page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_TEXT)
    for b in raw["blocks"]:
        for l in b.get("lines", []):
            horiz = round(l["dir"][0]) == 1 and round(l["dir"][1]) == 0
            for s in l["spans"]:
                for ch in s["chars"]:
                    c = ch["c"]
                    if not c.strip():
                        continue
                    o = ch["origin"]
                    out.append({"c": c, "origin": o, "font": s["font"], "flags": s["flags"],
                                "size": s["size"], "color": s["color"], "horiz": horiz,
                                "key": (c, round(o[0], 1), round(o[1], 1))})
    return out


def restore_chars(page, chars):
    """Réécrit des caractères à leur position exacte. Renvoie True si une police Windows a été intégrée."""
    from .core import system_font_file
    if not chars:
        return False
    fonts, writers, embedded = {}, {}, False
    for c in chars:
        if not c["horiz"]:
            continue
        fkey = (c["font"], c["flags"] & 18)
        if fkey not in fonts:
            ff = system_font_file(c["font"], c["flags"])
            try:
                fonts[fkey] = pymupdf.Font(fontfile=ff) if ff else pymupdf.Font(base14_for(c["font"], c["flags"]))
                embedded |= bool(ff)
            except Exception:
                fonts[fkey] = pymupdf.Font(base14_for(c["font"], c["flags"]))
        col = c["color"]
        if col not in writers:
            writers[col] = pymupdf.TextWriter(page.rect)
        try:
            writers[col].append(c["origin"], c["c"], font=fonts[fkey], fontsize=c["size"])
        except Exception:
            pass
    for col, tw in writers.items():
        rgb = ((col >> 16) & 255, (col >> 8) & 255, col & 255)
        tw.write_text(page, color=tuple(v / 255 for v in rgb))
    return embedded


def sort_words(page):
    return page.get_text("words", sort=False)


class Tool:
    hand = False
    fields_clickable = False   # un clic sur un champ de formulaire le remplit
    cursor = Qt.CrossCursor
    name = ""

    def __init__(self, win):
        self.win = win

    @property
    def view(self):
        return self.win.current_view()

    @property
    def pdf(self):
        return self.view.pdf

    def st(self, k):
        return self.win.style[k]

    def activate(self): pass
    def deactivate(self): pass
    def press(self, idx, pt, sp, ev): pass
    def move(self, idx, pt, sp, ev): pass
    def release(self, idx, pt, sp, ev): pass
    def double(self, idx, pt, sp, ev): pass
    def key(self, ev): return False
    def paint(self, p): pass

    def done(self, pages=None, full=False):
        self.win.after_edit(self.view, None if full else pages)


class HandTool(Tool):
    hand = True
    fields_clickable = True
    cursor = Qt.OpenHandCursor
    name = "Main"


# ------------------------------------------------------------------ glisser un rectangle
class DragTool(Tool):
    """Outil générique : on glisse un rectangle sur une page."""
    min_size = 4
    allow_click = False

    def __init__(self, win):
        super().__init__(win)
        self.start = None   # (idx, pdf_pt, scene_pt)
        self.cur = None

    def press(self, idx, pt, sp, ev):
        if idx is None:
            return
        self.start = (idx, pt, sp)
        self.cur = sp

    def move(self, idx, pt, sp, ev):
        if self.start:
            self.cur = sp

    def release(self, idx, pt, sp, ev):
        if not self.start:
            return
        sidx, spt, ssp = self.start
        self.start = None
        endpt = self.view.scene_to_pdf(sidx, sp)
        r = pymupdf.Rect(spt, endpt).normalize()
        page = self.pdf.doc[sidx]
        r = r & page.mediabox if not r.is_empty else r
        if abs(ssp.x() - sp.x()) < self.min_size and abs(ssp.y() - sp.y()) < self.min_size:
            if self.allow_click:
                self.click(sidx, spt)
            return
        self.apply(sidx, page, pymupdf.Rect(spt, endpt).normalize())

    def click(self, idx, pt): pass
    def apply(self, idx, page, rect): pass

    def paint(self, p):
        if not self.start or self.cur is None:
            return
        r = QRectF(self.start[2], self.cur).normalized()
        self.paint_shape(p, r)

    def paint_shape(self, p, r):
        p.setPen(QPen(QColor("#0078d7"), 1, Qt.DashLine))
        p.setBrush(QColor(0, 120, 215, 30))
        p.drawRect(r)


# ------------------------------------------------------------------ sélection d'annotations
class SelectTool(Tool):
    cursor = Qt.ArrowCursor
    fields_clickable = True
    name = "Sélection"

    def __init__(self, win):
        super().__init__(win)
        self.sel = None        # (idx, xref)
        self.drag = None       # (idx, start_pt, orig_rect)
        self.offset = None

    def find_annot(self, idx, pt):
        # garder la page vivante : une annotation dont la page est libérée fait planter MuPDF
        self._page = page = self.pdf.doc[idx]
        hit = None
        for a in page.annots():
            if (a.rect + (-3, -3, 3, 3)).contains(pt):
                hit = a
        return hit

    def press(self, idx, pt, sp, ev):
        self.view.selection = None
        self.sel = None
        if idx is None:
            return
        a = self.find_annot(idx, pt)
        if a is None:
            self.win.annot_selected(None)
            return
        self.sel = (idx, a.xref)
        self.view.selection = (idx, a.rect)
        if a.type[0] in MOVABLE:
            self.drag = (idx, pt, pymupdf.Rect(a.rect))
            self.offset = (0, 0)
        self.win.annot_selected(a)

    def move(self, idx, pt, sp, ev):
        if self.drag and ev.buttons() & Qt.LeftButton:
            didx = self.drag[0]
            p = self.view.scene_to_pdf(didx, sp)
            self.offset = (p.x - self.drag[1].x, p.y - self.drag[1].y)
            r = self.drag[2]
            self.view.selection = (didx, pymupdf.Rect(r.x0 + self.offset[0], r.y0 + self.offset[1],
                                                       r.x1 + self.offset[0], r.y1 + self.offset[1]))
        elif idx is not None and not ev.buttons():
            a = self.find_annot(idx, pt)
            self.view.viewport().setCursor(Qt.SizeAllCursor if a is not None and a.type[0] in MOVABLE
                                           else Qt.PointingHandCursor if a is not None else Qt.ArrowCursor)

    def release(self, idx, pt, sp, ev):
        if self.drag and self.offset and (abs(self.offset[0]) > 1 or abs(self.offset[1]) > 1):
            didx, _, r = self.drag
            self.pdf.snapshot()
            a = self.annot()
            if a is not None:
                nr = pymupdf.Rect(r.x0 + self.offset[0], r.y0 + self.offset[1],
                                  r.x1 + self.offset[0], r.y1 + self.offset[1])
                a.set_rect(nr)
                a.update()
                self.view.selection = (didx, a.rect)
            self.done([didx])
        self.drag = None
        self.offset = None

    def annot(self):
        if not self.sel:
            return None
        self._page = page = self.pdf.doc[self.sel[0]]
        for a in page.annots():
            if a.xref == self.sel[1]:
                return a
        return None

    def double(self, idx, pt, sp, ev):
        a = self.annot()
        if a is not None:
            self.win.edit_annot(self.sel[0], a)

    def key(self, ev):
        if ev.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.sel:
            a = self.annot()
            if a is not None:
                self.pdf.snapshot()
                self._page.delete_annot(a)
                idx = self.sel[0]
                self.sel = None
                self.view.selection = None
                self.done([idx])
                self.win.refresh_panels()
            return True
        if ev.key() == Qt.Key_Escape:
            self.sel = None
            self.view.selection = None
            return True
        return False


# ------------------------------------------------------------------ sélection de texte
class TextSelectTool(Tool):
    cursor = Qt.IBeamCursor
    name = "Sélection de texte"
    markup = None   # None = copier ; sinon 'highlight' / 'underline' / 'strikeout'
    fields_clickable = True

    def __init__(self, win):
        super().__init__(win)
        self.start = None
        self.words = None
        self.sel_words = []

    def _word_index(self, pt):
        best, bd = None, None
        for i, w in enumerate(self.words):
            r = pymupdf.Rect(w[:4])
            if r.contains(pt):
                return i
            c = pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)
            dy = 0 if r.y0 <= pt.y <= r.y1 else min(abs(pt.y - r.y0), abs(pt.y - r.y1))
            d = dy * 4 + abs(pt.x - c.x)
            if bd is None or d < bd:
                best, bd = i, d
        return best

    def press(self, idx, pt, sp, ev):
        self.view.text_sel = {}
        if idx is None:
            self.start = None
            return
        self.words = sort_words(self.pdf.doc[idx])
        if not self.words:
            self.start = None
            self.win.status("Aucun texte sur cette page (document scanné ? utilise l'OCR).")
            return
        self.start = (idx, self._word_index(pt))
        self.sel_words = []

    def move(self, idx, pt, sp, ev):
        if not self.start or not (ev.buttons() & Qt.LeftButton):
            return
        sidx, si = self.start
        p = self.view.scene_to_pdf(sidx, sp)
        ei = self._word_index(p)
        a, b = sorted((si, ei))
        self.sel_words = self.words[a:b + 1]
        self.view.text_sel = {sidx: [pymupdf.Rect(w[:4]) for w in self.sel_words]}

    def release(self, idx, pt, sp, ev):
        if not self.start:
            return
        sidx = self.start[0]
        self.move(idx, pt, sp, _Fake(ev))
        self.start = None
        if not self.sel_words:
            return
        if self.markup:
            self.apply_markup(sidx)
            self.view.text_sel = {}
        else:
            self.copy()

    def copy(self):
        lines, last = [], None
        for w in self.sel_words:
            key = (w[5], w[6])
            if last is not None and key != last:
                lines.append("\n")
            elif lines:
                lines.append(" ")
            lines.append(w[4])
            last = key
        txt = "".join(lines)
        QGuiApplication.clipboard().setText(txt)
        self.win.status(f"{len(self.sel_words)} mot(s) copié(s) dans le presse-papiers.")

    def apply_markup(self, idx):
        page = self.pdf.doc[idx]
        # un quadrilatère par ligne
        groups = {}
        for w in self.sel_words:
            groups.setdefault((w[5], w[6]), []).append(pymupdf.Rect(w[:4]))
        quads = []
        for rects in groups.values():
            r = rects[0]
            for x in rects[1:]:
                r |= x
            quads.append(r.quad)
        self.pdf.snapshot()
        fn = {"highlight": page.add_highlight_annot, "underline": page.add_underline_annot,
              "strikeout": page.add_strikeout_annot, "squiggly": page.add_squiggly_annot}[self.markup]
        a = fn(quads)
        col = hex_to_rgb(self.st("hl_color") if self.markup == "highlight" else self.st("color"))
        a.set_colors(stroke=col)
        a.set_opacity(self.st("opacity") if self.markup != "highlight" else min(1.0, self.st("opacity")))
        a.set_info(title=self.win.author())
        a.update()
        self.done([idx])
        self.win.refresh_panels()

    def key(self, ev):
        from PySide6.QtGui import QKeySequence
        if ev.matches(QKeySequence.Copy):
            if self.sel_words:
                self.copy()
            return True
        return False


class _Fake:
    def __init__(self, ev):
        self._ev = ev

    def buttons(self):
        return Qt.LeftButton

    def __getattr__(self, n):
        return getattr(self._ev, n)


class MarkupTool(TextSelectTool):
    fields_clickable = False

    def __init__(self, win, kind):
        super().__init__(win)
        self.markup = kind
        self.name = {"highlight": "Surligner", "underline": "Souligner",
                     "strikeout": "Barrer", "squiggly": "Ondulé"}[kind]


# ------------------------------------------------------------------ formes
class ShapeTool(DragTool):
    def __init__(self, win, kind):
        super().__init__(win)
        self.kind = kind
        self.name = {"rect": "Rectangle", "circle": "Ellipse", "line": "Ligne", "arrow": "Flèche"}[kind]

    def paint_shape(self, p, r):
        p.setPen(QPen(QColor(self.st("color")), max(1, self.st("width") * self.view.zoom)))
        fill = self.st("fill")
        p.setBrush(QColor(fill) if fill and self.kind in ("rect", "circle") else Qt.NoBrush)
        if self.kind == "rect":
            p.drawRect(r)
        elif self.kind == "circle":
            p.drawEllipse(r)
        else:
            p.drawLine(self.start[2], self.cur)

    def release(self, idx, pt, sp, ev):
        if self.start and self.kind in ("line", "arrow"):
            sidx, spt, ssp = self.start
            self.start = None
            if abs(ssp.x() - sp.x()) + abs(ssp.y() - sp.y()) < 4:
                return
            ept = self.view.scene_to_pdf(sidx, sp)
            page = self.pdf.doc[sidx]
            self.pdf.snapshot()
            a = page.add_line_annot(spt, ept)
            if self.kind == "arrow":
                a.set_line_ends(pymupdf.PDF_ANNOT_LE_NONE, pymupdf.PDF_ANNOT_LE_CLOSED_ARROW)
            self._style(a, fill_ok=self.kind == "arrow")
            self.done([sidx])
            return
        super().release(idx, pt, sp, ev)

    def apply(self, idx, page, r):
        self.pdf.snapshot()
        a = page.add_rect_annot(r) if self.kind == "rect" else page.add_circle_annot(r)
        self._style(a, fill_ok=True)
        self.done([idx])

    def _style(self, a, fill_ok):
        col = hex_to_rgb(self.st("color"))
        fill = self.st("fill")
        if self.kind == "arrow":
            a.set_colors(stroke=col, fill=col)
        else:
            a.set_colors(stroke=col, fill=hex_to_rgb(fill) if fill and fill_ok else None)
        a.set_border(width=self.st("width"))
        a.set_opacity(self.st("opacity"))
        a.set_info(title=self.win.author())
        a.update()
        self.win.refresh_panels()


class InkTool(Tool):
    name = "Dessin libre"

    def __init__(self, win):
        super().__init__(win)
        self.idx = None
        self.pts = []
        self.spts = []

    def press(self, idx, pt, sp, ev):
        if idx is None:
            return
        self.idx = idx
        self.pts = [pt]
        self.spts = [sp]

    def move(self, idx, pt, sp, ev):
        if self.idx is not None and ev.buttons() & Qt.LeftButton:
            self.pts.append(self.view.scene_to_pdf(self.idx, sp))
            self.spts.append(sp)

    def release(self, idx, pt, sp, ev):
        if self.idx is None or len(self.pts) < 2:
            self.idx = None
            return
        page = self.pdf.doc[self.idx]
        self.pdf.snapshot()
        a = page.add_ink_annot([[(p.x, p.y) for p in self.pts]])
        a.set_colors(stroke=hex_to_rgb(self.st("color")))
        a.set_border(width=self.st("width"))
        a.set_opacity(self.st("opacity"))
        a.set_info(title=self.win.author())
        a.update()
        i = self.idx
        self.idx = None
        self.pts, self.spts = [], []
        self.done([i])
        self.win.refresh_panels()

    def paint(self, p):
        if len(self.spts) > 1:
            p.setPen(QPen(QColor(self.st("color")), max(1, self.st("width") * self.view.zoom),
                          Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            for a, b in zip(self.spts, self.spts[1:]):
                p.drawLine(a, b)


# ------------------------------------------------------------------ texte
class AddTextTool(DragTool):
    """Zone de texte (annotation FreeText, déplaçable et modifiable)."""
    name = "Ajouter du texte"
    cursor = Qt.IBeamCursor
    allow_click = True

    def click(self, idx, pt):
        self.create(idx, pymupdf.Rect(pt.x, pt.y - 2, pt.x, pt.y))

    def apply(self, idx, page, rect):
        self.create(idx, rect)

    def create(self, idx, rect):
        from .dialogs import TextDialog
        d = TextDialog(self.win, "Ajouter du texte", font=self.st("font"), size=self.st("fontsize"),
                       color=self.st("text_color"))
        if not d.exec():
            return
        text, font, size, color = d.values()
        if not text.strip():
            return
        self.win.style.update(font=font, fontsize=size, text_color=color)
        add_freetext(self.win, self.pdf, idx, rect, text, font, size, color)
        self.done([idx])
        self.win.refresh_panels()


def add_freetext(win, pdf, idx, rect, text, font, size, color, border=None, fill=None, align=0,
                 snapshot=True):
    page = pdf.doc[idx]
    fname = FREETEXT_FONTS.get(font, font)
    lines = text.split("\n")
    fz = pymupdf.Font(fontname={"zadb": "zadb", "helv": "helv", "tiro": "tiro", "cour": "cour"}.get(fname, "helv"))
    w = max(fz.text_length(l, fontsize=size) for l in lines) + size * 0.9 + (8 if border else 0)
    h = len(lines) * size * 1.25 + size * 0.5 + (8 if border else 0)
    r = pymupdf.Rect(rect)
    if page.rotation in (90, 270):
        # le texte court le long de la hauteur du rectangle non pivoté
        w, h = h, w
    if r.width < w:
        r.x1 = r.x0 + w
    if r.height < h:
        r.y1 = r.y0 + h
    # rester dans la page
    pr = page.rect * page.derotation_matrix
    pr = pr.normalize()
    if r.x1 > pr.x1:
        r.x0, r.x1 = max(pr.x0, pr.x1 - r.width), pr.x1
    if r.y1 > pr.y1:
        r.y0, r.y1 = max(pr.y0, pr.y1 - r.height), pr.y1
    if snapshot:
        pdf.snapshot()
    kw = dict(fontsize=size, fontname=fname, text_color=hex_to_rgb(color), align=align,
              rotate=page.rotation)
    if fill:
        kw["fill_color"] = hex_to_rgb(fill)
    if border:
        # sans texte riche, la bordure prend la couleur du texte
        kw["border_width"] = 2
    try:
        a = page.add_freetext_annot(r, text, **kw)
    except (TypeError, ValueError):
        kw.pop("border_width", None)
        a = page.add_freetext_annot(r, text, **kw)
    a.set_info(title=win.author() if win else "")
    a.update()
    return a


class EditTextTool(Tool):
    """Modifier un paragraphe de texte existant du PDF."""
    name = "Modifier le texte"
    cursor = Qt.IBeamCursor

    def __init__(self, win):
        super().__init__(win)
        self.hover = None

    def find_block(self, idx, pt):
        """Renvoie (lignes du paragraphe, cadre) sous le point."""
        page = self.pdf.doc[idx]
        d = page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)
        for b in d["blocks"]:
            lines = [l for l in b.get("lines", []) if l["spans"] and "".join(s["text"] for s in l["spans"]).strip()]
            for l in lines:
                if pymupdf.Rect(l["bbox"]).contains(pt):
                    # paragraphe seulement pour du texte horizontal ; sinon la ligne seule
                    if l["dir"] != (1.0, 0.0):
                        return [l], pymupdf.Rect(l["bbox"])
                    group = next(g for g in self.paragraphs([m for m in lines if m["dir"] == (1.0, 0.0)])
                                 if l in g)
                    r = pymupdf.Rect()
                    for m in group:
                        r |= m["bbox"]
                    return group, r
        return None, None

    def move(self, idx, pt, sp, ev):
        self.hover = None
        if idx is not None:
            lines, r = self.find_block(idx, pt)
            if lines:
                self.hover = (idx, r)

    def paint(self, p):
        if self.hover:
            r = self.view.pdf_rect_to_scene(*self.hover)
            p.setPen(QPen(QColor("#0078d7"), 1))
            p.setBrush(QColor(0, 120, 215, 25))
            p.drawRect(r.adjusted(-2, -2, 2, 2))

    @staticmethod
    def paragraphs(lines):
        """Sépare un bloc en paragraphes : coupure si la police change (titre en gras, autre taille)
        ou si l'écart vertical est nettement plus grand que l'interligne."""
        def style(l):
            sp = max(l["spans"], key=lambda s: len(s["text"].strip()))
            return sp["font"], round(sp["size"])
        groups = []
        for l in lines:
            if groups:
                g = groups[-1]
                prev = g[-1]
                gap = l["bbox"][1] - prev["bbox"][3]
                h = prev["bbox"][3] - prev["bbox"][1]
                if style(l) == style(prev) and gap < 0.6 * h:
                    g.append(l)
                    continue
            groups.append([l])
        return groups

    @staticmethod
    def line_text(l):
        return "".join(s["text"] for s in l["spans"]).rstrip()

    def press(self, idx, pt, sp, ev):
        if idx is None:
            return
        lines, block = self.find_block(idx, pt)
        if not lines:
            self.win.status("Clique sur un texte. (Sur un scan, lance d'abord l'OCR.)")
            return
        page = self.pdf.doc[idx]
        spans = [s for l in lines for s in l["spans"]]
        s0 = max(spans, key=lambda s: len(s["text"]))
        # lignes du paragraphe réunies ; un trait d'union en fin de ligne recolle le mot
        old = ""
        for l in lines:
            t = self.line_text(l).strip()
            old = (old[:-1] + t) if old.endswith("-") and t[:1].islower() else (old + " " + t if old else t)
        from .dialogs import EditLineDialog
        color = "#%06x" % s0["color"]
        fname = base14_for(s0["font"], s0["flags"])
        from .core import system_font_file
        ffile = system_font_file(s0["font"], s0["flags"])
        d = EditLineDialog(self.win, old, s0["font"], round(s0["size"], 1), color, fname, ffile)
        if not d.exec():
            return
        text, size, color, fname = d.values()
        if text == old and d.unchanged():
            return
        self.pdf.snapshot()
        rects = [pymupdf.Rect(l["bbox"]) for l in lines]
        bases = [(l["spans"][0]["origin"][1], pymupdf.Rect(l["bbox"])) for l in lines]
        before = page_chars(page)
        for r in rects:
            page.add_redact_annot(r, fill=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
        # MuPDF efface tout caractère dont la boîte (parfois très haute, ex. Cambria) touche la
        # zone : on réécrit à l'identique les caractères voisins perdus au passage.
        after = {c["key"] for c in page_chars(page)}
        lost = [c for c in before if c["key"] not in after
                and not any(abs(c["origin"][1] - y) < 0.6 and r.x0 - 1 <= c["origin"][0] <= r.x1 + 1
                            for y, r in bases)]
        if restore_chars(page, lost):
            self.pdf.embedded_fonts = True
        extra = 0
        if text:
            import os
            if fname == "orig" and ffile:
                alias = "F" + "".join(c for c in os.path.basename(ffile) if c.isalnum())
                kw = dict(fontname=alias, fontfile=ffile)
                font = pymupdf.Font(fontfile=ffile)
                self.pdf.embedded_fonts = True
            else:
                kw = dict(fontname=fname)
                font = pymupdf.Font(fname)
            kw.update(fontsize=size, color=hex_to_rgb(color))
            l0 = lines[0]
            origin = pymupdf.Point(l0["spans"][0]["origin"])
            if l0["dir"] != (1.0, 0.0):
                dx, dy = l0["dir"]
                rot = {(1, 0): 0, (0, -1): 90, (-1, 0): 180, (0, 1): 270}.get((round(dx), round(dy)), 0)
                page.insert_text(origin, " ".join(text.split()), rotate=rot, **kw)
            else:
                x_first = origin.x
                x_next = lines[1]["spans"][0]["origin"][0] if len(lines) > 1 else x_first
                if len(lines) > 1:
                    right = block.x1 + 1
                    ys = [l["spans"][0]["origin"][1] for l in lines]
                    diffs = sorted(b - a for a, b in zip(ys, ys[1:]))
                    step = diffs[len(diffs) // 2]          # interligne médian du paragraphe
                    step = step if step > 0 else size * 1.2
                else:
                    right = page.rect.width - 30      # une seule ligne : on ne force pas de retour
                    step = size * 1.2
                out = self.wrap(text, font, size, right - x_first, right - x_next)
                y = origin.y
                for k, t in enumerate(out):
                    if t:
                        page.insert_text((x_first if k == 0 else x_next, y), t, **kw)
                    y += step
                extra = len(out) - len(lines)
        self.hover = None
        self.done([idx])
        if extra > 0:
            self.win.status(f"Le paragraphe fait {extra} ligne(s) de plus qu'avant : vérifie qu'il ne "
                            "chevauche pas le texte suivant (Ctrl+Z pour annuler).", 12000)

    @staticmethod
    def wrap(text, font, size, w_first, w_next):
        """Découpe en lignes tenant dans la largeur (la 1re ligne peut avoir un retrait différent)."""
        out = []
        for para in text.split("\n"):
            cur, width = "", w_first if not out else w_next
            for word in para.split():
                test = (cur + " " + word) if cur else word
                if cur and font.text_length(test, fontsize=size) > width:
                    out.append(cur)
                    cur, width = word, w_next
                else:
                    cur = test
            out.append(cur)
        return out


# ------------------------------------------------------------------ note, image, lien, etc.
class NoteTool(Tool):
    name = "Note"
    cursor = Qt.PointingHandCursor

    def press(self, idx, pt, sp, ev):
        if idx is None:
            return
        txt, ok = QInputDialog.getMultiLineText(self.win, "Note", "Commentaire :")
        if not ok or not txt.strip():
            return
        page = self.pdf.doc[idx]
        self.pdf.snapshot()
        a = page.add_text_annot(pt, txt, icon="Comment")
        a.set_colors(stroke=hex_to_rgb("#ffd200"))
        a.set_info(title=self.win.author())
        a.update()
        self.done([idx])
        self.win.refresh_panels()


class SymbolTool(Tool):
    """Coche, croix, point, date : pour remplir les formulaires non interactifs."""
    cursor = Qt.PointingHandCursor

    def __init__(self, win, kind):
        super().__init__(win)
        self.kind = kind
        self.name = {"check": "Coche", "cross": "Croix", "dot": "Point", "date": "Date"}[kind]

    def press(self, idx, pt, sp, ev):
        if idx is None:
            return
        size = self.st("fontsize")
        if self.kind == "date":
            text, font = datetime.date.today().strftime("%d/%m/%Y"), "helv"
        else:
            text, font = {"check": "4", "cross": "8", "dot": "l"}[self.kind], "zadb"
        r = pymupdf.Rect(pt.x - size * 0.45, pt.y - size * 0.75, pt.x + size, pt.y + size * 0.6)
        add_freetext(self.win, self.pdf, idx, r, text, font, size, self.st("text_color"))
        self.done([idx])
        self.win.refresh_panels()


class StampTool(Tool):
    name = "Tampon"
    cursor = Qt.PointingHandCursor

    def press(self, idx, pt, sp, ev):
        if idx is None:
            return
        text = self.win.stamp_text()
        if not text:
            return
        color = {"APPROUVÉ": "#2e7d32", "PAYÉ": "#2e7d32", "REÇU": "#1565c0", "REFUSÉ": "#c62828",
                 "CONFIDENTIEL": "#c62828", "URGENT": "#c62828"}.get(text.split("\n")[0], "#1565c0")
        size = 18
        r = pymupdf.Rect(pt.x, pt.y, pt.x, pt.y)
        add_freetext(self.win, self.pdf, idx, r, text, "Helvetica", size, color, border=color,
                     align=1)
        self.done([idx])
        self.win.refresh_panels()


class ImageTool(DragTool):
    name = "Image"
    allow_click = True

    def click(self, idx, pt):
        self.insert(idx, pymupdf.Rect(pt.x, pt.y, pt.x, pt.y), auto=True)

    def apply(self, idx, page, rect):
        self.insert(idx, rect)

    def insert(self, idx, rect, auto=False):
        fn, _ = QFileDialog.getOpenFileName(self.win, "Insérer une image", self.win.last_dir(),
                                            "Images (*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp)")
        if not fn:
            return
        self.win.remember_dir(fn)
        img = QImage(fn)
        if img.isNull():
            QMessageBox.warning(self.win, "Image", "Image illisible.")
            return
        if auto:
            w = min(img.width() * 72 / 150, 300)
            h = w * img.height() / img.width()
            rect = pymupdf.Rect(rect.x0, rect.y0, rect.x0 + w, rect.y0 + h)
        insert_png(self.pdf, idx, rect, qimage_png(img))
        self.done([idx])


def qimage_png(img):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def insert_png(pdf, idx, rect, png, snapshot=True):
    page = pdf.doc[idx]
    if snapshot:
        pdf.snapshot()
    page.insert_image(rect, stream=png, keep_proportion=True, overlay=True,
                      rotate=(360 - page.rotation) % 360 if page.rotation else 0)


class SignatureTool(Tool):
    """Place la signature choisie : clic = taille par défaut, glisser = taille libre."""
    name = "Signature"
    cursor = Qt.CrossCursor

    def __init__(self, win, png):
        super().__init__(win)
        self.png = png
        self.img = QImage.fromData(png)
        self.hover = None
        self.start = None
        self.cur = None

    def _default_rect(self, sp):
        w = self.win.style.get("sig_width", 150) * self.view.zoom
        h = w * self.img.height() / max(1, self.img.width())
        return QRectF(sp.x() - w / 2, sp.y() - h / 2, w, h)

    def press(self, idx, pt, sp, ev):
        if idx is not None:
            self.start = (idx, sp)
            self.cur = sp

    def move(self, idx, pt, sp, ev):
        self.hover = sp
        if self.start:
            self.cur = sp

    def release(self, idx, pt, sp, ev):
        if not self.start:
            return
        sidx, ssp = self.start
        self.start = None
        if abs(ssp.x() - sp.x()) + abs(ssp.y() - sp.y()) < 6:
            qr = self._default_rect(ssp)
        else:
            qr = QRectF(ssp, sp).normalized()
        a = self.view.scene_to_pdf(sidx, qr.topLeft())
        b = self.view.scene_to_pdf(sidx, qr.bottomRight())
        insert_png(self.pdf, sidx, pymupdf.Rect(a, b).normalize(), self.png)
        self.done([sidx])
        self.win.status("Signature apposée. Ctrl+Z pour annuler.")

    def paint(self, p):
        if self.start and self.cur and (abs(self.start[1].x() - self.cur.x()) + abs(self.start[1].y() - self.cur.y())) >= 6:
            r = QRectF(self.start[1], self.cur).normalized()
        elif self.hover is not None:
            r = self._default_rect(self.hover)
        else:
            return
        p.setOpacity(0.6)
        p.drawImage(r, self.img)
        p.setOpacity(1)
        p.setPen(QPen(QColor("#0078d7"), 1, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRect(r)


class WhiteoutTool(DragTool):
    name = "Masquer (blanc)"

    def paint_shape(self, p, r):
        p.setPen(QPen(QColor("#888"), 1, Qt.DashLine))
        p.setBrush(QColor(255, 255, 255, 220))
        p.drawRect(r)

    def apply(self, idx, page, rect):
        self.pdf.snapshot()
        page.draw_rect(rect, color=None, fill=(1, 1, 1), overlay=True)
        self.done([idx])
        self.win.status("Zone masquée visuellement seulement : le texte dessous reste copiable. "
                        "Pour une information sensible, utilise « Caviarder ».", 12000)


class RedactTool(DragTool):
    name = "Caviarder"

    def paint_shape(self, p, r):
        p.setPen(QPen(QColor("#c62828"), 1.5))
        p.setBrush(QColor(0, 0, 0, 90))
        p.drawRect(r)

    def apply(self, idx, page, rect):
        self.pdf.snapshot()
        a = page.add_redact_annot(rect, fill=(0, 0, 0))
        a.set_colors(stroke=(0.8, 0, 0))
        a.update()
        self.done([idx])
        self.win.status("Zone marquée. « Appliquer le caviardage » supprime définitivement le contenu.")
        self.win.refresh_panels()


class LinkTool(DragTool):
    name = "Lien"

    def apply(self, idx, page, rect):
        txt, ok = QInputDialog.getText(self.win, "Lien",
                                       "Adresse web (https://…) ou numéro de page :")
        if not ok or not txt.strip():
            return
        txt = txt.strip()
        self.pdf.snapshot()
        if txt.isdigit():
            n = int(txt) - 1
            if not 0 <= n < self.pdf.doc.page_count:
                QMessageBox.warning(self.win, "Lien", "Numéro de page invalide.")
                return
            page.insert_link({"kind": pymupdf.LINK_GOTO, "from": rect, "page": n, "to": pymupdf.Point(0, 0)})
        else:
            if "://" not in txt and not txt.startswith("mailto:"):
                txt = ("mailto:" + txt) if "@" in txt else "https://" + txt
            page.insert_link({"kind": pymupdf.LINK_URI, "from": rect, "uri": txt})
        self.done([idx])
        self.win.status("Lien ajouté.")


class CropTool(DragTool):
    name = "Recadrer"

    def paint_shape(self, p, r):
        p.setPen(QPen(QColor("#0078d7"), 2))
        p.setBrush(Qt.NoBrush)
        p.drawRect(r)

    def apply(self, idx, page, rect):
        b = QMessageBox.question(self.win, "Recadrer", "Appliquer le recadrage à toutes les pages ?\n"
                                 "Oui = toutes, Non = cette page seulement.",
                                 QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
        if b == QMessageBox.Cancel:
            return
        self.pdf.snapshot()
        pages = range(self.pdf.doc.page_count) if b == QMessageBox.Yes else [idx]
        cb = page.cropbox
        r = pymupdf.Rect(rect) + (cb.x0, cb.y0, cb.x0, cb.y0)
        errors = 0
        for i in pages:
            pg = self.pdf.doc[i]
            try:
                pg.set_cropbox(r & pg.mediabox)
            except Exception:
                errors += 1
        self.win.set_tool("hand")
        self.done(full=True)
        if errors:
            self.win.status(f"{errors} page(s) non recadrée(s) (zone hors page).")


# ------------------------------------------------------------------ formulaires
class FormFillTool(Tool):
    name = "Remplir"
    cursor = Qt.ArrowCursor

    def widget_at(self, idx, pt):
        self._page = page = self.pdf.doc[idx]
        for w in page.widgets():
            if w.rect.contains(pt):
                return w
        return None

    def move(self, idx, pt, sp, ev):
        if idx is None:
            return
        w = self.widget_at(idx, pt)
        cur = Qt.ArrowCursor
        if w is not None:
            cur = Qt.IBeamCursor if w.field_type == pymupdf.PDF_WIDGET_TYPE_TEXT else Qt.PointingHandCursor
        self.view.viewport().setCursor(cur)

    def press(self, idx, pt, sp, ev):
        if idx is None:
            return
        w = self.widget_at(idx, pt)
        if w is not None:
            self.win.fill_widget(self.view, idx, w.xref)


class FieldCreateTool(DragTool):
    def __init__(self, win, kind):
        super().__init__(win)
        self.kind = kind
        self.name = {"text": "Champ texte", "check": "Case à cocher", "combo": "Liste déroulante",
                     "sig": "Champ signature"}[kind]

    def apply(self, idx, page, rect):
        n = 1 + sum(1 for p in self.pdf.doc for _ in p.widgets())
        name, ok = QInputDialog.getText(self.win, self.name, "Nom du champ :", text=f"champ_{n}")
        if not ok or not name.strip():
            return
        w = pymupdf.Widget()
        w.rect = rect
        w.field_name = name.strip()
        w.text_font = "Helv"
        w.text_fontsize = 0
        w.border_color = (0.4, 0.4, 0.4)
        w.border_width = 1
        if self.kind == "text":
            w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            if rect.height > 30:
                w.field_flags |= pymupdf.PDF_TX_FIELD_IS_MULTILINE
        elif self.kind == "check":
            w.field_type = pymupdf.PDF_WIDGET_TYPE_CHECKBOX
            w.field_value = False
        elif self.kind == "combo":
            vals, ok = QInputDialog.getText(self.win, self.name, "Choix (séparés par ;) :", text="Oui;Non")
            if not ok:
                return
            w.field_type = pymupdf.PDF_WIDGET_TYPE_COMBOBOX
            w.choice_values = [v.strip() for v in vals.split(";") if v.strip()]
            w.field_value = w.choice_values[0] if w.choice_values else ""
        else:
            w.field_type = pymupdf.PDF_WIDGET_TYPE_SIGNATURE
        self.pdf.snapshot()
        page.add_widget(w)
        self.done([idx])
        self.win.refresh_panels()
