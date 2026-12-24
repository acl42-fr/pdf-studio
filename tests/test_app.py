"""Tests automatiques : .venv\\Scripts\\python.exe -m unittest discover tests"""
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = tempfile.TemporaryDirectory(prefix="pdfstudio-tests-", ignore_cleanup_errors=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["APPDATA"] = TMP.name   # signatures et réglages séparés de ceux de l'utilisateur

import pymupdf  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtGui import QCloseEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
from app import core, main as M, ops, single  # noqa: E402

M.QSettings = lambda *a: QSettings(os.path.join(TMP.name, "t.ini"), QSettings.IniFormat)
app = QApplication.instance() or QApplication([])
AES = pymupdf.PDF_ENCRYPT_AES_256


def tmp(name):
    return os.path.join(TMP.name, name)


def make(name, form=0, pages=1, text="Bonjour", **kw):
    d = pymupdf.open()
    for i in range(pages):
        pg = d.new_page()
        pg.insert_text((72, 72), f"{text} {i + 1}")
        for k in range(form):
            w = pymupdf.Widget()
            w.field_name = f"c{i}_{k}"
            w.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            w.rect = pymupdf.Rect(20 + k % 10 * 50, 100 + k // 10 * 20, 65 + k % 10 * 50, 116 + k // 10 * 20)
            pg.add_widget(w)
    d.save(tmp(name), **kw)
    d.close()
    return tmp(name)


class Protection(unittest.TestCase):
    def edit(self, d):
        d.snapshot()
        d.doc[0].insert_text((72, 200), "AJOUT")

    def test_mot_de_passe_conserve(self):
        p = make("u.pdf", encryption=AES, user_pw="u", owner_pw="o", permissions=pymupdf.PDF_PERM_PRINT)
        d = core.PdfDoc(p)
        self.assertTrue(d.authenticate("u"))
        self.edit(d)
        d.save()
        for step in (d.undo, d.redo):
            self.assertTrue(step())
            self.assertFalse(d.needs_pass)
            d.save()
        r = pymupdf.open(p)
        self.assertTrue(r.needs_pass)
        self.assertTrue(r.authenticate("u"))
        self.assertIn("AJOUT", r[0].get_text())
        self.assertTrue(pymupdf.open(p).authenticate("o") & 4)

    def test_restrictions_conservees(self):
        p = make("o.pdf", encryption=AES, user_pw="", owner_pw="o", permissions=pymupdf.PDF_PERM_PRINT)
        d = core.PdfDoc(p)
        self.edit(d)
        d.undo()
        d.redo()
        d.save()
        r = pymupdf.open(p)
        self.assertFalse(r.permissions & pymupdf.PDF_PERM_MODIFY)
        self.assertIn("AJOUT", r[0].get_text())

    def test_retrait_volontaire_puis_annulation(self):
        p = make("r.pdf", encryption=AES, user_pw="u", owner_pw="o")
        d = core.PdfDoc(p)
        d.authenticate("u")
        self.edit(d)
        d.save(encryption=pymupdf.PDF_ENCRYPT_NONE)
        self.assertFalse(d.protected)
        d.undo()
        self.assertIn("Bonjour", d.doc[0].get_text())
        d.save()
        self.assertFalse(pymupdf.open(p).needs_pass)

    def test_mauvais_mot_de_passe_proprietaire(self):
        d = core.PdfDoc(make("p.pdf", encryption=AES, user_pw="u", owner_pw="o", permissions=4))
        d.authenticate("u")
        self.assertFalse(d.is_owner_password("faux") or d.is_owner_password("u"))
        self.assertTrue(d.is_owner_password("o"))
        self.assertIn("Bonjour", d.doc[0].get_text())

    def test_protection_perdue_signalee(self):
        d = core.PdfDoc(make("a4.pdf", encryption=AES, user_pw="", owner_pw="o", permissions=4))
        self.assertFalse(d.protection_lost)
        d.replace_doc(ops.to_a4(d.doc))
        self.assertTrue(d.protection_lost)
        d.undo()
        self.assertFalse(d.protection_lost)

    def test_conversion_ne_casse_pas_la_suite(self):
        for alg in (AES, pymupdf.PDF_ENCRYPT_AES_128, pymupdf.PDF_ENCRYPT_RC4_128):
            p = make(f"c{alg}.pdf", encryption=alg, user_pw="u", owner_pw="o")
            d = core.PdfDoc(p)
            d.authenticate("u")
            self.assertFalse(d.needs_pass)
            self.assertIn("Bonjour", pymupdf.open("pdf", d.plain_bytes())[0].get_text())
            self.edit(d)
            d.save()
            r = pymupdf.open(p)
            self.assertTrue(r.authenticate("u"))
            self.assertIn("AJOUT", r[0].get_text())

    def test_pdf_simple(self):
        p = make("s.pdf")
        d = core.PdfDoc(p)
        self.edit(d)
        d.save()
        self.assertFalse(d.protected or d.encrypted)
        self.assertIn("AJOUT", pymupdf.open(p)[0].get_text())


class Annulation(unittest.TestCase):
    def test_memoire_limitee(self):
        d = core.PdfDoc(make("m.pdf"))
        d.MAX_UNDO_BYTES = 1
        for _ in range(10):
            d.snapshot()
        self.assertEqual(len(d._undo), d.MIN_UNDO)
        d.MAX_UNDO_BYTES = 10 ** 9
        for _ in range(40):
            d.snapshot()
        self.assertEqual(len(d._undo), d.MAX_UNDO)


class Excel(unittest.TestCase):
    def test_nombres(self):
        nb = "\u202f"
        for s, v in {"0612345678": "0612345678", "01": "01", "06 12 34 56 78": "06 12 34 56 78", "42000": 42000,
                     "1 297,43": 1297.43, f"1{nb}297,43 €": 1297.43, "1.297,43": 1297.43, "1,297.43": 1297.43,
                     "-5,2": -5.2, "0,5": 0.5, "0": 0, "1_000": "1_000", "12-34": "12-34", "": "", "12 34": "12 34",
                     "12345678901234567890": "12345678901234567890", "12/05/2026": "12/05/2026"}.items():
            self.assertEqual(ops._num(s), v, s)
        self.assertIsNone(ops._num(None))

    def test_ecriture(self):
        from openpyxl import Workbook
        wb = Workbook()
        ops._append(wb.active, ["a\x02b", "=1+1", None, "0612345678"])
        ops._append(wb.active, ["1 297,43"])
        wb.save(tmp("t.xlsx"))
        ws = load_workbook(tmp("t.xlsx")).active
        self.assertEqual([c.value for c in ws[1]], ["ab", "=1+1", None, "0612345678"])
        self.assertEqual(ws["B1"].data_type, "s")
        self.assertEqual(ws["A2"].value, 1297.43)

    def test_conversion_complete(self):
        self.assertEqual(ops.to_xlsx(pymupdf.open(make("x.pdf")), tmp("x.xlsx")), 0)


class Fichiers(unittest.TestCase):
    def test_jamais_ecrases(self):
        doc = pymupdf.open(make("f.pdf", pages=2))
        d = tmp("sortie")
        os.makedirs(d, exist_ok=True)
        for _ in range(2):
            ops.split(doc, "Une page par fichier", 1, "", d, "f")
            ops.export_images(doc, [0], "PNG", 30, d, "f")
        self.assertEqual(sorted(os.listdir(d)), ["f_p001 (2).png", "f_p001.png", "f_p1 (2).pdf", "f_p1.pdf",
                                                 "f_p2 (2).pdf", "f_p2.pdf"])


class Fenetre(unittest.TestCase):
    def setUp(self):
        self.win = M.MainWindow()
        self.win.show()

    def tearDown(self):
        for i in range(self.win.docs.count()):
            self.win.docs.widget(i).pdf.modified = False
        self.win.close()

    def open(self, path):
        self.win.open_file(path)
        QTest.qWait(150)
        return self.win.current_view()

    def type(self, v, text):
        self.win.fill_widget(v, 0, v.page_fields(0)[0][0])
        v._inline[0].setText(text)

    def value(self, v):
        page = v.pdf.doc[0]
        return next(page.widgets()).field_value

    def test_saisie_gardee(self):
        actions = {"imprimer": lambda v: self.win.need_doc(), "zoom": lambda v: v.set_zoom(v.zoom * 1.3)}
        for name, fn in actions.items():
            v = self.open(make(f"g_{name}.pdf", form=1))
            self.type(v, name)
            fn(v)
            self.assertEqual(self.value(v), name)
            self.assertTrue(v.pdf.modified)

    def test_fermeture_demande_enregistrement(self):
        v = self.open(make("ferm.pdf", form=1))
        self.type(v, "SAISIE")
        seen, old = [], QMessageBox.exec
        QMessageBox.exec = lambda box: seen.append(box.text()) or 0
        try:
            e = QCloseEvent()
            self.win.closeEvent(e)
        finally:
            QMessageBox.exec = old
        self.assertEqual(len(seen), 1)
        self.assertFalse(e.isAccepted())
        self.assertEqual(self.value(v), "SAISIE")

    def test_ouvre_pdf_avec_mot_de_passe(self):
        p = make("mdp.pdf", encryption=AES, user_pw="u", owner_pw="o")
        rep, old = iter(["faux", "u"]), (M.QInputDialog.getText, QMessageBox.warning)
        M.QInputDialog.getText = lambda *a, **k: (next(rep), True)
        QMessageBox.warning = lambda *a: None
        try:
            v = self.open(p)
        finally:
            M.QInputDialog.getText, QMessageBox.warning = old
        self.assertIn("Bonjour", v.pdf.doc[0].get_text())

    def test_enregistrer_sans_protection_demande(self):
        p = make("prot.pdf", encryption=AES, user_pw="", owner_pw="o", permissions=4)
        v = self.open(p)
        v.pdf.replace_doc(ops.to_a4(v.pdf.doc))
        old = QMessageBox.question
        try:
            QMessageBox.question = lambda *a: QMessageBox.No
            self.assertFalse(self.win.save())
            self.assertFalse(pymupdf.open(p).permissions & pymupdf.PDF_PERM_MODIFY)
            QMessageBox.question = lambda *a: QMessageBox.Yes
            self.assertTrue(self.win.save())
            self.assertTrue(pymupdf.open(p).permissions & pymupdf.PDF_PERM_MODIFY)
        finally:
            QMessageBox.question = old

    def test_gros_formulaire_rapide(self):
        v = self.open(make("gros.pdf", form=300))
        v.widget_xref_at(0, pymupdf.Point(1, 1))
        t = time.perf_counter()
        for _ in range(20):
            v.widget_xref_at(0, pymupdf.Point(1, 1))
        self.assertLess((time.perf_counter() - t) / 20, 0.01)

    def test_champ_ajoute_puis_supprime(self):
        v = self.open(make("ch.pdf", form=1))
        self.assertEqual(len(v.page_fields(0)), 1)
        v.pdf.snapshot()
        page = v.pdf.doc[0]
        page.delete_widget(next(page.widgets()))
        self.win.after_edit(v, [0])
        self.assertEqual(len(v.page_fields(0)), 0)
        self.win.undo()
        self.assertEqual(len(v.page_fields(0)), 1)


CHILD = """
import os, sys
sys.path.insert(0, sys.argv[1])
from PySide6.QtCore import QCoreApplication
from app import single
QCoreApplication([])
sys.exit(10 if single.Instance(sys.argv[2]).acquire(sys.argv[3:], 1.0) else 20)
"""


class InstanceUnique(unittest.TestCase):
    def child(self, name, *files):
        return subprocess.Popen([sys.executable, "-c", CHILD, ROOT, name, *files])

    def wait(self, p):
        end = time.time() + 30
        while p.poll() is None and time.time() < end:
            app.processEvents()
            time.sleep(0.01)
        return p.returncode

    def test_transmission(self):
        name = f"PDFStudio-test-{os.getpid()}"
        got = []
        inst = single.Instance(name)
        self.assertTrue(inst.acquire([]))
        inst.listen(got.append)
        # plusieurs fichiers ouverts d'un coup dans l'explorateur = plusieurs lancements simultanés
        ps = [self.child(name, f"C:\\é {k}.pdf") for k in range(3)]
        self.assertEqual([self.wait(p) for p in ps], [20, 20, 20])
        self.assertEqual(sorted(got), [[f"C:\\é {k}.pdf"] for k in range(3)])

    def test_autre_fenetre_muette(self):
        name = f"PDFStudio-muet-{os.getpid()}"
        inst = single.Instance(name)
        self.assertTrue(inst.acquire([]))
        self.assertEqual(self.wait(self.child(name, "a.pdf")), 10)


if __name__ == "__main__":
    unittest.main()
