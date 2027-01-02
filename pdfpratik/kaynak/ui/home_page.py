"""Ekran 1: Ana Sayfa."""
from __future__ import annotations

import os

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen, QPixmap, QRegion
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from core import settings
from core.config import CONTACT_EMAIL, ICONS_DIR, SUPPORT_ON
from core.version import APP_NAME, APP_SLOGAN, APP_VERSION, DEVELOPER_NAME, DEVELOPER_ROLE
from ui.theme import theme
from ui.widgets import IconButton, IconLabel
from core.lang import T_

# Kümeler ve adlar üst menüyle aynıdır: (anahtar, simge, ad, açıklama)
GROUPS = [
    (T_("Sayfalar"), [
        ("blank", "new-pdf", T_("Boş PDF Oluştur"), T_("Yazı, resim ve imza ekle")),
        ("merge", "merge", T_("Birleştir"), T_("Dosyaları tek PDF yap")),
        ("split", "split-files", T_("Böl"), T_("Birkaç dosyaya ayır")),
        ("edit", "pages", T_("Sayfa Düzenle"), T_("Sırala, döndür, sil")),
        ("compare", "compare", T_("İki PDF Karşılaştır"), T_("Farkları gör")),
        ("scan", "scan", T_("Tarayıcıdan Al"), T_("Kâğıttan PDF yap")),
    ]),
    (T_("Yazı ve imza"), [
        ("annotate", "annotate", T_("Düzenle & İşaretle"), T_("Yazı, vurgu, şekil, not")),
        ("sign", "sign", T_("İmzala"), T_("İmza ve kaşe ekle")),
        ("form", "form", T_("Form Doldur"), T_("PDF formuna yaz")),
        ("stamp", "watermark", T_("Filigran ve Numara"), T_("Yazı, logo, sayfa numarası")),
        ("ocr", "ocr", T_("Taranmışı Metne Çevir"), T_("Resimdeki yazıyı tanı (OCR)")),
    ]),
    (T_("Dönüştür ve küçült"), [
        ("word", "word", T_("PDF'ten Word'e"), T_("Yazısını değiştir")),
        ("excel", "excel", T_("PDF'ten Excel'e"), T_("Tabloları al")),
        ("image", "image", T_("PDF'ten Resme"), T_("JPG veya PNG")),
        ("topdf", "file", T_("Başka Dosyadan PDF'e"), T_("Word, Excel, resim")),
        ("compress", "compress", T_("Sıkıştır"), T_("Dosya boyutunu küçült")),
    ]),
    (T_("Güvenlik"), [
        ("lock", "lock", T_("Şifrele / Kilit Aç"), T_("Belgeni koru")),
        ("redact", "redact", T_("Toplu Karartma"), T_("Kişisel bilgileri sil")),
        ("everywhere", "everywhere", T_("Simge / Alan Kapat"), T_("Bütün sayfalarda")),
        ("clean", "sanitize", T_("Derin Temizlik"), T_("Gizli verileri sil")),
    ]),
]
WIDE = [
    ("batch", "batch", T_("Toplu İşlem"), T_("Çok dosyaya aynı iş")),
    ("guide", "guide", T_("Kullanım Kılavuzu"), T_("Resimli yardım")),
    ("settings", "settings", T_("Ayarlar"), T_("Tema, ipuçları, yardım")),
]


def logo_pixmap(width: int, dpr: float) -> QPixmap:
    """Yatay logo. Dosya değişmez; yalnızca çevresindeki şeffaf boşluk gösterilmez."""
    source = QPixmap(str(ICONS_DIR / "pdfpratik_logo_horizontal.png"))
    visible = QRegion(source.mask()).boundingRect() if source.hasAlphaChannel() else source.rect()
    crop = source.copy(visible if not visible.isEmpty() else source.rect())
    result = crop.scaledToWidth(round(width * dpr), Qt.TransformationMode.SmoothTransformation)
    result.setDevicePixelRatio(dpr)
    return result


class Clickable(QFrame):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)


class FunctionRow(Clickable):
    """Bir işlev: simge, tam adı ve altında ne işe yaradığı."""

    def __init__(self, icon: str, title: str, sub: str):
        super().__init__()
        self.setObjectName("RecentRow")
        self.setAccessibleName(title)
        self.setFixedHeight(48)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 6, 4)
        row.setSpacing(12)
        row.addWidget(IconLabel(icon, 26))
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(QLabel(title, objectName="CardTitle"))
        text.addWidget(QLabel(sub, objectName="CardSub"))
        row.addLayout(text, 1)


class GroupCard(QFrame):
    """Birbirine yakın işlevler tek çerçevede, alt alta."""

    def __init__(self, title: str):
        super().__init__(objectName="Card")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(8, 10, 8, 8)
        self.box.setSpacing(1)
        self.box.addWidget(QLabel(title, objectName="GroupTitle"))


class WideCard(Clickable):
    """Kümelerin altında tek satırlık işlev."""

    def __init__(self, icon: str, title: str, sub: str):
        super().__init__()
        self.setObjectName("Card")
        self.setAccessibleName(title)
        self.setFixedHeight(52)
        row = QHBoxLayout(self)
        row.setContentsMargins(18, 0, 18, 0)
        row.setSpacing(12)
        row.addWidget(IconLabel(icon, 26))
        row.addWidget(QLabel(title, objectName="CardTitle"))
        row.addWidget(QLabel(sub, objectName="Sub"), 1)


class DropZone(Clickable):
    def __init__(self):
        super().__init__()
        self.setObjectName("DropZone")
        self.setAccessibleName(T_("Dosya aç"))
        self.setMinimumHeight(190)
        self.active = False
        box = QVBoxLayout(self)
        box.setSpacing(6)
        center = Qt.AlignmentFlag.AlignHCenter
        box.addStretch(1)
        box.addWidget(IconLabel("upload", 40), 0, center)
        box.addWidget(QLabel(T_("Dosyanı buraya bırak veya seçmek için tıkla"), objectName="DropTitle"), 0, center)
        box.addWidget(QLabel(T_("PDF, Word, Excel, PowerPoint, Resim, Metin"), objectName="Sub"), 0, center)
        box.addStretch(1)

    def set_active(self, on: bool) -> None:
        if on != self.active:
            self.active = on
            self.update()

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hot = self.active or self.underMouse() or self.hasFocus()
        pen = QPen(theme.color("action" if self.active else "brand" if hot else "line"), 2)
        pen.setStyle(Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([5, 4])
        p.setPen(pen)
        p.setBrush(theme.color("card"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 14, 14)


class RecentRow(Clickable):
    removed = Signal(str)

    def __init__(self, path: str):
        super().__init__()
        self.path = path
        self.setObjectName("RecentRow")
        self.setFixedHeight(34)
        self.setToolTip(path)
        self.setAccessibleName(os.path.basename(path))
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 0, 8, 0)
        row.setSpacing(12)
        row.addWidget(IconLabel("file", 20))
        row.addWidget(QLabel(os.path.basename(path), textFormat=Qt.TextFormat.PlainText))
        folder = QLabel(os.path.dirname(path), objectName="Sub", textFormat=Qt.TextFormat.PlainText)
        folder.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(folder, 1)
        close = IconButton("close", T_("Listeden kaldır"), 26, 14)
        close.clicked.connect(lambda: self.removed.emit(self.path))
        row.addWidget(close)


class HomePage(QScrollArea):
    function_clicked = Signal(str)
    open_clicked = Signal()
    recent_clicked = Signal(str)
    support_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        self.setWidget(page)
        outer = QHBoxLayout(page)
        outer.setContentsMargins(28, 18, 28, 18)
        outer.addStretch(1)
        column = QWidget()
        column.setMaximumWidth(1240)
        column.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        outer.addWidget(column, 100)
        outer.addStretch(1)
        box = QVBoxLayout(column)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        center = Qt.AlignmentFlag.AlignHCenter

        logo = QLabel()
        logo.setPixmap(logo_pixmap(250, self.devicePixelRatioF()))
        logo.setAccessibleName(APP_NAME)
        box.addWidget(logo, 0, center)
        box.addSpacing(6)
        box.addWidget(QLabel(APP_SLOGAN, objectName="Slogan"), 0, center)
        box.addSpacing(16)
        top = QHBoxLayout()
        top.setSpacing(12)
        self.drop_zone = DropZone()
        self.drop_zone.clicked.connect(self.open_clicked)
        top.addWidget(self.drop_zone, 1)
        self.recent_card = GroupCard(T_("Son Açılan Dosyalar"))
        area = QScrollArea(objectName="RecentArea")
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget(objectName="RecentInner")
        self._recent = QVBoxLayout(inner)
        self._recent.setContentsMargins(0, 0, 4, 0)
        self._recent.setSpacing(1)
        area.setWidget(inner)
        self.recent_card.box.addWidget(area, 1)
        self.recent_card.setFixedHeight(218)
        top.addWidget(self.recent_card, 1)
        box.addLayout(top)
        box.addSpacing(12)

        groups = QHBoxLayout()
        groups.setSpacing(12)
        for title, rows in GROUPS:
            card = GroupCard(title)
            for key, icon, name, sub in rows:
                row = FunctionRow(icon, name, sub)
                row.clicked.connect(lambda k=key: self.function_clicked.emit(k))
                card.box.addWidget(row)
            card.box.addStretch(1)
            groups.addWidget(card, 1)
        box.addLayout(groups)
        box.addSpacing(12)
        wide = QHBoxLayout()
        wide.setSpacing(12)
        for key, icon, title, sub in WIDE:
            card = WideCard(icon, title, sub)
            card.clicked.connect(lambda k=key: self.function_clicked.emit(k))
            wide.addWidget(card, 1)
        box.addLayout(wide)
        box.addSpacing(14)
        self.credit = QLabel(objectName="Sub")
        self.credit.setOpenExternalLinks(True)
        theme.changed.connect(self._write_credit)
        box.addWidget(self.credit, 0, center)
        box.addSpacing(4)
        self.support = QLabel(objectName="CardSub")
        self.support.linkActivated.connect(lambda _: self.support_clicked.emit())
        self._write_credit()
        self.support.setVisible(SUPPORT_ON)
        box.addWidget(self.support, 0, center)
        box.addStretch(1)
        self.refresh_recent()

    def _write_credit(self, *_) -> None:
        """En altta programı yapan kişi, e-postası ve sürüm."""
        self.credit.setText(T_("{0}: <b>{1}</b>  •  <a style=\"color:{2}; text-decoration:none\" href=\"mailto:{3}\">{4}</a>  •  Sürüm {5}").format(DEVELOPER_ROLE, DEVELOPER_NAME, theme.hex("brand"), CONTACT_EMAIL, CONTACT_EMAIL, APP_VERSION))
        self.support.setText(T_("PDFPratik ücretsizdir · <a style=\"color:{0}; text-decoration:none\" href=\"destek\">Geliştirmeyi Destekle</a>").format(theme.hex("brand")))

    def refresh_recent(self) -> None:
        while self._recent.count():
            widget = self._recent.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        files = settings.recent_files()
        for path in files:
            row = RecentRow(path)
            row.clicked.connect(lambda p=path: self.recent_clicked.emit(p))
            row.removed.connect(self._remove)
            self._recent.addWidget(row)
        if not files:
            self._recent.addWidget(QLabel(T_("Açtığın dosyalar burada görünecek."), objectName="Sub"))
        self._recent.addStretch(1)

    def _remove(self, path: str) -> None:
        settings.remove_recent(path)
        self.refresh_recent()
