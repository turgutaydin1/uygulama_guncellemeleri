"""Böl penceresi: nasıl bölüneceğini sorar, oluşacak dosyaları önceden gösterir."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QRadioButton,
                               QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from core.page_ranges import parse_parts
from ui.tips import TipLine
from ui.widgets import Button, IconLabel
from core.lang import T_

SHOWN = 60  # listede en çok bu kadar dosya çizilir


def range_text(pages: list[int]) -> str:
    if len(pages) > 1 and pages == list(range(pages[0], pages[-1] + 1)):
        return T_("Sayfa {0} – {1}").format(pages[0] + 1, pages[-1] + 1)
    return T_("Sayfa ") + ", ".join(str(n + 1) for n in pages[:6]) + ("…" if len(pages) > 6 else "")


class SplitDialog(QDialog):
    """Kapanınca `parts` her dosyaya girecek sayfaları taşır."""

    def __init__(self, parent, name: str, count: int):
        super().__init__(parent)
        self.setWindowTitle(T_("PDF'i Böl"))
        self.resize(660, 560)
        self.name, self.total = name, count
        self.parts: list[list[int]] = []
        box = QVBoxLayout(self)
        box.setContentsMargins(26, 18, 26, 20)
        box.setSpacing(10)
        box.addWidget(TipLine("split"))
        box.addWidget(QLabel(T_("PDF nasıl bölünsün?"), objectName="Section"))
        box.addWidget(QLabel(T_("{0}.pdf, {1} sayfa").format(name, count), objectName="Sub", textFormat=Qt.TextFormat.PlainText))
        group = QButtonGroup(self)
        self.single = QRadioButton(T_("Her sayfa ayrı dosya olsun"))
        self.every, self.typed = QRadioButton(T_("Her")), QRadioButton(T_("Yazdığım sayfaları ayır:"))
        self.step = QSpinBox(minimum=1, maximum=max(1, count - 1), value=max(1, min(10, (count + 1) // 2)))
        self.step.setFixedWidth(76)
        self.step.setAccessibleName(T_("Kaç sayfada bir"))
        self.edit = QLineEdit(placeholderText=T_("örnek: 1-{0}, {1}-{2}").format(max(1, count // 2), count // 2 + 1, count))
        self.edit.setAccessibleName(T_("Ayrılacak sayfalar"))
        for button in (self.every, self.single, self.typed):
            group.addButton(button)
            button.toggled.connect(self._sync)
        box.addWidget(self.single)
        row = QHBoxLayout()
        row.addWidget(self.every)
        row.addWidget(self.step)
        row.addWidget(QLabel(T_("sayfada bir ayır")))
        row.addStretch(1)
        box.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(self.typed)
        row.addWidget(self.edit, 1)
        box.addLayout(row)
        hint = QLabel(T_("Virgülle ayırdığın her aralık ayrı dosya olur."), objectName="Sub")
        hint.setContentsMargins(26, 0, 0, 0)
        box.addWidget(hint)
        self.step.valueChanged.connect(lambda: (self.every.setChecked(True), self._sync()))
        self.edit.textEdited.connect(lambda: (self.typed.setChecked(True), self._sync()))
        self.result_text = QLabel("", objectName="Section")
        box.addWidget(self.result_text)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box.addWidget(self.area, 1)
        self.note = QLabel("", objectName="Warning")
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        row = QHBoxLayout()
        row.addWidget(QLabel(T_("Önce sonucu görürsün, sonra kaydedersin."), objectName="Sub"), 1)
        cancel = Button(T_("Vazgeç"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.go = Button(T_("Böl ve Göster"), "split-files", "PrimaryButton")
        self.go.setDefault(True)
        self.go.clicked.connect(self._finish)
        row.addWidget(cancel)
        row.addWidget(self.go)
        box.addLayout(row)
        self.every.setChecked(True)

    def wanted(self) -> list[list[int]] | None:
        if self.single.isChecked():
            return [[n] for n in range(self.total)]
        if self.every.isChecked():
            step = self.step.value()
            return [list(range(n, min(n + step, self.total))) for n in range(0, self.total, step)]
        return parse_parts(self.edit.text(), self.total) if self.edit.text().strip() else []

    def file_name(self, n: int, count: int) -> str:
        return f"{self.name}_{n:0{len(str(count))}}.pdf"

    def _sync(self) -> None:
        parts = self.wanted()
        self.note.setText("")
        if parts is None:
            self.note.setText(T_("Sayfaları “1-3, 4-10” gibi yaz. Belge {0} sayfa.").format(self.total))
        elif parts and self.typed.isChecked():
            left = sorted(set(range(self.total)) - {n for part in parts for n in part})
            if left:
                self.note.setText(T_("{0} hiçbir dosyaya girmiyor.").format(range_text(left)))
        parts = parts or []
        self.parts = parts
        self.result_text.setText(T_("Şu dosyalar oluşacak: {0} dosya").format(len(parts)) if parts else "")
        self.go.setEnabled(bool(parts))
        inner = QWidget()
        grid = QGridLayout(inner)
        grid.setContentsMargins(0, 0, 6, 0)
        grid.setSpacing(10)
        for n, pages in enumerate(parts[:SHOWN]):
            card = QFrame(objectName="Card")
            card.setFixedHeight(92)
            col = QVBoxLayout(card)
            col.setSpacing(2)
            center = Qt.AlignmentFlag.AlignHCenter
            col.addWidget(IconLabel("file", 24), 0, center)
            for text, name in ((self.file_name(n + 1, len(parts)), ""), (range_text(pages), "Sub")):
                label = QLabel(text, alignment=center, textFormat=Qt.TextFormat.PlainText, objectName=name)
                label.setMinimumWidth(10)
                label.setToolTip(text)
                col.addWidget(label)
            grid.addWidget(card, n // 3, n % 3)
        for n in range(3):
            grid.setColumnStretch(n, 1)
        if len(parts) > SHOWN:
            grid.addWidget(QLabel(T_("ve {0} dosya daha").format(len(parts) - SHOWN), objectName="Sub"), SHOWN // 3, 0, 1, 3)
        grid.setRowStretch(grid.rowCount(), 1)
        self.area.setWidget(inner)

    def _finish(self) -> None:
        self.parts = self.wanted() or []
        self.accept()
