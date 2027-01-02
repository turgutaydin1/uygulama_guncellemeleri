"""Tarayıcıdan veya telefonla çekilmiş fotoğraftan belge alma penceresi."""
from __future__ import annotations

import itertools
import os
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame,
                               QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QRadioButton, QScrollArea, QVBoxLayout,
                               QWidget)

from core import scan_clean, scanner, settings
from core.pdf_document import IMAGE_EXTS, PdfError
from core.scan_clean import Corners, Fixes
from ui.corner_dialog import CornerDialog
from ui.page_desk import dropped_paths
from ui.page_look import PageLook
from ui.tips import TipLine
from ui.widgets import Button, IconButton, ask, run_busy, show_error
from core.lang import T_

THUMB = QSize(140, 184)
DATA = Qt.ItemDataRole.UserRole
SOURCES = ((T_("Cam (kapağın altı)"), "glass"), (T_("Kâğıt besleyici"), "feeder"),
           (T_("Besleyici, çift yüz"), "duplex"), (T_("Önce ön, sonra arka yüz"), "two-pass"))
_ids = itertools.count(1)


@dataclass
class ScanPage:
    raw: bytes
    dpi: Optional[float]                 # None: fotoğraf, A4'e sığdırılır
    mono: bool = False
    corners: Optional[Corners] = None
    angle: int = 0
    key: int = field(default_factory=lambda: next(_ids))
    done: tuple = ()                     # sonucun hangi ayarlarla hazırlandığı
    image: bytes = b""
    size: tuple[int, int] = (1, 1)
    blank: bool = False

    @property
    def photo(self) -> bool:
        return self.dpi is None

    def wanted(self, fixes: Fixes) -> tuple:
        return fixes, self.corners, self.angle

    def prepare(self, fixes: Fixes) -> None:
        want = self.wanted(fixes)
        if self.done == want:
            return
        image = scan_clean.clean(scan_clean.load(self.raw), fixes, self.corners, self.angle)
        self.blank = scan_clean.is_blank(image)
        self.image, self.size = scanner.packed(image, self.mono), (image.shape[1], image.shape[0])
        self.done = want

    def paper_dpi(self) -> float:
        if self.dpi:
            return self.dpi
        w, h = self.size
        short, long_ = (8.27, 11.69) if h >= w else (11.69, 8.27)
        return max(w / short, h / long_)


class PageList(QListWidget):
    """Küçük resimler sürüklenerek sıralanır; dışarıdan fotoğraf da bırakılabilir."""
    moved = Signal()
    files_dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setIconSize(THUMB)
        self.setGridSize(QSize(THUMB.width() + 30, THUMB.height() + 44))
        self.setWordWrap(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)

    def dragEnterEvent(self, event):
        if event.source() is self or dropped_paths(event.mimeData()):
            event.setDropAction(Qt.DropAction.MoveAction if event.source() is self else Qt.DropAction.CopyAction)
            event.accept()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event):
        paths = dropped_paths(event.mimeData())
        if event.source() is not self:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.files_dropped.emit(paths)
            return
        event.setDropAction(Qt.DropAction.IgnoreAction)  # Qt'nin kendisi satır silmesin
        event.accept()
        self.move_to(self.gap_at(event.position().toPoint()))

    def gap_at(self, pos) -> int:
        item = self.itemAt(pos)
        if item is None:
            rects = [self.visualItemRect(self.item(i)) for i in range(self.count())]
            return next((i for i, r in enumerate(rects) if r.top() > pos.y() or (r.bottom() > pos.y() and r.left() > pos.x())),
                        self.count())
        return self.row(item) + int(pos.x() > self.visualItemRect(item).center().x())

    def move_to(self, gap: int) -> None:
        rows = sorted(self.row(i) for i in self.selectedItems())
        if not rows:
            return
        self.blockSignals(True)
        items = [self.takeItem(r) for r in reversed(rows)][::-1]
        gap -= sum(r < gap for r in rows)
        for n, item in enumerate(items):
            self.insertItem(gap + n, item)
            item.setSelected(True)
        self.setCurrentItem(items[0])
        for item in items:
            item.setSelected(True)
        self.blockSignals(False)
        self.moved.emit()


class ScanDialog(QDialog):
    """Kapanınca `data` hazır PDF'i, `gap` açık belgede konacağı yeri (yeni PDF ise None), `ocr` yazı tanıma isteğini taşır.

    `target`: açık belgenin (adı, sayfa sayısı, bakılan sayfası).
    """

    def __init__(self, parent, target: tuple[str, int, int] | None = None):
        super().__init__(parent)
        self.setWindowTitle(T_("Tarayıcıdan Al"))
        self.resize(1060, 740)
        self.data, self.ocr, self.gap, self.target = b"", False, None, target
        self.pages: dict[int, ScanPage] = {}
        self._backs: list[int] = []
        saved = settings.scan_choices()
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)
        middle = QHBoxLayout()
        middle.setSpacing(16)
        middle.addWidget(self._left(saved))
        middle.addLayout(self._right(), 1)
        root.addLayout(middle, 1)
        row = QHBoxLayout()
        self.note = QLabel("", objectName="Sub")
        self.note.setWordWrap(True)
        row.addWidget(self.note, 1)
        cancel = Button(T_("Vazgeç"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.go = Button(T_("PDF Yap ve Göster"), "file", "PrimaryButton")
        self.go.setAutoDefault(False)
        self.go.clicked.connect(self._finish)
        row.addWidget(cancel)
        row.addWidget(self.go)
        root.addLayout(row)
        self.find(saved.get("device"))

    # ---- görünüm
    def _left(self, saved: dict) -> QWidget:
        inner = QWidget()
        box = QVBoxLayout(inner)
        box.setContentsMargins(0, 0, 10, 0)
        box.setSpacing(8)
        box.addWidget(TipLine("scan"))
        box.addWidget(QLabel(T_("1. Kâğıdı al"), objectName="Section"))
        form = QFormLayout()
        form.setVerticalSpacing(7)
        self.device = QComboBox()
        again = IconButton("rotate", T_("Listeyi yenile"), 30, 18)
        again.clicked.connect(lambda: self.find())
        row = QHBoxLayout()
        row.addWidget(self.device, 1)
        row.addWidget(again)
        form.addRow(T_("Tarayıcı"), row)
        self.device.setAccessibleName(T_("Tarayıcı"))
        self.source, self.color, self.quality = QComboBox(), QComboBox(), QComboBox()
        for text, key in SOURCES:
            self.source.addItem(text, key)
        for text, key in scanner.COLORS:
            self.color.addItem(text, key)
        for key, text in scanner.QUALITIES:
            self.quality.addItem(text, key)
        self.quality.setCurrentIndex(1)
        for label, name, combo in ((T_("Kâğıt nerede?"), "source", self.source), (T_("Renk"), "color", self.color),
                                   (T_("Kalite"), "quality", self.quality)):
            combo.setAccessibleName(label)
            combo.setCurrentIndex(max(combo.findData(saved.get(name)), 0) if name in saved else combo.currentIndex())
            combo.setMinimumContentsLength(16)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            form.addRow(label, combo)
        box.addLayout(form)
        self.scan_button = Button(T_(" Tara"), "scan", "BrandButton")
        self.scan_button.setMinimumHeight(40)
        self.scan_button.setDefault(True)  # Enter: aynı ayarlarla tara
        self.scan_button.clicked.connect(self._scan)
        box.addWidget(self.scan_button)
        self.photo_button = Button(T_("Fotoğraftan Ekle…"), "image")
        self.photo_button.setToolTip(T_("Telefonla çektiğin kâğıdı düz ve temiz sayfaya çevirir"))
        self.photo_button.setAutoDefault(False)
        self.photo_button.clicked.connect(self._choose_photos)
        box.addWidget(self.photo_button)
        box.addSpacing(8)
        box.addWidget(QLabel(T_("2. Kendiliğinden düzelt"), objectName="Section"))
        on = saved.get("fixes", {})
        self.fixes = {}
        for key, text, tip in (("straighten", T_("Eğri sayfayı düzelt"), T_("Yazı satırlarını yatay yapar")),
                               ("trim", T_("Koyu kenarları kırp"), T_("Kapağın bıraktığı siyah kenarları keser")),
                               ("whiten", T_("Zemini beyazlat"), T_("Gölgeyi, sararmayı ve arka yüzün izini giderir")),
                               ("blank", T_("Boş sayfaları ayıkla"), T_("Boş sayfanın işaretini kaldırır; istersen geri işaretlersin"))):
            check = QCheckBox(text, checked=bool(on.get(key, True)))
            check.setToolTip(tip)
            check.toggled.connect(self._fix_changed)
            self.fixes[key] = check
            box.addWidget(check)
        box.addSpacing(8)
        box.addWidget(QLabel(T_("3. Sonuç"), objectName="Section"))
        self.fresh = QRadioButton(T_("Yeni PDF olsun"), checked=True)
        self.into = QRadioButton(T_("Açık belgeye eklensin"))
        self.where = QComboBox()
        self.where.setAccessibleName(T_("Belgenin neresine"))
        group = QButtonGroup(self)
        group.addButton(self.fresh)
        group.addButton(self.into)
        if self.target:
            name, count, now = self.target
            self.into.setToolTip(name)
            self.where.addItem(T_("En sona"), count)
            self.where.addItem(T_("Baktığım sayfadan ({0}) sonra").format(now + 1), now + 1)
            self.where.addItem(T_("En başa"), 0)
        self.into.toggled.connect(self._sync)
        box.addWidget(self.fresh)
        box.addWidget(self.into)
        box.addWidget(self.where)
        self.into.setVisible(self.target is not None)
        self.read = QCheckBox(T_("Yazıları da tanı (OCR)"), checked=bool(saved.get("ocr", True)))
        self.read.setToolTip(T_("Belge aranabilir, yazısı seçilip kopyalanabilir olur"))
        box.addWidget(self.read)
        box.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(inner)
        area.setFixedWidth(350)
        return area

    def _right(self) -> QVBoxLayout:
        box = QVBoxLayout()
        box.setSpacing(8)
        self.count = QLabel("", objectName="Section")
        box.addWidget(self.count)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.enlarge = Button(T_("Büyüt"), "zoom-in", "RibbonButton")
        self.turn = Button(T_("Döndür"), "rotate", "RibbonButton")
        self.edges = Button(T_("Kenarları Ayarla"), "corners", "RibbonButton")
        self.again = Button(T_("Yeniden Tara"), "scan", "RibbonButton")
        self.again.setToolTip(T_("Seçili sayfanın yerine yenisini tarar"))
        self.flip = Button(T_("Arkaların Sırasını Çevir"), "move", "RibbonButton")
        self.flip.setToolTip(T_("Arka yüzler ters sırayla geldiyse düzeltir"))
        self.remove = Button(T_("Sil"), "trash", "RibbonButton")
        for button, run in ((self.enlarge, self._enlarge), (self.turn, self._turn), (self.edges, self._corners),
                            (self.again, self._rescan), (self.flip, self._flip_backs), (self.remove, self._remove)):
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, f=run: f())
            row.addWidget(button)
        row.addStretch(1)
        self.flip.hide()
        box.addLayout(row)
        self.list = PageList()
        self.list.setAccessibleName(T_("Taranan sayfalar"))
        self.list.setToolTip(T_("Sırasını değiştirmek için sürükle, büyütmek için çift tıkla"))
        self.list.itemSelectionChanged.connect(self._sync)
        self.list.itemChanged.connect(self._sync)
        self.list.moved.connect(self._number)
        self.list.files_dropped.connect(self.add_photos)
        self.look = PageLook(self, self.list.count, lambda i: self._page(i).size,
                             lambda i, width: partial(QImage.fromData, self._page(i).image))
        self.list.itemDoubleClicked.connect(lambda item: self.look.open_at(self.list.row(item)))
        box.addWidget(self.list, 1)
        self.empty = QLabel(T_("Kâğıdı yerleştirip Tara'ya bas.\n\nTarayıcın yoksa kâğıdın fotoğrafını telefonla çek, bilgisayara al ve buraya sürükle."), self.list, objectName="Sub", alignment=Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        return box

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_empty()

    def showEvent(self, event):
        super().showEvent(event)
        self._place_empty()

    def _place_empty(self) -> None:
        self.empty.setGeometry(self.list.viewport().rect().adjusted(40, 40, -40, -40))

    # ---- cihaz
    def find(self, wanted: str | None = None) -> None:
        wanted = wanted or self.device.currentData()
        self.device.clear()
        try:
            for d in run_busy(self, T_("Tarayıcılar aranıyor…"), scanner.devices):
                self.device.addItem(d.name, d.key)
            self.note.setText("" if self.device.count() else
                              T_("Tarayıcı bulunamadı. Cihazın açık ve bağlı olduğundan emin ol, sonra yenile düğmesine bas. Yazıcı-tarayıcılarda üreticinin tam sürücüsü kurulu olmalı."))
        except Exception as exc:
            self.note.setText(T_("Tarayıcılar listelenemedi: {0}").format(exc))
        self.device.setCurrentIndex(max(0, self.device.findData(wanted)))
        self._sync()

    def _order(self, feeder: bool | None = None) -> scanner.Order:
        kind = self.source.currentData()
        return scanner.Order(self.device.currentData(), self.color.currentData(), self.quality.currentData(),
                             kind != "glass" if feeder is None else feeder, kind == "duplex" and feeder is None)

    def _take(self, order: scanner.Order, text: str = T_("Taranıyor…")) -> list[bytes] | None:
        try:
            return run_busy(self, text, lambda report: scanner.scan(order, stopped=report.stopped), progress=True)
        except InterruptedError:
            return None
        except PdfError as exc:
            show_error(self, str(exc))
        except Exception as exc:
            show_error(self, T_("Tarama yapılamadı: {0}").format(exc))
        return None

    def _scan(self) -> None:
        self._remember()
        order = self._order()
        found = self._take(order)
        if not found:
            return
        if self.source.currentData() != "two-pass":
            self.add(found, order.dpi)
            return
        answer = ask(self, T_("{0} ön yüz tarandı.\n\nŞimdi kâğıt destesini olduğu gibi ters çevirip besleyiciye yeniden koy, sonra Arka Yüzleri Tara'ya bas.").format(len(found)),
                     [(T_("Arkaları Boş, Geç"), None, "PlainButton"), (T_("Arka Yüzleri Tara"), True, "PrimaryButton")], "scan")
        backs = self._take(order, T_("Arka yüzler taranıyor…")) if answer else None
        self.add_two_sided(found, backs or [], order.dpi)

    # ---- sayfalar
    def _page(self, row: int) -> ScanPage:
        return self.pages[self.list.item(row).data(DATA)]

    def _rows(self) -> list[int]:
        return sorted(self.list.row(i) for i in self.list.selectedItems())

    def _fixes(self) -> Fixes:
        return Fixes(*(self.fixes[k].isChecked() for k in ("straighten", "trim", "whiten")))

    def add(self, pages, dpi: float | None, mono: bool | None = None) -> list[int]:
        """Yeni sayfaları sona ekler, düzeltir ve küçük resimlerini gösterir."""
        mono = self.color.currentData() == 4 if mono is None and dpi else bool(mono)
        return self._put([ScanPage(data, dpi, mono) for data in pages], self.list.count())

    def add_two_sided(self, fronts, backs, dpi: float) -> None:
        mono = self.color.currentData() == 4
        a, b = ([ScanPage(d, dpi, mono) for d in side] for side in (fronts, backs))
        self._put(scan_clean.interleave(a, b), self.list.count())
        self._backs = [p.key for p in b]
        self.flip.setVisible(len(b) > 1)
        if backs and len(fronts) != len(backs):
            self.note.setText(T_("Dikkat: {0} ön, {1} arka yüz tarandı. Sırayı kontrol et.").format(len(fronts), len(backs)))

    def add_photos(self, paths) -> None:
        good = [p for p in paths if os.path.splitext(p)[1].lower() in IMAGE_EXTS]
        if len(good) < len(paths):
            self.note.setText(T_("{0} dosya resim değil, eklenmedi. iPhone'un HEIC fotoğrafını önce JPG yap.").format(len(paths) - len(good)))
        if not good:
            return

        def work(report):
            pages = []
            for n, path in enumerate(good):
                report(n, len(good))
                raw = Path(path).read_bytes()
                pages.append(ScanPage(raw, None, corners=scan_clean.find_corners(scan_clean.load(raw))))
            return pages
        try:
            pages = run_busy(self, T_("Kâğıdın kenarları bulunuyor…"), work, progress=True)
        except InterruptedError:
            return
        except (OSError, PdfError) as exc:
            show_error(self, str(exc))
            return
        self._put(pages, self.list.count())
        lost = sum(p.corners is None for p in pages)
        if lost:
            self.note.setText(T_("{0} fotoğrafta kâğıdın kenarı bulunamadı. Gerekirse seçip Kenarları Ayarla'ya bas.").format(lost))

    def _choose_photos(self) -> None:
        kinds = " ".join(f"*{e}" for e in sorted(IMAGE_EXTS))
        paths, _ = QFileDialog.getOpenFileNames(self, T_("Fotoğrafları Seç"), str(Path.home()), T_("Resim ({0})").format(kinds))
        self.add_photos(paths)

    def _put(self, pages: list[ScanPage], row: int) -> list[int]:
        if not self._rework(pages):
            return []
        self.list.blockSignals(True)
        for n, page in enumerate(pages):
            self.pages[page.key] = page
            item = QListWidgetItem()
            item.setData(DATA, page.key)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable
                          | Qt.ItemFlag.ItemIsDragEnabled)
            item.setCheckState(self._state(page))
            self.list.insertItem(row + n, item)
        self.list.blockSignals(False)
        self._draw([p.key for p in pages])
        self.list.scrollToItem(self.list.item(row + len(pages) - 1))
        return [p.key for p in pages]

    def _state(self, page: ScanPage) -> Qt.CheckState:
        return Qt.CheckState.Unchecked if page.blank and self.fixes["blank"].isChecked() else Qt.CheckState.Checked

    def _rework(self, pages: list[ScanPage]) -> bool:
        """Sayfaları seçili düzeltmelerle yeniden hazırlar."""
        fixes = self._fixes()
        todo = [p for p in pages if p.done != p.wanted(fixes)]

        def work(report):
            for n, page in enumerate(todo):
                report(n, len(todo))
                if report.stopped():
                    raise InterruptedError
                page.prepare(fixes)
        try:
            if todo:
                run_busy(self, T_("Sayfalar düzeltiliyor…"), work, progress=True)
            return True
        except InterruptedError:
            return False
        except Exception as exc:
            show_error(self, T_("Sayfa hazırlanamadı: {0}").format(exc))
            return False

    def _draw(self, keys) -> None:
        """Küçük resimleri yeniler."""
        dpr = self.devicePixelRatioF()
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            if self.list.item(i).data(DATA) in keys:
                image = QImage.fromData(self._page(i).image).scaled(
                    THUMB * dpr, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                image = image.convertToFormat(QImage.Format.Format_RGB32)
                p = QPainter(image)
                p.setPen(QPen(QColor("#CBD5E1"), 2))
                p.drawRect(image.rect().adjusted(1, 1, -1, -1))
                p.end()
                image.setDevicePixelRatio(dpr)
                self.list.item(i).setIcon(QIcon(QPixmap.fromImage(image)))
        self.list.blockSignals(False)
        self._number()

    def _fix_changed(self) -> None:
        pages = [self._page(i) for i in range(self.list.count())]
        if not self._rework(pages):
            self._sync()
            return
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            if self.sender() is self.fixes["blank"]:
                self.list.item(i).setCheckState(self._state(self._page(i)))
        self.list.blockSignals(False)
        self._draw([p.key for p in pages])

    def _enlarge(self) -> None:
        rows = self._rows()
        if rows:
            self.look.open_at(rows[0])

    def _turn(self) -> None:
        self._change(lambda page: setattr(page, "angle", (page.angle + 90) % 360))

    def _change(self, change) -> None:
        pages = [self._page(r) for r in self._rows()]
        for page in pages:
            change(page)
        if pages and self._rework(pages):
            self._draw([p.key for p in pages])

    def _corners(self) -> None:
        rows = self._rows()
        if not rows:
            return
        page = self._page(rows[0])
        image = scan_clean.load(page.raw)
        found = scan_clean.find_corners(image)
        shown = QImage(image.data, image.shape[1], image.shape[0], image.shape[1] * 3, QImage.Format.Format_RGB888).copy()
        dialog = CornerDialog(self, shown, page.corners, found)
        if dialog.exec():
            page.corners = dialog.corners
            if self._rework([page]):
                self._draw([page.key])

    def _rescan(self) -> None:
        rows = self._rows()
        if not rows:
            return
        order = self._order(feeder=False)
        found = self._take(order)
        if found:
            page = self._page(rows[0])
            page.raw, page.dpi, page.mono = found[0], order.dpi, self.color.currentData() == 4
            page.corners, page.angle, page.done = None, 0, ()
            if self._rework([page]):
                self.list.item(rows[0]).setCheckState(Qt.CheckState.Checked)
                self._draw([page.key])

    def _flip_backs(self) -> None:
        """Arka yüzler yerlerinde kalır, aralarındaki sıra ters döner."""
        rows = [i for i in range(self.list.count()) if self.list.item(i).data(DATA) in self._backs]
        keys = [self.list.item(i).data(DATA) for i in rows][::-1]
        self.list.blockSignals(True)
        for row, key in zip(rows, keys):
            self.list.item(row).setData(DATA, key)
            self.list.item(row).setCheckState(self._state(self.pages[key]))
        self.list.blockSignals(False)
        self._draw(keys)

    def _remove(self) -> None:
        for row in reversed(self._rows()):
            self.pages.pop(self.list.takeItem(row).data(DATA), None)
        self._number()

    def _number(self) -> None:
        self.list.blockSignals(True)
        n = 0
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                n += 1
                item.setText(T_("Sayfa {0}").format(n))
            else:
                item.setText(T_("Boş, alınmayacak") if self._page(i).blank else T_("Alınmayacak"))
        self.list.blockSignals(False)
        self._sync()

    def _taken(self) -> list[ScanPage]:
        return [self._page(i) for i in range(self.list.count()) if self.list.item(i).checkState() == Qt.CheckState.Checked]

    def _sync(self, *_) -> None:
        if not hasattr(self, "go"):
            return
        if self.sender() is self.list and self.list.signalsBlocked() is False:
            taken = len(self._taken())
            shown = sum(self.list.item(i).text().startswith(T_("Sayfa")) for i in range(self.list.count()))
            if taken != shown:  # işareti elle değişti
                self._number()
                return
        count, taken, rows = self.list.count(), len(self._taken()), self._rows()
        self.empty.setVisible(not count)
        self.scan_button.setText(T_(" Tara, Sona Ekle") if count else T_(" Tara"))
        self.scan_button.setEnabled(self.device.count() > 0)
        self.count.setText(T_("{0} sayfa alınacak").format(taken) + (T_(", {0} sayfa alınmayacak").format(count - taken) if count > taken else "")
                           if count else T_("Sayfalar"))
        for button in (self.enlarge, self.edges):
            button.setEnabled(len(rows) == 1)
        self.turn.setEnabled(bool(rows))
        self.remove.setEnabled(bool(rows))
        self.again.setEnabled(len(rows) == 1 and self.device.count() > 0)
        self.where.setVisible(self.into.isChecked())
        self.go.setText(T_(" Belgeye Ekle ve Göster") if self.into.isChecked() else T_(" PDF Yap ve Göster"))
        self.go.setEnabled(taken > 0)

    # ---- bitiş
    def _remember(self) -> None:
        settings.set_scan_choices({
            "device": self.device.currentData(), "source": self.source.currentData(), "color": self.color.currentData(),
            "quality": self.quality.currentData(), "ocr": self.read.isChecked(),
            "fixes": {k: c.isChecked() for k, c in self.fixes.items()}})

    def _finish(self) -> None:
        pages = [(p.image, p.paper_dpi()) for p in self._taken()]
        try:
            self.data = run_busy(self, T_("PDF hazırlanıyor…"), lambda: scanner.to_pdf(pages))
        except Exception as exc:
            show_error(self, T_("PDF yapılamadı: {0}").format(exc))
            return
        self._remember()
        self.ocr = self.read.isChecked()
        self.gap = self.where.currentData() if self.into.isChecked() else None
        self.look.wait()
        self.accept()

    def reject(self) -> None:
        if self.list.count() and ask(self, T_("Aldığın sayfalar silinecek. Pencere kapansın mı?"),
                                     [(T_("Kapat"), True, "PlainButton"), (T_("Geri Dön"), None, "PrimaryButton")],
                                     "warning") is None:
            return
        self.look.wait()
        super().reject()
