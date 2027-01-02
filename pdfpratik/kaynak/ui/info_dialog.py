"""Belge bilgileri ve sayfa boyutu eşitleme pencereleri."""
from __future__ import annotations

from collections import Counter

from PySide6.QtWidgets import QButtonGroup, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QRadioButton, QVBoxLayout

from core.blank import SIZES
from core.resize import INFO, differs, target_for
from ui.widgets import Button
from core.lang import T_


class _Asking(QDialog):
    def _buttons(self, box, text: str, icon: str, note: str) -> None:
        row = QHBoxLayout()
        row.addWidget(QLabel(note, objectName="Sub"), 1)
        cancel = Button(T_("Vazgeç"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.go = Button(text, icon, "PrimaryButton")
        self.go.setDefault(True)
        self.go.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(self.go)
        box.addLayout(row)


class InfoDialog(_Asking):
    def __init__(self, parent, facts, info: dict[str, str]):
        super().__init__(parent)
        self.setWindowTitle(T_("Belge Bilgileri"))
        self.setMinimumWidth(640)
        self._first = {k: info.get(k) or "" for k, _ in INFO}
        box = QVBoxLayout(self)
        box.setContentsMargins(26, 20, 26, 20)
        box.setSpacing(12)
        form = QFormLayout()
        form.setVerticalSpacing(8)
        for name, value in facts:
            label = QLabel(value)
            label.setWordWrap(True)
            form.addRow(name, label)
        self.edits = {}
        for key, name in INFO:
            edit = QLineEdit(self._first[key])
            edit.setAccessibleName(name)
            edit.textChanged.connect(self._sync)
            self.edits[key] = edit
            form.addRow(name, edit)
        box.addLayout(form)
        self._buttons(box, T_("Değiştir ve Göster"), "info", T_("Önce sonucu görürsün, sonra kaydedersin."))
        self._sync()

    @property
    def info(self) -> dict[str, str]:
        return {k: e.text().strip() for k, e in self.edits.items()}

    def _sync(self) -> None:
        self.go.setEnabled(self.info != {k: v.strip() for k, v in self._first.items()})


class EqualDialog(_Asking):
    """Kapanınca `paper` seçilen kâğıt boyunu taşır."""

    def __init__(self, parent, sizes):
        super().__init__(parent)
        self.setWindowTitle(T_("Sayfa Boyutlarını Eşitle"))
        self.setMinimumWidth(640)
        self.sizes = sizes
        common = Counter((round(min(s)), round(max(s))) for s in sizes).most_common(1)[0][0]
        self._common = next(tuple(sorted(s)) for s in sizes if (round(min(s)), round(max(s))) == common)
        box = QVBoxLayout(self)
        box.setContentsMargins(26, 20, 26, 20)
        box.setSpacing(10)
        box.addWidget(QLabel(T_("Bütün sayfalar hangi boyda olsun?"), objectName="Section"))
        group = QButtonGroup(self)
        self.usual = QRadioButton(T_("Belgede en çok kullanılan boy ({0})").format(self._cm(self._common)))
        row = QHBoxLayout()
        self.pick = QRadioButton(T_("Kâğıt boyu seç:"), checked=True)
        self.choice = QComboBox()
        self.choice.setAccessibleName(T_("Kâğıt boyu"))
        for _, text, size in SIZES:
            self.choice.addItem(text, size)
        row.addWidget(self.pick)
        row.addWidget(self.choice, 1)
        box.addLayout(row)
        box.addWidget(self.usual)
        for button in (self.usual, self.pick):
            group.addButton(button)
            button.toggled.connect(self._sync)
        self.choice.activated.connect(lambda: (self.pick.setChecked(True), self._sync()))
        self.note = QLabel("", objectName="Sub")
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        self._buttons(box, T_("Eşitle ve Göster"), "fit-page", T_("Önce sonucu görürsün, sonra kaydedersin."))
        self._sync()

    @staticmethod
    def _cm(size) -> str:
        return " × ".join(f"{v / 72 * 2.54:.1f}".replace(".", ",") for v in size) + " cm"

    @property
    def paper(self) -> tuple[float, float]:
        return self._common if self.usual.isChecked() else self.choice.currentData()

    def _sync(self) -> None:
        count = sum(differs(s, target_for(s, self.paper)) for s in self.sizes)
        self.note.setText(T_("{0} sayfa değişecek. İçerik bozulmadan ölçeklenir, yatay sayfa yatay kalır.").format(count) if count else
                          T_("Bütün sayfalar zaten bu boyda."))
        self.go.setEnabled(count > 0)
