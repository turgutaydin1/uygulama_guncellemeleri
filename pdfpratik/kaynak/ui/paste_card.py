"""Paylaşırken hep üstte duran küçük kart: tek düğmeyle dosyayı ekler ya da sürükleyip bıraktırır."""
from __future__ import annotations

import sys

from PySide6.QtCore import QMimeData, QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import QDrag, QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ui import icons
from ui.widgets import Button, IconButton, IconLabel
from core.lang import T_

# pencere adında aranacak sözler: tuş yanlış programa gitmesin
WINDOWS = {"whatsapp": ("whatsapp",), "gmail": ("gmail", "mail.google"), "outlook": ("outlook", "posta", "mail"),
           "telegram": ("telegram",)}
WHERE = {"whatsapp": T_("göndereceğin kişiye tıkla"), "telegram": T_("göndereceğin kişiye tıkla"),
         "gmail": T_("iletinin yazı alanına tıkla"), "outlook": T_("iletinin yazı alanına tıkla")}


def front_title() -> str:
    """Önde duran pencerenin adı."""
    if sys.platform != "win32":
        return ""
    import ctypes
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = ctypes.c_void_p
    text = ctypes.create_unicode_buffer(512)
    user.GetWindowTextW(ctypes.c_void_p(user.GetForegroundWindow()), text, 512)
    return text.value


def press_paste() -> None:
    """Öndeki pencereye Ctrl+V gönderir."""
    if sys.platform != "win32":
        return
    import ctypes
    key = ctypes.windll.user32.keybd_event
    for code, flag in ((0x11, 0), (0x56, 0), (0x56, 2), (0x11, 2)):
        key(code, 0, flag, 0)


class DragFile(QFrame):
    """Sürüklenip sohbete bırakılan dosya."""

    def __init__(self, paths, parent=None):
        super().__init__(parent)
        self.setObjectName("DragFile")
        self.paths = paths
        self._start: QPoint | None = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(T_("Tut, sohbetin üstüne sürükle ve bırak"))
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 7, 10, 7)
        row.addWidget(IconLabel("file", 24))
        name = paths[0].name if len(paths) == 1 else T_("{0} dosya").format(len(paths))
        label = QLabel(self.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, 210), textFormat=Qt.TextFormat.PlainText)
        row.addWidget(label, 1)
        row.addWidget(IconLabel("move", 18))

    def mime(self) -> QMimeData:
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(p)) for p in self.paths])
        return data

    def mousePressEvent(self, event):
        self._start = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self._start is None or (event.position().toPoint() - self._start).manhattanLength() < 8:
            return
        self._start = None
        drag = QDrag(self)
        drag.setMimeData(self.mime())
        drag.setPixmap(icons.pixmap("file", 40, self.devicePixelRatioF()))
        drag.exec(Qt.DropAction.CopyAction)


class PasteCard(QWidget):
    def __init__(self, key: str, name: str, paths):
        # Odağı almaz: düğmeye basınca WhatsApp'ta seçili sohbet seçili kalır.
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.key, self.name = key, name
        self._move: QPoint | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(objectName="PasteCard")
        outer.addWidget(frame)
        box = QVBoxLayout(frame)
        box.setContentsMargins(16, 10, 10, 14)
        box.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(QLabel(T_("{0} ile paylaş").format(name), objectName="Section"), 1)
        close = IconButton("close", T_("Kapat"), 26, 14)
        close.clicked.connect(self.close)
        head.addWidget(close)
        box.addLayout(head)
        self.text = QLabel(T_("1.  {0} penceresinde {1}.\n2.  Sonra şu düğmeye bas:").format(name, WHERE[key]))
        self.text.setWordWrap(True)
        box.addWidget(self.text)
        self.add = Button(T_("Dosyayı Ekle"), "plus", "PrimaryButton")
        self.add.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.add.clicked.connect(self._paste)
        box.addWidget(self.add)
        box.addWidget(QLabel(T_("ya da dosyayı buradan tutup sohbete sürükle:"), objectName="Sub"))
        self.file = DragFile(paths)
        box.addWidget(self.file)
        self.setFixedWidth(330)
        self.adjustSize()
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(area.right() - self.width() - 24, area.bottom() - self.height() - 24)

    def _paste(self) -> None:
        title = front_title().lower()
        if not any(word in title for word in WINDOWS[self.key]):
            self.text.setText(T_("Önce {0} penceresine geç ve {1}, sonra düğmeye yeniden bas.").format(self.name, WHERE[self.key]))
            return
        press_paste()
        self.text.setText(T_("Eklendi. {0} penceresinde Gönder'e bas. Eklenmediyse yeniden dene ya da dosyayı sürükle.").format(self.name))
        QTimer.singleShot(15000, self, self.close)

    def mousePressEvent(self, event):
        self._move = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self._move is not None:
            self.move(event.globalPosition().toPoint() - self._move)

    def mouseReleaseEvent(self, event):
        self._move = None
