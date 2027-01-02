"""Tek pencere: program açıkken başlatılan yeni kopya, işini açık olana verip kapanır."""
from __future__ import annotations

import getpass
import json
import sys
from typing import Callable

from PySide6.QtCore import QObject, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

NAME = f"PDFPratik-{getpass.getuser()}"


def hand_over(action: str, paths: list[str], name: str = NAME) -> bool:
    """Açık bir pencere varsa işi ona gönderir."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(400):
        return False
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # açık pencere öne gelebilsin
    socket.write(json.dumps([action, paths]).encode("utf-8") + b"\n")
    if socket.bytesToWrite():
        socket.waitForBytesWritten(3000)
    answered = socket.bytesAvailable() or socket.waitForReadyRead(5000)
    socket.disconnectFromServer()
    return bool(answered)


class Listener(QObject):
    def __init__(self, run: Callable[[str, list], None], name: str = NAME, parent=None):
        super().__init__(parent)
        self.run, self.waiting = run, []
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not self.server.listen(name):
            QLocalServer.removeServer(name)  # çöken programdan kalmış ad
            self.server.listen(name)
        self.server.newConnection.connect(self._connected)
        self.timer = QTimer(self, interval=200)
        self.timer.timeout.connect(self._next)

    def _connected(self) -> None:
        socket = self.server.nextPendingConnection()
        socket.readyRead.connect(lambda: self._read(socket))
        socket.disconnected.connect(socket.deleteLater)
        if socket.bytesAvailable():
            self._read(socket)

    def _read(self, socket) -> None:
        if not socket.canReadLine():
            return
        try:
            action, paths = json.loads(bytes(socket.readLine()).decode("utf-8"))
            self.add(str(action), [str(p) for p in paths])
        except (ValueError, TypeError):
            pass
        socket.write(b"tamam\n")
        socket.flush()

    def add(self, action: str, paths: list[str]) -> None:
        self.waiting.append((action, paths))
        self.timer.start()

    def _next(self) -> None:
        """Açık bir soru penceresi varken yeni iş araya girmez."""
        if QApplication.activeModalWidget() or not self.waiting:
            if not self.waiting:
                self.timer.stop()
            return
        self.timer.stop()
        job = self.waiting.pop(0)
        if self.waiting:
            QTimer.singleShot(0, self, self.timer.start)
        self.run(*job)
