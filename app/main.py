"""Fenêtre principale de PDF Studio."""
import json
import os
import sys
import traceback

import pymupdf
from PySide6.QtCore import Qt, QSize, QSettings, QThread, Signal, QEventLoop, QTimer, QUrl
from PySide6.QtGui import (QAction, QActionGroup, QKeySequence, QIcon, QPixmap, QImage, QPainter,
                           QDesktopServices, QColor, QPalette)
from PySide6.QtWidgets import (QApplication, QMainWindow, QTabWidget, QToolBar, QWidget, QVBoxLayout,
                               QHBoxLayout, QSplitter, QListWidget, QListWidgetItem, QLabel,
                               QPushButton, QFileDialog, QMessageBox, QInputDialog, QSpinBox,
                               QComboBox, QStackedWidget, QTreeWidget, QTreeWidgetItem, QLineEdit,
                               QTableWidget, QTableWidgetItem, QHeaderView, QProgressDialog, QMenu,
                               QAbstractItemView, QToolButton, QCheckBox, QDoubleSpinBox, QSizePolicy,
                               QStyleFactory)
from PySide6.QtPrintSupport import QPrinter, QPrintDialog

from . import ops, single, theme, updater, wininteg
from . import icons as icons_mod
from .core import PdfDoc, APP_NAME, APP_VERSION, parse_ranges, hex_to_rgb
from .dialogs import (ColorButton, AnnotDialog, SignatureDialog, WatermarkDialog, HeaderFooterDialog,
                      SplitDialog, CompressDialog, SecurityDialog, MetadataDialog, ImagesDialog,
                      BlankPageDialog, OcrDialog, ToPdfDialog, MergeDialog)
from .icons import icon, app_icon
from .tools import (HandTool, SelectTool, TextSelectTool, MarkupTool, ShapeTool, InkTool, AddTextTool,
                    EditTextTool, NoteTool, SymbolTool, StampTool, ImageTool, SignatureTool,
                    WhiteoutTool, RedactTool, LinkTool, CropTool, FormFillTool, FieldCreateTool,
                    insert_png)
from .view import PdfView

FILTER_OPEN = ("PDF et images (convertis en PDF) (*.pdf *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.gif *.webp *.xps *.oxps *.epub "
               "*.cbz *.fb2 *.svg);;PDF (*.pdf);;Tous les fichiers (*.*)")


# ------------------------------------------------------------------ tâches longues
class Worker(QThread):
    progressed = Signal(int, int, str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.result = None
        self.error = None
        self.cancel = False

    def run(self):
        try:
            self.result = self.fn(self._progress)
        except ops.Cancelled:
            self.error = "Annulé."
        except Exception as e:
            traceback.print_exc()
            self.error = str(e) or e.__class__.__name__

    def _progress(self, i, n, msg=""):
        self.progressed.emit(i, n, msg)
        return not self.cancel


# ------------------------------------------------------------------ panneaux latéraux
class ThumbPanel(QListWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setViewMode(QListWidget.IconMode)
        self.setFlow(QListWidget.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListWidget.Adjust)
        self.setIconSize(QSize(120, 160))
        self.setSpacing(6)
        self.setMovement(QListWidget.Snap)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.menu)
        self.itemClicked.connect(lambda it: self.win.goto(self.row(it)))
        self.model().rowsMoved.connect(self.moved)
        self._queue = []
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._render_some)
        self.pdf = None

    def load(self, pdf):
        self.pdf = pdf
        self.blockSignals(True)
        self.clear()
        self.blockSignals(False)
        if not pdf:
            return
        ph = QPixmap(90, 120)
        ph.fill(Qt.white)
        for i in range(pdf.doc.page_count):
            it = QListWidgetItem(QIcon(ph), str(i + 1))
            it.setData(Qt.UserRole, i)
            it.setTextAlignment(Qt.AlignHCenter)
            self.addItem(it)
        self._queue = list(range(pdf.doc.page_count))
        self._timer.start(0)

    def update_pages(self, pages):
        for p in pages:
            if p not in self._queue:
                self._queue.insert(0, p)
        self._timer.start(0)

    def _render_some(self):
        if not self.pdf or not self._queue:
            self._timer.stop()
            return
        for _ in range(4):
            if not self._queue:
                break
            i = self._queue.pop(0)
            if i >= self.count() or i >= self.pdf.doc.page_count:
                continue
            page = self.pdf.doc[i]
            z = 120 / max(page.rect.width, page.rect.height) * 1.33
            try:
                pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
                self.item(i).setIcon(QIcon(QPixmap.fromImage(img)))
            except Exception:
                pass

    def selected_pages(self):
        rows = sorted(self.row(it) for it in self.selectedItems())
        return rows or [self.win.current_view().current_page()]

    def moved(self, *a):
        order = [self.item(i).data(Qt.UserRole) for i in range(self.count())]
        if order == list(range(len(order))):
            return
        v = self.win.current_view()
        v.pdf.snapshot()
        v.pdf.doc.select(order)
        self.win.after_structure(v, keep_page=order.index(v.current_page()) if v.current_page() in order else 0)

    def menu(self, pos):
        m = QMenu(self)
        w = self.win
        for name in ("rot_left", "rot_right", "dup", "extract", "blank", "insert_file", "delete"):
            m.addAction(w.acts[name])
        m.exec(self.mapToGlobal(pos))


class BookmarkPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemClicked.connect(self.clicked)
        self.tree.itemDoubleClicked.connect(lambda *a: self.rename())
        lay.addWidget(self.tree)
        hb = QHBoxLayout()
        for txt, fn in (("Ajouter", self.add), ("Renommer", self.rename), ("Supprimer", self.delete)):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            hb.addWidget(b)
        lay.addLayout(hb)
        self.toc = []

    def load(self, pdf):
        self.tree.clear()
        self.toc = pdf.doc.get_toc(simple=False) if pdf else []
        stack = [(0, self.tree.invisibleRootItem())]
        for k, t in enumerate(self.toc):
            lvl, title, page = t[0], t[1], t[2]
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            parent = stack[-1][1] if stack else self.tree.invisibleRootItem()
            it = QTreeWidgetItem(parent, [f"{title}"])
            it.setToolTip(0, f"Page {page}")
            it.setData(0, Qt.UserRole, k)
            stack.append((lvl, it))
        self.tree.expandToDepth(0)

    def clicked(self, it):
        t = self.toc[it.data(0, Qt.UserRole)]
        y = None
        if len(t) > 3 and isinstance(t[3], dict) and t[3].get("to"):
            try:
                y = t[3]["to"].y
            except Exception:
                y = None
        self.win.goto(t[2] - 1, y)

    def _save(self, toc):
        v = self.win.current_view()
        v.pdf.snapshot()
        v.pdf.doc.set_toc([t[:3] for t in toc])
        self.win.after_edit(v, [])
        self.load(v.pdf)

    def add(self):
        v = self.win.current_view()
        if not v:
            return
        p = v.current_page()
        title, ok = QInputDialog.getText(self, "Nouveau signet", "Titre :", text=f"Page {p + 1}")
        if not ok or not title:
            return
        toc = [list(t[:3]) for t in self.toc]
        it = self.tree.currentItem()
        lvl = 1
        if it is not None:
            lvl = self.toc[it.data(0, Qt.UserRole)][0]
        toc.append([lvl if toc else 1, title, p + 1])
        if all(t[0] == 1 for t in toc):
            toc.sort(key=lambda t: t[2])
        self._save(toc)

    def rename(self):
        it = self.tree.currentItem()
        if not it:
            return
        k = it.data(0, Qt.UserRole)
        title, ok = QInputDialog.getText(self, "Renommer le signet", "Titre :", text=self.toc[k][1])
        if ok and title:
            toc = [list(t[:3]) for t in self.toc]
            toc[k][1] = title
            self._save(toc)

    def delete(self):
        it = self.tree.currentItem()
        if not it:
            return
        k = it.data(0, Qt.UserRole)
        toc = [list(t[:3]) for t in self.toc]
        lvl = toc[k][0]
        # supprime aussi les enfants
        end = k + 1
        while end < len(toc) and toc[end][0] > lvl:
            end += 1
        del toc[k:end]
        self._save(toc)


class CommentPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.itemClicked.connect(self.clicked)
        self.list.itemDoubleClicked.connect(self.edit)
        lay.addWidget(self.list)
        hb = QHBoxLayout()
        b = QPushButton("Supprimer")
        b.clicked.connect(self.delete)
        hb.addWidget(b)
        b2 = QPushButton("Tout supprimer")
        b2.clicked.connect(self.delete_all)
        hb.addWidget(b2)
        lay.addLayout(hb)

    def load(self, pdf):
        self.list.clear()
        if not pdf:
            return
        for page in pdf.doc:
            for a in page.annots():
                if a.type[0] in (pymupdf.PDF_ANNOT_LINK, pymupdf.PDF_ANNOT_WIDGET, pymupdf.PDF_ANNOT_POPUP):
                    continue
                info = a.info
                txt = info.get("content") or ""
                if not txt and a.type[0] in (pymupdf.PDF_ANNOT_HIGHLIGHT, pymupdf.PDF_ANNOT_UNDERLINE,
                                             pymupdf.PDF_ANNOT_STRIKE_OUT):
                    try:
                        txt = page.get_textbox(a.rect).strip()
                    except Exception:
                        txt = ""
                label = f"p.{page.number + 1} · {TYPE_FR.get(a.type[1], a.type[1])}"
                if info.get("title"):
                    label += f" · {info['title']}"
                if txt:
                    label += "\n" + txt[:160]
                it = QListWidgetItem(label)
                it.setData(Qt.UserRole, (page.number, a.xref))
                self.list.addItem(it)

    def _annot(self, it):
        pno, xref = it.data(Qt.UserRole)
        page = self.win.current_view().pdf.doc[pno]
        for a in page.annots():
            if a.xref == xref:
                return page, a
        return page, None

    def clicked(self, it):
        page, a = self._annot(it)
        v = self.win.current_view()
        if a is not None:
            v.selection = (page.number, a.rect)
            v.goto_page(page.number, y_pdf=(a.rect * page.rotation_matrix).y0)
            v.viewport().update()

    def edit(self, it):
        page, a = self._annot(it)
        if a is not None:
            self.win.edit_annot(page.number, a)

    def delete(self):
        it = self.list.currentItem()
        if not it:
            return
        page, a = self._annot(it)
        if a is None:
            return
        v = self.win.current_view()
        v.pdf.snapshot()
        page.delete_annot(a)
        v.selection = None
        self.win.after_edit(v, [page.number])
        self.load(v.pdf)

    def delete_all(self):
        v = self.win.current_view()
        if not v or QMessageBox.question(self, "Commentaires", "Supprimer tous les commentaires et "
                                         "annotations du document ?") != QMessageBox.Yes:
            return
        v.pdf.snapshot()
        for page in v.pdf.doc:
            for a in list(page.annots()):
                if a.type[0] not in (pymupdf.PDF_ANNOT_LINK, pymupdf.PDF_ANNOT_WIDGET):
                    page.delete_annot(a)
        self.win.after_edit(v, None)
        self.load(v.pdf)


TYPE_FR = {"Highlight": "Surlignage", "Underline": "Soulignement", "StrikeOut": "Barré", "Squiggly": "Ondulé",
           "FreeText": "Texte", "Text": "Note", "Square": "Rectangle", "Circle": "Ellipse", "Line": "Ligne",
           "Ink": "Dessin", "Stamp": "Tampon", "Redact": "Caviardage", "Polygon": "Polygone",
           "PolyLine": "Polyligne", "FileAttachment": "Pièce jointe", "Caret": "Insertion"}

WTYPE_FR = {pymupdf.PDF_WIDGET_TYPE_TEXT: "Texte", pymupdf.PDF_WIDGET_TYPE_CHECKBOX: "Case",
            pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: "Bouton radio", pymupdf.PDF_WIDGET_TYPE_COMBOBOX: "Liste",
            pymupdf.PDF_WIDGET_TYPE_LISTBOX: "Liste", pymupdf.PDF_WIDGET_TYPE_SIGNATURE: "Signature",
            pymupdf.PDF_WIDGET_TYPE_BUTTON: "Bouton"}


class FieldPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        self.info = QLabel()
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Champ", "Type", "Valeur"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.itemChanged.connect(self.changed)
        self.table.cellClicked.connect(self.clicked)
        lay.addWidget(self.table)
        hb = QHBoxLayout()
        for txt, fn in (("Exporter…", self.export), ("Importer…", self.import_)):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            hb.addWidget(b)
        lay.addLayout(hb)
        self.rows = []
        self._loading = False

    def load(self, pdf):
        self._loading = True
        self.table.setRowCount(0)
        self.rows = []
        if pdf:
            for page in pdf.doc:
                for w in page.widgets():
                    self.rows.append((page.number, w.xref, w.field_type))
                    r = self.table.rowCount()
                    self.table.insertRow(r)
                    n = QTableWidgetItem(w.field_name or "")
                    n.setFlags(n.flags() & ~Qt.ItemIsEditable)
                    n.setToolTip(f"Page {page.number + 1}")
                    t = QTableWidgetItem(WTYPE_FR.get(w.field_type, w.field_type_string))
                    t.setFlags(t.flags() & ~Qt.ItemIsEditable)
                    val = w.field_value
                    if w.field_type in (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON):
                        vi = QTableWidgetItem("")
                        vi.setFlags((vi.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsEditable)
                        vi.setCheckState(Qt.Checked if val not in (False, "Off", "", None) else Qt.Unchecked)
                    else:
                        vi = QTableWidgetItem("" if val is None else str(val))
                        if w.field_type in (pymupdf.PDF_WIDGET_TYPE_SIGNATURE, pymupdf.PDF_WIDGET_TYPE_BUTTON):
                            vi.setFlags(vi.flags() & ~Qt.ItemIsEditable)
                    self.table.setItem(r, 0, n)
                    self.table.setItem(r, 1, t)
                    self.table.setItem(r, 2, vi)
        n = len(self.rows)
        self.info.setText(f"{n} champ(s) de formulaire. Clique dans un champ de la page ou modifie la "
                          "valeur ici." if n else "Aucun champ interactif. Utilise « Ajouter du texte », "
                          "« Coche »… pour remplir un formulaire papier, ou crée des champs.")
        self._loading = False

    def _widget(self, r):
        pno, xref, _ = self.rows[r]
        page = self.win.current_view().pdf.doc[pno]
        for w in page.widgets():
            if w.xref == xref:
                return page, w
        return page, None

    def clicked(self, r, c):
        pno = self.rows[r][0]
        page, w = self._widget(r)
        if w is not None:
            v = self.win.current_view()
            v.goto_page(pno, y_pdf=(w.rect * page.rotation_matrix).y0)
            v.selection = (pno, w.rect)
            v.viewport().update()

    def changed(self, item):
        if self._loading or item.column() != 2:
            return
        r = item.row()
        page, w = self._widget(r)
        if w is None:
            return
        v = self.win.current_view()
        v.pdf.snapshot()
        if w.field_type in (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON):
            w.field_value = w.on_state() if item.checkState() == Qt.Checked else "Off"
        else:
            w.field_value = item.text()
        w.update()
        self.win.after_edit(v, [page.number], panels=False)

    def export(self):
        v = self.win.current_view()
        if not v:
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Exporter les données", self.win.last_dir(),
                                            "JSON (*.json);;CSV (*.csv)")
        if not fn:
            return
        data = {}
        for page in v.pdf.doc:
            for w in page.widgets():
                data[w.field_name] = w.field_value
        if fn.lower().endswith(".csv"):
            import csv
            with open(fn, "w", newline="", encoding="utf-8-sig") as f:
                wr = csv.writer(f, delimiter=";")
                wr.writerow(["Champ", "Valeur"])
                for k, val in data.items():
                    wr.writerow([k, val])
        else:
            with open(fn, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        self.win.status(f"{len(data)} champ(s) exporté(s).")

    def import_(self):
        v = self.win.current_view()
        if not v:
            return
        fn, _ = QFileDialog.getOpenFileName(self, "Importer les données", self.win.last_dir(), "JSON (*.json)")
        if not fn:
            return
        with open(fn, encoding="utf-8") as f:
            data = json.load(f)
        v.pdf.snapshot()
        n = 0
        for page in v.pdf.doc:
            for w in page.widgets():
                if w.field_name in data:
                    w.field_value = data[w.field_name]
                    w.update()
                    n += 1
        self.win.after_edit(v, None)
        self.win.status(f"{n} champ(s) rempli(s).")


class SearchPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Rechercher dans le document…")
        self.edit.setClearButtonEnabled(True)
        self.edit.returnPressed.connect(self.search)
        lay.addWidget(self.edit)
        hb = QHBoxLayout()
        bp = QPushButton("◀ Précédent")
        bp.clicked.connect(lambda: self.step(-1))
        bn = QPushButton("Suivant ▶")
        bn.clicked.connect(lambda: self.step(1))
        hb.addWidget(bp)
        hb.addWidget(bn)
        lay.addLayout(hb)
        self.count = QLabel()
        lay.addWidget(self.count)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.itemClicked.connect(lambda it: self.show_hit(self.list.row(it)))
        lay.addWidget(self.list)
        self.hits = []
        self.pos = -1

    def search(self):
        v = self.win.current_view()
        q = self.edit.text().strip()
        self.list.clear()
        self.hits = []
        self.pos = -1
        if not v:
            return
        v.search_hits = {}
        if not q:
            v.viewport().update()
            self.count.setText("")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for page in v.pdf.doc:
                rects = page.search_for(q)
                if rects:
                    v.search_hits[page.number] = rects
                    for r in rects:
                        self.hits.append((page.number, r))
                        ctx = page.get_textbox(r + (-120, -2, 120, 2)).replace("\n", " ").strip()
                        self.list.addItem(f"p.{page.number + 1} : …{ctx[:110]}…")
        finally:
            QApplication.restoreOverrideCursor()
        self.count.setText(f"{len(self.hits)} résultat(s)" if self.hits else "Aucun résultat "
                           "(document scanné ? lance l'OCR)")
        v.viewport().update()
        if self.hits:
            self.show_hit(0)

    def step(self, d):
        if not self.hits:
            self.search()
            return
        self.show_hit((self.pos + d) % len(self.hits))

    def show_hit(self, k):
        self.pos = k
        v = self.win.current_view()
        pno, r = self.hits[k]
        v.current_hit = (pno, r)
        v.ensure_visible_rect(pno, r)
        self.list.setCurrentRow(k)
        v.viewport().update()


# ------------------------------------------------------------------ fenêtre principale
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.settings = QSettings("ACL", "PDFStudio")
        self.style = dict(color="#d32f2f", hl_color="#ffeb3b", fill="", width=2.0, opacity=1.0,
                          fontsize=12.0, font="Helvetica", text_color="#000000", sig_width=150)
        self.tools = {}
        self.acts = {}
        self.act_icons = {}
        self.dark = self.settings.value("dark", False, type=bool)
        self.signature_png = None
        self.setAcceptDrops(True)

        self._build_ribbon()
        self._build_central()
        self._build_status()
        self.resize(1400, 900)
        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        self.update_state()

    # ---------- construction ----------
    def act(self, key, text, ico=None, slot=None, shortcut=None, checkable=False, tip=None):
        a = QAction(icon(ico) if ico else QIcon(), text, self)
        if ico:
            self.act_icons[key] = ico
        if slot:
            a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.setCheckable(checkable)
        a.setToolTip(tip or text + (f" ({shortcut})" if shortcut else ""))
        self.acts[key] = a
        self.addAction(a)
        return a

    def tool_act(self, key, text, ico, factory, shortcut=None, tip=None):
        a = self.act(key, text, ico, lambda: self.set_tool(key), shortcut, checkable=True, tip=tip)
        self.tool_factories[key] = factory
        self.tool_group.addAction(a)
        return a

    def _bar(self, title):
        tb = QToolBar(title)
        tb.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        tb.setIconSize(QSize(26, 26))
        tb.setMovable(False)
        self.ribbon.addTab(tb, title)
        return tb

    def _build_ribbon(self):
        self.ribbon = QTabWidget()
        self.ribbon.setObjectName("ribbon")
        self.tool_group = QActionGroup(self)
        self.tool_group.setExclusive(True)
        self.tool_factories = {}
        A, T = self.act, self.tool_act

        A("open", "Ouvrir", "open", self.open_dialog, "Ctrl+O")
        A("save", "Enregistrer", "save", self.save, "Ctrl+S")
        A("saveas", "Enregistrer\nsous", "saveas", self.save_as, "Ctrl+Shift+S")
        A("print", "Imprimer", "print", self.print_doc, "Ctrl+P")
        A("close", "Fermer", "close", lambda: self.close_tab(self.docs.currentIndex()), "Ctrl+W")
        A("undo", "Annuler", "undo", self.undo, "Ctrl+Z")
        A("redo", "Rétablir", "redo", self.redo, "Ctrl+Y")
        A("zoomin", "Zoom +", "zoomin", lambda: self.zoom_by(1.2), "Ctrl++")
        A("zoomout", "Zoom −", "zoomout", lambda: self.zoom_by(1 / 1.2), "Ctrl+-")
        A("fitwidth", "Largeur", "fitwidth", lambda: self.current_view() and self.current_view().fit_width(), "Ctrl+1")
        A("fitpage", "Page\nentière", "fitpage", lambda: self.current_view() and self.current_view().fit_page(), "Ctrl+0")
        A("find", "Rechercher", "search", self.focus_search, "Ctrl+F")
        A("props", "Propriétés", "properties", self.properties, "Ctrl+D")
        T("hand", "Main", "hand", lambda: HandTool(self), "H")
        T("select", "Sélection", "select", lambda: SelectTool(self), "V",
          tip="Sélectionner, déplacer (glisser), modifier (double-clic) ou supprimer (Suppr) une annotation")
        T("textsel", "Sélection\ndu texte", "textselect", lambda: TextSelectTool(self), "T",
          tip="Glisser sur le texte pour le copier")

        tb = self._bar("Accueil")
        A("saveprot", "Enregistrer\nprotégé", "lock", self.encrypt,
          tip="Enregistrer une copie protégée contre la modification")
        for k in ("open", "save", "saveas", "saveprot", "print"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        for k in ("undo", "redo"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        for k in ("hand", "select", "textsel"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        for k in ("zoomout", "zoomin", "fitwidth", "fitpage", "find", "props"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        A("topdf", "Créer\nun PDF", "add", self.create_pdf)
        A("merge", "Fusionner", "merge", self.merge)
        tb.addAction(self.acts["topdf"])
        tb.addAction(self.acts["merge"])

        # Modifier
        T("edittext", "Modifier\nle texte", "edit", lambda: EditTextTool(self), "E",
          tip="Cliquer sur une ligne du PDF pour la réécrire")
        T("addtext", "Ajouter\ndu texte", "text", lambda: AddTextTool(self), "X")
        T("image", "Image", "image", lambda: ImageTool(self), tip="Cliquer ou tracer un cadre puis choisir l'image")
        T("link", "Lien", "link", lambda: LinkTool(self))
        T("whiteout", "Masquer\n(blanc)", "eraser", lambda: WhiteoutTool(self),
          tip="Recouvrir une zone de blanc. Attention : le contenu reste présent dessous "
              "(copiable) ; pour le supprimer vraiment, utilise « Caviarder ».")
        T("redact", "Caviarder", "redact", lambda: RedactTool(self),
          tip="Marquer une zone à supprimer définitivement")
        A("applyredact", "Appliquer le\ncaviardage", "check", self.apply_redactions)
        A("redactsearch", "Caviarder\nune recherche", "search", self.redact_search)
        T("crop", "Recadrer", "crop", lambda: CropTool(self))
        A("watermark", "Filigrane", "watermark", self.watermark)
        A("numbers", "Numéros\nde page", "numbers", self.header_footer)
        A("flatten", "Aplatir les\nannotations", "flatten", self.flatten)
        tb = self._bar("Modifier")
        for k in ("edittext", "addtext", "image", "link"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        for k in ("whiteout", "redact", "applyredact", "redactsearch"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        for k in ("crop", "watermark", "numbers", "flatten"):
            tb.addAction(self.acts[k])

        # Commenter
        T("highlight", "Surligner", "highlight", lambda: MarkupTool(self, "highlight"), "U")
        T("underline", "Souligner", "underline", lambda: MarkupTool(self, "underline"))
        T("strike", "Barrer", "strike", lambda: MarkupTool(self, "strikeout"))
        T("note", "Note", "note", lambda: NoteTool(self), "N")
        T("ink", "Dessin\nlibre", "ink", lambda: InkTool(self), "D")
        T("rect", "Rectangle", "rect", lambda: ShapeTool(self, "rect"))
        T("circle", "Ellipse", "circle", lambda: ShapeTool(self, "circle"))
        T("line", "Ligne", "line", lambda: ShapeTool(self, "line"))
        T("arrow", "Flèche", "arrow", lambda: ShapeTool(self, "arrow"))
        T("stamp", "Tampon", "stamp", lambda: StampTool(self))
        tb = self._bar("Commenter")
        for k in ("highlight", "underline", "strike", "note"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        for k in ("ink", "rect", "circle", "line", "arrow", "stamp"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        tb.addWidget(self._style_widget())

        # Remplir et signer
        T("fill", "Remplir les\nchamps", "field", lambda: FormFillTool(self), "F")
        T("check", "Coche", "check", lambda: SymbolTool(self, "check"))
        T("cross", "Croix", "cross", lambda: SymbolTool(self, "cross"))
        T("dot", "Point", "checkbox", lambda: SymbolTool(self, "dot"))
        T("date", "Date", "date", lambda: SymbolTool(self, "date"))
        A("sign", "Signer", "signature", self.sign, "Ctrl+Shift+G")
        T("f_text", "Champ\ntexte", "field", lambda: FieldCreateTool(self, "text"))
        T("f_check", "Champ\ncase", "checkbox", lambda: FieldCreateTool(self, "check"))
        T("f_combo", "Champ\nliste", "numbers", lambda: FieldCreateTool(self, "combo"))
        T("f_sig", "Champ\nsignature", "signature", lambda: FieldCreateTool(self, "sig"))
        A("resetform", "Réinitialiser\nle formulaire", "undo", self.reset_form)
        A("flattenform", "Aplatir le\nformulaire", "flatten", self.flatten)
        tb = self._bar("Remplir et signer")
        for k in ("fill", "addtext", "check", "cross", "dot", "date"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        tb.addAction(self.acts["sign"])
        tb.addSeparator()
        for k in ("f_text", "f_check", "f_combo", "f_sig", "resetform", "flattenform"):
            tb.addAction(self.acts[k])

        # Pages
        A("rot_left", "Pivoter à\ngauche", "rotateleft", lambda: self.rotate(-90), "Ctrl+Shift+-")
        A("rot_right", "Pivoter à\ndroite", "rotate", lambda: self.rotate(90), "Ctrl+Shift++")
        A("delete", "Supprimer", "delete", self.delete_pages)
        A("dup", "Dupliquer", "duplicate", self.duplicate_pages)
        A("extract", "Extraire", "extract", self.extract_pages)
        A("blank", "Page\nvierge", "page", self.insert_blank)
        A("insert_file", "Insérer un\nfichier", "insert", self.insert_file)
        A("split", "Fractionner", "split", self.split)
        A("a4", "Tout au\nformat A4", "fitpage", self.to_a4)
        A("reverse", "Inverser\nl'ordre", "convert", self.reverse)
        tb = self._bar("Pages")
        for k in ("rot_left", "rot_right", "delete", "dup", "extract"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        for k in ("blank", "insert_file", "merge", "split"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        for k in ("crop", "a4", "reverse", "numbers"):
            tb.addAction(self.acts[k])

        # Convertir
        A("to_word", "Word", "word", lambda: self.convert("docx"))
        A("to_excel", "Excel", "numbers", lambda: self.convert("xlsx"))
        A("to_pptx", "PowerPoint", "image", lambda: self.convert("pptx"))
        A("to_img", "Images", "image", self.export_images)
        A("to_txt", "Texte", "text", lambda: self.convert("txt"))
        A("to_html", "HTML", "doc", lambda: self.convert("html"))
        A("to_md", "Markdown", "doc", lambda: self.convert("md"))
        A("ocr", "OCR\n(texte des scans)", "ocr", self.ocr)
        tb = self._bar("Convertir")
        lbl = QLabel("  PDF vers :  ")
        tb.addWidget(lbl)
        for k in ("to_word", "to_excel", "to_pptx", "to_img", "to_txt", "to_html", "to_md"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        tb.addWidget(QLabel("  Vers PDF :  "))
        tb.addAction(self.acts["topdf"])
        tb.addSeparator()
        tb.addAction(self.acts["ocr"])

        # Protéger
        A("encrypt", "Interdire la\nmodification", "lock", self.encrypt,
          tip="Enregistrer une copie protégée contre la modification (mot de passe d'ouverture facultatif)")
        A("decrypt", "Retirer la\nprotection", "unlock", self.decrypt)
        A("compress", "Réduire\nla taille", "compress", self.compress)
        A("meta", "Propriétés", "properties", self.properties)
        tb = self._bar("Protéger")
        for k in ("encrypt", "decrypt"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        for k in ("redact", "applyredact", "redactsearch"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        for k in ("compress", "meta"):
            tb.addAction(self.acts[k])

        # Aide
        # Paramètres
        st = self.settings
        A("night", "Mode nuit", "moon", lambda c: self.set_dark(c), "Ctrl+Shift+N", checkable=True)
        self.acts["night"].setChecked(self.dark)
        A("invert", "Pages\nsombres", "contrast", lambda c: self.set_invert(c), checkable=True,
          tip="Afficher les pages en négatif pour lire dans le noir (le fichier n'est pas modifié)")
        self.acts["invert"].setChecked(st.value("invert", False, type=bool))
        A("restore", "Rouvrir la\nsession", "history", lambda c: st.setValue("restore", c), checkable=True,
          tip="Rouvrir au démarrage les documents ouverts à la fermeture")
        self.acts["restore"].setChecked(st.value("restore", False, type=bool))
        A("author", "Nom de\nl'auteur", "edit", self.set_author)
        A("sigfolder", "Dossier des\nsignatures", "folder", self.open_sig_folder)
        A("openwith", "Intégrer à\nWindows", "windows", self.register_open_with,
          tip="Menu Démarrer, « Ouvrir avec », Applications par défaut")
        A("update", "Mises à\njour", "sync", lambda: self.check_updates(silent=False))
        A("autoupdate", "Vérifier au\ndémarrage", "check", lambda c: st.setValue("autoupdate", c), checkable=True)
        self.acts["autoupdate"].setChecked(st.value("autoupdate", True, type=bool))
        A("about", "À propos", "info", self.about)
        A("guide", "Mode\nd'emploi", "help", self.show_guide, "F1")
        tb = self._bar("Paramètres")
        tb.addAction(self.acts["guide"])
        tb.addSeparator()
        for k in ("night", "invert"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        tb.addWidget(QLabel("  Zoom à l'ouverture  "))
        self.zoom_default = QComboBox()
        self.zoom_default.addItems(["Largeur", "Page entière", "100 %"])
        self.zoom_default.setCurrentText(st.value("zoom_default", "Largeur"))
        self.zoom_default.currentTextChanged.connect(lambda t: st.setValue("zoom_default", t))
        tb.addWidget(self.zoom_default)
        for k in ("restore", "author", "sigfolder"):
            tb.addAction(self.acts[k])
        tb.addSeparator()
        for k in ("openwith", "update", "autoupdate", "about"):
            tb.addAction(self.acts[k])

        self.act("esc", "Échap", None, lambda: self.set_tool("hand"), "Esc")
        self.ribbon.setDocumentMode(True)

    def _style_widget(self):
        w = QWidget()
        g = QHBoxLayout(w)
        g.setContentsMargins(6, 0, 6, 0)
        col = QVBoxLayout()
        row1 = QHBoxLayout()
        row2 = QHBoxLayout()
        c = ColorButton(self.style["color"])
        c.changed.connect(lambda v: self.style.update(color=v))
        h = ColorButton(self.style["hl_color"])
        h.changed.connect(lambda v: self.style.update(hl_color=v))
        f = ColorButton(None, allow_none=True)
        f.changed.connect(lambda v: self.style.update(fill=v))
        row1.addWidget(QLabel("Trait"))
        row1.addWidget(c)
        row1.addWidget(QLabel("Surlign."))
        row1.addWidget(h)
        row1.addWidget(QLabel("Fond"))
        row1.addWidget(f)
        ws = QDoubleSpinBox()
        ws.setRange(0.5, 20)
        ws.setSingleStep(0.5)
        ws.setValue(self.style["width"])
        ws.setSuffix(" pt")
        ws.valueChanged.connect(lambda v: self.style.update(width=v))
        op = QSpinBox()
        op.setRange(5, 100)
        op.setValue(100)
        op.setSuffix(" %")
        op.valueChanged.connect(lambda v: self.style.update(opacity=v / 100))
        row2.addWidget(QLabel("Épaisseur"))
        row2.addWidget(ws)
        row2.addWidget(QLabel("Opacité"))
        row2.addWidget(op)
        col.addLayout(row1)
        col.addLayout(row2)
        g.addLayout(col)
        return w

    def _build_central(self):
        top = QWidget()
        lay = QVBoxLayout(top)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.ribbon)

        self.side = QTabWidget()
        self.side.setObjectName("side")
        self.side.setTabPosition(QTabWidget.West)
        self.thumbs = ThumbPanel(self)
        self.bookmarks = BookmarkPanel(self)
        self.comments = CommentPanel(self)
        self.fields = FieldPanel(self)
        self.searchp = SearchPanel(self)
        self.side.addTab(self.thumbs, "Pages")
        self.side.addTab(self.bookmarks, "Signets")
        self.side.addTab(self.comments, "Commentaires")
        self.side.addTab(self.fields, "Formulaire")
        self.side.addTab(self.searchp, "Recherche")
        self.side.setMinimumWidth(180)

        self.docs = QTabWidget()
        self.docs.setObjectName("docs")
        self.docs.setTabsClosable(True)
        self.docs.setMovable(True)
        self.docs.setDocumentMode(True)
        self.docs.tabCloseRequested.connect(self.close_tab)
        self.docs.currentChanged.connect(self.tab_changed)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._welcome())
        self.stack.addWidget(self.docs)

        self.split = QSplitter()
        self.split.addWidget(self.side)
        self.split.addWidget(self.stack)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([290, 1100])
        lay.addWidget(self.split, 1)
        self.setCentralWidget(top)

    def _welcome(self):
        w = QWidget()
        w.setObjectName("welcome")
        v = QVBoxLayout(w)
        v.addStretch()
        t = QLabel(f"<h1 style='color:#c62828'>{APP_NAME}</h1>"
                   "<p style='color:#555'>Ouvrir, modifier, remplir, signer et convertir vos PDF.<br>"
                   "Glissez-déposez un fichier ici.</p>")
        t.setAlignment(Qt.AlignCenter)
        v.addWidget(t)
        hb = QHBoxLayout()
        hb.addStretch()
        for txt, fn, ico in (("Ouvrir un fichier", self.open_dialog, "open"),
                             ("Créer un PDF", self.create_pdf, "add"),
                             ("Fusionner des PDF", self.merge, "merge"),
                             ("Mode d'emploi", lambda: self.show_guide(), "help")):
            b = QPushButton(icon(ico), "  " + txt)
            b.setIconSize(QSize(22, 22))
            b.setMinimumHeight(44)
            b.setMinimumWidth(190)
            b.clicked.connect(fn)
            hb.addWidget(b)
        hb.addStretch()
        v.addLayout(hb)
        v.addSpacing(20)
        self.recent_list = QListWidget()
        self.recent_list.setMaximumWidth(640)
        self.recent_list.setMaximumHeight(260)
        self.recent_list.itemActivated.connect(lambda it: self.open_file(it.data(Qt.UserRole)))
        self.recent_list.itemClicked.connect(lambda it: self.open_file(it.data(Qt.UserRole)))
        rl = QLabel("<b>Fichiers récents</b>")
        rl.setAlignment(Qt.AlignCenter)
        v.addWidget(rl)
        h2 = QHBoxLayout()
        h2.addStretch()
        h2.addWidget(self.recent_list, 3)
        h2.addStretch()
        v.addLayout(h2)
        v.addStretch()
        self.refresh_recent()
        return w

    def _build_status(self):
        sb = self.statusBar()
        self.msg = QLabel()
        sb.addWidget(self.msg, 1)
        nav = QWidget()
        h = QHBoxLayout(nav)
        h.setContentsMargins(0, 0, 0, 0)
        for ico, fn in (("first", lambda: self.goto(0)), ("prev", lambda: self.goto(self.cur_page() - 1))):
            b = QToolButton()
            b.setIcon(icon(ico))
            b.setAutoRaise(True)
            b.clicked.connect(fn)
            h.addWidget(b)
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, 1)
        self.page_spin.setKeyboardTracking(False)
        self.page_spin.setButtonSymbols(QSpinBox.NoButtons)
        self.page_spin.setAlignment(Qt.AlignCenter)
        self.page_spin.setFixedWidth(48)
        self.page_spin.valueChanged.connect(lambda v: self.goto(v - 1))
        h.addWidget(self.page_spin)
        self.page_total = QLabel("/ 0")
        h.addWidget(self.page_total)
        for ico, fn in (("next", lambda: self.goto(self.cur_page() + 1)),
                        ("last", lambda: self.goto(10 ** 6))):
            b = QToolButton()
            b.setIcon(icon(ico))
            b.setAutoRaise(True)
            b.clicked.connect(fn)
            h.addWidget(b)
        h.addSpacing(16)
        self.zoom_combo = QComboBox()
        self.zoom_combo.setEditable(True)
        self.zoom_combo.addItems(["50 %", "75 %", "100 %", "125 %", "150 %", "200 %", "300 %", "400 %"])
        self.zoom_combo.setFixedWidth(90)
        self.zoom_combo.lineEdit().returnPressed.connect(self._zoom_from_combo)
        self.zoom_combo.activated.connect(lambda *_: self._zoom_from_combo())
        h.addWidget(self.zoom_combo)
        sb.addPermanentWidget(nav)

    # ---------- utilitaires ----------
    def status(self, text, ms=6000):
        self.msg.setText(text)
        if ms:
            QTimer.singleShot(ms, lambda: self.msg.text() == text and self.msg.setText(""))

    def author(self):
        return self.settings.value("author", os.environ.get("USERNAME", ""))

    def set_author(self):
        t, ok = QInputDialog.getText(self, "Auteur", "Nom affiché sur tes commentaires :", text=self.author())
        if ok:
            self.settings.setValue("author", t)

    def last_dir(self):
        return self.settings.value("lastdir", os.path.join(os.path.expanduser("~"), "Documents"))

    def remember_dir(self, path):
        self.settings.setValue("lastdir", os.path.dirname(path))

    def current_view(self):
        w = self.docs.currentWidget()
        return w if isinstance(w, PdfView) else None

    def cur_page(self):
        v = self.current_view()
        return v.current_page() if v else 0

    def need_doc(self):
        v = self.current_view()
        if not v:
            QMessageBox.information(self, APP_NAME, "Ouvre d'abord un document.")
        else:
            v.cancel_inline(commit=True)   # imprimer ou convertir doit inclure la saisie en cours
        return v

    def goto(self, p, y=None):
        v = self.current_view()
        if v:
            v.goto_page(max(0, min(p, v.pdf.doc.page_count - 1)), y_pdf=y)

    def zoom_by(self, f):
        v = self.current_view()
        if v:
            v.fit_mode = None
            v.set_zoom(v.zoom * f)

    def _zoom_from_combo(self):
        v = self.current_view()
        try:
            z = float(self.zoom_combo.currentText().replace("%", "").replace(",", ".").strip()) / 100
        except ValueError:
            return
        if v:
            v.fit_mode = None
            v.set_zoom(z)

    def focus_search(self):
        self.side.setCurrentWidget(self.searchp)
        v = self.current_view()
        if v:
            sel = " ".join(w[4] for w in getattr(v.tool, "sel_words", []) or [])
            if sel:
                self.searchp.edit.setText(sel)
        self.searchp.edit.setFocus()
        self.searchp.edit.selectAll()

    def run_task(self, title, fn):
        dlg = QProgressDialog(title, "Annuler", 0, 0, self)
        dlg.setWindowTitle(APP_NAME)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(300)
        dlg.setMinimumWidth(380)
        wk = Worker(fn)
        loop = QEventLoop()

        def prog(i, n, msg):
            dlg.setMaximum(max(n, 1))
            dlg.setValue(i)
            if msg:
                dlg.setLabelText(f"{title}\n{msg}")
        wk.progressed.connect(prog)
        dlg.canceled.connect(lambda: setattr(wk, "cancel", True))
        wk.finished.connect(loop.quit)
        wk.start()
        loop.exec()
        dlg.close()
        if wk.error:
            if wk.error != "Annulé.":
                QMessageBox.warning(self, APP_NAME, f"{title}\n\nErreur : {wk.error}")
            return None
        return wk.result

    # ---------- outils ----------
    def set_tool(self, key):
        v = self.current_view()
        self.acts[key].setChecked(True)
        if key not in self.tools:
            self.tools[key] = self.tool_factories[key]()
        self.current_tool_key = key
        for i in range(self.docs.count()):
            w = self.docs.widget(i)
            if isinstance(w, PdfView):
                w.set_tool(self.tools[key])
        if key in ("fill",):
            self.side.setCurrentWidget(self.fields)
        name = self.tools[key].name
        if name and key not in ("hand",):
            self.status(f"Outil : {name}. Échap pour revenir à la main.", 0)
        else:
            self.status("")

    def annot_selected(self, a):
        if a is not None:
            self.status(f"{TYPE_FR.get(a.type[1], a.type[1])} sélectionné(e) — glisser pour déplacer, "
                        "double-clic pour modifier, Suppr pour effacer.", 0)

    def edit_annot(self, idx, a):
        v = self.current_view()
        d = AnnotDialog(self, a)
        if d.exec():
            v.pdf.snapshot()
            d.apply()
            self.after_edit(v, [idx])

    def stamp_text(self):
        items = ["APPROUVÉ", "PAYÉ", "REÇU", "REFUSÉ", "CONFIDENTIEL", "URGENT", "COPIE", "BROUILLON",
                 "VU", "À TRAITER", "BON POUR ACCORD"]
        t, ok = QInputDialog.getItem(self, "Tampon", "Texte du tampon (modifiable) :", items,
                                     0, True)
        if not ok or not t.strip():
            return None
        import datetime
        if QMessageBox.question(self, "Tampon", "Ajouter la date et ton nom sous le tampon ?") == QMessageBox.Yes:
            t = t.strip() + "\n" + datetime.date.today().strftime("%d/%m/%Y") + (
                f" - {self.author()}" if self.author() else "")
        return t.strip()

    def sign(self):
        v = self.need_doc()
        if not v:
            return
        d = SignatureDialog(self)
        if not d.exec() or not d.chosen:
            return
        self.signature_png = d.chosen
        self.tools["signature"] = SignatureTool(self, d.chosen)
        self.tool_factories["signature"] = lambda: SignatureTool(self, self.signature_png)
        if "signature" not in self.acts:
            a = QAction("Signature", self)
            a.setCheckable(True)
            self.tool_group.addAction(a)
            self.acts["signature"] = a
        self.set_tool("signature")
        self.status("Clique pour placer la signature (ou trace un cadre pour choisir sa taille). "
                    "Échap pour terminer.", 0)

    def fill_widget(self, view, idx, xref):
        pdf = view.pdf
        page = pdf.doc[idx]

        def fresh():
            for x in page.widgets():
                if x.xref == xref:
                    return x
            return None

        w = fresh()
        if w is None:
            return
        t = w.field_type

        if t == pymupdf.PDF_WIDGET_TYPE_TEXT:
            multi = bool(w.field_flags & pymupdf.PDF_TX_FIELD_IS_MULTILINE)

            def commit(text):
                x = fresh()
                if x is None or (x.field_value or "") == text:
                    return
                pdf.snapshot()
                x.field_value = text
                x.update()
                self.after_edit(view, [idx], panels=False)
                self.fields.load(pdf)

            def on_tab(back):
                order = [(p.number, x.xref) for p in pdf.doc for x in p.widgets()
                         if x.field_type == pymupdf.PDF_WIDGET_TYPE_TEXT and not x.field_flags & 1]
                if (idx, xref) not in order:
                    return
                k = order.index((idx, xref)) + (-1 if back else 1)
                if 0 <= k < len(order):
                    pno, xr = order[k]
                    pg = pdf.doc[pno]
                    for x in pg.widgets():
                        if x.xref == xr:
                            view.ensure_visible_rect(pno, x.rect)
                            QTimer.singleShot(0, lambda: self.fill_widget(view, pno, xr))
                            break
            if w.field_flags & 1:   # lecture seule
                self.status("Champ en lecture seule.")
                return
            if "signature" in (w.field_name or "").lower() and not w.field_value:
                b = QMessageBox.question(self, "Champ de signature",
                                         "Apposer ta signature dans ce champ ?\n(Non = saisir du texte)",
                                         QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
                if b == QMessageBox.Cancel:
                    return
                if b == QMessageBox.Yes:
                    d = SignatureDialog(self)
                    if d.exec() and d.chosen:
                        self.sign_field(view, idx, xref, d.chosen)
                    return
            view.start_inline(idx, w.rect, w.field_value or "", multi, commit, on_tab,
                              fontsize=w.text_fontsize or 11)
        elif t in (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON):
            pdf.snapshot()
            checked = w.field_value not in (False, "Off", "", None)
            if t == pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON:
                w.field_value = True
            else:
                w.field_value = "Off" if checked else w.on_state()
            w.update()
            self.after_edit(view, [idx], panels=False)
            self.fields.load(pdf)
        elif t in (pymupdf.PDF_WIDGET_TYPE_COMBOBOX, pymupdf.PDF_WIDGET_TYPE_LISTBOX):
            vals = [c[1] if isinstance(c, (list, tuple)) else c for c in (w.choice_values or [])]
            cur = vals.index(w.field_value) if w.field_value in vals else 0
            v, ok = QInputDialog.getItem(self, w.field_name or "Choix", "Valeur :", vals, cur,
                                         t == pymupdf.PDF_WIDGET_TYPE_COMBOBOX and bool(w.field_flags & (1 << 18)))
            if ok:
                pdf.snapshot()
                w.field_value = v
                w.update()
                self.after_edit(view, [idx], panels=False)
                self.fields.load(pdf)
        elif t == pymupdf.PDF_WIDGET_TYPE_SIGNATURE:
            d = SignatureDialog(self)
            if d.exec() and d.chosen:
                self.sign_field(view, idx, xref, d.chosen)

    def sign_field(self, view, idx, xref, png):
        """Remplace le champ par la signature : le champ (fond gris) masquerait l'image."""
        pdf = view.pdf
        pdf.snapshot()
        page = pdf.doc[idx]
        for x in page.widgets():
            if x.xref == xref:
                rect = pymupdf.Rect(x.rect)
                page.delete_widget(x)
                break
        else:
            return
        insert_png(pdf, idx, rect, png, snapshot=False)
        self.after_edit(view, [idx])
        self.fields.load(pdf)
        self.status("Signature apposée dans le champ (Ctrl+Z pour annuler).")

    # ---------- documents ----------
    def open_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Ouvrir", self.last_dir(), FILTER_OPEN)
        for f in files:
            self.open_file(f)

    def open_file(self, path):
        path = os.path.abspath(path)
        for i in range(self.docs.count()):
            w = self.docs.widget(i)
            if w.pdf.path and os.path.normcase(w.pdf.path) == os.path.normcase(path):
                self.docs.setCurrentIndex(i)
                return
        if not os.path.exists(path):
            QMessageBox.warning(self, APP_NAME, f"Fichier introuvable :\n{path}")
            self.remove_recent(path)
            return
        try:
            pdf = PdfDoc(path)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Impossible d'ouvrir le fichier :\n{e}")
            return
        while pdf.needs_pass:
            pwd, ok = QInputDialog.getText(self, "Document protégé",
                                           f"Mot de passe pour {os.path.basename(path)} :", QLineEdit.Password)
            if not ok:
                return
            if not pdf.authenticate(pwd):
                QMessageBox.warning(self, APP_NAME, "Mot de passe incorrect.")
        self.remember_dir(path)
        if pdf.path:
            self.add_recent(path)
        else:
            pdf.title = os.path.splitext(os.path.basename(path))[0] + ".pdf"
            pdf.modified = True
        self.add_view(pdf)

    def add_view(self, pdf):
        v = PdfView(pdf)
        v.on_widget_click = self.fill_widget
        v.pageChanged.connect(self.page_changed)
        v.zoomChanged.connect(lambda z: self.zoom_combo.setEditText(f"{round(z * 100)} %"))
        i = self.docs.addTab(v, pdf.title)
        self.docs.setTabToolTip(i, pdf.path or pdf.title)
        self.docs.setCurrentIndex(i)
        self.stack.setCurrentIndex(1)
        key = getattr(self, "current_tool_key", "hand")
        self.set_tool(key if key in self.tools or key in self.tool_factories else "hand")
        v.invert = self.acts["invert"].isChecked()
        v.setBackgroundBrush(QColor(theme.VIEW_BG[self.dark]))
        zd = self.zoom_default.currentText()
        QTimer.singleShot(0, v.fit_width if zd == "Largeur" else v.fit_page if zd == "Page entière"
                          else lambda: (setattr(v, "fit_mode", None), v.set_zoom(1.0)))
        if pdf.doc.is_form_pdf:
            self.status("Formulaire : clique dans une zone à remplir pour écrire (Tab = champ suivant, "
                        "Entrée = valider).", 15000)

    def tab_changed(self, i):
        v = self.current_view()
        if not v:
            self.stack.setCurrentIndex(0)
            self.refresh_panels()
            self.update_state()
            return
        key = getattr(self, "current_tool_key", "hand")
        if key in self.tools and v.tool is not self.tools[key]:
            v.set_tool(self.tools[key])
        self.refresh_panels()
        self.thumbs.load(v.pdf)
        self.page_changed(v.current_page())
        self.zoom_combo.setEditText(f"{round(v.zoom * 100)} %")
        self.update_state()

    def page_changed(self, p):
        v = self.current_view()
        if not v:
            return
        n = v.pdf.doc.page_count
        self.page_spin.blockSignals(True)
        self.page_spin.setRange(1, max(1, n))
        self.page_spin.setValue(p + 1)
        self.page_spin.blockSignals(False)
        self.page_total.setText(f"/ {n}")
        if 0 <= p < self.thumbs.count():
            self.thumbs.blockSignals(True)
            self.thumbs.setCurrentRow(p)
            self.thumbs.blockSignals(False)

    def refresh_panels(self):
        v = self.current_view()
        pdf = v.pdf if v else None
        self.bookmarks.load(pdf)
        self.comments.load(pdf)
        self.fields.load(pdf)
        if not v:
            self.thumbs.load(None)

    def update_state(self):
        v = self.current_view()
        has = v is not None
        for k, a in self.acts.items():
            if k not in ("open", "topdf", "merge", "about", "openwith", "author", "esc", "night", "invert",
                         "restore", "sigfolder", "update", "autoupdate", "guide"):
                a.setEnabled(has)
        if has:
            self.acts["undo"].setEnabled(v.pdf.can_undo())
            self.acts["redo"].setEnabled(v.pdf.can_redo())
            i = self.docs.indexOf(v)
            self.docs.setTabText(i, ("● " if v.pdf.modified else "") + v.pdf.title)
            self.setWindowTitle(f"{v.pdf.title}{' *' if v.pdf.modified else ''} — {APP_NAME}")
        else:
            self.setWindowTitle(APP_NAME)

    def after_edit(self, view, pages=None, panels=True):
        """Après une modification de contenu (pages=None : tout le document)."""
        view.refresh(pages)
        if view is self.current_view():
            self.thumbs.update_pages(pages if pages is not None else range(view.pdf.doc.page_count))
            if panels:
                self.comments.load(view.pdf)
                if pages is None:
                    self.fields.load(view.pdf)
        self.update_state()

    def after_structure(self, view, keep_page=None):
        """Après un changement de structure (pages ajoutées, supprimées, déplacées)."""
        view.rebuild(keep_page)
        if view.fit_mode == "width":
            QTimer.singleShot(0, view.fit_width)
        if view is self.current_view():
            self.thumbs.load(view.pdf)
            self.refresh_panels()
            self.page_changed(view.current_page())
        self.update_state()

    def undo(self):
        v = self.current_view()
        if v and v.pdf.undo():
            self.after_structure(v, v.current_page())

    def redo(self):
        v = self.current_view()
        if v and v.pdf.redo():
            self.after_structure(v, v.current_page())

    def save(self):
        v = self.current_view()
        if not v:
            return False
        if not v.pdf.path:
            return self.save_as()
        return self._save_to(v, v.pdf.path)

    def save_as(self):
        v = self.current_view()
        if not v:
            return False
        start = v.pdf.path or os.path.join(self.last_dir(), v.pdf.title)
        fn, _ = QFileDialog.getSaveFileName(self, "Enregistrer sous", start, "PDF (*.pdf)")
        if not fn:
            return False
        if not fn.lower().endswith(".pdf"):
            fn += ".pdf"
        return self._save_to(v, fn)

    def _save_to(self, v, fn, **kw):
        v.cancel_inline(commit=True)
        if v.pdf.protection_lost and "encryption" not in kw:
            if QMessageBox.question(self, APP_NAME, "Ce PDF était protégé, mais la dernière opération (OCR, "
                                    "compression ou format A4) a retiré sa protection.\n\nL'enregistrer sans "
                                    "protection ?\n(Pour le protéger : onglet Protéger)",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return False
            kw["encryption"] = pymupdf.PDF_ENCRYPT_NONE
        try:
            v.pdf.save(fn, **kw)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Échec de l'enregistrement :\n{e}\n\n"
                                "Le fichier est peut-être ouvert dans un autre programme.")
            return False
        self.remember_dir(fn)
        self.add_recent(fn)
        self.docs.setTabToolTip(self.docs.indexOf(v), fn)
        self.update_state()
        self.status(f"Enregistré : {fn}")
        return True

    def maybe_save(self, v):
        v.cancel_inline(commit=True)
        if not v.pdf.modified:
            return True
        # boutons nommés à la main : la traduction Qt ne couvre pas « Save / Discard »
        box = QMessageBox(QMessageBox.Question, APP_NAME,
                          f"Enregistrer les modifications de « {v.pdf.title} » ?", parent=self)
        save = box.addButton("Enregistrer", QMessageBox.AcceptRole)
        drop = box.addButton("Ne pas enregistrer", QMessageBox.DestructiveRole)
        box.addButton("Annuler", QMessageBox.RejectRole)
        box.setDefaultButton(save)
        box.exec()
        if box.clickedButton() is save:
            return self.save()
        return box.clickedButton() is drop

    def close_tab(self, i):
        if i < 0:
            return
        v = self.docs.widget(i)
        self.docs.setCurrentIndex(i)
        if not self.maybe_save(v):
            return
        self.docs.removeTab(i)
        v.pdf.doc.close()
        v.deleteLater()
        if self.docs.count() == 0:
            self.stack.setCurrentIndex(0)
            self.refresh_recent()
            self.tab_changed(-1)

    def closeEvent(self, ev):
        for i in range(self.docs.count()):
            self.docs.setCurrentIndex(i)
            if not self.maybe_save(self.docs.widget(i)):
                ev.ignore()
                return
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("session", [self.docs.widget(i).pdf.path for i in range(self.docs.count())
                                           if self.docs.widget(i).pdf.path])
        ev.accept()

    # ---------- récents ----------
    def recent(self):
        r = self.settings.value("recent", [])
        return [r] if isinstance(r, str) else list(r or [])

    def add_recent(self, path):
        r = [p for p in self.recent() if os.path.normcase(p) != os.path.normcase(path)]
        r.insert(0, path)
        self.settings.setValue("recent", r[:15])

    def remove_recent(self, path):
        self.settings.setValue("recent", [p for p in self.recent() if p != path])
        self.refresh_recent()

    def refresh_recent(self):
        self.recent_list.clear()
        for p in self.recent():
            it = QListWidgetItem(icon("doc"), f"{os.path.basename(p)}   —   {os.path.dirname(p)}")
            it.setData(Qt.UserRole, p)
            self.recent_list.addItem(it)

    # ---------- glisser-déposer ----------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def open_from_other(self, files):
        """Fichiers transmis par un second lancement de l'appli (double-clic dans Windows)."""
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        if QApplication.activeModalWidget():
            # une boîte de dialogue ou une conversion est en cours : ouvrir ensuite
            QTimer.singleShot(500, lambda: self.open_from_other(files))
            return
        for f in files:
            self.open_file(f)

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.isLocalFile():
                self.open_file(u.toLocalFile())

    # ---------- impression ----------
    def print_doc(self):
        from .dialogs import PrintDialog
        v = self.need_doc()
        if not v:
            return
        d = PrintDialog(self, v.pdf.doc.page_count, v.current_page(), self.settings)
        if not d.exec():
            return
        try:
            pages = d.pages()
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        st = self.settings
        st.setValue("print_printer", d.v("printer"))
        st.setValue("print_duplex", d.duplex())
        st.setValue("print_color", d.v("color"))
        pr = QPrinter(QPrinter.HighResolution)
        pr.setPrinterName(d.v("printer"))
        pr.setDocName(v.pdf.title)
        pr.setCopyCount(d.v("copies"))
        pr.setCollateCopies(True)
        pr.setDuplex({"none": QPrinter.DuplexNone, "long": QPrinter.DuplexLongSide,
                      "short": QPrinter.DuplexShortSide}[d.duplex()])
        gray = d.v("color") == "Noir et blanc"
        pr.setColorMode(QPrinter.GrayScale if gray else QPrinter.Color)
        fit = d.v("fit") == "Adapter à la feuille"
        rotate = d.v("rotate")
        dpi = min(300, pr.resolution())
        p = QPainter()
        if not p.begin(pr):
            QMessageBox.warning(self, APP_NAME, "Impossible de démarrer l'impression.")
            return
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QTransform
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for k, i in enumerate(pages):
                if k:
                    pr.newPage()
                pix = v.pdf.doc[i].get_pixmap(dpi=dpi, alpha=False,
                                              colorspace=pymupdf.csGRAY if gray else pymupdf.csRGB)
                fmt = QImage.Format_Grayscale8 if gray else QImage.Format_RGB888
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, fmt)
                area = p.viewport()
                # page paysage sur feuille portrait (ou l'inverse) : on la tourne d'un quart de tour
                if rotate and (img.width() > img.height()) != (area.width() > area.height()):
                    img = img.transformed(QTransform().rotate(90))
                if fit:
                    s = min(area.width() / img.width(), area.height() / img.height())
                else:
                    s = pr.resolution() / dpi
                w, h = img.width() * s, img.height() * s
                p.drawImage(QRectF((area.width() - w) / 2, (area.height() - h) / 2, w, h), img)
        finally:
            p.end()
            QApplication.restoreOverrideCursor()
        rv = {"none": "", "long": ", recto verso", "short": ", recto verso bord court"}[d.duplex()]
        self.status(f"{len(pages)} page(s) × {d.v('copies')} envoyée(s) à {d.v('printer')}{rv}.")

    # ---------- pages ----------
    def rotate(self, deg):
        v = self.need_doc()
        if not v:
            return
        pages = self.thumbs.selected_pages()
        v.pdf.snapshot()
        for i in pages:
            pg = v.pdf.doc[i]
            pg.set_rotation((pg.rotation + deg) % 360)
        self.after_structure(v, v.current_page())

    def delete_pages(self):
        v = self.need_doc()
        if not v:
            return
        pages = self.thumbs.selected_pages()
        if len(pages) >= v.pdf.doc.page_count:
            QMessageBox.warning(self, APP_NAME, "Impossible de supprimer toutes les pages.")
            return
        if QMessageBox.question(self, APP_NAME, f"Supprimer {len(pages)} page(s) : "
                                f"{', '.join(str(p + 1) for p in pages[:20])}{'…' if len(pages) > 20 else ''} ?") != QMessageBox.Yes:
            return
        v.pdf.snapshot()
        v.pdf.doc.delete_pages(pages)
        self.after_structure(v, min(pages[0], v.pdf.doc.page_count - 1))

    def duplicate_pages(self):
        v = self.need_doc()
        if not v:
            return
        pages = self.thumbs.selected_pages()
        v.pdf.snapshot()
        for k, i in enumerate(sorted(pages, reverse=True)):
            v.pdf.doc.fullcopy_page(i, i + 1)
        self.after_structure(v, pages[-1] + 1)

    def extract_pages(self):
        v = self.need_doc()
        if not v:
            return
        sel = self.thumbs.selected_pages()
        default = ",".join(str(p + 1) for p in sel)
        txt, ok = QInputDialog.getText(self, "Extraire des pages", "Pages à extraire (ex. 1-3,7) :", text=default)
        if not ok:
            return
        try:
            pages = parse_ranges(txt, v.pdf.doc.page_count)
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        out = pymupdf.open()
        for i in pages:
            out.insert_pdf(v.pdf.doc, from_page=i, to_page=i)
        base = os.path.splitext(v.pdf.title)[0]
        fn, _ = QFileDialog.getSaveFileName(self, "Enregistrer l'extrait",
                                            os.path.join(self.last_dir(), f"{base}_extrait.pdf"), "PDF (*.pdf)")
        if not fn:
            return
        out.save(fn, garbage=3, deflate=True)
        out.close()
        if QMessageBox.question(self, APP_NAME, "Extrait enregistré. L'ouvrir ?") == QMessageBox.Yes:
            self.open_file(fn)

    def insert_blank(self):
        v = self.need_doc()
        if not v:
            return
        d = BlankPageDialog(self)
        if not d.exec():
            return
        cur = v.current_page()
        size = BlankPageDialog.SIZES[d.v("size")]
        if size is None:
            r = v.pdf.doc[cur].rect
            size = (r.width, r.height)
        where = d.v("where")
        at = cur + 1 if where.startswith("Après") else cur if where.startswith("Avant") else v.pdf.doc.page_count
        v.pdf.snapshot()
        ops.insert_blank(v.pdf.doc, at, d.v("count"), size)
        self.after_structure(v, at)

    def insert_file(self):
        v = self.need_doc()
        if not v:
            return
        fn, _ = QFileDialog.getOpenFileName(self, "Insérer un fichier", self.last_dir(),
                                            FILTER_OPEN + ";;Office (*.docx *.doc *.xlsx *.xls *.pptx *.odt)")
        if not fn:
            return
        try:
            src = ops.file_to_pdf(fn)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        if src.is_encrypted:
            QMessageBox.warning(self, APP_NAME, "Ce fichier est protégé par mot de passe.")
            return
        items = ["Après la page courante", "Avant la page courante", "À la fin", "Au début"]
        where, ok = QInputDialog.getItem(self, "Insérer", f"{src.page_count} page(s) à insérer :", items, 0, False)
        if not ok:
            return
        cur = v.current_page()
        at = {0: cur + 1, 1: cur, 2: v.pdf.doc.page_count, 3: 0}[items.index(where)]
        v.pdf.snapshot()
        v.pdf.doc.insert_pdf(src, start_at=at)
        self.after_structure(v, at)

    def reverse(self):
        v = self.need_doc()
        if not v:
            return
        v.pdf.snapshot()
        v.pdf.doc.select(list(range(v.pdf.doc.page_count - 1, -1, -1)))
        self.after_structure(v, 0)

    def to_a4(self):
        v = self.need_doc()
        if not v:
            return
        if QMessageBox.question(self, APP_NAME, "Mettre toutes les pages au format A4 ?\n"
                                "(les annotations et champs de formulaire sont aplatis)") != QMessageBox.Yes:
            return
        v.pdf.replace_doc(ops.to_a4(v.pdf.doc))
        self.after_structure(v, v.current_page())

    def merge(self):
        v = self.current_view()
        d = MergeDialog(self, self.last_dir(), v.pdf.path if v and v.pdf.path else None)
        if not d.exec() or len(d.files()) < 1:
            return
        files = d.files()
        out = self.run_task("Fusion en cours…", lambda prog: ops.merge(files, prog))
        if out is None:
            return
        pdf = PdfDoc(data=out.tobytes(garbage=3, deflate=True), title="Fusion.pdf")
        pdf.modified = True
        self.add_view(pdf)
        self.status(f"{len(files)} fichiers fusionnés ({pdf.doc.page_count} pages). Pense à enregistrer.")

    def split(self):
        v = self.need_doc()
        if not v:
            return
        folder = os.path.dirname(v.pdf.path) if v.pdf.path else self.last_dir()
        d = SplitDialog(self, v.pdf.doc.page_count, folder)
        if not d.exec():
            return
        base = os.path.splitext(v.pdf.title)[0]
        data = v.pdf.plain_bytes()

        def job(prog):
            doc = pymupdf.open("pdf", data)
            return ops.split(doc, d.v("mode"), d.v("n"), d.v("ranges"), d.v("folder"), base, prog)
        outs = self.run_task("Fractionnement…", job)
        if outs:
            self.status(f"{len(outs)} fichiers créés.")
            if QMessageBox.question(self, APP_NAME, f"{len(outs)} fichiers créés dans\n{d.v('folder')}\n\n"
                                    "Ouvrir le dossier ?") == QMessageBox.Yes:
                QDesktopServices.openUrl(QUrl.fromLocalFile(d.v("folder")))

    # ---------- modifier ----------
    def apply_redactions(self):
        v = self.need_doc()
        if not v:
            return
        n = sum(1 for p in v.pdf.doc for a in p.annots(types=[pymupdf.PDF_ANNOT_REDACT]))
        if not n:
            QMessageBox.information(self, APP_NAME, "Aucune zone à caviarder. Utilise d'abord l'outil "
                                    "« Caviarder » ou « Caviarder une recherche ».")
            return
        if QMessageBox.question(self, APP_NAME, f"Appliquer {n} caviardage(s) ?\nLe texte, les images et "
                                "dessins sous ces zones seront supprimés définitivement à l'enregistrement.") != QMessageBox.Yes:
            return
        v.pdf.snapshot()
        for p in v.pdf.doc:
            p.apply_redactions()
        self.after_edit(v, None)
        self.status(f"{n} zone(s) caviardée(s). Enregistre pour rendre la suppression définitive.")

    def redact_search(self):
        v = self.need_doc()
        if not v:
            return
        q, ok = QInputDialog.getText(self, "Caviarder une recherche",
                                     "Texte à caviarder partout (nom, n° de compte…) :")
        if not ok or not q.strip():
            return
        v.pdf.snapshot()
        n = 0
        for p in v.pdf.doc:
            for r in p.search_for(q.strip()):
                a = p.add_redact_annot(r, fill=(0, 0, 0))
                a.set_colors(stroke=(0.8, 0, 0))
                a.update()
                n += 1
        self.after_edit(v, None)
        self.status(f"{n} occurrence(s) marquée(s). Clique « Appliquer le caviardage » pour supprimer.")

    def watermark(self):
        v = self.need_doc()
        if not v:
            return
        d = WatermarkDialog(self, v.pdf.doc.page_count)
        if not d.exec():
            return
        try:
            pages = parse_ranges(d.v("pages"), v.pdf.doc.page_count)
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        v.pdf.snapshot()
        ops.watermark(v.pdf.doc, pages, d.v("text"), d.v("size"), d.v("color"), d.v("opacity"),
                      d.v("angle"), d.v("below"))
        self.after_edit(v, None)

    def header_footer(self):
        v = self.need_doc()
        if not v:
            return
        d = HeaderFooterDialog(self, v.pdf.doc.page_count)
        if not d.exec():
            return
        try:
            pages = parse_ranges(d.v("pages"), v.pdf.doc.page_count)
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        v.pdf.snapshot()
        ops.header_footer(v.pdf.doc, pages, d.v("fmt"), d.v("pos"), d.v("size"), d.v("color"), d.v("font"),
                          d.v("start"), d.v("margin"), v.pdf.title)
        self.after_edit(v, None)

    def flatten(self):
        v = self.need_doc()
        if not v:
            return
        if QMessageBox.question(self, APP_NAME, "Aplatir les annotations et champs de formulaire ?\n"
                                "Ils deviennent partie intégrante des pages et ne sont plus modifiables.") != QMessageBox.Yes:
            return
        v.pdf.snapshot()
        v.pdf.doc.bake(annots=True, widgets=True)
        self.after_edit(v, None)

    def reset_form(self):
        v = self.need_doc()
        if not v:
            return
        v.pdf.snapshot()
        for p in v.pdf.doc:
            for w in p.widgets():
                if w.field_type in (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON):
                    w.field_value = False
                elif w.field_type in (pymupdf.PDF_WIDGET_TYPE_BUTTON, pymupdf.PDF_WIDGET_TYPE_SIGNATURE):
                    continue
                else:
                    w.field_value = ""
                w.update()
        self.after_edit(v, None)

    # ---------- conversions ----------
    def _out_path(self, v, ext, label):
        base = os.path.splitext(v.pdf.title)[0]
        d = os.path.dirname(v.pdf.path) if v.pdf.path else self.last_dir()
        fn, _ = QFileDialog.getSaveFileName(self, f"Exporter en {label}", os.path.join(d, f"{base}.{ext}"),
                                            f"{label} (*.{ext})")
        if fn and not fn.lower().endswith("." + ext):
            fn += "." + ext
        return fn

    def convert(self, kind):
        v = self.need_doc()
        if not v:
            return
        label = {"docx": "Word", "xlsx": "Excel", "pptx": "PowerPoint", "txt": "Texte", "html": "HTML",
                 "md": "Markdown"}[kind]
        fn = self._out_path(v, kind, label)
        if not fn:
            return
        data = v.pdf.plain_bytes()

        def job(prog):
            if kind == "docx":
                ops.to_docx(data, fn, progress=prog)
                return True
            doc = pymupdf.open("pdf", data)
            if kind == "xlsx":
                return ops.to_xlsx(doc, fn, prog)
            if kind == "pptx":
                ops.to_pptx(doc, fn, prog)
            elif kind == "txt":
                ops.to_text(doc, fn)
            elif kind == "html":
                ops.to_html(doc, fn)
            elif kind == "md":
                ops.to_markdown(doc, fn)
            return True
        res = self.run_task(f"Conversion en {label}…", job)
        if res is None:
            return
        extra = ""
        if kind == "xlsx":
            extra = f"\n{res} tableau(x) détecté(s)." if res else "\nAucun tableau détecté : texte exporté ligne par ligne."
        # Excel lit lui-même les scans : l'avertissement ne concerne que les autres formats
        if kind != "xlsx" and not any(p.get_text().strip() for p in v.pdf.doc):
            extra += "\n\nAttention : le document ne contient pas de texte (scan). Lance d'abord l'OCR."
        if QMessageBox.question(self, APP_NAME, f"Fichier créé :\n{fn}{extra}\n\nL'ouvrir ?") == QMessageBox.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(fn))

    def export_images(self):
        v = self.need_doc()
        if not v:
            return
        folder = os.path.dirname(v.pdf.path) if v.pdf.path else self.last_dir()
        d = ImagesDialog(self, v.pdf.doc.page_count, folder)
        if not d.exec():
            return
        try:
            pages = parse_ranges(d.v("pages"), v.pdf.doc.page_count)
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        data = v.pdf.plain_bytes()
        base = os.path.splitext(v.pdf.title)[0]
        outs = self.run_task("Export des images…", lambda prog: ops.export_images(
            pymupdf.open("pdf", data), pages, d.v("fmt"), d.v("dpi"), d.v("folder"), base, prog))
        if outs and QMessageBox.question(self, APP_NAME, f"{len(outs)} image(s) créée(s). Ouvrir le dossier ?") == QMessageBox.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(d.v("folder")))

    def create_pdf(self):
        d = ToPdfDialog(self, self.last_dir())
        if not d.exec() or not d.files():
            return
        files = d.files()
        combine, a4 = d.combine.isChecked(), d.a4.isChecked()
        res = self.run_task("Conversion en PDF…", lambda prog: [(f, x.tobytes()) for f, x in
                                                                ops.files_to_pdf(files, a4, prog)])
        if not res:
            return
        self.remember_dir(files[0])
        if combine:
            out = pymupdf.open()
            for f, data in res:
                out.insert_pdf(pymupdf.open("pdf", data))
            name = os.path.splitext(os.path.basename(files[0]))[0] + ".pdf"
            pdf = PdfDoc(data=out.tobytes(garbage=3, deflate=True), title=name)
            pdf.modified = True
            self.add_view(pdf)
        else:
            for f, data in res:
                pdf = PdfDoc(data=data, title=os.path.splitext(os.path.basename(f))[0] + ".pdf")
                pdf.modified = True
                self.add_view(pdf)
        self.status("PDF créé. Pense à l'enregistrer (Ctrl+S).")

    def ocr(self):
        v = self.need_doc()
        if not v:
            return
        d = OcrDialog(self, v.pdf.doc.page_count)
        if not d.exec():
            return
        try:
            pages = parse_ranges(d.v("pages"), v.pdf.doc.page_count)
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        data = v.pdf.plain_bytes()
        lang, dpi, skip = d.lang(), d.v("dpi"), d.v("skip")
        res = self.run_task("Reconnaissance du texte…", lambda prog: ops.ocr(data, pages, lang, dpi, skip, prog))
        if not res:
            return
        out, done = res
        if not done:
            QMessageBox.information(self, APP_NAME, "Aucune page à traiter : elles contiennent déjà du texte.")
            return
        v.pdf.snapshot()
        v.pdf._restore(out)
        self.after_structure(v, v.current_page())
        self.status(f"OCR terminé sur {done} page(s). Le texte est maintenant sélectionnable.")

    # ---------- protéger ----------
    def encrypt(self):
        v = self.need_doc()
        if not v:
            return
        d = SecurityDialog(self)
        if not d.exec():
            return
        perm = 0
        if d.v("print"):
            perm |= pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ
        if d.v("copy"):
            perm |= pymupdf.PDF_PERM_COPY | pymupdf.PDF_PERM_ACCESSIBILITY
        if d.v("modify"):
            perm |= pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ASSEMBLE
        if d.v("annot"):
            perm |= pymupdf.PDF_PERM_ANNOTATE | pymupdf.PDF_PERM_FORM
        if d.v("form"):
            perm |= pymupdf.PDF_PERM_FORM
        base = os.path.splitext(v.pdf.title)[0]
        start = os.path.join(os.path.dirname(v.pdf.path) if v.pdf.path else self.last_dir(), f"{base}_protégé.pdf")
        fn, _ = QFileDialog.getSaveFileName(self, "Enregistrer le PDF protégé", start, "PDF (*.pdf)")
        if not fn:
            return
        user = d.v("user")
        owner = d.v("owner")
        try:
            data = v.pdf.plain_bytes(garbage=3, deflate=True, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                                     user_pw=user, owner_pw=owner, permissions=perm)
            with open(fn, "wb") as f:
                f.write(data)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Échec : {e}")
            return
        QMessageBox.information(self, APP_NAME, f"PDF protégé enregistré :\n{fn}\n\n"
                                "Le document ouvert ici reste modifiable ; c'est le fichier enregistré "
                                "qui est protégé.")

    def decrypt(self):
        v = self.need_doc()
        if not v:
            return
        if not v.pdf.protected:
            QMessageBox.information(self, APP_NAME, "Ce document n'est pas protégé.")
            return
        if v.pdf.encrypted and not v.pdf.doc.permissions & pymupdf.PDF_PERM_MODIFY:
            pwd, ok = QInputDialog.getText(self, "Mot de passe propriétaire",
                                           "Mot de passe propriétaire du document :", QLineEdit.Password)
            if not ok:
                return
            if not v.pdf.is_owner_password(pwd):
                QMessageBox.warning(self, APP_NAME, "Mot de passe incorrect.")
                return
        fn, _ = QFileDialog.getSaveFileName(self, "Enregistrer sans protection",
                                            v.pdf.path or os.path.join(self.last_dir(), v.pdf.title), "PDF (*.pdf)")
        if not fn:
            return
        if self._save_to(v, fn, encryption=pymupdf.PDF_ENCRYPT_NONE):
            self.status("Protection retirée.")

    def compress(self):
        v = self.need_doc()
        if not v:
            return
        d = CompressDialog(self)
        if not d.exec():
            return
        dpi = {"Léger": 200, "Moyen": 150, "Fort": 100, "Maximal": 72}[d.v("level").split()[0]]
        before = len(v.pdf.plain_bytes(garbage=3, deflate=True))
        data = v.pdf.plain_bytes()
        q, strip = d.v("quality"), d.v("meta")

        def job(prog):
            doc = pymupdf.open("pdf", data)
            prog(0, 1, "Recompression des images…")
            ops.compress(doc, dpi, q, strip)
            return doc.tobytes(garbage=4, deflate=True, deflate_images=True, deflate_fonts=True,
                               use_objstms=True)
        out = self.run_task("Compression…", job)
        if out is None:
            return
        after = len(out)
        v.pdf.snapshot()
        v.pdf._restore(out)
        self.after_structure(v, v.current_page())
        QMessageBox.information(self, APP_NAME, f"Taille : {before / 1e6:.2f} Mo → {after / 1e6:.2f} Mo "
                                f"({(1 - after / max(1, before)) * 100:.0f} % gagnés).\n\nEnregistre pour conserver.")

    def properties(self):
        v = self.need_doc()
        if not v:
            return
        doc = v.pdf.doc
        r = doc[v.current_page()].rect
        size = os.path.getsize(v.pdf.path) if v.pdf.path and os.path.exists(v.pdf.path) else 0
        info = (f"Fichier : {v.pdf.path or '(non enregistré)'}\nTaille : {size / 1e6:.2f} Mo — "
                f"{doc.page_count} page(s) — page courante {r.width / 72 * 25.4:.0f} × {r.height / 72 * 25.4:.0f} mm\n"
                f"Format : {doc.metadata.get('format', '')} — chiffré : {'oui' if v.pdf.protected else 'non'}"
                f" — formulaire : {'oui' if doc.is_form_pdf else 'non'}")
        d = MetadataDialog(self, doc.metadata, info)
        if d.exec():
            v.pdf.snapshot()
            m = dict(doc.metadata)
            m.update(d.values())
            doc.set_metadata({k: m.get(k, "") for k in ("title", "author", "subject", "keywords", "creator",
                                                        "producer", "creationDate", "modDate")})
            self.update_state()

    # ---------- aide ----------
    def about(self):
        QMessageBox.about(self, APP_NAME,
                          f"<h3>{APP_NAME} {APP_VERSION}</h3>"
                          "<p>Éditeur PDF : affichage, modification, annotations, formulaires, "
                          "signatures, pages, conversions, OCR, protection.</p>"
                          f"<p>Moteur : PyMuPDF {pymupdf.VersionBind} (MuPDF {pymupdf.VersionFitz}), Qt, "
                          "pdf2docx, Tesseract (OCR), LibreOffice (conversions Office → PDF).</p>"
                          "<p><b>Raccourcis</b> : Ctrl+O ouvrir, Ctrl+S enregistrer, Ctrl+Z/Y annuler/rétablir, "
                          "Ctrl+F rechercher, Ctrl+molette zoom, Échap outil main, V sélection, "
                          "T texte, E modifier texte, X ajouter texte, U surligner, F remplir.</p>")

    def register_open_with(self):
        if not getattr(sys, "frozen", False):
            QMessageBox.information(self, APP_NAME, "Disponible uniquement depuis l'exe.")
            return
        try:
            wininteg.register()
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Échec : {e}")
            return
        if QMessageBox.question(self, APP_NAME, "PDF Studio est maintenant dans le menu Démarrer, dans "
                                "« Ouvrir avec » et dans les applications installées.\n\nPour en faire le lecteur "
                                "PDF par défaut, Windows impose de le choisir dans Paramètres > Applications par "
                                "défaut. Ouvrir ces paramètres ?") == QMessageBox.Yes:
            os.startfile("ms-settings:defaultapps?registeredAppUser=" + APP_NAME)

    # ---------- paramètres ----------
    def show_guide(self):
        from .guide import GuideDialog
        GuideDialog(self).exec()

    def set_dark(self, dark):
        self.dark = dark
        self.settings.setValue("dark", dark)
        theme.apply(QApplication.instance(), STYLE, dark)
        icons_mod.CURRENT["color"] = theme.ICON_COLOR[dark]
        icons_mod._cache.clear()
        for k, ico in self.act_icons.items():
            self.acts[k].setIcon(icon(ico))
        for i in range(self.docs.count()):
            self.docs.widget(i).setBackgroundBrush(QColor(theme.VIEW_BG[dark]))

    def set_invert(self, on):
        self.settings.setValue("invert", on)
        for i in range(self.docs.count()):
            v = self.docs.widget(i)
            v.invert = on
            v.refresh()

    def open_sig_folder(self):
        from .dialogs import sig_dir
        os.startfile(sig_dir())

    def check_updates(self, silent=True):
        repo = self.settings.value("update_repo", updater.DEFAULT_REPO)
        if silent:
            # en arrière-plan, sans fenêtre : on ne prévient que si une version existe
            self._upd = Worker(lambda prog: updater.latest(repo))
            self._upd.finished.connect(lambda: self._update_found(self._upd.result, silent=True)
                                       if self._upd.result else None)
            self._upd.start()
            return
        info = self.run_task("Recherche de mises à jour…", lambda prog: updater.latest(repo))
        if info:
            self._update_found(info, silent=False)

    def _update_found(self, info, silent):
        if not updater.is_newer(info["version"]):
            if not silent:
                QMessageBox.information(self, APP_NAME, f"Tu as la dernière version ({APP_VERSION}).")
            return
        notes = info["notes"].strip()[:1500]
        if silent:
            self.acts["update"].setText("Mise à jour\ndisponible")
            self.status(f"Nouvelle version {info['version']} disponible : onglet Paramètres > Mises à jour.", 0)
            # une seule alerte par version et par session (la vérification se répète toutes les 24 h)
            if getattr(self, "_alerted", None) == info["version"]:
                return
            self._alerted = info["version"]
            box = QMessageBox(QMessageBox.Information, "Nouvelle version disponible",
                              f"PDF Studio {info['version'].lstrip('v')} est disponible "
                              f"(version actuelle : {APP_VERSION}).\n\n{notes}", parent=self)
            now = box.addButton("Installer maintenant", QMessageBox.AcceptRole)
            box.addButton("Plus tard", QMessageBox.RejectRole)
            box.setDefaultButton(now)
            box.exec()
            if box.clickedButton() is not now:
                return
        elif QMessageBox.question(self, APP_NAME, f"Version {info['version']} disponible (actuelle : {APP_VERSION})."
                                  f"\n\n{notes}\n\nTélécharger et installer maintenant ? PDF Studio va redémarrer.") != QMessageBox.Yes:
            return
        if not info["url"]:
            QDesktopServices.openUrl(QUrl(info["page"]))
            return
        if not getattr(sys, "frozen", False):
            QMessageBox.information(self, APP_NAME, "Installation automatique possible uniquement depuis l'exe.")
            return
        for i in range(self.docs.count()):
            self.docs.setCurrentIndex(i)
            if not self.maybe_save(self.docs.widget(i)):
                return
        path = self.run_task("Téléchargement de la mise à jour…", lambda prog: updater.download(info["url"], prog))
        if not path:
            return
        if self.run_task("Préparation de l'installation…", lambda prog: updater.install(path, prog)):
            for i in range(self.docs.count()):
                self.docs.widget(i).pdf.modified = False
            self.settings.setValue("geometry", self.saveGeometry())
            QApplication.instance().quit()



STYLE = """
* { font-family: "Segoe UI Variable Text", "Segoe UI"; font-size: 9.5pt; }
QMainWindow, QWidget#welcome { background: #f5f6f8; }
QToolTip { background: #ffffff; color: #1f1f1f; border: 1px solid #d6d9de; padding: 4px 6px; }

/* ruban */
QTabWidget#ribbon::pane { border: 0; border-bottom: 1px solid #e3e5e8; background: #ffffff; }
QTabWidget#ribbon > QTabBar { background: #ffffff; }
QTabWidget#ribbon > QTabBar::tab { background: transparent; color: #505459; border: 0;
    padding: 7px 14px 6px 14px; margin: 0 2px; border-bottom: 2px solid transparent; }
QTabWidget#ribbon > QTabBar::tab:hover { color: #1f1f1f; }
QTabWidget#ribbon > QTabBar::tab:selected { color: #1f1f1f; font-weight: 600; border-bottom: 2px solid #c42b1c; }
QToolBar { background: #ffffff; border: 0; spacing: 1px; padding: 4px 6px; }
QToolBar::separator { width: 1px; background: #e3e5e8; margin: 8px 6px; }
QToolBar QToolButton { color: #2b2d31; padding: 4px 6px; border: 1px solid transparent; border-radius: 6px;
    min-width: 56px; font-size: 8.5pt; }
QToolBar QToolButton:hover { background: #f0f2f5; border-color: #e6e8ec; }
QToolBar QToolButton:pressed { background: #e6e9ee; }
QToolBar QToolButton:checked { background: #e8f0fb; border-color: #bcd3f1; color: #0f4c96; }
QToolBar QToolButton:disabled { color: #a6a9ad; }
QToolBar QLabel { color: #6b6f75; }

/* onglets des documents */
QTabWidget#docs::pane { border: 0; }
QTabWidget#docs > QTabBar { background: #f5f6f8; }
QTabWidget#docs > QTabBar::tab { background: transparent; color: #505459; padding: 6px 12px; margin: 4px 2px 0 2px;
    border: 1px solid transparent; border-bottom: 0; border-top-left-radius: 6px; border-top-right-radius: 6px; }
QTabWidget#docs > QTabBar::tab:hover { background: #eceef1; }
QTabWidget#docs > QTabBar::tab:selected { background: #ffffff; color: #1f1f1f; border-color: #e3e5e8; }

/* panneau latéral */
QTabWidget#side::pane { border: 0; border-right: 1px solid #e3e5e8; background: #fbfbfc; }
QTabWidget#side > QTabBar::tab { background: transparent; color: #5f6368; padding: 12px 6px; margin: 2px 0;
    border-left: 2px solid transparent; }
QTabWidget#side > QTabBar::tab:hover { color: #1f1f1f; background: #eceef1; }
QTabWidget#side > QTabBar::tab:selected { color: #1f1f1f; font-weight: 600; border-left: 2px solid #c42b1c; background: #ffffff; }

/* listes et tableaux */
QListWidget, QTreeWidget, QTableWidget { background: #ffffff; border: 1px solid #e3e5e8; border-radius: 6px;
    outline: 0; selection-background-color: #e8f0fb; selection-color: #1f1f1f; }
QListWidget::item, QTreeWidget::item { padding: 3px; border-radius: 4px; }
QListWidget::item:hover, QTreeWidget::item:hover { background: #f3f5f8; }
QListWidget::item:selected, QTreeWidget::item:selected { background: #e8f0fb; color: #1f1f1f; }
QHeaderView::section { background: #f7f8fa; color: #505459; border: 0; border-bottom: 1px solid #e3e5e8;
    padding: 4px 6px; }

/* boutons et champs */
QPushButton { background: #ffffff; color: #1f1f1f; border: 1px solid #d3d6db; border-radius: 6px;
    padding: 5px 14px; min-height: 18px; }
QPushButton:hover { background: #f3f5f8; }
QPushButton:pressed { background: #e8ebef; }
QPushButton:default { background: #c42b1c; color: #ffffff; border-color: #a92417; }
QPushButton:default:hover { background: #b1261a; }
QPushButton:disabled { color: #a6a9ad; border-color: #e3e5e8; }
QWidget#welcome QPushButton { background: #ffffff; border: 1px solid #dfe2e6; border-radius: 8px;
    padding: 10px 18px; font-size: 10pt; }
QWidget#welcome QPushButton:hover { border-color: #c42b1c; background: #fffafa; }
QLineEdit, QPlainTextEdit, QComboBox { background: #ffffff; border: 1px solid #d3d6db;
    border-radius: 4px; padding: 3px 6px; selection-background-color: #0f6cbd; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border: 1px solid #0f6cbd; }
QComboBox::drop-down { border: 0; width: 18px; }
QComboBox QAbstractItemView { border: 1px solid #d3d6db; selection-background-color: #e8f0fb; selection-color: #1f1f1f; }
QCheckBox { spacing: 6px; }
QGroupBox { border: 1px solid #e3e5e8; border-radius: 6px; margin-top: 10px; padding-top: 6px; }

/* menus, barre d'état, défilement */
QMenu { background: #ffffff; border: 1px solid #d6d9de; border-radius: 6px; padding: 4px; }
QMenu::item { padding: 5px 22px 5px 12px; border-radius: 4px; }
QMenu::item:selected { background: #eef1f5; color: #1f1f1f; }
QStatusBar { background: #ffffff; border-top: 1px solid #e3e5e8; color: #505459; }
QStatusBar QToolButton { border-radius: 4px; padding: 2px; }
QStatusBar QToolButton:hover { background: #f0f2f5; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle { background: #c4c8ce; border-radius: 3px; min-height: 30px; min-width: 30px; }
QScrollBar::handle:hover { background: #a3a8b0; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSplitter::handle { background: #e3e5e8; width: 1px; }
QProgressBar { border: 1px solid #d3d6db; border-radius: 4px; text-align: center; background: #ffffff; }
QProgressBar::chunk { background: #c42b1c; border-radius: 3px; }
"""


def apply_light_palette(app):
    """Thème clair forcé : sinon le mode sombre de Windows rend certains textes illisibles."""
    try:
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    except Exception:
        pass
    p = QPalette()
    p.setColor(QPalette.Window, QColor("#f3f3f3"))
    p.setColor(QPalette.WindowText, QColor("#1f1f1f"))
    p.setColor(QPalette.Base, QColor("#ffffff"))
    p.setColor(QPalette.AlternateBase, QColor("#f5f5f5"))
    p.setColor(QPalette.ToolTipBase, QColor("#ffffe1"))
    p.setColor(QPalette.ToolTipText, QColor("#1f1f1f"))
    p.setColor(QPalette.Text, QColor("#1f1f1f"))
    p.setColor(QPalette.PlaceholderText, QColor("#8a8a8a"))
    p.setColor(QPalette.Button, QColor("#f7f7f7"))
    p.setColor(QPalette.ButtonText, QColor("#1f1f1f"))
    p.setColor(QPalette.BrightText, QColor("#c62828"))
    p.setColor(QPalette.Highlight, QColor("#0078d7"))
    p.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    p.setColor(QPalette.Link, QColor("#0063b1"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor("#a0a0a0"))
    app.setPalette(p)


def _safe(fn):
    try:
        fn()
    except Exception:
        pass


def main():
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("ACL")
    app.setStyle(QStyleFactory.create("Fusion"))
    dark = QSettings("ACL", "PDFStudio").value("dark", False, type=bool)
    theme.apply(app, STYLE, dark)
    icons_mod.CURRENT["color"] = theme.ICON_COLOR[dark]
    app.setWindowIcon(app_icon())
    # boutons standard (Oui, Non, Annuler…) en français
    from PySide6.QtCore import QTranslator, QLibraryInfo, QLocale
    QLocale.setDefault(QLocale(QLocale.French, QLocale.France))
    app._tr = []
    for name in ("qtbase_fr", "qt_fr"):
        tr = QTranslator(app)
        if tr.load(name, QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            app.installTranslator(tr)
            app._tr.append(tr)
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ACL.PDFStudio")
    except Exception:
        pass
    files = [os.path.abspath(a) for a in sys.argv[1:] if os.path.exists(a)]
    inst = single.Instance()
    if not inst.acquire(files):
        return   # transmis à la fenêtre déjà ouverte
    win = MainWindow()
    win.show()
    inst.listen(win.open_from_other)
    if not files and win.settings.value("restore", False, type=bool):
        sess = win.settings.value("session", [])
        files = [p for p in ([sess] if isinstance(sess, str) else sess or []) if os.path.exists(p)]
    for a in files:
        win.open_file(a)
    if not win.settings.value("guide_seen", False, type=bool):
        # premier lancement : on montre le mode d'emploi une seule fois
        win.settings.setValue("guide_seen", True)
        QTimer.singleShot(600, win.show_guide)
    if getattr(sys, "frozen", False):
        QTimer.singleShot(1500, lambda: _safe(wininteg.register))
        QTimer.singleShot(2500, lambda: _safe(updater.cleanup))
        if win.settings.value("autoupdate", True, type=bool):
            QTimer.singleShot(3000, win.check_updates)
        # revérifier toutes les 24 h si l'appli reste ouverte (l'option peut être décochée entre-temps)
        win._upd_timer = QTimer(win)
        win._upd_timer.timeout.connect(lambda: win.settings.value("autoupdate", True, type=bool)
                                       and win.check_updates())
        win._upd_timer.start(24 * 3600 * 1000)
    sys.exit(app.exec())
