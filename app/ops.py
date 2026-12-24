"""Opérations sur les documents et conversions (sans interface)."""
import datetime
import os
import re
import shutil
import subprocess
import tempfile

import pymupdf

from .core import hex_to_rgb

OFFICE_EXT = {".doc", ".docx", ".odt", ".rtf", ".xls", ".xlsx", ".ods", ".csv", ".ppt", ".pptx",
              ".odp", ".html", ".htm", ".wpd", ".pub", ".vsd", ".vsdx", ".dot", ".dotx", ".xlsm"}
NATIVE_EXT = {".pdf", ".xps", ".oxps", ".epub", ".fb2", ".cbz", ".mobi", ".svg", ".txt"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp", ".jxr", ".pnm", ".pbm"}


class Cancelled(Exception):
    pass


def _tick(progress, i, n, msg=""):
    if progress and progress(i, n, msg) is False:
        raise Cancelled()


def free_path(path):
    """Chemin libre : « nom (2).pdf » si le fichier existe déjà, pour ne jamais écraser."""
    base, ext = os.path.splitext(path)
    k = 2
    while os.path.exists(path):
        path = f"{base} ({k}){ext}"
        k += 1
    return path


# ------------------------------------------------------------------ marquage des pages
def watermark(doc, pages, text, size, color, opacity, angle, below):
    font = pymupdf.Font("helv")
    for i in pages:
        page = doc[i]
        r = page.rect  # page affichée
        tw = font.text_length(text, fontsize=size)
        center = pymupdf.Point(r.width / 2, r.height / 2) * page.derotation_matrix
        start = pymupdf.Point(center.x - tw / 2, center.y + size * 0.35)
        page.insert_text(start, text, fontname="helv", fontsize=size, color=hex_to_rgb(color),
                         fill_opacity=opacity / 100, stroke_opacity=opacity / 100,
                         morph=(center, pymupdf.Matrix(angle + page.rotation)), overlay=not below)


def header_footer(doc, pages, fmt, pos, size, color, font, start, margin, filename):
    fname = {"Helvetica": "helv", "Times": "tiro", "Courier": "cour"}[font]
    fnt = pymupdf.Font(fname)
    total = len(pages)
    today = datetime.date.today().strftime("%d/%m/%Y")
    for k, i in enumerate(pages):
        page = doc[i]
        txt = (fmt.replace("{n}", str(start + k)).replace("{total}", str(total + start - 1))
               .replace("{date}", today).replace("{fichier}", filename))
        r = page.rect
        tw = fnt.text_length(txt, fontsize=size)
        x = {"centre": (r.width - tw) / 2, "droite": r.width - margin - tw, "gauche": margin}[pos.split()[1]]
        y = margin + size if pos.startswith("Haut") else r.height - margin
        p = pymupdf.Point(x, y) * page.derotation_matrix
        page.insert_text(p, txt, fontname=fname, fontsize=size, color=hex_to_rgb(color),
                         rotate=page.rotation)


def insert_blank(doc, at, count, size):
    for k in range(count):
        doc.new_page(pno=at + k, width=size[0], height=size[1])


def to_a4(doc):
    out = pymupdf.open()
    for page in doc:
        r = page.rect
        w, h = (842, 595) if r.width > r.height else (595, 842)
        np_ = out.new_page(width=w, height=h)
        np_.show_pdf_page(np_.rect, doc, page.number, keep_proportion=True)
    return out


# ------------------------------------------------------------------ fichiers
def merge(files, progress=None):
    out = pymupdf.open()
    for k, f in enumerate(files):
        _tick(progress, k, len(files), os.path.basename(f))
        ext = os.path.splitext(f)[1].lower()
        src = pymupdf.open(f)
        if not src.is_pdf:
            src = pymupdf.open("pdf", src.convert_to_pdf())
        if src.is_encrypted:
            raise ValueError(f"{os.path.basename(f)} est protégé par mot de passe.")
        out.insert_pdf(src)
        src.close()
    return out


def split(doc, mode, n, ranges, folder, base, progress=None):
    from .core import parse_ranges
    N = doc.page_count
    groups = []
    if mode.startswith("Une page"):
        groups = [([i], f"{base}_p{i + 1}") for i in range(N)]
    elif mode.startswith("Toutes"):
        for a in range(0, N, n):
            b = min(N, a + n)
            groups.append((list(range(a, b)), f"{base}_p{a + 1}-{b}"))
    elif mode.startswith("Selon des plages"):
        for k, part in enumerate([p for p in ranges.split(",") if p.strip()]):
            idx = parse_ranges(part, N)
            groups.append((idx, f"{base}_{k + 1}_p{part.strip()}"))
    else:
        toc = [t for t in doc.get_toc() if t[0] == 1]
        if not toc:
            raise ValueError("Le document n'a pas de signets de niveau 1.")
        for k, t in enumerate(toc):
            a = max(0, t[2] - 1)
            b = (toc[k + 1][2] - 1) if k + 1 < len(toc) else N
            safe = "".join(c for c in t[1] if c not in '\\/:*?"<>|').strip()[:60] or f"partie_{k + 1}"
            groups.append((list(range(a, max(a + 1, b))), f"{k + 1:02d}_{safe}"))
    outs = []
    for k, (idx, name) in enumerate(groups):
        _tick(progress, k, len(groups), name)
        o = pymupdf.open()
        for i in idx:
            o.insert_pdf(doc, from_page=i, to_page=i)
        path = free_path(os.path.join(folder, name + ".pdf"))
        o.save(path, garbage=3, deflate=True)
        o.close()
        outs.append(path)
    return outs


def compress(doc, dpi, quality, strip):
    try:
        doc.rewrite_images(dpi_threshold=dpi + 20, dpi_target=dpi, quality=quality, lossy=True,
                           lossless=True, bitonal=False, color=True, gray=True, set_to_gray=False)
    except TypeError:
        doc.rewrite_images(dpi_threshold=dpi + 20, dpi_target=dpi, quality=quality)
    try:
        doc.subset_fonts()
    except Exception:
        pass
    if strip:
        try:
            doc.scrub(attached_files=True, clean_pages=True, embedded_files=True, hidden_text=False,
                      javascript=True, metadata=False, redactions=False, redact_images=0,
                      remove_links=False, reset_fields=False, reset_responses=False, thumbnails=True,
                      xml_metadata=True)
        except Exception:
            pass


def export_images(doc, pages, fmt, dpi, folder, base, progress=None):
    ext = {"PNG": "png", "JPEG": "jpg", "TIFF": "tif"}[fmt]
    outs = []
    for k, i in enumerate(pages):
        _tick(progress, k, len(pages), f"page {i + 1}")
        pix = doc[i].get_pixmap(dpi=dpi, alpha=False)
        path = free_path(os.path.join(folder, f"{base}_p{i + 1:03d}.{ext}"))
        if ext == "jpg":
            pix.save(path, jpg_quality=90)
        elif ext == "tif":
            _save_tif(pix, path)
        else:
            pix.save(path)
        outs.append(path)
    return outs


def _save_tif(pix, path):
    from PySide6.QtGui import QImage
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
    img.save(path, "TIFF")


# ------------------------------------------------------------------ conversions depuis PDF
def to_docx(pdf_bytes, out, pages=None, progress=None):
    from pdf2docx import Converter
    tmp = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
    tmp.write(pdf_bytes)
    tmp.close()
    try:
        _tick(progress, 0, 2, "Analyse de la mise en page…")
        cv = Converter(tmp.name)
        cv.convert(out, pages=pages)
        cv.close()
        _tick(progress, 2, 2, "")
    finally:
        os.remove(tmp.name)


def to_xlsx(doc, out, progress=None):
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    wb.remove(wb.active)
    found = 0
    from .scantable import is_scan, page_rows
    for i, page in enumerate(doc):
        _tick(progress, i, doc.page_count, f"page {i + 1}")
        if is_scan(page):
            # page scannée : OCR et reconstitution des cellules d'après les traits du tableau
            _tick(progress, i, doc.page_count, f"page {i + 1} : lecture du scan (OCR)…")
            rows = page_rows(page)
            if rows:
                found += 1
                ws = wb.create_sheet(f"Page {i + 1}")
                for row in rows:
                    _append(ws, row)
                _fit_columns(ws)
            continue
        try:
            tabs = page.find_tables()
        except Exception:
            tabs = None
        for k, t in enumerate(tabs.tables if tabs else []):
            data = t.extract()
            if not data:
                continue
            found += 1
            ws = wb.create_sheet(f"P{i + 1}-T{k + 1}")
            for row in data:
                _append(ws, row)
            for c in range(1, len(data[0]) + 1):
                ws.column_dimensions[get_column_letter(c)].width = 18
    if not found:
        # pas de tableau détecté : texte ligne par ligne, colonnes séparées par les grands espaces
        ws = wb.create_sheet("Texte")
        for i, page in enumerate(doc):
            for line in _lines_as_columns(page):
                _append(ws, line)
            ws.append([])
    wb.save(out)
    return found


def _fit_columns(ws):
    from openpyxl.utils import get_column_letter
    widths = {}
    for row in ws.iter_rows():
        for c in row:
            if c.value is not None:
                widths[c.column] = max(widths.get(c.column, 0), len(str(c.value)))
    for col, n in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = min(60, max(8, n + 2))


def _append(ws, row):
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    vals = [ILLEGAL_CHARACTERS_RE.sub("", v) if isinstance(v, str) else v for v in map(_num, row)]
    ws.append(vals or [None])
    for c, v in enumerate(vals, 1):
        if isinstance(v, str) and v.startswith("="):
            ws.cell(ws.max_row, c).data_type = "s"   # du texte, pas une formule


def _num(v):
    """Nombre si la valeur en est un sans ambiguïté, sinon texte (téléphone, code postal, référence…)."""
    if v is None:
        return None
    s = str(v).strip()
    t = re.sub(r"[\u202f\u2009\xa0]", " ", s).replace("€", "").strip()
    if " " in t:
        # espaces admis seulement comme séparateurs de milliers
        if not re.fullmatch(r"-? ?\d{1,3}( \d{3})+([.,]\d+)?|- \d+([.,]\d+)?", t):
            return s
        t = t.replace(" ", "")
    if "," in t and "." in t:
        # le dernier signe est la décimale : 1.297,43 ou 1,297.43
        t = t.replace(".", "") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    t = t.replace(",", ".")
    if not re.fullmatch(r"-?(0|[1-9]\d{0,14})(\.\d+)?", t):
        return s
    return float(t) if "." in t else int(t)


def _lines_as_columns(page):
    words = page.get_text("words", sort=True)
    rows = {}
    for w in words:
        key = round((w[1] + w[3]) / 2 / 3)
        rows.setdefault(key, []).append(w)
    out = []
    for key in sorted(rows):
        ws = sorted(rows[key], key=lambda w: w[0])
        cells, cur, last_x = [], [], None
        for w in ws:
            if last_x is not None and w[0] - last_x > 12:
                cells.append(" ".join(cur))
                cur = []
            cur.append(w[4])
            last_x = w[2]
        cells.append(" ".join(cur))
        out.append(cells)
    return out


def to_pptx(doc, out, progress=None):
    from pptx import Presentation
    from pptx.util import Emu
    prs = Presentation()
    r = doc[0].rect
    prs.slide_width = Emu(int(r.width * 12700))
    prs.slide_height = Emu(int(r.height * 12700))
    blank = prs.slide_layouts[6]
    tmpd = tempfile.mkdtemp()
    try:
        for i, page in enumerate(doc):
            _tick(progress, i, doc.page_count, f"page {i + 1}")
            s = prs.slides.add_slide(blank)
            p = os.path.join(tmpd, f"{i}.png")
            page.get_pixmap(dpi=150).save(p)
            s.shapes.add_picture(p, 0, 0, prs.slide_width, prs.slide_height)
            txt = page.get_text().strip()
            if txt:
                s.notes_slide.notes_text_frame.text = txt
        prs.save(out)
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)


def to_text(doc, out):
    with open(out, "w", encoding="utf-8") as f:
        for i, page in enumerate(doc):
            f.write(page.get_text(sort=True))
            f.write("\n\f")


def to_html(doc, out):
    parts = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>%s</title></head><body>"
             % (doc.metadata.get("title") or "")]
    for page in doc:
        parts.append(page.get_text("xhtml"))
        parts.append("<hr>")
    parts.append("</body></html>")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))


def to_markdown(doc, out):
    try:
        import pymupdf4llm
        md = pymupdf4llm.to_markdown(doc)
    except Exception:
        md = "\n\n".join(p.get_text(sort=True) for p in doc)
    with open(out, "w", encoding="utf-8") as f:
        f.write(md)


# ------------------------------------------------------------------ conversions vers PDF
def find_soffice():
    for p in (r"C:\Program Files\LibreOffice\program\soffice.exe",
              r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"):
        if os.path.exists(p):
            return p
    return shutil.which("soffice")


def office_to_pdf(path):
    soffice = find_soffice()
    if not soffice:
        raise RuntimeError("LibreOffice n'est pas installé : il est nécessaire pour convertir les "
                           "documents Office. Installe-le depuis https://fr.libreoffice.org/")
    outdir = tempfile.mkdtemp()
    prof = "file:///" + tempfile.mkdtemp().replace("\\", "/")
    cmd = [soffice, f"-env:UserInstallation={prof}", "--headless", "--norestore",
           "--convert-to", "pdf", "--outdir", outdir, path]
    subprocess.run(cmd, capture_output=True, timeout=300,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out = os.path.join(outdir, os.path.splitext(os.path.basename(path))[0] + ".pdf")
    if not os.path.exists(out):
        raise RuntimeError(f"Échec de conversion de {os.path.basename(path)}.")
    with open(out, "rb") as f:
        data = f.read()
    shutil.rmtree(outdir, ignore_errors=True)
    return pymupdf.open("pdf", data)


def file_to_pdf(path, a4=False):
    ext = os.path.splitext(path)[1].lower()
    if ext in IMAGE_EXT:
        img = pymupdf.open(path)
        pdf = pymupdf.open("pdf", img.convert_to_pdf())
        if a4:
            pdf = to_a4(pdf)
        return pdf
    if ext in NATIVE_EXT:
        d = pymupdf.open(path)
        return d if d.is_pdf else pymupdf.open("pdf", d.convert_to_pdf())
    if ext in OFFICE_EXT:
        return office_to_pdf(path)
    # dernier recours : LibreOffice sait ouvrir beaucoup de formats
    return office_to_pdf(path)


def files_to_pdf(files, a4=False, progress=None):
    docs = []
    for k, f in enumerate(files):
        _tick(progress, k, len(files), os.path.basename(f))
        docs.append((f, file_to_pdf(f, a4)))
    return docs


# ------------------------------------------------------------------ OCR
def ocr(pdf_bytes, pages, lang, dpi, skip_text, progress=None):
    src = pymupdf.open("pdf", pdf_bytes)
    out = pymupdf.open()
    done = 0
    pages = set(pages)
    for i, page in enumerate(src):
        _tick(progress, i, src.page_count, f"page {i + 1}/{src.page_count}")
        if i not in pages or (skip_text and page.get_text().strip()):
            out.insert_pdf(src, from_page=i, to_page=i)
            continue
        pix = page.get_pixmap(dpi=dpi)
        ocr_pdf = pymupdf.open("pdf", pix.pdfocr_tobytes(compress=True, language=lang))
        np_ = out.new_page(width=page.rect.width, height=page.rect.height)
        np_.show_pdf_page(np_.rect, ocr_pdf, 0)
        ocr_pdf.close()
        done += 1
    out.set_metadata(src.metadata)
    out.set_toc(src.get_toc())
    return out.tobytes(garbage=3, deflate=True), done
