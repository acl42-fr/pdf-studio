"""Une seule fenêtre : un second lancement transmet ses fichiers à l'appli déjà ouverte."""
import ctypes
import json
import os
import time

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

ALREADY_EXISTS = 183


class Instance(QObject):
    def __init__(self, name=None):
        super().__init__()
        self.name = name or "PDFStudio-" + os.environ.get("USERNAME", "")
        self.k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k32.CreateMutexW.restype = ctypes.c_void_p
        self.k32.CloseHandle.argtypes = [ctypes.c_void_p]
        self.mutex = None
        self.server = None
        self.callback = None

    def _first(self):
        # verrou Windows : deux QLocalServer peuvent écouter le même nom, il ne suffit donc pas
        h = self.k32.CreateMutexW(None, False, "Local\\" + self.name)
        if h and ctypes.get_last_error() == ALREADY_EXISTS:
            self.k32.CloseHandle(h)
            return False
        self.mutex = h
        return True

    def acquire(self, files, timeout=5.0):
        """Vrai si cette instance doit ouvrir sa fenêtre, faux si les fichiers ont été transmis."""
        end = time.monotonic() + timeout
        while not self._first():
            if self._send(files):
                return False
            if time.monotonic() > end:
                return True   # l'autre fenêtre ne répond pas : on ouvre quand même
            time.sleep(0.15)
        return True

    def _send(self, files):
        s = QLocalSocket()
        s.connectToServer(self.name)
        if not s.waitForConnected(500):
            return False
        try:
            # autorise l'autre fenêtre à passer au premier plan
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        except Exception:
            pass
        s.write(json.dumps(files).encode("utf-8") + b"\n")
        s.waitForBytesWritten(1000)
        # accusé de réception : sans lui, le fichier serait perdu si l'autre appli est en train de se fermer
        ok = s.waitForReadyRead(4000) and s.readAll().data().startswith(b"ok")
        s.disconnectFromServer()
        return ok

    def listen(self, callback):
        if self.mutex is None:
            return
        self.callback = callback
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.newConnection.connect(self._connected)
        self.server.listen(self.name)

    def _connected(self):
        while self.server.hasPendingConnections():
            s = self.server.nextPendingConnection()
            s.readyRead.connect(lambda s=s: self._read(s))
            s.disconnected.connect(s.deleteLater)
            if s.canReadLine():
                self._read(s)

    def _read(self, s):
        if not s.canReadLine():
            return
        try:
            files = [f for f in json.loads(s.readLine().data().decode("utf-8")) if isinstance(f, str)]
        except (ValueError, TypeError):
            return
        s.write(b"ok\n")
        s.flush()
        self.callback(files)
