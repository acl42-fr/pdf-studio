import os
import sys

# exe sans console : certaines bibliothèques écrivent sur stdout/stderr
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")


def selftest(src, outdir):
    """Vérifie les conversions dans l'exe : PDF Studio.exe --selftest fichier.pdf dossier"""
    import os
    import traceback
    import pymupdf
    from app import ops
    os.makedirs(outdir, exist_ok=True)
    log = open(os.path.join(outdir, "selftest.log"), "w", encoding="utf-8")
    data = open(src, "rb").read()
    tests = {
        "docx": lambda: ops.to_docx(data, os.path.join(outdir, "t.docx")),
        "xlsx": lambda: ops.to_xlsx(pymupdf.open("pdf", data), os.path.join(outdir, "t.xlsx")),
        "pptx": lambda: ops.to_pptx(pymupdf.open("pdf", data), os.path.join(outdir, "t.pptx")),
        "md": lambda: ops.to_markdown(pymupdf.open("pdf", data), os.path.join(outdir, "t.md")),
        "ocr": lambda: ops.ocr(pymupdf.open("pdf", data).convert_to_pdf(), [0], "fra", 200, False)[1],
        "office": lambda: ops.file_to_pdf(os.path.join(outdir, "t.docx")).page_count,
    }
    for k, fn in tests.items():
        try:
            log.write(f"OK  {k} {fn()}\n")
        except Exception:
            log.write(f"ERR {k}\n{traceback.format_exc()}\n")
        log.flush()
    log.close()


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--selftest":
        selftest(sys.argv[2], sys.argv[3])
    else:
        from app.main import main
        main()
