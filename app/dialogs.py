"""Boîtes de dialogue."""
import os
import glob

from PySide6.QtCore import Qt, QPointF, QRectF, QSize, Signal
from PySide6.QtGui import (QColor, QPainter, QPen, QImage, QPainterPath, QFont, QIcon, QPixmap,
                           QFontDatabase)
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLineEdit, QSpinBox,
                               QDoubleSpinBox, QComboBox, QCheckBox, QPushButton, QDialogButtonBox,
                               QColorDialog, QPlainTextEdit, QLabel, QWidget, QListWidget,
                               QListWidgetItem, QFileDialog, QTabWidget, QMessageBox, QRadioButton,
                               QButtonGroup, QGroupBox, QSlider)

from .core import data_dir
from .tools import qimage_png


class ColorButton(QPushButton):
    changed = Signal(str)

    def __init__(self, color="#000000", allow_none=False, parent=None):
        super().__init__(parent)
        self.allow_none = allow_none
        self.setFixedSize(38, 24)
        self.set_color(color)
        self.clicked.connect(self.pick)

    def set_color(self, c):
        self.color = c
        if c:
            self.setStyleSheet(f"background:{c};border:1px solid #777;border-radius:3px;")
            self.setText("")
        else:
            self.setStyleSheet("background:white;border:1px solid #777;border-radius:3px;color:#c00;")
            self.setText("∅")

    def pick(self):
        if self.allow_none:
            from PySide6.QtWidgets import QMenu
            m = QMenu(self)
            m.addAction("Aucune", lambda: (self.set_color(None), self.changed.emit("")))
            m.addAction("Choisir une couleur…", self._dialog)
            m.exec(self.mapToGlobal(self.rect().bottomLeft()))
        else:
            self._dialog()

    def _dialog(self):
        c = QColorDialog.getColor(QColor(self.color or "#ffffff"), self, "Couleur")
        if c.isValid():
            self.set_color(c.name())
            self.changed.emit(c.name())


class Form(QDialog):
    """Petit constructeur de formulaires."""

    def __init__(self, parent, title, width=420):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.lay = QVBoxLayout(self)
        self.form = QFormLayout()
        self.lay.addLayout(self.form)
        self.w = {}

    def note(self, text):
        l = QLabel(text)
        l.setWordWrap(True)
        l.setStyleSheet("color:#555;")
        self.form.addRow(l)

    def line(self, key, label, value="", password=False, placeholder=""):
        e = QLineEdit(value)
        if password:
            e.setEchoMode(QLineEdit.Password)
        e.setPlaceholderText(placeholder)
        self.form.addRow(label, e)
        self.w[key] = e
        return e

    def text(self, key, label, value=""):
        e = QPlainTextEdit(value)
        e.setMinimumHeight(90)
        self.form.addRow(label, e)
        self.w[key] = e
        return e

    def spin(self, key, label, value, lo, hi, step=1, dec=0, suffix=""):
        s = QDoubleSpinBox() if dec else QSpinBox()
        if dec:
            s.setDecimals(dec)
        s.setRange(lo, hi)
        s.setSingleStep(step)
        s.setValue(value)
        if suffix:
            s.setSuffix(suffix)
        self.form.addRow(label, s)
        self.w[key] = s
        return s

    def combo(self, key, label, items, current=None, editable=False):
        c = QComboBox()
        c.setEditable(editable)
        c.addItems(items)
        if current is not None:
            c.setCurrentText(current)
        self.form.addRow(label, c)
        self.w[key] = c
        return c

    def check(self, key, label, value=False):
        c = QCheckBox(label)
        c.setChecked(value)
        self.form.addRow(c)
        self.w[key] = c
        return c

    def color(self, key, label, value="#000000", allow_none=False):
        b = ColorButton(value, allow_none)
        self.form.addRow(label, b)
        self.w[key] = b
        return b

    def folder(self, key, label, value=""):
        h = QHBoxLayout()
        e = QLineEdit(value)
        b = QPushButton("…")
        b.setFixedWidth(30)
        b.clicked.connect(lambda: e.setText(QFileDialog.getExistingDirectory(self, label, e.text()) or e.text()))
        h.addWidget(e)
        h.addWidget(b)
        self.form.addRow(label, h)
        self.w[key] = e
        return e

    def buttons(self, ok="OK"):
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(ok)
        bb.button(QDialogButtonBox.Cancel).setText("Annuler")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.lay.addWidget(bb)

    def v(self, key):
        w = self.w[key]
        if isinstance(w, QLineEdit):
            return w.text()
        if isinstance(w, QPlainTextEdit):
            return w.toPlainText()
        if isinstance(w, (QSpinBox, QDoubleSpinBox)):
            return w.value()
        if isinstance(w, QComboBox):
            return w.currentText()
        if isinstance(w, QCheckBox):
            return w.isChecked()
        if isinstance(w, ColorButton):
            return w.color
        return None


# ------------------------------------------------------------------ texte
class TextDialog(Form):
    def __init__(self, parent, title, text="", font="Helvetica", size=12, color="#000000"):
        super().__init__(parent, title)
        self.text("text", "Texte :", text)
        self.combo("font", "Police :", ["Helvetica", "Times", "Courier"], font)
        self.spin("size", "Taille :", size, 4, 144, 1, 1)
        self.color("color", "Couleur :", color)
        self.buttons()
        self.w["text"].setFocus()

    def values(self):
        return self.v("text"), self.v("font"), self.v("size"), self.v("color")


class EditLineDialog(Form):
    FONTS = [("Helvetica", "helv"), ("Helvetica gras", "hebo"), ("Helvetica italique", "heit"),
             ("Helvetica gras italique", "hebi"), ("Times", "tiro"), ("Times gras", "tibo"),
             ("Times italique", "tiit"), ("Times gras italique", "tibi"), ("Courier", "cour"),
             ("Courier gras", "cobo")]

    def __init__(self, parent, text, orig_font, size, color, fname, orig_file=None):
        super().__init__(parent, "Modifier le texte", 620)
        self.fonts = list(self.FONTS)
        clean = orig_font.split("+", 1)[-1]
        if orig_file:
            self.fonts.insert(0, (f"Police d'origine ({clean})", "orig"))
            self.note("Le texte est réécrit avec la police d'origine, trouvée sur ce PC.")
        else:
            self.note(f"Police d'origine : {clean}, absente de ce PC : le texte est réécrit avec la "
                      "police standard la plus proche.")
        ed = QPlainTextEdit(text)
        ed.setMinimumWidth(520)
        n = max(2, min(14, len(text) // 70 + text.count("\n") + 2))
        ed.setFixedHeight(ed.fontMetrics().lineSpacing() * n + 14)
        self.w["text"] = ed
        self.form.addRow("Texte :", ed)
        self.note("Le texte revient à la ligne tout seul dans la largeur d'origine. "
                  "Entrée = nouveau paragraphe.")
        names = [n for n, _ in self.fonts]
        cur = names[0] if orig_file else next((n for n, c in self.fonts if c == fname), "Helvetica")
        self.combo("font", "Police :", names, cur)
        self.spin("size", "Taille :", size, 3, 200, 0.5, 1)
        self.color("color", "Couleur :", color)
        self.buttons("Remplacer")
        self._orig = (cur, size, color)

    def unchanged(self):
        return (self.v("font"), self.v("size"), self.v("color")) == self._orig

    def values(self):
        code = dict(self.fonts)[self.v("font")]
        return self.v("text").strip(), self.v("size"), self.v("color"), code


class AnnotDialog(Form):
    def __init__(self, parent, annot):
        import pymupdf
        from .core import rgb_to_hex
        super().__init__(parent, "Propriétés de l'annotation")
        self.annot = annot
        t = annot.type[0]
        self.is_free = t == pymupdf.PDF_ANNOT_FREE_TEXT
        cols = annot.colors or {}
        info = annot.info
        self.text("content", "Texte / commentaire :", info.get("content", ""))
        if self.is_free:
            size, color = 12.0, "#000000"
            try:
                import re
                da = annot.parent.parent.xref_get_key(annot.xref, "DA")[1]
                m = re.search(r"([\d.]+)\s+Tf", da)
                if m:
                    size = float(m.group(1))
                m = re.search(r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+rg", da)
                if m:
                    color = rgb_to_hex([float(x) for x in m.groups()])
            except Exception:
                pass
            self.spin("size", "Taille du texte :", size, 4, 144, 1, 1)
            self.color("color", "Couleur du texte :", color)
        else:
            self.color("color", "Couleur du trait :", rgb_to_hex(cols.get("stroke")) if cols.get("stroke") else "#000000")
            if t in (pymupdf.PDF_ANNOT_SQUARE, pymupdf.PDF_ANNOT_CIRCLE):
                f = cols.get("fill")
                self.color("fill", "Remplissage :", rgb_to_hex(f) if f else None, allow_none=True)
            if annot.border and "width" in annot.border and t not in (
                    pymupdf.PDF_ANNOT_HIGHLIGHT, pymupdf.PDF_ANNOT_TEXT):
                self.spin("width", "Épaisseur :", max(0.0, annot.border.get("width") or 1), 0, 20, 0.5, 1)
        self.spin("opacity", "Opacité (%) :", int(round((annot.opacity if annot.opacity >= 0 else 1) * 100)), 5, 100)
        self.line("author", "Auteur :", info.get("title", ""))
        self.buttons()

    def apply(self):
        from .core import hex_to_rgb
        a = self.annot
        a.set_info(content=self.v("content"), title=self.v("author"))
        a.set_opacity(self.v("opacity") / 100)
        if self.is_free:
            a.update(fontsize=self.v("size"), text_color=hex_to_rgb(self.v("color")))
            return
        fill = self.v("fill") if "fill" in self.w else None
        kw = {"stroke": hex_to_rgb(self.v("color"))}
        if "fill" in self.w:
            kw["fill"] = hex_to_rgb(fill) if fill else None
        a.set_colors(**kw)
        if "width" in self.w:
            a.set_border(width=self.v("width"))
        a.update()


# ------------------------------------------------------------------ signatures
def sig_dir():
    d = os.path.join(data_dir(), "signatures")
    os.makedirs(d, exist_ok=True)
    return d


def trim_image(img):
    """Recadre sur les pixels non transparents."""
    img = img.convertToFormat(QImage.Format_ARGB32)
    w, h = img.width(), img.height()
    bits = img.constBits().tobytes() if hasattr(img.constBits(), "tobytes") else bytes(img.constBits())
    bpl = img.bytesPerLine()
    x0, y0, x1, y1 = w, h, -1, -1
    for y in range(0, h):
        row = bits[y * bpl:(y + 1) * bpl]
        alphas = row[3::4]
        if any(alphas[:w]):
            y0 = min(y0, y)
            y1 = y
            # bornes horizontales
            for x in range(w):
                if alphas[x]:
                    x0 = min(x0, x)
                    break
            for x in range(w - 1, -1, -1):
                if alphas[x]:
                    x1 = max(x1, x)
                    break
    if x1 < 0:
        return img
    m = 6
    return img.copy(max(0, x0 - m), max(0, y0 - m), min(w, x1 + m + 1) - max(0, x0 - m),
                    min(h, y1 + m + 1) - max(0, y0 - m))


def remove_white(img, threshold=200):
    """Rend transparent le fond clair d'une signature scannée."""
    img = img.convertToFormat(QImage.Format_ARGB32)
    if img.width() > 1400:
        img = img.scaledToWidth(1400, Qt.SmoothTransformation)
    w, h = img.width(), img.height()
    data = bytearray(img.constBits().tobytes() if hasattr(img.constBits(), "tobytes") else bytes(img.constBits()))
    for i in range(0, len(data), 4):
        b, g, r = data[i], data[i + 1], data[i + 2]
        lum = (r * 299 + g * 587 + b * 114) // 1000
        if lum >= threshold:
            data[i + 3] = 0
        else:
            # bord adouci
            data[i + 3] = min(255, int((threshold - lum) * 255 / max(1, threshold - 60))) if lum > 60 else 255
    out = QImage(bytes(data), w, h, img.bytesPerLine(), QImage.Format_ARGB32).copy()
    return out


class SignaturePad(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(560, 200)
        self.strokes = []
        self.color = QColor("#0d2a8a")
        self.width = 3.0
        self.setCursor(Qt.CrossCursor)
        self.setStyleSheet("background:white;")
        self.setAttribute(Qt.WA_StyledBackground, True)

    def clear(self):
        self.strokes = []
        self.update()

    def mousePressEvent(self, e):
        self.strokes.append([e.position()])
        self.update()

    def mouseMoveEvent(self, e):
        if self.strokes and e.buttons() & Qt.LeftButton:
            self.strokes[-1].append(e.position())
            self.update()

    def _paint(self, p, scale=1.0):
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(self.color, self.width * scale, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        for s in self.strokes:
            if len(s) == 1:
                p.drawPoint(s[0] * scale)
                continue
            path = QPainterPath(s[0] * scale)
            for a, b in zip(s, s[1:]):
                mid = (a + b) / 2
                path.quadTo(a * scale, mid * scale)
            path.lineTo(s[-1] * scale)
            p.drawPath(path)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.white)
        p.setPen(QPen(QColor("#ccc"), 1, Qt.DashLine))
        y = int(self.height() * 0.75)
        p.drawLine(20, y, self.width_px() - 20, y)
        p.setPen(QColor("#aaa"))
        p.drawText(24, y + 18, "Signe au-dessus de la ligne")
        self._paint(p)
        p.end()

    def width_px(self):
        return self.rect().width()

    def image(self):
        if not self.strokes:
            return None
        s = 3.0
        img = QImage(int(self.rect().width() * s), int(self.rect().height() * s), QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        self._paint(p, s)
        p.end()
        return trim_image(img)


SCRIPT_FONTS = ["Segoe Script", "Lucida Handwriting", "Ink Free", "Brush Script MT", "Freestyle Script",
                "Mistral", "Vladimir Script", "Edwardian Script ITC", "Kunstler Script", "Segoe Print"]


class SignatureDialog(QDialog):
    """Gestion des signatures : dessiner, taper, importer, choisir."""

    def __init__(self, parent, initials=False):
        super().__init__(parent)
        self.setWindowTitle("Signatures et initiales")
        self.resize(720, 520)
        self.chosen = None
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Mes signatures enregistrées</b> (double-clic pour signer)"))
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(200, 80))
        self.list.setGridSize(QSize(220, 110))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMaximumHeight(140)
        self.list.itemDoubleClicked.connect(self.use)
        lay.addWidget(self.list)
        hb = QHBoxLayout()
        bdel = QPushButton("Supprimer la sélection")
        bdel.clicked.connect(self.delete)
        hb.addStretch()
        hb.addWidget(bdel)
        lay.addLayout(hb)

        lay.addWidget(QLabel("<b>Créer une nouvelle signature</b>"))
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)

        # dessiner
        w1 = QWidget()
        v1 = QVBoxLayout(w1)
        self.pad = SignaturePad()
        v1.addWidget(self.pad)
        h1 = QHBoxLayout()
        self.pcolor = ColorButton("#0d2a8a")
        self.pcolor.changed.connect(lambda c: (setattr(self.pad, "color", QColor(c)), self.pad.update()))
        self.pwidth = QSlider(Qt.Horizontal)
        self.pwidth.setRange(1, 10)
        self.pwidth.setValue(3)
        self.pwidth.setFixedWidth(120)
        self.pwidth.valueChanged.connect(lambda v: (setattr(self.pad, "width", float(v)), self.pad.update()))
        bclr = QPushButton("Effacer")
        bclr.clicked.connect(self.pad.clear)
        h1.addWidget(QLabel("Couleur"))
        h1.addWidget(self.pcolor)
        h1.addWidget(QLabel("Épaisseur"))
        h1.addWidget(self.pwidth)
        h1.addStretch()
        h1.addWidget(bclr)
        v1.addLayout(h1)
        self.tabs.addTab(w1, "Dessiner")

        # taper
        w2 = QWidget()
        v2 = QVBoxLayout(w2)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Ton nom (ex. Cédric Legat)")
        v2.addWidget(self.name)
        fams = set(QFontDatabase.families())
        self.fonts = QListWidget()
        for f in SCRIPT_FONTS:
            if f in fams:
                it = QListWidgetItem(f)
                it.setData(Qt.UserRole, f)
                self.fonts.addItem(it)
        self.fonts.setCurrentRow(0)
        self.name.textChanged.connect(self._preview_fonts)
        v2.addWidget(self.fonts)
        h2 = QHBoxLayout()
        self.tcolor = ColorButton("#0d2a8a")
        h2.addWidget(QLabel("Couleur"))
        h2.addWidget(self.tcolor)
        h2.addStretch()
        v2.addLayout(h2)
        self.tabs.addTab(w2, "Taper")

        # importer
        w3 = QWidget()
        v3 = QVBoxLayout(w3)
        v3.addWidget(QLabel("Importe une photo ou un scan de ta signature sur fond blanc.\n"
                            "Le fond est rendu transparent automatiquement."))
        bimp = QPushButton("Choisir une image…")
        bimp.clicked.connect(self.import_image)
        v3.addWidget(bimp)
        self.thr = QSlider(Qt.Horizontal)
        self.thr.setRange(120, 245)
        self.thr.setValue(200)
        self.thr.valueChanged.connect(self._reprocess)
        v3.addWidget(QLabel("Seuil de suppression du fond :"))
        v3.addWidget(self.thr)
        self.imp_prev = QLabel()
        self.imp_prev.setAlignment(Qt.AlignCenter)
        self.imp_prev.setMinimumHeight(120)
        self.imp_prev.setStyleSheet("background:repeating-linear-gradient(45deg,#eee,#eee 6px,#fff 6px,#fff 12px);"
                                    "border:1px solid #ccc;")
        v3.addWidget(self.imp_prev)
        v3.addStretch()
        self._imp_src = None
        self._imp_img = None
        self.tabs.addTab(w3, "Importer une image")

        hb2 = QHBoxLayout()
        self.save_cb = QCheckBox("Enregistrer pour la prochaine fois")
        self.save_cb.setChecked(True)
        hb2.addWidget(self.save_cb)
        hb2.addStretch()
        bnew = QPushButton("Utiliser la nouvelle signature")
        bnew.setDefault(True)
        bnew.clicked.connect(self.create)
        bc = QPushButton("Fermer")
        bc.clicked.connect(self.reject)
        hb2.addWidget(bnew)
        hb2.addWidget(bc)
        lay.addLayout(hb2)
        self.load()
        if self.list.count():
            self.list.setCurrentRow(0)

    def _preview_fonts(self, txt):
        for i in range(self.fonts.count()):
            it = self.fonts.item(i)
            f = QFont(it.data(Qt.UserRole), 20)
            it.setFont(f)
            it.setText(txt or it.data(Qt.UserRole))

    def load(self):
        self.list.clear()
        for fn in sorted(glob.glob(os.path.join(sig_dir(), "*.png")), key=os.path.getmtime, reverse=True):
            it = QListWidgetItem(QIcon(QPixmap(fn)), "")
            it.setData(Qt.UserRole, fn)
            self.list.addItem(it)

    def delete(self):
        it = self.list.currentItem()
        if it and QMessageBox.question(self, "Supprimer", "Supprimer cette signature ?") == QMessageBox.Yes:
            os.remove(it.data(Qt.UserRole))
            self.load()

    def use(self, it=None):
        it = it or self.list.currentItem()
        if not it:
            return
        with open(it.data(Qt.UserRole), "rb") as f:
            self.chosen = f.read()
        self.accept()

    def import_image(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Image de signature", os.path.expanduser("~"),
                                            "Images (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
        if not fn:
            return
        self._imp_src = QImage(fn)
        self._reprocess()

    def _reprocess(self):
        if self._imp_src is None or self._imp_src.isNull():
            return
        src = self._imp_src
        if src.hasAlphaChannel() and self.thr.value() == 200 and self._has_transparency(src):
            img = src.convertToFormat(QImage.Format_ARGB32)
        else:
            img = remove_white(src, self.thr.value())
        self._imp_img = trim_image(img)
        self.imp_prev.setPixmap(QPixmap.fromImage(self._imp_img).scaled(500, 140, Qt.KeepAspectRatio,
                                                                         Qt.SmoothTransformation))

    @staticmethod
    def _has_transparency(img):
        img = img.convertToFormat(QImage.Format_ARGB32)
        return any(QColor(img.pixel(x, y)).alpha() < 255 for x in (0, img.width() - 1) for y in (0, img.height() - 1))

    def typed_image(self):
        txt = self.name.text().strip()
        it = self.fonts.currentItem()
        if not txt or not it:
            return None
        f = QFont(it.data(Qt.UserRole), 96)
        from PySide6.QtGui import QFontMetrics
        fm = QFontMetrics(f)
        w = fm.horizontalAdvance(txt) + 80
        h = fm.height() + 60
        img = QImage(w, h, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setFont(f)
        p.setPen(QColor(self.tcolor.color))
        p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, txt)
        p.end()
        return trim_image(img)

    def create(self):
        tab = self.tabs.currentIndex()
        img = [self.pad.image, self.typed_image, lambda: self._imp_img][tab]()
        if img is None or img.isNull():
            QMessageBox.information(self, "Signature", "Crée d'abord une signature (dessin, texte ou image).")
            return
        png = qimage_png(img)
        if self.save_cb.isChecked():
            import time
            with open(os.path.join(sig_dir(), f"sig_{int(time.time() * 1000)}.png"), "wb") as f:
                f.write(png)
        self.chosen = png
        self.accept()


# ------------------------------------------------------------------ pages / document
class WatermarkDialog(Form):
    def __init__(self, parent, npages):
        super().__init__(parent, "Filigrane")
        self.line("text", "Texte :", "CONFIDENTIEL")
        self.spin("size", "Taille :", 60, 8, 300)
        self.color("color", "Couleur :", "#c62828")
        self.spin("opacity", "Opacité (%) :", 20, 3, 100)
        self.spin("angle", "Angle (°) :", 45, -180, 180)
        self.line("pages", "Pages :", f"1-{npages}")
        self.check("below", "Derrière le contenu", False)
        self.buttons("Appliquer")


class HeaderFooterDialog(Form):
    POS = ["Bas centre", "Bas droite", "Bas gauche", "Haut centre", "Haut droite", "Haut gauche"]

    def __init__(self, parent, npages):
        super().__init__(parent, "Numéros de page / en-tête / pied de page", 480)
        self.note("Variables : {n} = numéro, {total} = nombre de pages, {date} = date du jour, "
                  "{fichier} = nom du fichier.")
        self.line("fmt", "Texte :", "Page {n} / {total}")
        self.combo("pos", "Position :", self.POS)
        self.spin("size", "Taille :", 10, 5, 48)
        self.color("color", "Couleur :", "#333333")
        self.combo("font", "Police :", ["Helvetica", "Times", "Courier"])
        self.spin("start", "Premier numéro :", 1, 0, 99999)
        self.spin("margin", "Marge (pt) :", 24, 4, 200)
        self.line("pages", "Pages :", f"1-{npages}")
        self.buttons("Appliquer")


class SplitDialog(Form):
    def __init__(self, parent, npages, folder):
        super().__init__(parent, "Fractionner le PDF", 480)
        self.combo("mode", "Mode :", ["Une page par fichier", "Toutes les N pages",
                                      "Selon des plages", "Selon les signets (niveau 1)"])
        self.spin("n", "N pages :", 2, 1, max(1, npages))
        self.line("ranges", "Plages :", "", placeholder="ex. 1-3, 4-7, 8-")
        self.folder("folder", "Dossier :", folder)
        self.buttons("Fractionner")


class CompressDialog(Form):
    def __init__(self, parent):
        super().__init__(parent, "Réduire la taille du PDF")
        self.combo("level", "Niveau :", ["Léger (images 200 dpi)", "Moyen (images 150 dpi)",
                                         "Fort (images 100 dpi)", "Maximal (images 72 dpi)"],
                   "Moyen (images 150 dpi)")
        self.spin("quality", "Qualité JPEG :", 75, 20, 95)
        self.check("meta", "Supprimer métadonnées XML, miniatures et fichiers joints", False)
        self.buttons("Compresser")


class SecurityDialog(Form):
    def __init__(self, parent):
        super().__init__(parent, "Protéger le PDF", 480)
        self.note("<b>Empêcher la modification</b> — le PDF s'ouvre librement, mais les droits ci-dessous "
                  "ne peuvent être changés qu'avec ce mot de passe (chiffrement AES-256).")
        self.line("owner", "Mot de passe de protection :", password=True)
        self.line("owner2", "Confirmer :", password=True)
        self.check("modify", "Autoriser la modification du contenu et des pages", False)
        self.check("annot", "Autoriser les commentaires", False)
        self.check("form", "Autoriser le remplissage des formulaires et la signature", True)
        self.check("print", "Autoriser l'impression", True)
        self.check("copy", "Autoriser la copie du texte", True)
        self.note("<b>Mot de passe d'ouverture</b> (facultatif) — à laisser vide pour que tout le monde "
                  "puisse lire le document.")
        self.line("user", "Mot de passe d'ouverture :", password=True)
        self.line("user2", "Confirmer :", password=True)
        self.note("<i>Ces restrictions sont respectées par Acrobat, Edge, Chrome et la plupart des logiciels, "
                  "mais certains outils peuvent les ignorer.</i>")
        self.buttons("Protéger et enregistrer")

    def accept(self):
        if not self.v("owner"):
            QMessageBox.warning(self, "Mot de passe", "Saisis le mot de passe de protection.")
            return
        if self.v("owner") != self.v("owner2") or self.v("user") != self.v("user2"):
            QMessageBox.warning(self, "Mot de passe", "Les mots de passe et leurs confirmations ne correspondent pas.")
            return
        if self.v("user") and self.v("user") == self.v("owner"):
            QMessageBox.warning(self, "Mot de passe", "Le mot de passe d'ouverture doit être différent du mot "
                                "de passe de protection, sinon il donnerait tous les droits.")
            return
        super().accept()


class MetadataDialog(Form):
    KEYS = [("title", "Titre"), ("author", "Auteur"), ("subject", "Sujet"), ("keywords", "Mots-clés"),
            ("creator", "Application"), ("producer", "Producteur")]

    def __init__(self, parent, meta, info_text):
        super().__init__(parent, "Propriétés du document", 520)
        for k, lbl in self.KEYS:
            self.line(k, lbl + " :", meta.get(k) or "")
        self.note(info_text)
        self.buttons("Enregistrer")

    def values(self):
        return {k: self.v(k) for k, _ in self.KEYS}


class ImagesDialog(Form):
    def __init__(self, parent, npages, folder):
        super().__init__(parent, "Exporter en images")
        self.combo("fmt", "Format :", ["PNG", "JPEG", "TIFF"])
        self.spin("dpi", "Résolution (dpi) :", 150, 36, 600)
        self.line("pages", "Pages :", f"1-{npages}")
        self.folder("folder", "Dossier :", folder)
        self.buttons("Exporter")


class BlankPageDialog(Form):
    SIZES = {"A4 portrait": (595, 842), "A4 paysage": (842, 595), "A3 portrait": (842, 1191),
             "A5 portrait": (420, 595), "Lettre US": (612, 792), "Comme la page courante": None}

    def __init__(self, parent):
        super().__init__(parent, "Insérer des pages vierges")
        self.combo("size", "Format :", list(self.SIZES), "Comme la page courante")
        self.spin("count", "Nombre :", 1, 1, 500)
        self.combo("where", "Position :", ["Après la page courante", "Avant la page courante",
                                           "À la fin du document"])
        self.buttons("Insérer")


class OcrDialog(Form):
    def __init__(self, parent, npages):
        super().__init__(parent, "Reconnaissance de texte (OCR)", 460)
        self.note("Rend le texte des pages scannées sélectionnable et recherchable. "
                  "Les pages concernées sont recomposées (image + texte invisible).")
        self.combo("lang", "Langue :", ["Français", "Anglais", "Français + Anglais"], "Français")
        self.spin("dpi", "Résolution (dpi) :", 300, 150, 600)
        self.line("pages", "Pages :", f"1-{npages}")
        self.check("skip", "Ignorer les pages qui contiennent déjà du texte", True)
        self.buttons("Lancer l'OCR")

    def lang(self):
        return {"Français": "fra", "Anglais": "eng", "Français + Anglais": "fra+eng"}[self.v("lang")]


class ToPdfDialog(QDialog):
    """Convertir des fichiers (images, Office, texte…) en PDF."""

    def __init__(self, parent, start_dir):
        super().__init__(parent)
        self.setWindowTitle("Créer un PDF à partir de fichiers")
        self.resize(620, 420)
        self.start_dir = start_dir
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Fichiers à convertir (dans l'ordre) : images, Word, Excel, PowerPoint, "
                             "OpenOffice, texte, HTML, RTF, EPUB, XPS…"))
        self.list = QListWidget()
        self.list.setDragDropMode(QListWidget.InternalMove)
        lay.addWidget(self.list)
        hb = QHBoxLayout()
        for txt, fn in (("Ajouter…", self.add), ("Retirer", self.remove), ("Monter", lambda: self.mv(-1)),
                        ("Descendre", lambda: self.mv(1))):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            hb.addWidget(b)
        hb.addStretch()
        lay.addLayout(hb)
        self.combine = QCheckBox("Combiner en un seul PDF")
        self.combine.setChecked(True)
        lay.addWidget(self.combine)
        self.a4 = QCheckBox("Images : mettre chaque image sur une page A4")
        lay.addWidget(self.a4)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Convertir")
        bb.button(QDialogButtonBox.Cancel).setText("Annuler")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def add(self, files=None):
        if not files:
            files, _ = QFileDialog.getOpenFileNames(self, "Fichiers", self.start_dir, "Tous les fichiers (*.*)")
        for f in files:
            it = QListWidgetItem(os.path.basename(f))
            it.setData(Qt.UserRole, f)
            it.setToolTip(f)
            self.list.addItem(it)

    def remove(self):
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))

    def mv(self, d):
        r = self.list.currentRow()
        if r < 0 or not 0 <= r + d < self.list.count():
            return
        it = self.list.takeItem(r)
        self.list.insertItem(r + d, it)
        self.list.setCurrentRow(r + d)

    def files(self):
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]


class MergeDialog(ToPdfDialog):
    def __init__(self, parent, start_dir, current=None):
        super().__init__(parent, start_dir)
        self.setWindowTitle("Fusionner des PDF")
        self.combine.hide()
        self.a4.hide()
        self.findChild(QLabel).setText("PDF à fusionner (glisser pour réordonner) :")
        if current:
            self.add([current])

    def add(self, files=None):
        if not files:
            files, _ = QFileDialog.getOpenFileNames(self, "PDF", self.start_dir,
                                                    "Documents (*.pdf *.png *.jpg *.jpeg *.tif *.tiff *.xps *.epub)")
        super().add(files)


class PrintDialog(Form):
    """Impression : remplace la boîte Windows, qui ne montre pas le recto verso."""
    DUPLEX = [("Non (recto seul)", "none"), ("Oui, reliure bord long (classique)", "long"),
              ("Oui, reliure bord court (bloc-notes)", "short")]

    def __init__(self, parent, npages, current, settings):
        from PySide6.QtPrintSupport import QPrinterInfo
        super().__init__(parent, "Imprimer", 460)
        self.infos = {p.printerName(): p for p in QPrinterInfo.availablePrinters()}
        default = QPrinterInfo.defaultPrinter().printerName()
        last = settings.value("print_printer", default)
        self.combo("printer", "Imprimante :", list(self.infos), last if last in self.infos else default)
        self.duplex_info = QLabel()
        self.duplex_info.setStyleSheet("color:#6b6f75;")
        self.form.addRow("", self.duplex_info)
        self.combo("pages", "Pages :", ["Toutes", "Page courante", "Pages choisies"])
        self.line("range", "Pages choisies :", f"1-{npages}", placeholder="ex. 1-3, 5")
        self.w["range"].setEnabled(False)
        self.w["pages"].currentTextChanged.connect(lambda t: self.w["range"].setEnabled(t == "Pages choisies"))
        self.spin("copies", "Copies :", 1, 1, 999)
        self.combo("duplex", "Recto verso :", [n for n, _ in self.DUPLEX])
        self.combo("color", "Couleur :", ["Couleur", "Noir et blanc"], settings.value("print_color", "Couleur"))
        self.combo("fit", "Mise à l'échelle :", ["Adapter à la feuille", "Taille réelle"])
        self.check("rotate", "Tourner les pages paysage pour remplir la feuille", True)
        self._duplex_pref = settings.value("print_duplex", "none")
        self.w["printer"].currentTextChanged.connect(self._printer_changed)
        self._printer_changed(self.v("printer"))
        self.buttons("Imprimer")
        self.npages, self.current = npages, current

    def _printer_changed(self, name):
        from PySide6.QtGui import QPageLayout  # noqa: F401  (import Qt déjà chargé)
        from PySide6.QtPrintSupport import QPrinter
        info = self.infos.get(name)
        modes = info.supportedDuplexModes() if info else []
        ok = any(m in modes for m in (QPrinter.DuplexLongSide, QPrinter.DuplexShortSide, QPrinter.DuplexAuto))
        c = self.w["duplex"]
        for i in (1, 2):
            c.model().item(i).setEnabled(ok)
        if not ok:
            c.setCurrentIndex(0)
        else:
            codes = [k for _, k in self.DUPLEX]
            c.setCurrentIndex(codes.index(self._duplex_pref) if self._duplex_pref in codes else 0)
        self.duplex_info.setText("Recto verso automatique disponible." if ok
                                 else "Cette imprimante ne gère pas le recto verso automatique.")

    def duplex(self):
        return dict(self.DUPLEX)[self.v("duplex")]

    def pages(self):
        from .core import parse_ranges
        mode = self.v("pages")
        if mode == "Page courante":
            return [self.current]
        if mode == "Pages choisies":
            return parse_ranges(self.v("range"), self.npages)
        return list(range(self.npages))
