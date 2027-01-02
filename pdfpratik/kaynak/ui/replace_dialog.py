"""Bul ve Değiştir penceresi: önce nerelerin değişeceğini gösterir."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QVBoxLayout)

from core import replacer
from ui.tips import TipLine
from ui.widgets import Button, run_busy, show_error
from core.lang import T_


class ReplaceDialog(QDialog):
    """Kapanınca `chosen` değişecek yerleri, `new` yeni yazıyı taşır."""

    def __init__(self, parent, document, start: str = ""):
        super().__init__(parent)
        self.setWindowTitle(T_("Bul ve Değiştir"))
        self.resize(720, 620)
        self.document, self.chosen, self.new = document, [], ""
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 18, 24, 18)
        box.setSpacing(10)
        box.addWidget(TipLine("swap"))
        form = QFormLayout()
        form.setVerticalSpacing(8)
        self.old_edit, self.new_edit = QLineEdit(start, placeholderText=T_("aranacak kelime")), QLineEdit(
            placeholderText=T_("yerine yazılacak (boş bırakırsan silinir)"))
        self.old_edit.setAccessibleName(T_("Aranacak"))
        self.new_edit.setAccessibleName(T_("Yerine yazılacak"))
        form.addRow(T_("Bul"), self.old_edit)
        form.addRow(T_("Yerine yaz"), self.new_edit)
        box.addLayout(form)
        row = QHBoxLayout()
        self.whole = QCheckBox(T_("Ekli halleri de bul (Havalimanında gibi)"), checked=True)
        self.case = QCheckBox(T_("Büyük küçük harf aynı olsun"))
        row.addWidget(self.whole)
        row.addWidget(self.case)
        row.addStretch(1)
        self.toggle = Button(T_("Hiçbirini Seçme"))
        self.toggle.clicked.connect(self._toggle_all)
        row.addWidget(self.toggle)
        box.addLayout(row)
        self.found = QLabel("", objectName="Section")
        box.addWidget(self.found)
        self.list = QListWidget()
        self.list.setAccessibleName(T_("Bulunan yerler"))
        self.list.itemChanged.connect(self._count)
        box.addWidget(self.list, 1)
        self.note = QLabel("", objectName="Sub")
        self.note.setWordWrap(True)
        box.addWidget(self.note)
        row = QHBoxLayout()
        row.addWidget(QLabel(T_("Belgede hemen görürsün, Geri Al ile dönersin."), objectName="Sub"), 1)
        cancel = Button(T_("Vazgeç"))
        cancel.clicked.connect(self.reject)
        self.go = Button(T_("Değiştir"), "text-edit", "PrimaryButton")
        self.go.setDefault(True)
        self.go.clicked.connect(self._finish)
        for button in (cancel, self.toggle):
            button.setAutoDefault(False)
        row.addWidget(cancel)
        row.addWidget(self.go)
        box.addLayout(row)
        self._timer = QTimer(self, singleShot=True, interval=350)
        self._timer.timeout.connect(self.search)
        self.old_edit.textChanged.connect(self._timer.start)
        self.whole.toggled.connect(self.search)
        self.case.toggled.connect(self.search)
        self.new_edit.textChanged.connect(self._count)
        self.search()

    def search(self, *_) -> None:
        self._timer.stop()
        needle, case, whole, pages = self.old_edit.text(), self.case.isChecked(), not self.whole.isChecked(), self.document.pages
        try:
            hits = run_busy(self, T_("Aranıyor…"), lambda report: replacer.find(pages, needle, case, whole, report), progress=True) \
                if needle.strip() else []
        except InterruptedError:
            return
        except Exception as exc:
            show_error(self, T_("Aranamadı: {0}").format(exc))
            return
        self.list.blockSignals(True)
        self.list.clear()
        for h in hits:
            item = QListWidgetItem(T_("Sayfa {0}   •   {1}【{2}】{3}").format(h.page + 1, h.before, h.text, h.after))
            item.setData(Qt.ItemDataRole.UserRole, h)
            if h.turned:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                item.setText(item.text() + T_("   (yan duran yazı, değiştirilemez)"))
                item.setCheckState(Qt.CheckState.Unchecked)
            else:
                item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked if h.near else Qt.CheckState.Checked)
                if h.near:
                    item.setText(item.text() + T_("   (tam okunamadı, doğruysa işaretle)"))
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.note.setText("" if hits or not needle.strip() else
                          T_("Bulunamadı. Yazımı kontrol et; kelimenin yalnızca başını yazmayı da deneyebilirsin."))
        self._count()

    def _checked(self) -> list:
        items = (self.list.item(i) for i in range(self.list.count()))
        return [i.data(Qt.ItemDataRole.UserRole) for i in items if i.checkState() == Qt.CheckState.Checked]

    def _count(self, *_) -> None:
        total, chosen = self.list.count(), len(self._checked())
        self.found.setText(T_("{0} yer bulundu, {1} seçili").format(total, chosen) if total else T_("Nerelerin değişeceği burada görünür"))
        self.toggle.setVisible(total > 0)
        self.toggle.setText(T_("Hiçbirini Seçme") if chosen else T_("Hepsini Seç"))
        self.go.setText(" " + (T_("{0} Yeri Değiştir") if self.new_edit.text() else T_("{0} Yeri Sil")).format(chosen) if chosen else T_(" Değiştir"))
        if total:
            long = len(self.new_edit.text().strip()) > 1.2 * len(self.old_edit.text().strip())
            self.note.setText(T_("Yeni yazı eskisinden uzun. Taranmış sayfada satır kaydırılamadığı için yerine sığacak kadar küçülür.")
                              if long and any(h.spot for h in self._checked()) else "")
        self.go.setEnabled(chosen > 0 and self.new_edit.text() != self.old_edit.text())

    def _toggle_all(self) -> None:
        state = Qt.CheckState.Unchecked if self._checked() else Qt.CheckState.Checked
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            if self.list.item(i).flags() & Qt.ItemFlag.ItemIsUserCheckable:
                self.list.item(i).setCheckState(state)
        self.list.blockSignals(False)
        self._count()

    def _finish(self) -> None:
        if self._timer.isActive():  # yazarken hemen Enter'a basıldı: önce liste güncellensin
            self.search()
            return
        self.chosen, self.new = self._checked(), self.new_edit.text()
        self.accept()
