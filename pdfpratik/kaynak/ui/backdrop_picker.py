"""Arka plan seçimi: beyaz, renk veya resim. Boş PDF ile Filigran pencerelerinde aynısı kullanılır."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QButtonGroup, QFileDialog, QHBoxLayout, QLabel, QRadioButton, QSlider, QVBoxLayout, QWidget

from core.backdrop import Backdrop, readable
from core.lang import T_
from ui.reader_view import SwatchRow
from ui.widgets import Button, show_error

COLORS = (("#FFF8E1", T_("Krem")), ("#FEF3C7", T_("Açık sarı")), ("#E0F2FE", T_("Açık mavi")), ("#DCFCE7", T_("Açık yeşil")),
          ("#FCE7F3", T_("Açık pembe")), ("#EDE9FE", T_("Açık mor")), ("#F1F5F9", T_("Açık gri")))


class BackdropPicker(QWidget):
    changed = Signal()

    def __init__(self, back: Backdrop | None = None, white: bool = False):
        """`white`: yanında "Beyaz" seçeneği de olsun (boş sayfa)."""
        super().__init__()
        back = back or Backdrop()
        self._image = back.image
        self._color = back.color or self._rgb(COLORS[0][0])
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(7)
        self.white, self.plain, self.picture = QRadioButton(T_("Beyaz")), QRadioButton(T_("Renk")), QRadioButton(T_("Resim"))
        group, row = QButtonGroup(self), QHBoxLayout()
        for button in (self.white, self.plain, self.picture):
            group.addButton(button)
            row.addWidget(button)
        row.addStretch(1)
        self.white.setVisible(white)
        box.addLayout(row)
        (self.picture if back.image else self.white if white and back.empty else self.plain).setChecked(True)

        self.colors = SwatchRow([c for c, _ in COLORS], True)
        for button, (_, name) in zip(self.colors.buttons, COLORS):
            button.setToolTip(name)
            button.setAccessibleName(name)
        self.colors.set_current(QColor.fromRgbF(*self._color).name())
        self.colors.picked.connect(self._pick_color)
        box.addWidget(self.colors, 0, Qt.AlignmentFlag.AlignLeading)

        self.image_part = QWidget()
        part = QVBoxLayout(self.image_part)
        part.setContentsMargins(0, 0, 0, 0)
        part.setSpacing(7)
        self.choose = Button("", "image")
        self.choose.setAutoDefault(False)
        self.choose.clicked.connect(self._choose)
        part.addWidget(self.choose, 0, Qt.AlignmentFlag.AlignLeading)
        line = QHBoxLayout()
        self.strength = QSlider(Qt.Orientation.Horizontal, minimum=10, maximum=100, value=back.strength)
        self.strength.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.strength.setAccessibleName(T_("Resmin koyuluğu"))
        self.share = QLabel(f"%{back.strength}", objectName="Sub")
        self.share.setMinimumWidth(38)
        self.strength.valueChanged.connect(lambda v: (self.share.setText(f"%{v}"), self.changed.emit()))
        line.addWidget(QLabel(T_("Resmin koyuluğu")))
        line.addWidget(self.strength, 1)
        line.addWidget(self.share)
        part.addLayout(line)
        box.addWidget(self.image_part)
        for button in (self.white, self.plain, self.picture):
            button.toggled.connect(self._sync)
        self._sync(False)

    @staticmethod
    def _rgb(color: str) -> tuple[float, float, float]:
        c = QColor(color)
        return c.redF(), c.greenF(), c.blueF()

    def _sync(self, on: bool) -> None:
        self.colors.setVisible(self.plain.isChecked())
        self.image_part.setVisible(self.picture.isChecked())
        self.choose.setText(" " + (T_("Resim seçildi, değiştir…") if self._image else T_("Resim seç…")))
        if on:
            self.changed.emit()

    def _pick_color(self, color: str) -> None:
        self._color = self._rgb(color)
        self.changed.emit()

    def _choose(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, T_("Arka Plan Resmini Seç"), str(Path.home()),
                                              T_("Resim (*.png *.jpg *.jpeg *.bmp *.webp)"))
        if not path:
            return
        try:
            data = Path(path).read_bytes()
        except OSError:
            data = b""
        if not readable(data):
            show_error(self, T_("Bu resim açılamadı."))
            return
        self._image = data
        self._sync(True)

    def value(self) -> Backdrop | None:
        """Seçilen arka plan. Beyazsa veya resim henüz seçilmediyse None."""
        if self.plain.isChecked():
            return Backdrop(color=self._color)
        if self.picture.isChecked() and self._image:
            return Backdrop(image=self._image, strength=self.strength.value())
        return None

    @property
    def waiting(self) -> bool:
        """Resim denmiş ama resim seçilmemiş."""
        return self.picture.isChecked() and not self._image
