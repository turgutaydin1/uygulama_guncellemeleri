"""İpucu kartı (ekran ve araçlar için) ve ipucu satırı (pencereler için). Ayarlar'dan kapatılır."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QWidget

from core import settings
from core.tips import TIPS
from ui.theme import theme
from ui.widgets import Button, IconButton, IconLabel, add_shadow
from core.lang import T_


def wanted(key: str) -> bool:
    return key in TIPS and settings.tips_on() and key not in settings.closed_tips()


def open_guide(topic: str) -> None:
    """Kılavuzu ana pencere üzerinden açar."""
    for window in QApplication.topLevelWidgets():
        if hasattr(window, "show_guide"):
            window.show_guide(topic)
            return


class TipCard(QFrame):
    """Pencerenin sol altında, işi bölmeden duran ipucu."""
    detail = Signal(str)

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("TipCard")
        self.key = ""
        self.left = lambda: 0  # solda açık panelin genişliği; düğmelerini örtme
        self.under = lambda: 0  # alttaki sayfa çubuğunun yüksekliği
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 8, 10)
        row.setSpacing(10)
        row.addWidget(IconLabel("tip", 24), 0, Qt.AlignmentFlag.AlignTop)
        self.text = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.text.setFixedWidth(330)
        row.addWidget(self.text, 1)
        more = Button(T_("Kılavuzda Gör"), "guide", "RibbonButton")
        more.clicked.connect(lambda: self.detail.emit(TIPS[self.key][1]))
        row.addWidget(more)
        self.close_button = IconButton("close", T_("Anladım, bu ipucunu bir daha gösterme"), 28, 14)
        self.close_button.clicked.connect(self._closed)
        row.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        add_shadow(self)
        self.hide()

    def show_tip(self, key: str) -> None:
        if not wanted(key):
            self.hide()
            return
        self.key = key
        self.text.setText(TIPS[key][0])
        self.text.setFixedHeight(self.text.heightForWidth(330))
        self.layout().activate()
        self.resize(self.layout().sizeHint())
        self.reposition()
        self.show()
        self.raise_()

    def reposition(self) -> None:
        self.move(18 + self.left(), self.parentWidget().height() - self.height() - 18 - self.under())

    def _closed(self) -> None:
        settings.close_tip(self.key)
        self.hide()


class TipLine(QFrame):
    """Pencerelerin üstünde tek satırlık ipucu; kapalıysa hiç yer tutmaz."""

    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self.setObjectName("TipLine")
        self.key = "everywhere" if key == "area" else key
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 4, 6)
        row.setSpacing(8)
        row.addWidget(IconLabel("tip", 18), 0, Qt.AlignmentFlag.AlignTop)
        text, topic = TIPS[self.key]
        color = theme.hex("brand")
        self.text = QLabel(T_("{0} <a style=\"color:{1}\" href=\"{2}\">Kılavuz</a>").format(text.replace("<", "&lt;").replace(">", "&gt;"), color, topic))
        self.text.setWordWrap(True)
        self.text.linkActivated.connect(open_guide)
        row.addWidget(self.text, 1)
        close = IconButton("close", T_("Anladım, bu ipucunu bir daha gösterme"), 24, 12)
        close.clicked.connect(lambda: (settings.close_tip(self.key), self.hide()))
        row.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        self.setVisible(False) if not wanted(self.key) else None

    def showEvent(self, event):
        super().showEvent(event)
        if not wanted(self.key):
            self.hide()
