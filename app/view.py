"""Vue continue des pages avec zoom, rendu paresseux et outils interactifs."""
from collections import OrderedDict

import pymupdf
from PySide6.QtCore import Qt, QRectF, QPointF, Signal, QTimer
from PySide6.QtGui import QImage, QPainter, QColor, QPen, QBrush, QKeySequence
from PySide6.QtWidgets import (QGraphicsView, QGraphicsScene, QGraphicsItem, QLineEdit,
                               QPlainTextEdit, QFrame)

from .core import to_view_rect

GAP = 14


class PageItem(QGraphicsItem):
    def __init__(self, view, idx):
        super().__init__()
        self.view = view
        self.idx = idx
        self.setCacheMode(QGraphicsItem.NoCache)

    def boundingRect(self):
        w, h = self.view.page_sizes[self.idx]
        z = self.view.zoom
        return QRectF(0, 0, w * z, h * z)

    def paint(self, p, opt, widget=None):
        r = self.boundingRect()
        p.fillRect(r.translated(3, 3), QColor(0, 0, 0, 40))
        img = self.view.page_image(self.idx)
        if img is not None:
            p.drawImage(r, img)
        else:
            p.fillRect(r, Qt.white)
        p.setPen(QPen(QColor("#b0b0b0"), 0))
        p.drawRect(r)
        self.view.paint_page_overlays(p, self.idx)


class PdfView(QGraphicsView):
    pageChanged = Signal(int)
    zoomChanged = Signal(float)
    docModified = Signal()

    def __init__(self, pdf, parent=None):
        super().__init__(parent)
        self.pdf = pdf
        self.zoom = 1.0
        self.items = []
        self.page_sizes = []
        self.cache = OrderedDict()
        self.fields_cache = {}         # page -> [(xref, Rect PDF, Rect affiché)]
        self.tool = None
        self.search_hits = {}          # page -> [Rect non pivotés]
        self.current_hit = None        # (page, rect)
        self.selection = None          # (page, Rect) sélection d'annotation
        self.text_sel = {}             # page -> [Rect] mots sélectionnés
        self.show_fields = True
        self._inline = None
        self._last_page = -1
        self.on_widget_click = None   # callback(view, page, xref)
        self.fit_mode = "width"
        self.invert = False   # pages en négatif (mode nuit)

        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#e9ebee"))
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setFrameShape(QFrame.NoFrame)
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.setMouseTracking(True)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.rebuild()

    # ---------- construction ----------
    def rebuild(self, keep_page=None):
        page = self.current_page() if keep_page is None else keep_page
        self.cancel_inline()
        self.scene().clear()
        self.items = []
        self.cache.clear()
        self.fields_cache.clear()
        self.selection = None
        self.text_sel = {}
        doc = self.pdf.doc
        self.page_sizes = []
        for i in range(doc.page_count):
            r = doc[i].rect
            self.page_sizes.append((r.width, r.height))
        for i in range(doc.page_count):
            it = PageItem(self, i)
            self.scene().addItem(it)
            self.items.append(it)
        self.relayout()
        if self.items:
            QTimer.singleShot(0, lambda: self.goto_page(min(page, len(self.items) - 1), keep_offset=True))

    def relayout(self):
        y = GAP
        maxw = max((w for w, h in self.page_sizes), default=600) * self.zoom
        for i, it in enumerate(self.items):
            w, h = self.page_sizes[i]
            it.prepareGeometryChange()
            it.setPos((maxw - w * self.zoom) / 2, y)
            y += h * self.zoom + GAP
        self.scene().setSceneRect(QRectF(-GAP, 0, maxw + 2 * GAP, y))
        self.viewport().update()

    def refresh(self, pages=None):
        """Re-rend les pages modifiées (toutes si None)."""
        if pages is None:
            self.cache.clear()
            self.fields_cache.clear()
            self.page_sizes = [(self.pdf.doc[i].rect.width, self.pdf.doc[i].rect.height)
                               for i in range(self.pdf.doc.page_count)]
            if len(self.page_sizes) != len(self.items):
                self.rebuild()
                return
            self.relayout()
        else:
            for p in pages:
                self.cache.pop(p, None)
                self.fields_cache.pop(p, None)
        self.viewport().update()

    # ---------- rendu ----------
    def page_image(self, idx):
        if idx in self.cache:
            self.cache.move_to_end(idx)
            return self.cache[idx]
        try:
            page = self.pdf.doc[idx]
            dpr = self.devicePixelRatioF()
            z = self.zoom * dpr
            pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False, annots=True)
            if self.invert:
                pix.invert_irect()
            img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        except Exception:
            return None
        self.cache[idx] = img
        while len(self.cache) > 24:
            self.cache.popitem(last=False)
        return img

    def page_fields(self, idx):
        """Champs de la page, gardés en mémoire : les relire à chaque mouvement de souris est trop lent."""
        if idx not in self.fields_cache:
            page = self.pdf.doc[idx]   # garder la page vivante pendant le parcours
            try:
                self.fields_cache[idx] = [(w.xref, pymupdf.Rect(w.rect), to_view_rect(page, w.rect))
                                          for w in page.widgets()]
            except Exception:
                self.fields_cache[idx] = []
        return self.fields_cache[idx]

    def paint_page_overlays(self, p, idx):
        page = self.pdf.doc[idx]
        z = self.zoom
        if self.show_fields:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(80, 140, 255, 38))
            for _, _, r in self.page_fields(idx):
                p.drawRect(QRectF(r.x0 * z, r.y0 * z, r.width * z, r.height * z))
        for r in self.search_hits.get(idx, []):
            vr = to_view_rect(page, r)
            cur = self.current_hit and self.current_hit[0] == idx and self.current_hit[1] == r
            p.setBrush(QColor(255, 140, 0, 120) if cur else QColor(255, 230, 0, 90))
            p.setPen(Qt.NoPen)
            p.drawRect(QRectF(vr.x0 * z, vr.y0 * z, vr.width * z, vr.height * z))
        for r in self.text_sel.get(idx, []):
            vr = to_view_rect(page, r)
            p.setBrush(QColor(0, 120, 215, 80))
            p.setPen(Qt.NoPen)
            p.drawRect(QRectF(vr.x0 * z, vr.y0 * z, vr.width * z, vr.height * z))
        if self.selection and self.selection[0] == idx:
            vr = to_view_rect(page, self.selection[1])
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor("#0078d7"), 1.5, Qt.DashLine))
            p.drawRect(QRectF(vr.x0 * z - 3, vr.y0 * z - 3, vr.width * z + 6, vr.height * z + 6))

    # ---------- coordonnées ----------
    def page_at(self, scene_pt):
        for i, it in enumerate(self.items):
            if it.sceneBoundingRect().contains(scene_pt):
                return i
        return None

    def nearest_page(self, scene_pt):
        best, bd = 0, None
        for i, it in enumerate(self.items):
            r = it.sceneBoundingRect()
            d = 0 if r.top() <= scene_pt.y() <= r.bottom() else min(abs(scene_pt.y() - r.top()), abs(scene_pt.y() - r.bottom()))
            if bd is None or d < bd:
                best, bd = i, d
        return best

    def scene_to_pdf(self, idx, scene_pt):
        """Point de scène -> point PDF (non pivoté) sur la page idx."""
        it = self.items[idx]
        lp = scene_pt - it.pos()
        page = self.pdf.doc[idx]
        return pymupdf.Point(lp.x() / self.zoom, lp.y() / self.zoom) * page.derotation_matrix

    def pdf_to_scene(self, idx, pt):
        page = self.pdf.doc[idx]
        v = pymupdf.Point(pt) * page.rotation_matrix
        return self.items[idx].pos() + QPointF(v.x * self.zoom, v.y * self.zoom)

    def pdf_rect_to_scene(self, idx, rect):
        page = self.pdf.doc[idx]
        v = to_view_rect(page, rect)
        pos = self.items[idx].pos()
        z = self.zoom
        return QRectF(pos.x() + v.x0 * z, pos.y() + v.y0 * z, v.width * z, v.height * z)

    # ---------- navigation ----------
    def current_page(self):
        if not self.items:
            return 0
        c = self.mapToScene(self.viewport().rect().center())
        top = self.mapToScene(0, 0)
        # page dont le haut est visible en priorité, sinon celle du centre
        for i, it in enumerate(self.items):
            r = it.sceneBoundingRect()
            if r.bottom() > top.y() + self.viewport().height() * 0.35:
                return i
        return self.nearest_page(c)

    def goto_page(self, idx, keep_offset=False, y_pdf=None):
        if not self.items:
            return
        idx = max(0, min(idx, len(self.items) - 1))
        r = self.items[idx].sceneBoundingRect()
        y = r.top() - GAP / 2
        if y_pdf is not None:
            y = r.top() + y_pdf * self.zoom - 60
        self.verticalScrollBar().setValue(int(self.mapFromScene(QPointF(r.left(), y)).y()
                                              + self.verticalScrollBar().value()))
        self._scrolled()

    def ensure_visible_rect(self, idx, rect):
        sr = self.pdf_rect_to_scene(idx, rect)
        self.ensureVisible(sr, 80, 120)

    def _scrolled(self, *a):
        p = self.current_page()
        if p != self._last_page:
            self._last_page = p
            self.pageChanged.emit(p)

    # ---------- zoom ----------
    def set_zoom(self, z, anchor=None):
        z = max(0.1, min(z, 8.0))
        if abs(z - self.zoom) < 1e-4:
            return
        self.cancel_inline(commit=True)   # ne pas perdre la saisie en cours
        if anchor is None:
            anchor = self.viewport().rect().center()
        old_scene = self.mapToScene(anchor)
        idx = self.nearest_page(old_scene)
        rel = (old_scene - self.items[idx].pos()) / self.zoom if self.items else QPointF()
        self.zoom = z
        self.cache.clear()
        self.relayout()
        if self.items:
            new_scene = self.items[idx].pos() + rel * z
            delta = self.mapFromScene(new_scene) - anchor
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + delta.y())
        self.zoomChanged.emit(z)

    def fit_width(self):
        self.fit_mode = "width"
        if not self.page_sizes:
            return
        w = max(w for w, h in self.page_sizes)
        avail = self.viewport().width() - 2 * GAP - 20
        self.set_zoom(avail / w)

    def fit_page(self):
        self.fit_mode = "page"
        if not self.page_sizes:
            return
        idx = self.current_page()
        w, h = self.page_sizes[idx]
        z = min((self.viewport().width() - 2 * GAP - 20) / w, (self.viewport().height() - 2 * GAP) / h)
        self.set_zoom(z)
        self.goto_page(idx)

    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.ControlModifier:
            f = 1.15 if ev.angleDelta().y() > 0 else 1 / 1.15
            self.fit_mode = None
            self.set_zoom(self.zoom * f, ev.position().toPoint())
            ev.accept()
            return
        super().wheelEvent(ev)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.fit_mode == "width":
            QTimer.singleShot(0, self.fit_width)

    # ---------- outils ----------
    def set_tool(self, tool):
        if self.tool:
            self.tool.deactivate()
        self.tool = tool
        self.text_sel = {}
        self.selection = None
        self.setDragMode(QGraphicsView.ScrollHandDrag if tool and tool.hand else QGraphicsView.NoDrag)
        self.viewport().setCursor(tool.cursor if tool else Qt.ArrowCursor)
        if tool:
            tool.activate()
        self.viewport().update()

    def _ev_args(self, ev):
        sp = self.mapToScene(ev.position().toPoint())
        idx = self.page_at(sp)
        if idx is None:
            return None, None, sp
        return idx, self.scene_to_pdf(idx, sp), sp

    def widget_xref_at(self, idx, pt):
        if idx is None:
            return None
        for xref, rect, _ in self.page_fields(idx):
            if rect.contains(pt):
                return xref
        return None

    def _field_click(self, ev):
        if not (self.tool and self.tool.fields_clickable and self.on_widget_click):
            return False
        idx, pt, sp = self._ev_args(ev)
        xref = self.widget_xref_at(idx, pt)
        if not xref:
            return False
        self.cancel_inline(commit=True)
        self.on_widget_click(self, idx, xref)
        return True

    def mousePressEvent(self, ev):
        self.setFocus()
        if ev.button() == Qt.LeftButton and self._field_click(ev):
            return
        if self.tool and not self.tool.hand and ev.button() == Qt.LeftButton:
            idx, pt, sp = self._ev_args(ev)
            self.cancel_inline(commit=True)
            self.tool.press(idx, pt, sp, ev)
            self.viewport().update()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self.tool and not self.tool.hand:
            idx, pt, sp = self._ev_args(ev)
            self.tool.move(idx, pt, sp, ev)
            self.viewport().update()
            if ev.buttons() & Qt.LeftButton:
                return
        if not ev.buttons() and self.tool and self.tool.fields_clickable:
            idx, pt, sp = self._ev_args(ev)
            if self.widget_xref_at(idx, pt):
                self.viewport().setCursor(Qt.PointingHandCursor)
                self._over_field = True
            elif getattr(self, "_over_field", False):
                self._over_field = False
                self.viewport().setCursor(self.tool.cursor)
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self.tool and not self.tool.hand and ev.button() == Qt.LeftButton:
            idx, pt, sp = self._ev_args(ev)
            self.tool.release(idx, pt, sp, ev)
            self.viewport().update()
            return
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if self.tool and not self.tool.hand and ev.button() == Qt.LeftButton:
            idx, pt, sp = self._ev_args(ev)
            self.tool.double(idx, pt, sp, ev)
            self.viewport().update()
            return
        super().mouseDoubleClickEvent(ev)

    def keyPressEvent(self, ev):
        if self.tool and self.tool.key(ev):
            self.viewport().update()
            return
        k = ev.key()
        sb = self.verticalScrollBar()
        if k == Qt.Key_PageDown or (k == Qt.Key_Right and not ev.modifiers()):
            self.goto_page(self.current_page() + 1)
        elif k == Qt.Key_PageUp or (k == Qt.Key_Left and not ev.modifiers()):
            self.goto_page(self.current_page() - 1)
        elif k == Qt.Key_Home and ev.modifiers() & Qt.ControlModifier:
            self.goto_page(0)
        elif k == Qt.Key_End and ev.modifiers() & Qt.ControlModifier:
            self.goto_page(len(self.items) - 1)
        elif k == Qt.Key_Space:
            sb.setValue(sb.value() + self.viewport().height() - 40)
        else:
            super().keyPressEvent(ev)

    def drawForeground(self, p, rect):
        if self.tool:
            self.tool.paint(p)

    # ---------- édition en place (champs de formulaire) ----------
    def start_inline(self, idx, rect, text, multiline, on_commit, on_tab=None, fontsize=11):
        self.cancel_inline()
        sr = self.pdf_rect_to_scene(idx, rect)
        vr = self.mapFromScene(sr).boundingRect()
        ed = QPlainTextEdit(self.viewport()) if multiline else QLineEdit(self.viewport())
        if multiline:
            ed.setPlainText(text)
        else:
            ed.setText(text)
            ed.selectAll()
        f = ed.font()
        f.setPointSizeF(max(7.0, min(fontsize or 11, 24) * self.zoom * 0.75))
        ed.setFont(f)
        # couleurs fixes : en mode nuit, le texte clair du thème serait illisible sur fond jaune
        ed.setStyleSheet("background:#fffbe0;color:#111111;border:2px solid #0078d7;"
                         "padding:0px 2px;margin:0px;selection-background-color:#0078d7;selection-color:#ffffff;")
        ed.setGeometry(vr.adjusted(-1, -1, 1, 1) if vr.height() > 18 else vr.adjusted(-1, -4, 1, 4))
        self._inline = (ed, on_commit, on_tab, multiline)
        ed.installEventFilter(self)
        ed.show()
        ed.setFocus()

    def eventFilter(self, obj, ev):
        if self._inline and obj is self._inline[0] and ev.type() == ev.Type.KeyPress:
            ed, commit, on_tab, multi = self._inline
            if ev.key() == Qt.Key_Escape:
                self.cancel_inline()
                return True
            if ev.key() in (Qt.Key_Tab, Qt.Key_Backtab):
                back = ev.key() == Qt.Key_Backtab
                self.cancel_inline(commit=True)
                if on_tab:
                    on_tab(back)
                return True
            if ev.key() in (Qt.Key_Return, Qt.Key_Enter) and (not multi or ev.modifiers() & Qt.ControlModifier):
                self.cancel_inline(commit=True)
                return True
        if (self._inline and obj is self._inline[0] and ev.type() == ev.Type.FocusOut
                and ev.reason() not in (Qt.ActiveWindowFocusReason, Qt.PopupFocusReason)):
            ed = obj
            QTimer.singleShot(0, lambda: self._inline and self._inline[0] is ed and self.cancel_inline(commit=True))
        return super().eventFilter(obj, ev)

    def cancel_inline(self, commit=False):
        if not self._inline:
            return
        ed, on_commit, on_tab, multi = self._inline
        self._inline = None
        text = ed.toPlainText() if multi else ed.text()
        ed.removeEventFilter(self)
        ed.hide()
        ed.deleteLater()
        if commit:
            on_commit(text)
