"""Boş PDF oluşturma ve araya boş sayfa ekleme penceresi."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QRadioButton, QSpinBox,
                               QVBoxLayout, QWidget)

from core import blank
from core.renderer import render
from ui.backdrop_picker import BackdropPicker
from ui.widgets import Button
from core.lang import T_

PLACES = (("after", T_("Seçtiğim sayfadan sonra")), ("start", T_("En başa")), ("end", T_("En sona")))


class BlankDialog(QDialog):
    """Kapanınca `source` boş sayfaları, `place` (yalnızca araya eklerken) yerini taşır."""

    def __init__(self, parent, near: tuple[float, float] | None = None, chosen: bool = False):
        super().__init__(parent)
        self.near = near
        insert = near is not None
        self.setWindowTitle(T_("Boş Sayfa Ekle") if insert else T_("Boş PDF Oluştur"))
        self.source: blank.Source | None = None
        self.place = "end"
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 20, 26, 20)
        root.setSpacing(12)
        root.addWidget(QLabel(T_("Nasıl bir boş sayfa eklensin?") if insert else T_("Nasıl bir boş PDF istiyorsun?"), objectName="Section"))
        middle = QHBoxLayout()
        middle.setSpacing(26)
        form = QFormLayout()
        form.setVerticalSpacing(10)
        self.size = QComboBox()
        self.size.setAccessibleName(T_("Kâğıt boyu"))
        if insert:
            self.size.addItem(T_("Yanındaki sayfayla aynı"), near)
        for _, text, size in blank.SIZES:
            self.size.addItem(text, size)
        form.addRow(T_("Kâğıt"), self.size)
        self.upright, self.wide = QRadioButton(T_("Dikey"), checked=True), QRadioButton(T_("Yatay"))
        self.turn = self._group((self.upright, self.wide))
        form.addRow(T_("Yön"), self.turn)
        self.styles = {key: QRadioButton(text) for key, text in blank.STYLES}
        self.styles["plain"].setChecked(True)
        form.addRow(T_("Görünüm"), self._group(self.styles.values()))
        self.back = BackdropPicker(white=True)
        form.addRow(T_("Arka plan"), self.back)
        self.count = QSpinBox(minimum=1, maximum=500, value=1)
        self.count.setAccessibleName(T_("Kaç sayfa"))
        self.count.setFixedWidth(90)
        form.addRow(T_("Kaç sayfa"), self.count)
        self.places = {}
        if insert:
            places = {key: QRadioButton(text) for key, text in PLACES if key != "after" or chosen}
            next(iter(places.values()) if chosen else iter([places["end"]])).setChecked(True)
            self.places = places
            form.addRow(T_("Nereye"), self._group(places.values(), True))
        middle.addLayout(form, 1)
        self.preview = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedSize(190, 230)
        self.preview.setAccessibleName(T_("Önizleme"))
        middle.addWidget(self.preview)
        root.addLayout(middle)
        row = QHBoxLayout()
        row.addWidget(QLabel("" if insert else T_("Sayfa açılınca üzerine yazı, resim ve imza ekleyebilirsin."), objectName="Sub"), 1)
        cancel = Button(T_("Vazgeç"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.go = Button(T_("Ekle") if insert else T_("Oluştur"), "new-pdf", "PrimaryButton")
        self.go.setDefault(True)
        self.go.clicked.connect(self._finish)
        row.addWidget(cancel)
        row.addWidget(self.go)
        root.addLayout(row)
        self.size.currentIndexChanged.connect(self._show)
        for button in (self.upright, *self.styles.values()):
            button.toggled.connect(self._show)
        self.back.changed.connect(self._show)
        self._show()

    def _group(self, buttons, column: bool = False) -> QWidget:
        holder, group = QWidget(), QButtonGroup(self)
        box = QVBoxLayout(holder) if column else QHBoxLayout(holder)
        box.setContentsMargins(0, 0, 0, 0)
        for button in buttons:
            group.addButton(button)
            box.addWidget(button)
        if not column:
            box.addStretch(1)
        return holder

    def wanted(self) -> tuple[tuple[float, float], str]:
        same = self.near is not None and self.size.currentIndex() == 0
        self.turn.setEnabled(not same)
        w, h = self.size.currentData()
        if not same and self.wide.isChecked():
            w, h = h, w
        return (w, h), next(k for k, b in self.styles.items() if b.isChecked())

    def _show(self) -> None:
        (w, h), style = self.wanted()
        k = min(180 / w, 220 / h) * self.devicePixelRatioF()
        self.go.setEnabled(not self.back.waiting)
        source = blank.make((w, h), 1, style, back=self.back.value())
        picture = QPixmap.fromImage(render(source, 0, max(20, round(w * k))))
        p = QPainter(picture)
        p.setPen(QColor("#94A3B8"))
        p.drawRect(0, 0, picture.width() - 1, picture.height() - 1)
        p.end()
        picture.setDevicePixelRatio(self.devicePixelRatioF())
        self.preview.setPixmap(picture)

    def _finish(self) -> None:
        size, style = self.wanted()
        self.source = blank.make(size, self.count.value(), style, back=self.back.value())
        self.place = next((k for k, b in self.places.items() if b.isChecked()), "end")
        self.accept()
