"""Hangi sayfalara konacağını soran parçalar."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QDialog, QHBoxLayout, QLabel, QLineEdit, QRadioButton, QVBoxLayout, QWidget

from core.page_ranges import parse_ranges
from ui.widgets import Button
from core.lang import T_


class PagePicker(QWidget):
    changed = Signal()

    def __init__(self, count: int, current: int, others: bool = False):
        """`others`: nesne baktığın sayfada zaten var, yalnızca ötekiler sorulur."""
        super().__init__()
        self.count, self.current = count, current
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        group = QButtonGroup(self)
        self.this = QRadioButton(T_("Yalnızca bu sayfaya ({0}. sayfa)").format(current + 1))
        self.every = QRadioButton(T_("Bütün sayfalara ({0} sayfa)").format(count))
        self.typed = QRadioButton(T_("Seçtiğim sayfalara:"))
        self.edit = QLineEdit(placeholderText=T_("örnek: 1, 3, 5-8"))
        self.edit.setAccessibleName(T_("Sayfalar"))
        self.edit.textEdited.connect(lambda: (self.typed.setChecked(True), self.changed.emit()))
        for button in (self.this, self.every, self.typed):
            group.addButton(button)
            button.toggled.connect(self.changed)
        box.addWidget(self.this)
        box.addWidget(self.every)
        row = QHBoxLayout()
        row.addWidget(self.typed)
        row.addWidget(self.edit, 1)
        box.addLayout(row)
        self.this.setHidden(others)
        (self.every if others else self.this).setChecked(True)

    def pages(self) -> list[int] | None:
        """Sayfa sıraları; yazım yanlışsa None."""
        if self.this.isChecked():
            return [self.current]
        return list(range(self.count)) if self.every.isChecked() else parse_ranges(self.edit.text(), self.count)


class SpreadDialog(QDialog):
    """Seçili imza, damga, resim veya yazıyı öteki sayfalara da koyar."""

    def __init__(self, parent, count: int, current: int):
        super().__init__(parent)
        self.setWindowTitle(T_("Öteki Sayfalara da Koy"))
        self.setMinimumWidth(480)
        box = QVBoxLayout(self)
        box.setContentsMargins(26, 20, 26, 20)
        box.setSpacing(12)
        box.addWidget(QLabel(T_("Aynı yere, hangi sayfalara konsun?"), objectName="Section"))
        self.picker = PagePicker(count, current, True)
        box.addWidget(self.picker)
        row = QHBoxLayout()
        row.addWidget(QLabel(T_("Geri Al ile hepsi birden döner."), objectName="Sub"), 1)
        cancel = Button(T_("Vazgeç"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.go = Button(T_("Koy"), "pages", "PrimaryButton")
        self.go.setDefault(True)
        self.go.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(self.go)
        box.addLayout(row)
        self.picker.changed.connect(self._sync)
        self._sync()

    def pages(self) -> list[int]:
        return [n for n in self.picker.pages() or () if n != self.picker.current]

    def _sync(self) -> None:
        self.go.setEnabled(bool(self.pages()))
