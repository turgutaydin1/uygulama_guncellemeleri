"""Dönüştürme: önce sorar, sonucu kaydetmeden gösterir."""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QRadioButton, QVBoxLayout, QWidget)

from core.page_ranges import parse_ranges
from core.pdf_document import unique_path
from ui import icons
from ui.share import ShareRow
from ui.widgets import Button, ask, open_in_system, show_error
from core.lang import T_

KINDS = (("docx", "Word", T_("Yazısını değiştirebileceğin belge"), "word"), ("xlsx", "Excel", T_("Belgedeki tablolar"), "excel"),
         ("jpg", T_("Resim JPG"), T_("Fotoğraf için, küçük dosya"), "image"), ("png", T_("Resim PNG"), T_("Yazı ve çizim için, net"), "image"))
QUALITY = ((300, T_("Yüksek, baskı için (300 DPI)")), (150, T_("Orta, ekran için (150 DPI)")), (96, T_("Küçük, e-posta için (96 DPI)")))


class ConvertDialog(QDialog):
    """Kapanınca `fmt`, `pages` (sayfa sıraları) ve `dpi` seçilenleri taşır."""

    def __init__(self, parent, name: str, count: int, current: int, fmt: str = "docx", selected=()):
        super().__init__(parent)
        self.setWindowTitle(T_("Dönüştür"))
        self.setMinimumWidth(620)
        self.total, self.current, self.selected = count, current, list(selected)
        self.fmt, self.pages, self.dpi = fmt, [], 300
        box = QVBoxLayout(self)
        box.setContentsMargins(26, 20, 26, 20)
        box.setSpacing(9)
        box.addWidget(QLabel(T_("“{0}” neye çevrilsin?").format(name), objectName="Section", textFormat=Qt.TextFormat.PlainText))
        self.kinds = QButtonGroup(self)
        self.kind_buttons = {}
        for key, title, sub, icon in KINDS:
            button = QRadioButton(f"{title}:  {sub}", checked=key == fmt)
            button.setIcon(icons.icon(icon, 18))
            button.toggled.connect(self._sync)
            self.kinds.addButton(button)
            self.kind_buttons[key] = button
            box.addWidget(button)
        self.quality_row = QWidget()
        row = QHBoxLayout(self.quality_row)
        row.setContentsMargins(26, 0, 0, 0)
        row.addWidget(QLabel(T_("Resim kalitesi:")))
        self.quality = QComboBox()
        for dpi, text in QUALITY:
            self.quality.addItem(text, dpi)
        self.quality.setAccessibleName(T_("Resim kalitesi"))
        row.addWidget(self.quality)
        row.addStretch(1)
        box.addWidget(self.quality_row)
        box.addSpacing(6)
        box.addWidget(QLabel(T_("Hangi sayfalar?"), objectName="Section"))
        scopes = QButtonGroup(self)
        self.every = QRadioButton(T_("Bütün sayfalar ({0})").format(count))
        self.chosen = QRadioButton(T_("Seçtiğim {0} sayfa").format(len(self.selected)))
        self.this = QRadioButton(T_("Yalnızca baktığım sayfa ({0})").format(current + 1))
        self.typed = QRadioButton(T_("Şu sayfalar:"))
        for button in (self.every, self.chosen, self.this, self.typed):
            scopes.addButton(button)
            button.toggled.connect(self._sync)
        self.edit = QLineEdit(placeholderText=T_("örnek: 1-3, 5"))
        self.edit.setAccessibleName(T_("Sayfa aralığı"))
        self.edit.textEdited.connect(lambda: (self.typed.setChecked(True), self._sync()))
        box.addWidget(self.every)
        box.addWidget(self.chosen)
        box.addWidget(self.this)
        row = QHBoxLayout()
        row.addWidget(self.typed)
        row.addWidget(self.edit, 1)
        box.addLayout(row)
        self.chosen.setVisible(bool(self.selected))
        self.this.setVisible(count > 1 and not self.selected)
        box.addStretch(1)
        row = QHBoxLayout()
        row.addWidget(QLabel(T_("Önce sonucu görürsün, sonra kaydedersin."), objectName="Sub"), 1)
        cancel = Button(T_("Vazgeç"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.go = Button(T_("Çevir ve Göster"), "convert", "PrimaryButton")
        self.go.setDefault(True)
        self.go.clicked.connect(self._finish)
        row.addWidget(cancel)
        row.addWidget(self.go)
        box.addLayout(row)
        (self.chosen if self.selected else self.every).setChecked(True)
        self._sync()

    def _pages(self) -> list[int] | None:
        if self.chosen.isChecked():
            return self.selected
        if self.this.isChecked():
            return [self.current]
        if self.typed.isChecked():
            return parse_ranges(self.edit.text(), self.total)
        return list(range(self.total))

    def _sync(self) -> None:
        self.fmt = next((k for k, b in self.kind_buttons.items() if b.isChecked()), self.fmt)
        self.quality_row.setVisible(self.fmt in ("jpg", "png"))
        if hasattr(self, "go"):
            self.go.setEnabled(bool(self._pages()))

    def _finish(self) -> None:
        self.pages, self.dpi = self._pages(), self.quality.currentData()
        self.accept()


class ResultDialog(QDialog):
    """PDF olmayan sonuçlar: bakılır, paylaşılır, beğenilirse kaydedilir. `saved` kaydedilen dosyaları taşır."""

    def __init__(self, parent, files, folder: str, note: str = ""):
        super().__init__(parent)
        self.setWindowTitle(T_("Sonuç"))
        self.files = [Path(f) for f in files]
        self.folder = folder
        self.saved: list[Path] = []
        count = len(self.files)
        self.setMinimumWidth(640)
        self.resize(660, 470 if count > 1 or self._is_image(self.files[0]) else 330)
        box = QVBoxLayout(self)
        box.setContentsMargins(26, 20, 26, 20)
        box.setSpacing(10)
        title = T_("“{0}” hazır").format(self.files[0].name) if count == 1 else T_("{0} dosya hazır").format(count)
        box.addWidget(QLabel(T_("{0}, henüz kaydedilmedi").format(title), objectName="Section", textFormat=Qt.TextFormat.PlainText))
        box.addWidget(QLabel(T_("Bakmak için çift tıkla veya seçip Aç ve Bak'a bas."), objectName="Sub"))
        self.list = QListWidget()
        self.list.setAccessibleName(T_("Sonuçlar"))
        self.list.setIconSize(QSize(64, 64))
        for path in self.files:
            size = path.stat().st_size
            text = f"{size / 1048576:.1f} MB".replace(".", ",") if size >= 1048576 else f"{max(1, round(size / 1024))} KB"
            item = QListWidgetItem(self._icon(path), f"{path.name}\n{text}")
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda i: open_in_system(i.data(Qt.ItemDataRole.UserRole)))
        box.addWidget(self.list, 1)
        if note:
            label = QLabel(note, objectName="Sub")
            label.setWordWrap(True)
            box.addWidget(label)
        self.share = ShareRow(self.files)
        box.addWidget(self.share)
        box.addWidget(self.share.note)
        row = QHBoxLayout()
        self.look = Button(T_("Aç ve Bak"), "read")
        self.look.clicked.connect(lambda: open_in_system(self.list.currentItem().data(Qt.ItemDataRole.UserRole)))
        self.discard = Button(T_("Vazgeç"))
        self.discard.clicked.connect(self.reject)
        self.keep = Button(T_("Kaydet…") if count == 1 else T_("Hepsini Kaydet…"), "save", "PrimaryButton")
        self.keep.clicked.connect(self.save)
        for button in (self.look, self.discard, self.keep):
            button.setAutoDefault(False)
        row.addWidget(self.look)
        row.addStretch(1)
        row.addWidget(self.discard)
        row.addWidget(self.keep)
        box.addLayout(row)

    @staticmethod
    def _is_image(path: Path) -> bool:
        return path.suffix.lower() in (".jpg", ".png")

    def _icon(self, path: Path) -> QIcon:
        if not self._is_image(path):
            return icons.icon({".docx": "word", ".xlsx": "excel"}.get(path.suffix.lower(), "file"), 40)
        reader = QImageReader(str(path))
        reader.setScaledSize(reader.size().scaled(128, 128, Qt.AspectRatioMode.KeepAspectRatio))
        return QIcon(QPixmap.fromImage(reader.read()))

    def save(self) -> None:
        if len(self.files) == 1:
            source = self.files[0]
            name, _ = QFileDialog.getSaveFileName(self, T_("Kaydet"), str(Path(self.folder) / source.name), f"*{source.suffix}",
                                                  options=QFileDialog.Option.DontConfirmOverwrite)
            if not name:
                return
            target = Path(name)
            if target.suffix.lower() != source.suffix.lower():
                target = target.with_name(target.name + source.suffix)
            if target.exists() and ask(self, T_("“{0}” zaten var. Üzerine yazılsın mı?").format(target.name),
                                       [(T_("Vazgeç"), None, "PlainButton"), (T_("Üzerine Yaz"), True, "PrimaryButton")],
                                       "warning") is None:
                return
            pairs = [(source, target)]
        else:
            folder = QFileDialog.getExistingDirectory(self, T_("Nereye Kaydedilsin?"), self.folder)
            if not folder:
                return
            pairs = [(f, None) for f in self.files]
        done = []
        try:
            for source, target in pairs:
                target = target or unique_path(Path(folder) / source.name)
                shutil.copyfile(source, target)
                done.append(target)
        except OSError as exc:
            show_error(self, T_("Kaydedilemedi: {0}").format(exc.strerror or exc))
            return
        self.saved = done
        self.accept()
