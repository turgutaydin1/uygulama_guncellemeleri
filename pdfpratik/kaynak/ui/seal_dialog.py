"""Hazır damga: ONAYLANDI, ÖDENDİ, ASLI GİBİDİR… Sayfaya resim gibi konur, taşınır ve büyütülür."""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout

from core.placing import SIZES, SPOTS, rect_at
from core.renderer import page_image
from ui.place_dialog import PagePicker
from ui.reader_view import SwatchRow
from ui.widgets import Button
from core.lang import T_

READY = ((T_("ONAYLANDI"), "#15803D"), (T_("ÖDENDİ"), "#15803D"), (T_("ASLI GİBİDİR"), "#1D4ED8"), (T_("GİZLİ"), "#DC2626"),
         (T_("İPTAL"), "#DC2626"), (T_("KOPYA"), "#1D4ED8"), (T_("TASLAK"), "#EA580C"), (T_("ACELE"), "#DC2626"))
COLORS = ("#DC2626", "#1D4ED8", "#15803D", "#EA580C", "#0F172A")


def seal(text: str, color: str, under: str = "", scale: int = 6) -> QImage:
    """Saydam zeminli, çerçeveli damga."""
    big, small = QFont("Arial"), QFont("Arial")
    big.setPixelSize(30 * scale)
    big.setBold(True)
    big.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.5 * scale)
    small.setPixelSize(13 * scale)
    small.setBold(True)
    wide = max(QFontMetricsF(big).horizontalAdvance(text), QFontMetricsF(small).horizontalAdvance(under)) + 36 * scale
    high = (52 + (18 if under else 0)) * scale
    image = QImage(round(wide), round(high), QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    p.setPen(QPen(QColor(color), 3 * scale))
    p.drawRoundedRect(QRectF(image.rect()).adjusted(2.5 * scale, 2.5 * scale, -2.5 * scale, -2.5 * scale), 7 * scale, 7 * scale)
    p.setFont(big)
    p.drawText(QRectF(0, 6 * scale, wide, 40 * scale), Qt.AlignmentFlag.AlignCenter, text)
    if under:
        p.setFont(small)
        p.drawText(QRectF(0, 45 * scale, wide, 17 * scale), Qt.AlignmentFlag.AlignCenter, under)
    p.end()
    return image


class SealDialog(QDialog):
    """Hangi damga, hangi sayfalara, sayfanın neresine? Kapanınca `data`, `pages`, `spot` ve `share` hazırdır."""

    def __init__(self, parent, document, current: int = 0):
        super().__init__(parent)
        self.setWindowTitle(T_("Damga Ekle"))
        self.document, self.current, self.data, self.pages = document, current, b"", []
        ref = document.pages[current]
        self.paper = page_image(ref, 520 if ref.size[0] <= ref.size[1] else 640, False)
        root = QHBoxLayout(self)
        root.setContentsMargins(26, 20, 26, 20)
        root.setSpacing(24)
        box = QVBoxLayout()
        box.setSpacing(10)
        root.addLayout(box, 1)
        box.addWidget(QLabel(T_("Hangi damga?"), objectName="Section"))
        grid, group = QGridLayout(), QButtonGroup(self)
        self.ready = {}
        for n, (text, color) in enumerate(READY):
            button = Button(text)
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, t=text, c=color: self._pick(t, c))
            group.addButton(button)
            self.ready[text] = button
            grid.addWidget(button, n // 4, n % 4)
        box.addLayout(grid)
        self.edit = QLineEdit(placeholderText=T_("veya kendi yazını yaz"), maxLength=40)
        self.edit.setAccessibleName(T_("Damga yazısı"))
        self.edit.textChanged.connect(self._show)
        box.addWidget(self.edit)
        row = QHBoxLayout()
        self.dated = QCheckBox(T_("Altına bugünün tarihini yaz"), checked=True)
        self.dated.toggled.connect(self._show)
        row.addWidget(self.dated)
        row.addStretch(1)
        row.addWidget(QLabel(T_("Renk")))
        self.color = COLORS[0]
        self.colors = SwatchRow(COLORS, custom=True)
        self.colors.picked.connect(self._recolor)
        row.addWidget(self.colors)
        box.addLayout(row)
        box.addSpacing(6)
        self.where = QLabel(T_("Hangi sayfalara?"), objectName="Section")
        box.addWidget(self.where)
        self.picker = PagePicker(len(document.pages), current)
        self.picker.changed.connect(self._show)
        box.addWidget(self.picker)
        self.where.setVisible(len(document.pages) > 1)
        self.picker.setVisible(len(document.pages) > 1)
        box.addSpacing(6)
        box.addWidget(QLabel(T_("Sayfanın neresine?"), objectName="Section"))
        row = QHBoxLayout()
        self.spots, self.sizes = QComboBox(), QComboBox()
        for name, x, y in SPOTS:
            self.spots.addItem(name, (x, y))
        for name, share in SIZES:
            self.sizes.addItem(name, share)
        self.sizes.setCurrentIndex(1)
        for text, combo in ((T_("Yeri"), self.spots), (T_("Boyu"), self.sizes)):
            combo.setAccessibleName(text)
            combo.currentIndexChanged.connect(self._show)
            row.addWidget(QLabel(text))
            row.addWidget(combo, 1)
        box.addLayout(row)
        box.addWidget(QLabel(T_("Koyduktan sonra tutup taşıyabilir, köşesinden büyütebilirsin."), objectName="Sub"))
        box.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = Button(T_("Vazgeç"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.go = Button(T_("Sayfaya Koy"), "stamp", "PrimaryButton")
        self.go.setDefault(True)
        self.go.clicked.connect(self._finish)
        row.addWidget(cancel)
        row.addWidget(self.go)
        box.addLayout(row)
        self.preview = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, objectName="StampPreview")
        self.preview.setFixedSize(self.paper.width() // 2 + 24, self.paper.height() // 2 + 24)
        self.preview.setAccessibleName(T_("Sayfada nasıl duracağı"))
        root.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignTop)
        self.ready[READY[0][0]].click()

    @property
    def spot(self) -> tuple[float, float]:
        return self.spots.currentData()

    @property
    def share(self) -> float:
        return self.sizes.currentData()

    def _pick(self, text: str, color: str) -> None:
        self.color = color
        self.colors.set_current(color)
        self.edit.setText(text)
        self._show()

    def _recolor(self, color: str) -> None:
        self.color = color
        self._show()

    def _image(self, scale: int) -> QImage:
        under = date.today().strftime("%d.%m.%Y") if self.dated.isChecked() else ""
        return seal(self.edit.text().strip(), self.color, under, scale)

    def _show(self, *_) -> None:
        if not hasattr(self, "preview"):
            return
        text, pages = self.edit.text().strip(), self.picker.pages()
        for name, button in self.ready.items():
            button.group().setExclusive(False)
            button.setChecked(name == text)
            button.group().setExclusive(True)
        self.go.setEnabled(bool(text) and bool(pages))
        self.go.setText(" " + T_("{0} Sayfaya Koy").format(len(pages)) if pages and len(pages) > 1 else " " + T_("Sayfaya Koy"))
        shown = self.paper.copy()
        if text:
            image = self._image(4)
            size = self.document.pages[self.current].size
            box, k = rect_at(size, image.height() / image.width(), self.spot, self.share), shown.width() / size[0]
            p = QPainter(shown)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(QRectF(box.x() * k, box.y() * k, box.width() * k, box.height() * k), image)
            p.end()
        shown.setDevicePixelRatio(2)
        self.preview.setPixmap(QPixmap.fromImage(shown))

    def _finish(self) -> None:
        image, buffer = self._image(6), QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        self.data, self.shape, self.pages = bytes(buffer.data()), image.height() / image.width(), self.picker.pages()
        self.accept()
