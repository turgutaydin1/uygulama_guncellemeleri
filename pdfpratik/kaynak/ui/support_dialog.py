"""Geliştirmeyi Destekle penceresi. Yalnızca kullanıcı tıklayınca açılır."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout

from core import support
from ui.widgets import Button
from core.lang import T_

TEXT = (T_("PDFPratik tamamen ücretsiz ve çevrimdışıdır. Uygulamanın geliştirilmesine ve yeni özelliklerin eklenmesine gönüllü olarak destek olabilirsiniz."))
SIDE = 240


class SupportDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(T_("Geliştirmeyi Destekle"))
        self.setFixedWidth(500)
        self.url = support.address()
        center = Qt.AlignmentFlag.AlignHCenter
        box = QVBoxLayout(self)
        box.setContentsMargins(28, 24, 28, 22)
        box.setSpacing(12)
        box.addWidget(QLabel(T_("Geliştirmeyi Destekle"), objectName="DropTitle", alignment=center))
        text = QLabel(TEXT, alignment=center)
        text.setWordWrap(True)
        box.addWidget(text)
        self.code = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.code.setFixedSize(SIDE, SIDE)
        self.code.setAccessibleName(T_("Destek sayfasının karekodu"))
        self.code.setStyleSheet("background: #FFFFFF; border-radius: 10px;")  # karanlık temada da beyaz: kamera okuyabilsin
        picture = QPixmap()
        picture.loadFromData(support.qr_png(self.url))
        ratio = self.devicePixelRatioF()
        picture = picture.scaled(QSize(1, 1) * round(SIDE * ratio), Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        picture.setDevicePixelRatio(ratio)
        self.code.setPixmap(picture)
        box.addWidget(self.code, 0, center)
        box.addWidget(QLabel(T_("Telefonunuzun kamerasıyla okutun veya tarayıcıda açın."), objectName="Sub", alignment=center))
        link = QLabel(self.url, objectName="Sub", alignment=center, textFormat=Qt.TextFormat.PlainText)
        link.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(link)
        self.open = Button(T_("Tarayıcıda Destek Sayfasını Aç"), "share", "PrimaryButton")
        self.open.setDefault(True)
        self.open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.url)))
        box.addWidget(self.open)
        row = QHBoxLayout()
        self.copy = Button(T_("Linki Kopyala"), "copy")
        self.copy.clicked.connect(self._copy)
        close = Button(T_("Kapat"))
        close.clicked.connect(self.reject)
        for button in (self.copy, close):
            button.setAutoDefault(False)
            row.addWidget(button, 1)
        box.addLayout(row)
        self._back = QTimer(self, singleShot=True, interval=2000)
        self._back.timeout.connect(lambda: self.copy.setText(T_(" Linki Kopyala")))

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.url)
        self.copy.setText(T_(" Kopyalandı ✓"))
        self._back.start()
