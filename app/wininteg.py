"""Intégration Windows (par utilisateur, sans droits administrateur) :
« Ouvrir avec », Applications par défaut, menu Démarrer, liste des applications installées."""
import os
import subprocess
import sys

from .core import APP_NAME, APP_VERSION

PROGID = "PDFStudio.Document"
EXE_NAME = "PDF Studio.exe"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\PDFStudio"


def exe_path():
    return sys.executable if getattr(sys, "frozen", False) else None


def start_menu_lnk():
    return os.path.join(os.environ["APPDATA"], r"Microsoft\Windows\Start Menu\Programs", APP_NAME + ".lnk")


def by_setup():
    """Installée par l'installeur (Inno Setup) : c'est lui qui gère raccourci et désinstallation."""
    exe = exe_path()
    return bool(exe) and os.path.exists(os.path.join(os.path.dirname(exe), "unins000.exe"))


def _set(root, path, values):
    import winreg
    with winreg.CreateKey(root, path) as k:
        for name, val in values.items():
            if isinstance(val, bytes):
                winreg.SetValueEx(k, name, 0, winreg.REG_NONE, val)
            else:
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, val)


def register():
    """Déclare l'application auprès de Windows. Idempotent : relancé à chaque démarrage de l'exe
    pour suivre un éventuel déplacement du dossier."""
    import winreg
    exe = exe_path()
    if not exe:
        return False
    H = winreg.HKEY_CURRENT_USER
    cmd = f'"{exe}" "%1"'
    ico = f'"{exe}",0'
    _set(H, rf"Software\Classes\{PROGID}", {"": "Document PDF", "FriendlyTypeName": "Document PDF"})
    _set(H, rf"Software\Classes\{PROGID}\DefaultIcon", {"": ico})
    _set(H, rf"Software\Classes\{PROGID}\shell\open\command", {"": cmd})
    _set(H, r"Software\Classes\.pdf\OpenWithProgids", {PROGID: b""})
    app_key = rf"Software\Classes\Applications\{EXE_NAME}"
    _set(H, app_key, {"FriendlyAppName": APP_NAME})
    _set(H, app_key + r"\DefaultIcon", {"": ico})
    _set(H, app_key + r"\shell\open\command", {"": cmd})
    _set(H, app_key + r"\SupportedTypes", {".pdf": ""})
    # visible dans Paramètres > Applications > Applications par défaut
    _set(H, r"Software\PDFStudio\Capabilities", {"ApplicationName": APP_NAME,
                                                  "ApplicationDescription": "Éditeur PDF",
                                                  "ApplicationIcon": ico})
    _set(H, r"Software\PDFStudio\Capabilities\FileAssociations", {".pdf": PROGID})
    _set(H, r"Software\RegisteredApplications", {APP_NAME: r"Software\PDFStudio\Capabilities"})
    if by_setup():
        # l'installeur a sa propre entrée de désinstallation : on retire l'éventuelle ancienne
        try:
            winreg.DeleteKey(H, UNINSTALL_KEY)
        except OSError:
            pass
        return True
    # visible dans Paramètres > Applications installées (avec désinstallation)
    folder = os.path.dirname(exe)
    _set(H, UNINSTALL_KEY, {"DisplayName": APP_NAME, "DisplayVersion": APP_VERSION, "Publisher": "ACL",
                            "DisplayIcon": ico, "InstallLocation": folder,
                            "UninstallString": f'"{exe}" --uninstall'})
    with winreg.CreateKey(H, UNINSTALL_KEY) as k:
        winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)
    _shortcut(start_menu_lnk(), exe)
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    except Exception:
        pass
    return True


def _shortcut(lnk, exe):
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK);"
          "$s.TargetPath=$env:EXE;$s.WorkingDirectory=Split-Path $env:EXE;$s.IconLocation=$env:EXE+',0';$s.Save()")
    env = dict(os.environ, LNK=lnk, EXE=exe)
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], env=env,
                   capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def unregister():
    import winreg
    H = winreg.HKEY_CURRENT_USER

    def delete_tree(path):
        try:
            with winreg.OpenKey(H, path, 0, winreg.KEY_ALL_ACCESS) as k:
                while True:
                    try:
                        sub = winreg.EnumKey(k, 0)
                    except OSError:
                        break
                    delete_tree(path + "\\" + sub)
            winreg.DeleteKey(H, path)
        except OSError:
            pass
    for p in (rf"Software\Classes\{PROGID}", rf"Software\Classes\Applications\{EXE_NAME}",
              r"Software\PDFStudio", UNINSTALL_KEY):
        delete_tree(p)
    for path, name in ((r"Software\Classes\.pdf\OpenWithProgids", PROGID),
                       (r"Software\RegisteredApplications", APP_NAME)):
        try:
            with winreg.OpenKey(H, path, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, name)
        except OSError:
            pass
    for lnk in (start_menu_lnk(), os.path.join(os.path.expanduser("~"), "Desktop", APP_NAME + ".lnk")):
        try:
            os.remove(lnk)
        except OSError:
            pass
