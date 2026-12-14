"""Lecture des tableaux d'une page scannée (image) : sens, redressement, cellules, OCR."""
import re

import numpy as np
import cv2
import pymupdf

DPI = 300


def ocr_words(gray, lang="fra"):
    """OCR d'une image en niveaux de gris -> mots (x0, y0, x1, y1, texte) en pixels."""
    h, w = gray.shape
    rgb = np.ascontiguousarray(np.dstack([gray] * 3))
    pix = pymupdf.Pixmap(pymupdf.csRGB, w, h, rgb.tobytes(), False)
    pix.set_dpi(DPI, DPI)
    doc = pymupdf.open("pdf", pix.pdfocr_tobytes(language=lang))
    k = DPI / 72
    return [(a * k, b * k, c * k, d * k, t) for a, b, c, d, t, *_ in doc[0].get_text("words")]


def _score(words):
    # mots plausibles : au moins 3 lettres, ou nombres
    return sum(1 for w in words if re.fullmatch(r"[A-Za-zÀ-ÿ'’]{3,}[.,:]?|\d[\d.,/:]*", w[4]))


def _group(vals, gap):
    out = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= gap:
            out[-1].append(v)
        else:
            out.append([v])
    return [int(np.mean(g)) for g in out]


def _binary(img):
    return cv2.adaptiveThreshold(img, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15)


def _orient(img, lang):
    """Remet la page dans le sens de lecture (0, 90 ou 270°) d'après un OCR rapide en basse résolution."""
    small = cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    best, best_k = -1, 0
    for k in (0, 1, 3):
        s = _score(ocr_words(np.ascontiguousarray(np.rot90(small, k)), lang))
        if s > best * 1.3 or best < 0:
            best, best_k = s, k
    return np.ascontiguousarray(np.rot90(img, best_k))


def _deskew(img):
    bw = _binary(img)
    H, W = img.shape
    hl = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (W // 15, 1)))
    lines = cv2.HoughLinesP(hl, 1, np.pi / 1800, 200, minLineLength=W // 6, maxLineGap=20)
    if lines is None:
        return img
    a = [np.degrees(np.arctan2(y2 - y1, x2 - x1))
         for x1, y1, x2, y2 in lines.reshape(-1, 4).astype(int) if x2 != x1]
    a = [x for x in a if abs(x) < 5]
    ang = float(np.median(a)) if a else 0.0
    if abs(ang) < 0.05:
        return img
    M = cv2.getRotationMatrix2D((W / 2, H / 2), ang, 1)
    return cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_CUBIC, borderValue=255)


def _text_rows(words):
    """Mots hors tableau -> lignes (chevauchement vertical) découpées en cellules aux grands écarts."""
    lines = []
    for w in sorted(words, key=lambda w: (w[1] + w[3]) / 2):
        cy = (w[1] + w[3]) / 2
        if lines and abs(cy - lines[-1]["cy"]) < (w[3] - w[1]) * 0.6:
            lines[-1]["w"].append(w)
        else:
            lines.append({"cy": cy, "w": [w]})
    out = []
    for l in lines:
        cells, cur, last = [], [], None
        for w in sorted(l["w"], key=lambda w: w[0]):
            if last is not None and w[0] - last > 60:
                cells.append(" ".join(cur))
                cur = []
            cur.append(w[4])
            last = w[2]
        cells.append(" ".join(cur))
        out.append((l["cy"], cells))
    return out


def _read_cell(clean, a, b, x0, x1, lang):
    """Relecture isolée d'une cellule restée vide (fond grisé tramé, chiffre seul…)."""
    crop = clean[a + 4:b - 4, x0 + 4:x1 - 4]
    if crop.shape[0] < 15 or crop.shape[1] < 20 or (crop < 128).mean() < 0.003:
        return ""
    c = cv2.medianBlur(crop, 3)
    _, c = cv2.threshold(c, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    c = cv2.copyMakeBorder(c, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255)
    txt = " ".join(w[4] for w in sorted(ocr_words(c, lang), key=lambda w: w[0]))
    # sur un fond tramé vide, l'OCR invente des lettres : on ne garde qu'un nombre ou un vrai mot
    return txt if re.search(r"\d|[A-Za-zÀ-ÿ]{3,}", txt) else ""


def page_rows(page, lang="fra"):
    """Renvoie les lignes de la page (listes de cellules), tableau(x) et texte, dans l'ordre."""
    pix = page.get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).copy()
    img = _deskew(_orient(img, lang))
    bw = _binary(img)
    H, W = img.shape
    hmask = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (W // 20, 1)))
    hy = _group(np.where(hmask.sum(1) > 255 * W * 0.25)[0], 4)
    bands = [(a, b) for a, b in zip(hy, hy[1:]) if b - a > 20]
    vmask = np.zeros_like(bw)
    if bands:
        # un trait vertical de tableau couvre presque toute la hauteur d'une ligne, une lettre non
        kh = max(20, int(0.75 * np.median([b - a for a, b in bands])))
        t0, t1 = bands[0][0], bands[-1][1]
        vmask[t0:t1 + 1] = cv2.morphologyEx(bw[t0:t1 + 1], cv2.MORPH_OPEN,
                                            cv2.getStructuringElement(cv2.MORPH_RECT, (1, kh)))
    rm = cv2.dilate(cv2.bitwise_or(hmask, vmask), np.ones((5, 5), np.uint8))
    clean = img.copy()
    clean[rm > 0] = 255
    words = ocr_words(clean, lang)
    table, xs_all = [], []
    for a, b in bands:
        m = vmask[a + 4:b - 4]
        if not m.size:
            continue
        xs = _group(np.where(m.sum(0) > 255 * m.shape[0] * 0.7)[0], 6)
        if len(xs) >= 2:
            table.append((a, b, xs))
            xs_all += xs
    gx = _group(xs_all, 15)
    used, rows = set(), []
    for a, b, xs in table:
        cells = [""] * max(1, len(gx) - 1)
        for x0, x1 in zip(xs, xs[1:]):
            inside = [i for i, w in enumerate(words)
                      if a <= (w[1] + w[3]) / 2 <= b and x0 <= (w[0] + w[2]) / 2 <= x1]
            used.update(inside)
            txt = " ".join(words[i][4] for i in sorted(inside, key=lambda i: words[i][0]))
            if not txt.strip() and x1 - x0 > 30:
                txt = _read_cell(clean, a, b, x0, x1, lang)
            ci = int(np.argmin([abs(x0 - g) for g in gx]))
            if ci < len(cells):
                cells[ci] = _tidy(txt)
        if any(cells):
            rows.append(((a + b) / 2, cells))
    rest = [(y, [_tidy(c) for c in cells]) for y, cells in _text_rows([w for i, w in enumerate(words) if i not in used])]
    rest = [(y, c) for y, c in rest if any(re.search(r"\w", x) for x in c)]
    return [c for _, c in sorted(rows + rest, key=lambda r: r[0])]


def _tidy(t):
    t = t.strip(" |_—-")
    # chiffre isolé dans une petite case, lu avec des parenthèses : « (0 », « [1] »
    m = re.fullmatch(r"[(\[{]?(\d+)[)\]}]?", t)
    return m.group(1) if m else t


def is_scan(page):
    """Page sans texte mais avec une image : un scan."""
    return len(page.get_text().strip()) < 20 and bool(page.get_images())
