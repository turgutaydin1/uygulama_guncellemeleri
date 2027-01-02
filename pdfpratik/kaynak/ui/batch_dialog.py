"""Toplu işlem penceresi: aynı işi birçok dosyaya uygular."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
                               QHeaderView, QLabel, QProgressBar, QRadioButton, QStackedWidget, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from core import batch, share
from core.compressor import PROFILES
from core.pdf_document import ALL_EXTS
from core.security import Protection
from core.stamp import Stamp
from ui.page_desk import dropped_paths
from ui.security_dialog import StrengthBar, _password
from ui.stamp_dialog import StampDialog
from ui.tips import TipLine
from ui.widgets import Button, IconButton, ask
from core.lang import T_

PATH = Qt.ItemDataRole.UserRole


class _Runner(QThread):
    started_one = Signal(int)
    finished_one = Signal(int, object)
    failed = Signal(str)

    def __init__(self, paths, options, parent=None):
        super().__init__(parent)
        self.paths, self.options = paths, options

    def run(self) -> None:
        def report(done: int, total: int) -> None:
            if self.isInterruptionRequested():
                raise InterruptedError
        report.stopped = self.isInterruptionRequested
        try:
            batch.run(self.paths, self.options, report, started=self.started_one.emit, finished=self.finished_one.emit)
        except InterruptedError:
            pass
        except Exception as exc:
            self.failed.emit(str(exc))


class BatchDialog(QDialog):
    """Kapanınca `outputs` geçici sonuçları, `notes` her birinin açıklamasını taşır. Hiçbir şey kaydedilmez."""

    def __init__(self, parent, paths=(), job: str = "", folder: str = ""):
        super().__init__(parent)
        self.setWindowTitle(T_("Toplu İşlem"))
        self.resize(760, 680)
        self.setAcceptDrops(True)
        self._start_folder = folder
        self.unsupported = ""
        self.outputs: list[Path] = []
        self.notes: list[str] = []
        self.password, self.combined = "", False
        self.place: Path | None = None  # geçici sonuç klasörü
        self.stamp: Stamp | None = None
        self.runner: _Runner | None = None
        self.results: dict[int, batch.Result] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(10)
        root.addWidget(TipLine("batch"))
        row = QHBoxLayout()
        row.addWidget(QLabel(T_("Dosyalar"), objectName="Section"))
        self.count = QLabel("", objectName="Sub")
        row.addWidget(self.count, 1)
        self.add_button = Button(T_("Dosya Ekle"), "plus", "BrandButton")
        self.add_button.clicked.connect(self._choose)
        self.remove_button = Button(T_("Listeden Çıkar"), "trash")
        self.remove_button.clicked.connect(self._remove)
        self.up = IconButton("chevron-up", T_("Seçili dosyayı yukarı al"), 32, 18)
        self.down = IconButton("chevron-down", T_("Seçili dosyayı aşağı al"), 32, 18)
        self.up.clicked.connect(lambda: self._shift(-1))
        self.down.clicked.connect(lambda: self._shift(1))
        row.addWidget(self.up)
        row.addWidget(self.down)
        for button in (self.remove_button, self.add_button):
            button.setAutoDefault(False)
            row.addWidget(button)
        root.addLayout(row)
        self.list = QTreeWidget()
        self.list.setHeaderLabels([T_("Dosya"), T_("Durum")])
        self.list.setRootIsDecorated(False)
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)  # sırayı sürükleyerek değiştirme
        self.list.model().rowsInserted.connect(lambda *_: QTimer.singleShot(0, self, self._number))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setAccessibleName(T_("İşlenecek dosyalar"))
        self.list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.list.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.list.setColumnWidth(1, 320)
        self.list.itemSelectionChanged.connect(self._sync)
        root.addWidget(self.list, 1)

        self.settings_part = QWidget()
        form = QFormLayout(self.settings_part)
        form.setContentsMargins(0, 4, 0, 4)
        form.setVerticalSpacing(10)
        self.job = QComboBox()
        self.job.addItem(T_("Seç…"), "")
        for key, (text, _) in batch.JOBS.items():
            self.job.addItem(text, key)
        self.job.setAccessibleName(T_("Yapılacak iş"))
        form.addRow(T_("Ne yapılsın?"), self.job)
        self.stack = QStackedWidget()
        self.pages = {"compress": self._compress_page(), "encrypt": self._encrypt_page(), "stamp": self._stamp_page()}
        self.empty_page = QLabel("", objectName="Sub")
        self.empty_page.setWordWrap(True)
        for page in (*self.pages.values(), self.empty_page):
            self.stack.addWidget(page)
        form.addRow("", self.stack)
        self.shape_part = QWidget()
        shape = QVBoxLayout(self.shape_part)
        shape.setContentsMargins(0, 0, 0, 0)
        shape.setSpacing(6)
        self.one = QRadioButton(T_("Hepsi tek dosya olsun (yukarıdaki sırayla)"))
        self.apart = QRadioButton(T_("Her dosya ayrı kalsın"))
        self.shapes = QButtonGroup(self)
        for button in (self.one, self.apart):
            self.shapes.addButton(button)
            button.toggled.connect(self._sync)
            shape.addWidget(button)
        self.shape_label = QLabel(T_("Sonuç nasıl olsun?"))
        form.addRow(self.shape_label, self.shape_part)
        root.addWidget(self.settings_part)
        note = QLabel(T_("Sonuç kaydedilmeden açılır. Beğenirsen sen kaydedersin, asıl dosyalarına dokunulmaz."), objectName="Sub")
        note.setWordWrap(True)
        root.addWidget(note)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        root.addWidget(self.bar)
        row = QHBoxLayout()
        self.summary = QLabel("", objectName="Section")
        self.summary.setWordWrap(True)
        row.addWidget(self.summary, 1)
        self.show_button = Button(T_("Sonuçları Göster"), "read", "PrimaryButton")
        self.show_button.setAutoDefault(False)
        self.show_button.clicked.connect(self._show_results)
        self.show_button.hide()
        self.close_button = Button(T_("Kapat"))
        self.close_button.setAutoDefault(False)
        self.close_button.clicked.connect(self.close)
        self.go = Button(T_("Başlat"), "batch", "PrimaryButton")
        self.go.setAutoDefault(False)
        self.go.clicked.connect(self._go)
        for button in (self.close_button, self.show_button, self.go):
            row.addWidget(button)
        root.addLayout(row)
        self.job.currentIndexChanged.connect(self._job_changed)
        self.job.setCurrentIndex(max(0, self.job.findData(job)))
        self.add(paths)
        self._job_changed()

    # ---- ayar sayfaları
    def _compress_page(self) -> QWidget:
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        self.profiles = QButtonGroup(self)
        for name, sub, _, _, at in PROFILES:
            button = QRadioButton(name)
            button.setToolTip(sub)
            button.setChecked(at == 50)
            self.profiles.addButton(button, at)
            row.addWidget(button)
        row.addStretch(1)
        return page

    def _encrypt_page(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(0, 0, 0, 0)
        self.first, self.second = _password(T_("Açma parolası")), _password(T_("Açma parolası (tekrar)"))
        self.meter = StrengthBar()
        form.addRow(T_("Açma parolası"), self.first)
        form.addRow("", self.meter)
        form.addRow(T_("Tekrar"), self.second)
        note = QLabel(T_("Bütün dosyalar bu parolayla açılır. Unutursan dosyalar bir daha açılamaz."), objectName="Sub")
        note.setWordWrap(True)
        form.addRow("", note)
        self.first.textChanged.connect(lambda t: (self.meter.show_strength(t), self._sync()))
        self.second.textChanged.connect(self._sync)
        return page

    def _stamp_page(self) -> QWidget:
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        self.stamp_button = Button(T_("Filigranı / Numarayı Ayarla…"), "watermark")
        self.stamp_button.setAutoDefault(False)
        self.stamp_button.clicked.connect(self._set_stamp)
        self.stamp_note = QLabel(T_("Henüz ayarlanmadı"), objectName="Sub")
        row.addWidget(self.stamp_button)
        row.addWidget(self.stamp_note, 1)
        return page

    def _set_stamp(self) -> None:
        dialog = StampDialog(self, stamp=self.stamp, finish=T_("Tamam"))
        if dialog.exec():
            self.stamp = dialog.stamp
            parts = [f"“{self.stamp.text}”" if self.stamp.text else "logo" if self.stamp.image else "",
                     T_("sayfa numarası") if self.stamp.number else "", T_("üst/alt bilgi") if self.stamp.lines else "",
                     T_("arka plan") if self.stamp.back else ""]
            self.stamp_note.setText(T_("Eklenecek: {0}").format(", ".join(p for p in parts if p)))
            self._sync()

    def _job_changed(self) -> None:
        job = self.job.currentData()
        self.empty_page.setText({
            "pdf": T_("Word, Excel, PowerPoint, metin ve resim dosyaları PDF olur."),
            "jpg": T_("Çok sayfalı belgenin resimleri kendi adıyla bir klasöre konur."),
            "png": T_("Çok sayfalı belgenin resimleri kendi adıyla bir klasöre konur.")}.get(job, T_("Her dosya ayrı ayrı çevrilir.")))
        if not job:
            self.empty_page.setText(T_("Önce yapılacak işi seç."))
        self.stack.setCurrentWidget(self.pages.get(job, self.empty_page))
        self.stack.setFixedHeight(self.stack.currentWidget().sizeHint().height())
        self._sync()

    # ---- dosya listesi
    def paths(self) -> list[str]:
        return [self.list.topLevelItem(i).data(0, PATH) for i in range(self.list.topLevelItemCount())]

    def add(self, paths) -> None:
        have = {os.path.normcase(p) for p in self.paths()}
        other = 0
        for path in paths:
            path = os.path.abspath(path)
            if os.path.splitext(path)[1].lower() not in ALL_EXTS:
                other += 1
            elif os.path.normcase(path) not in have:
                have.add(os.path.normcase(path))
                item = QTreeWidgetItem([os.path.basename(path), T_("Bekliyor")])
                item.setData(0, PATH, path)
                item.setToolTip(0, path)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
                self.list.addTopLevelItem(item)
        self.unsupported = T_("{0} dosyanın türü desteklenmiyor, eklenmedi.").format(other) if other else ""
        self._sync()

    def _choose(self) -> None:
        kinds = " ".join(f"*{e}" for e in sorted(ALL_EXTS))
        start = os.path.dirname(self.paths()[0]) if self.paths() else self._start_folder
        paths, _ = QFileDialog.getOpenFileNames(self, T_("Dosyaları Seç"), start, T_("Desteklenen dosyalar ({0})").format(kinds))
        self.add(paths)

    def _remove(self) -> None:
        for item in self.list.selectedItems():
            self.list.takeTopLevelItem(self.list.indexOfTopLevelItem(item))
        self._sync()

    def _shift(self, step: int) -> None:
        item = self.list.currentItem()
        i = self.list.indexOfTopLevelItem(item) if item else -1
        if i < 0 or not 0 <= i + step < self.list.topLevelItemCount():
            return
        self.list.takeTopLevelItem(i)
        self.list.insertTopLevelItem(i + step, item)
        self.list.setCurrentItem(item)
        self._number()

    def _number(self) -> None:
        """Birleştirme sırası görünsün diye satırları numaralar."""
        for i in range(self.list.topLevelItemCount()):
            item = self.list.topLevelItem(i)
            text = f"{i + 1}.  {os.path.basename(item.data(0, PATH))}"
            if item.text(0) != text:
                item.setText(0, text)
        self._sync()

    @property
    def asks_shape(self) -> bool:
        """Birden çok dosyada sonuç tek mi ayrı mı olacak, kullanıcı söyler."""
        return self.list.topLevelItemCount() > 1 and self.job.currentData() not in ("", *batch.IMAGE_JOBS)

    # ---- çalıştırma
    def options(self) -> batch.Options:
        job = self.job.currentData()
        return batch.Options(job, self.place, self.profiles.checkedId(),
                             Protection(self.first.text()) if job == "encrypt" else None,
                             self.stamp if job == "stamp" else None,
                             self.asks_shape and self.one.isChecked())

    @property
    def running(self) -> bool:
        return self.runner is not None and self.runner.isRunning()

    def _sync(self) -> None:
        if not hasattr(self, "go"):
            return
        count, busy = self.list.topLevelItemCount(), self.running
        self.count.setText(T_("{0} dosya").format(count) if count else T_("Dosyaları buraya sürükleyip bırakabilirsin"))
        self.shape_part.setVisible(self.asks_shape)
        self.shape_label.setVisible(self.asks_shape)
        self.up.setEnabled(not busy and self.list.currentItem() is not None)
        self.down.setEnabled(not busy and self.list.currentItem() is not None)
        job = self.job.currentData()
        answered = not self.asks_shape or self.one.isChecked() or self.apart.isChecked()
        ready = count > 0 and bool(job) and answered and {"encrypt": bool(self.first.text()) and self.first.text() == self.second.text(),
                               "stamp": self.stamp is not None}.get(job, True)
        self.settings_part.setEnabled(not busy)
        self.add_button.setEnabled(not busy)
        self.remove_button.setEnabled(not busy and bool(self.list.selectedItems()))
        self.close_button.setEnabled(not busy)
        self.go.setText(T_(" Durdur") if busy else T_(" Yeniden Başlat") if self.results else T_(" Başlat"))
        self.go.setEnabled(busy or ready)
        if not busy and not self.results:
            hint = "" if ready or not count or not job or answered else T_("Sonuç nasıl olsun, birini seç.")
            self.summary.setText(" ".join(filter(None, (self.unsupported, hint))))

    def _go(self) -> None:
        if self.running:
            self.go.setEnabled(False)
            self.summary.setText(T_("Durduruluyor…"))
            self.runner.requestInterruption()
            return
        self.results.clear()
        self.place = share.new_folder()
        paths, options = self.paths(), self.options()
        self.combined, self.password = options.combine, self.first.text() if options.job == "encrypt" else ""
        for i in range(len(paths)):
            self._status(i, T_("Bekliyor"))
        self.show_button.hide()
        self.bar.setRange(0, len(paths))
        self.bar.setValue(0)
        self.bar.show()
        self.summary.setText(T_("Çalışıyor…"))
        self.runner = _Runner(paths, options, self)
        self.runner.started_one.connect(lambda i: (self._status(i, T_("İşleniyor…")),
                                                   self.list.scrollToItem(self.list.topLevelItem(i))))
        self.runner.finished_one.connect(self._one_done)
        self.runner.failed.connect(lambda text: self.summary.setText(T_("Yapılamadı: {0}").format(text)))
        self.runner.finished.connect(self._all_done)
        self.runner.start()
        self._sync()

    def _status(self, i: int, text: str) -> None:
        item = self.list.topLevelItem(i)
        item.setText(1, text)
        item.setToolTip(1, text)

    def _one_done(self, i: int, result: batch.Result) -> None:
        self.results[i] = result
        self._status(i, ("✓  " if result.ok else "✗  ") + result.note)
        self.bar.setValue(len(self.results))

    def _all_done(self) -> None:
        good = sum(r.ok for r in self.results.values())
        bad, left = len(self.results) - good, self.list.topLevelItemCount() - len(self.results)
        for i in range(self.list.topLevelItemCount()):
            if i not in self.results:
                self._status(i, T_("Yapılmadı"))
        if self.results or not self.summary.text().startswith(T_("Yapılamadı")):
            self.summary.setText(", ".join(t for t in (T_("{0} dosya hazır").format(good), T_("{0} dosya atlandı").format(bad) if bad else "",
                                                       T_("{0} dosya yapılmadı").format(left) if left else "") if t) + ".")
        self.bar.hide()
        self._collect()
        self.show_button.setVisible(bool(self.outputs))
        self._sync()
        if self.outputs and not bad and not left:
            self.accept()  # her şey yolunda: sonuç hemen gösterilsin

    def _collect(self) -> None:
        """Sonuç dosyaları ve açıklamaları. Tek belge olduysa bir tanedir."""
        self.outputs, self.notes = [], []
        verb = {"compress": T_("Sıkıştırıldı"), "encrypt": T_("Şifrelendi"), "pdf": T_("PDF'e çevrildi"), "stamp": "Eklendi"}.get(
            self.job.currentData(), T_("Hazır"))
        for i in sorted(self.results):
            r = self.results[i]
            if not r.ok or r.output is None:
                continue
            own = r.output.parent != self.place  # çok sayfalı belgenin resimleri kendi klasöründe
            for path in sorted(r.output.parent.glob(f"*{r.output.suffix}")) if own else [r.output]:
                if path not in self.outputs and path.exists():
                    self.outputs.append(path)
                    self.notes.append(T_("{0} dosya tek PDF oldu. Sayfaları sürükleyerek sırasını değiştirebilirsin.").format(sum(x.ok for x in self.results.values())) if self.combined else f"{verb}: {r.note}.")

    def _show_results(self) -> None:
        self.accept()

    # ---- pencere
    def dragEnterEvent(self, event):
        if dropped_paths(event.mimeData()) and not self.running:
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.add(dropped_paths(event.mimeData()))
        event.acceptProposedAction()

    def reject(self) -> None:
        """Vazgeç, çarpı ve Esc buradan geçer; iş sürüyorsa önce sorar."""
        if self.running:
            if ask(self, T_("İşlem sürüyor. Durdurulsun mu?"), [(T_("Sürsün"), None, "PlainButton"),
                                                            (T_("Durdur"), True, "PrimaryButton")], "warning") is None:
                return
            self.runner.requestInterruption()
            self.runner.wait()
        super().reject()
