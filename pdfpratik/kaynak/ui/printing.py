"""Yazdırma önizlemesi, seçenekleri ve baskı. Önizleme ile baskı aynı yerleşimi kullanır."""
from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import Optional, Sequence

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPageLayout, QPageSize, QPainter
from PySide6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QProgressDialog, QSizePolicy, QSpinBox, QVBoxLayout, QWidget)

from core.page_ranges import parse_ranges
from core.pdf_document import PageRef, PdfDocument, PdfError
from core.renderer import page_image
from ui.page_look import PageLook
from ui.theme import theme
from ui.tips import TipLine
from ui.widgets import Button, IconButton, show_error
from core.lang import T_

GRIDS = {1: (1, 1), 2: (1, 2), 4: (2, 2), 6: (2, 3), 9: (3, 3)}  # dikey kâğıtta sütun, satır
GUTTER = 10.0
VIRTUAL = ("pdf", "xps", "onenote")  # kâğıda değil dosyaya basan yazıcılar


@dataclass
class PrintOptions:
    paper: QSizeF                       # dikey kâğıt boyutu, punto
    margins: QMarginsF                  # yazıcının basamadığı kenarlar, punto (dikeyde)
    orientation: str = "auto"           # auto, portrait, landscape
    scale: str = "fit"                  # fit, actual, custom
    percent: int = 100
    per_sheet: int = 1
    gray: bool = False


@dataclass
class Sheet:
    landscape: bool
    size: QSizeF
    items: list[tuple[PageRef, QRectF, QRectF]]  # sayfa, yeri, kesileceği hücre (punto)


def make_sheets(pages: Sequence[PageRef], o: PrintOptions) -> list[Sheet]:
    sheets = []
    for start in range(0, len(pages), o.per_sheet):
        group = pages[start:start + o.per_sheet]
        wide = group[0].size[0] > group[0].size[1]
        cols, rows = GRIDS[o.per_sheet]
        if o.orientation == "auto":
            # 2 ve 6'lı düzende dikey sayfalar yan kâğıda daha büyük sığar.
            landscape = wide != (cols != rows)
        else:
            landscape = o.orientation == "landscape"
        if landscape and cols != rows:
            cols, rows = rows, cols
        w, h = o.paper.width(), o.paper.height()
        m = o.margins
        left, top, right, bottom = m.left(), m.top(), m.right(), m.bottom()
        if landscape:
            w, h = h, w
            left, top, right, bottom = bottom, left, top, right
        area = QRectF(left, top, w - left - right, h - top - bottom)
        gap = GUTTER if o.per_sheet > 1 else 0
        cw, ch = (area.width() - gap * (cols - 1)) / cols, (area.height() - gap * (rows - 1)) / rows
        items = []
        for k, ref in enumerate(group):
            cell = QRectF(area.left() + (k % cols) * (cw + gap), area.top() + (k // cols) * (ch + gap), cw, ch)
            pw, ph = ref.size
            if o.per_sheet > 1 or o.scale == "fit":
                factor = min(cw / pw, ch / ph)
            else:
                factor = 1.0 if o.scale == "actual" else o.percent / 100
            place = QRectF(0, 0, pw * factor, ph * factor)
            place.moveCenter(cell.center())
            items.append((ref, place, cell))
        sheets.append(Sheet(landscape, QSizeF(w, h), items))
    return sheets


def print_sheets(parent, printer: QPrinter, sheets: Sequence[Sheet], gray: bool, copies: int = 1) -> bool:
    """`copies` yalnızca sürücü çoğaltmayı kendisi yapamıyorsa 1'den büyüktür."""
    dpi = min(300, printer.resolution())
    total = len(sheets) * copies
    progress = QProgressDialog(T_("Yazdırılıyor…"), T_("Vazgeç"), 0, total, parent)
    progress.setWindowTitle(T_("Yazdır"))
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    printer.setFullPage(True)
    painter = QPainter()
    for n in range(total):
        progress.setValue(n)
        if progress.wasCanceled():
            printer.abort()
            if painter.isActive():
                painter.end()
            return False
        sheet = sheets[n % len(sheets)]
        printer.setPageOrientation(QPageLayout.Orientation.Landscape if sheet.landscape
                                   else QPageLayout.Orientation.Portrait)
        if n == 0:
            if not painter.begin(printer):
                raise PdfError(T_("Yazıcı başlatılamadı. Açık ve bağlı olduğundan emin ol."))
        else:
            printer.newPage()
        unit = printer.resolution() / 72
        for ref, place, cell in sheet.items:
            image = page_image(ref, place.width() / 72 * dpi, gray)
            painter.save()
            painter.setClipRect(_scaled(cell, unit))
            painter.drawImage(_scaled(place, unit), image)
            painter.restore()
    painter.end()
    progress.setValue(total)
    return True


def _scaled(r: QRectF, k: float) -> QRectF:
    return QRectF(r.x() * k, r.y() * k, r.width() * k, r.height() * k)


class Preview(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(T_("Büyütmek için tıkla"))
        self.setMinimumSize(440, 460)
        self.sheet: Optional[Sheet] = None
        self.gray = False
        self._cache: dict = {}

    def show_sheet(self, sheet: Optional[Sheet], gray: bool) -> None:
        self.sheet, self.gray = sheet, gray
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), theme.color("canvas"))
        if not self.sheet:
            return
        s = self.sheet.size
        k = min((self.width() - 40) / s.width(), (self.height() - 40) / s.height())
        paper = QRectF(0, 0, s.width() * k, s.height() * k)
        paper.moveCenter(QRectF(self.rect()).center())
        p.fillRect(paper.translated(2, 3), QColor(0, 0, 0, 40))
        p.fillRect(paper, Qt.GlobalColor.white)
        draw_sheet(p, self.sheet, paper, k, self.devicePixelRatioF(), self._picture)

    def _picture(self, ref: PageRef, width: float) -> QImage:
        key = (ref.uid, ref.look, ref.rotation, round(width), self.gray)
        if key not in self._cache:
            if len(self._cache) > 40:
                self._cache.clear()
            self._cache[key] = page_image(ref, width, self.gray)
        return self._cache[key]

    def mouseReleaseEvent(self, event):
        if self.sheet and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()


def draw_sheet(p: QPainter, sheet: Sheet, paper: QRectF, k: float, dpr: float, picture) -> None:
    p.setClipRect(paper)
    for ref, place, cell in sheet.items:
        target = QRectF(_scaled(place, k).translated(paper.topLeft()).toRect())
        p.save()
        p.setClipRect(_scaled(cell, k).translated(paper.topLeft()), Qt.ClipOperation.IntersectClip)
        p.drawImage(target, picture(ref, target.width() * dpr))
        p.restore()
        if len(sheet.items) > 1:
            p.setPen(QColor(0, 0, 0, 40))
            p.drawRect(target)


def sheet_image(sheet: Sheet, width: int, gray: bool) -> QImage:
    """Yaprağın bütün hali, büyük gösterim için."""
    k = width / sheet.size.width()
    image = QImage(width, max(1, round(sheet.size.height() * k)), QImage.Format.Format_RGB888)
    image.fill(Qt.GlobalColor.white)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    draw_sheet(p, sheet, QRectF(image.rect()), k, 1.0, lambda ref, wide: page_image(ref, wide, gray))
    p.end()
    return image


class PrintDialog(QDialog):
    def __init__(self, parent, document: PdfDocument, current: int, selected: Sequence[int] = ()):
        super().__init__(parent)
        self.document, self.current, self.selected = document, current, list(selected)
        self.setWindowTitle(T_("Yazdır"))
        self.resize(900, 640)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        left = QVBoxLayout()
        left.setSpacing(0)
        self.preview = Preview()
        left.addWidget(self.preview, 1)
        self.look = PageLook(self, lambda: len(self.sheets), lambda i: (self.sheets[i].size.width(), self.sheets[i].size.height()),
                             lambda i, width: partial(sheet_image, self.sheets[i], width, bool(self.color.currentData())),
                             lambda i: T_("Yaprak {0}").format(i + 1))
        self.preview.clicked.connect(lambda: self.look.open_at(self.index))
        bar = QFrame(objectName="ModeStrip")
        bar.setFixedHeight(46)
        row = QHBoxLayout(bar)
        row.addStretch(1)
        self.back = IconButton("chevron-up", T_("Önceki yaprak"), 30, 16)
        self.next = IconButton("chevron-down", T_("Sonraki yaprak"), 30, 16)
        self.counter = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.counter.setMinimumWidth(120)
        self.back.clicked.connect(lambda: self._go(-1))
        self.next.clicked.connect(lambda: self._go(1))
        for w in (self.back, self.counter, self.next):
            row.addWidget(w)
        self.enlarge = Button(T_("Büyüt"), "zoom-in", "RibbonButton")
        self.enlarge.setAutoDefault(False)
        self.enlarge.clicked.connect(lambda: self.look.open_at(self.index))
        row.addWidget(self.enlarge)
        row.addStretch(1)
        left.addWidget(bar)
        root.addLayout(left, 1)

        side = QWidget()
        side.setFixedWidth(330)
        box = QVBoxLayout(side)
        box.setContentsMargins(20, 18, 20, 18)
        box.addWidget(QLabel(T_("Yazdırma Seçenekleri"), objectName="Section"))
        form = QFormLayout()
        form.setVerticalSpacing(9)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        box.addWidget(TipLine("print"))
        box.addSpacing(8)
        box.addLayout(form)
        self.printer_box = QComboBox()
        self.printers = QPrinterInfo.availablePrinters()
        for info in self.printers:
            self.printer_box.addItem(info.description() or info.printerName(), info.printerName())
        self.copies = QSpinBox(minimum=1, maximum=999)
        self.which = QComboBox()
        self.which.addItem(T_("Tüm sayfalar"), "all")
        self.which.addItem(T_("Bu sayfa ({0})").format(current + 1), "current")
        if self.selected:
            self.which.addItem(T_("Seçili sayfalar ({0})").format(len(self.selected)), "selected")
        self.which.addItem(T_("Sayfa aralığı"), "range")
        self.range = QLineEdit(placeholderText=T_("örnek: 1-3, 5"))
        self.color = self._choices((T_("Renkli"), False), (T_("Siyah-beyaz"), True))
        self.duplex = QComboBox()
        self.paper = QComboBox()
        self.orientation = self._choices((T_("Otomatik"), "auto"), (T_("Dikey"), "portrait"), (T_("Yatay"), "landscape"))
        self.scale = self._choices((T_("Kâğıda sığdır"), "fit"), (T_("Gerçek boyut"), "actual"), (T_("Özel oran"), "custom"))
        self.percent = QSpinBox(minimum=10, maximum=400, value=100, suffix=" %", singleStep=5)
        self.per_sheet = self._choices(*((T_("{0} sayfa").format(n) if n > 1 else T_("1 sayfa"), n) for n in GRIDS))
        for text, widget in ((T_("Yazıcı"), self.printer_box), (T_("Kopya"), self.copies), (T_("Sayfalar"), self.which),
                             ("", self.range), (T_("Renk"), self.color), (T_("Çift yüz"), self.duplex),
                             (T_("Kâğıt"), self.paper), (T_("Yön"), self.orientation), (T_("Boyut"), self.scale),
                             ("", self.percent), (T_("Yaprak başına"), self.per_sheet)):
            widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            form.addRow(text, widget)
            widget.setAccessibleName(text or {self.range: T_("Sayfa aralığı")}.get(widget, "Oran"))
        self.form = form
        self.note = QLabel(objectName="Sub")
        self.note.setWordWrap(True)
        box.addSpacing(6)
        box.addWidget(self.note)
        box.addStretch(1)
        self.system = Button(T_("Yazıcı Özellikleri…"), "settings")
        self.system.setAutoDefault(False)
        self.system.clicked.connect(self._system_dialog)
        box.addWidget(self.system)
        box.addSpacing(8)
        buttons = QHBoxLayout()
        cancel = Button(T_("Vazgeç"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.go = Button(T_("Yazdır"), "print", "PrimaryButton")
        self.go.setDefault(True)
        self.go.clicked.connect(self._print)
        buttons.addWidget(cancel, 1)
        buttons.addWidget(self.go, 1)
        box.addLayout(buttons)
        root.addWidget(side)

        self.printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        self.index = 0
        self.sheets: list[Sheet] = []
        default = QPrinterInfo.defaultPrinterName()
        self.printer_box.setCurrentIndex(max(0, self.printer_box.findData(default)))
        self._printer_changed()
        self.printer_box.currentIndexChanged.connect(self._printer_changed)
        for w in (self.which, self.color, self.paper, self.orientation, self.scale, self.per_sheet):
            w.currentIndexChanged.connect(self.refresh)
        self.percent.valueChanged.connect(self.refresh)
        self.range.textChanged.connect(self.refresh)
        self.refresh()

    @staticmethod
    def _choices(*items) -> QComboBox:
        box = QComboBox()
        for text, value in items:
            box.addItem(text, value)
        return box

    def _printer_changed(self) -> None:
        name = self.printer_box.currentData()
        self.paper.blockSignals(True)
        self.paper.clear()
        self.duplex.clear()
        self.duplex.addItem(T_("Kapalı"), QPrinter.DuplexMode.DuplexNone)
        sizes, default = [], QPageSize(QPageSize.PageSizeId.A4)
        own = custom = None
        if name:
            self.printer.setPrinterName(name)
            info = QPrinterInfo.printerInfo(name)
            sizes = info.supportedPageSizes()
            if info.defaultPageSize().isValid():
                default = info.defaultPageSize()
            custom = info.supportsCustomPageSizes()
            modes = info.supportedDuplexModes()
            for text, mode in ((T_("Uzun kenardan çevir"), QPrinter.DuplexMode.DuplexLongSide),
                               (T_("Kısa kenardan çevir"), QPrinter.DuplexMode.DuplexShortSide)):
                if mode in modes:
                    self.duplex.addItem(text, mode)
        for size in sizes or [QPageSize(i) for i in (QPageSize.PageSizeId.A4, QPageSize.PageSizeId.A3,
                                                     QPageSize.PageSizeId.A5, QPageSize.PageSizeId.Letter)]:
            self.paper.addItem(size.name(), size)
        if custom or self._virtual():
            own = self._own_size()
            if not self.printer.setPageSize(own):  # sürücü özel boyutu kabul etmiyor
                own = None
            elif not any(self.paper.itemData(i).isEquivalentTo(own) for i in range(self.paper.count())):
                self.paper.insertItem(0, T_("Belgeyle aynı boyut"), own)
            if own and self._virtual():  # dosyaya basarken kâğıda uydurmaya gerek yok
                default = own
        k = next((i for i in range(self.paper.count()) if self.paper.itemData(i).isEquivalentTo(default)), 0)
        self.paper.setCurrentIndex(k)
        self.duplex.setEnabled(self.duplex.count() > 1)
        if self.duplex.count() == 1:
            self.duplex.setItemText(0, T_("Bu yazıcıda yok"))
        self.paper.blockSignals(False)
        self.refresh()

    def _virtual(self) -> bool:
        name = f"{self.printer_box.currentText()} {self.printer_box.currentData() or ''}".lower()
        return any(word in name for word in VIRTUAL)

    def _own_size(self) -> QPageSize:
        """İlk sayfanın boyutunda kâğıt; yön ayrıca verildiği için hep dikey tanımlanır."""
        w, h = sorted(self.document.pages[0].size)
        return QPageSize(QSizeF(w, h), QPageSize.Unit.Point, T_("Belge"), QPageSize.SizeMatchPolicy.FuzzyMatch)

    def pages(self) -> list[PageRef] | None:
        every = self.document.pages
        which = self.which.currentData()
        if which == "all":
            return list(every)
        if which == "current":
            return [every[self.current]]
        if which == "selected":
            return [every[i] for i in self.selected]
        chosen = parse_ranges(self.range.text(), len(every))
        return [every[i] for i in chosen] if chosen else None

    def options(self) -> PrintOptions:
        size: QPageSize = self.paper.currentData()
        self.printer.setPageOrientation(QPageLayout.Orientation.Portrait)
        self.printer.setPageSize(size)
        least = self.printer.pageLayout().minimumMargins()
        unit = {QPageLayout.Unit.Millimeter: 72 / 25.4, QPageLayout.Unit.Inch: 72.0}.get(
            self.printer.pageLayout().units(), 1.0)
        margins = QMarginsF(least.left() * unit, least.top() * unit, least.right() * unit, least.bottom() * unit)
        return PrintOptions(QSizeF(size.size(QPageSize.Unit.Point)), margins, self.orientation.currentData(),
                            self.scale.currentData(), self.percent.value(), self.per_sheet.currentData(),
                            self.color.currentData())

    def refresh(self) -> None:
        self.form.setRowVisible(self.range, self.which.currentData() == "range")
        many = self.per_sheet.currentData() > 1
        self.scale.setEnabled(not many)
        self.form.setRowVisible(self.percent, self.scale.currentData() == "custom" and not many)
        pages = self.pages()
        self.sheets = make_sheets(pages, self.options()) if pages else []
        self.go.setEnabled(bool(self.sheets) and bool(self.printers))
        self.system.setEnabled(bool(self.printers))
        if not self.printers:
            self.note.setText(T_("Bu bilgisayarda kurulu yazıcı bulunamadı."))
        elif not pages:
            self.note.setText(T_("Sayfa aralığını 1-3, 5 gibi yaz. Belge {0} sayfa.").format(len(self.document.pages)))
        elif any(place.width() > cell.width() + 1 or place.height() > cell.height() + 1
                 for s in self.sheets for _, place, cell in s.items):
            self.note.setText(T_("Sayfa kâğıda sığmıyor, kenarları kesilecek."))
        elif not many and self.scale.currentData() == "fit" and self._spare(self.sheets[0]) > 0.15:
            w, h = pages[0].size
            shape = "kare" if abs(w - h) < 0.03 * h else T_("kâğıttan farklı biçimde")
            self.note.setText(T_("Sayfan {0} olduğu için kâğıtta boşluk kalıyor. Sayfa bozulmadan en büyük haliyle yerleştirildi.").format(shape))
        else:
            self.note.setText("")
        self._go(0)

    @staticmethod
    def _spare(sheet: Sheet) -> float:
        """Yaprağın boş kalan bölümü (0-1)."""
        _, place, cell = sheet.items[0]
        return 1 - place.width() * place.height() / (cell.width() * cell.height())

    def _go(self, step: int) -> None:
        last = len(self.sheets) - 1
        self.index = max(0, min(last, self.index + step))
        self.preview.show_sheet(self.sheets[self.index] if self.sheets else None, self.color.currentData())
        self.counter.setText(T_("Yaprak {0} / {1}").format(self.index + 1, last + 1) if self.sheets else "")
        self.back.setEnabled(self.index > 0)
        self.next.setEnabled(self.index < last)

    def wheelEvent(self, event):
        if self.preview.underMouse():
            self._go(-1 if event.angleDelta().y() > 0 else 1)

    def _configure(self) -> int:
        """Seçimleri yazıcıya aktarır; elle çoğaltılacak kopya sayısını döndürür."""
        p = self.printer
        p.setDocName(self.document.title)
        p.setPageSize(self.paper.currentData())
        p.setDuplex(self.duplex.currentData())
        p.setColorMode(QPrinter.ColorMode.GrayScale if self.color.currentData() else QPrinter.ColorMode.Color)
        if p.supportsMultipleCopies():
            p.setCopyCount(self.copies.value())
            p.setCollateCopies(True)
            return 1
        return self.copies.value()

    def _system_dialog(self) -> None:
        """Tepsi, kalite gibi sürücüye özel ayarlar için Windows'un kendi penceresi."""
        self._configure()
        dialog = QPrintDialog(self.printer, self)
        if dialog.exec() != QPrintDialog.DialogCode.Accepted:
            return
        self.printer_box.blockSignals(True)
        self.printer_box.setCurrentIndex(max(0, self.printer_box.findData(self.printer.printerName())))
        self.printer_box.blockSignals(False)
        self.copies.setValue(max(1, self.printer.copyCount()))
        self.color.setCurrentIndex(int(self.printer.colorMode() == QPrinter.ColorMode.GrayScale))
        chosen, duplex = self.printer.pageLayout().pageSize(), self.printer.duplex()
        for i in range(self.paper.count()):
            if self.paper.itemData(i).isEquivalentTo(chosen):
                self.paper.setCurrentIndex(i)
                break
        self.duplex.setCurrentIndex(max(0, self.duplex.findData(duplex)))
        self.refresh()

    def _print(self) -> None:
        copies = self._configure()
        try:
            if print_sheets(self, self.printer, self.sheets, self.color.currentData(), copies):
                self.accept()
        except PdfError as exc:
            show_error(self, str(exc))
