"""Mises à jour depuis les releases GitHub du dépôt public (aucun jeton nécessaire)."""
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

from .core import APP_VERSION

DEFAULT_REPO = "acl42-fr/pdf-studio"
UA = {"User-Agent": "PDFStudio-updater", "Accept": "application/vnd.github+json"}


def _vtuple(v):
    v = v.strip().lstrip("vV")
    out = []
    for part in v.split("."):
        num = "".join(c for c in part if c.isdigit())
        out.append(int(num) if num else 0)
    return tuple(out + [0] * (3 - len(out)))


def is_newer(remote, local=APP_VERSION):
    return _vtuple(remote) > _vtuple(local)


def latest(repo=DEFAULT_REPO, timeout=10):
    """Renvoie {version, notes, url, size, page} de la dernière release, ou lève une exception."""
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest", headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    assets = data.get("assets", [])
    from .wininteg import by_setup
    # installée par l'installeur → on prend l'installeur ; copie dézippée → on prend le zip
    want = (lambda n: n.endswith(".exe") and "setup" in n) if by_setup() else (lambda n: n.endswith(".zip"))
    asset = next((a for a in assets if want(a["name"].lower())), None)
    return {"version": data.get("tag_name", "0"), "notes": data.get("body") or "",
            "url": asset["browser_download_url"] if asset else None,
            "size": asset["size"] if asset else 0, "page": data.get("html_url", "")}


def download(url, progress=None):
    fd, path = tempfile.mkstemp(suffix=".exe" if url.lower().endswith(".exe") else ".zip", prefix="pdfstudio_")
    os.close(fd)
    req = urllib.request.Request(url, headers={"User-Agent": UA["User-Agent"]})
    with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and progress(done >> 20, max(1, total >> 20), f"{done >> 20} / {total >> 20} Mo") is False:
                raise RuntimeError("Annulé.")
    return path


def install(zip_path, progress=None):
    """Décompresse puis lance un script qui remplace le dossier de l'application après sa fermeture."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("La mise à jour automatique ne fonctionne que depuis l'exe.")
    exe = sys.executable
    dst = os.path.dirname(exe)
    work = tempfile.mkdtemp(prefix="pdfstudio_maj_")
    if zip_path.lower().endswith(".exe"):
        # installeur : lancé en silencieux dans le même dossier une fois l'appli fermée
        bat = os.path.join(work, "maj.bat")
        with open(bat, "w", encoding="mbcs") as f:
            f.write(f"""@echo off
:attente
tasklist /FI "PID eq {os.getpid()}" | find "{os.getpid()}" >nul && (timeout /t 1 /nobreak >nul & goto attente)
"{zip_path}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="{dst}"
start "" "{exe}"
del "{zip_path}"
(goto) 2>nul & rmdir /s /q "{work}"
""")
        _launch(bat)
        return True
    if progress:
        progress(0, 1, "Décompression…")
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(work)
    src = None
    for root, dirs, files in os.walk(work):
        if os.path.basename(exe) in files and "_internal" in dirs:
            src = root
            break
    if not src:
        raise RuntimeError("Archive de mise à jour invalide (exe introuvable).")
    # on ne remplace que l'exe et _internal : les autres fichiers du dossier ne sont jamais touchés
    if not os.path.isdir(os.path.join(dst, "_internal")):
        raise RuntimeError("Installation inattendue (_internal introuvable) : mise à jour annulée.")
    name = os.path.basename(exe)
    bat = os.path.join(work, "maj.bat")
    with open(bat, "w", encoding="mbcs") as f:
        f.write(f"""@echo off
:attente
tasklist /FI "PID eq {os.getpid()}" | find "{os.getpid()}" >nul && (timeout /t 1 /nobreak >nul & goto attente)
robocopy "{src}\_internal" "{dst}\_internal" /MIR /R:5 /W:1 /NFL /NDL /NJH /NJS /NP >nul
copy /y "{src}\{name}" "{dst}\{name}" >nul
start "" "{exe}"
del "{zip_path}"
(goto) 2>nul & rmdir /s /q "{work}"
""")
    _launch(bat)
    return True


def _launch(bat):
    flags = 0x08000000 | 0x00000008   # sans fenêtre, détaché
    try:
        # survivre à la fermeture de l'appli même si elle tourne dans un « job » Windows
        subprocess.Popen(["cmd", "/c", bat], creationflags=flags | 0x01000000)
    except OSError:
        subprocess.Popen(["cmd", "/c", bat], creationflags=flags)
