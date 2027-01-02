"""İki PDF karşılaştırma ekranı: yan yana eş zamanlı görünüm, görsel fark, fark listesi ve rapor."""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QLabel, QProgressBar, QSplitter,
                               QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from core.comparator import (Change, CompareThread, OverlayThread, Result, page_title, report_bytes, summary)
from core.pdf_document import PdfDocument, Source
from core.renderer import RenderService
from core.version import APP_NAME
from ui.home_page import Clickable
from ui.page_desk import dropped_paths
from ui.reader import MAX_ZOOM, MIN_ZOOM, ReaderCanvas
from ui.theme import theme
from ui.tips import TipLine
from ui.widgets import Button, IconButton, IconLabel, run_busy, separator, show_error
from core.lang import T_

COLORS = {"added": "#16A34A", "removed": "#DC2626", "visual": "#EA580C"}
SIGNS = {"added": "+", "removed": "−", "visual": "◆"}
NAMES = (T_("Eski Sürüm (Belge A)"), T_("Yeni Sürüm (Belge B)"))


class DropSlot(Clickable):
    """Henüz seçilmemiş belge için tıklanan ve üzerine dosya bırakılan alan."""

    def __init__(self, title: str):
        super().__init__()
        self.setObjectName("CompareSlot")
        self.setAccessibleName(title)
        box = QVBoxLayout(self)
        box.setSpacing(8)
        center = Qt.AlignmentFlag.AlignHCenter
        box.addStretch(1)
        box.addWidget(IconLabel("upload", 36), 0, center)
        box.addWidget(QLabel(title, objectName="DropTitle"), 0, center)
        box.addWidget(QLabel(T_("PDF'i buraya bırak veya seçmek için tıkla"), objectName="Sub"), 0, center)
        box.addStretch(1)


class CompareCanvas(ReaderCanvas):
    """Bir belgeyi, üzerinde fark kutularıyla gösterir."""

    def __init__(self, document: PdfDocument, renderer: RenderService, side: int, parent=None):
        super().__init__(document, renderer, parent)
        self.side = side
        self.fit = "width"
        self.boxes: dict[int, list[tuple[Change, QRectF]]] = {}
        self.current: Optional[Change] = None

    def set_changes(self, changes) -> None:
        self.boxes = {}
        for c in changes:
            page = c.old_page if self.side == 0 else c.new_page
            for x0, y0, x1, y1 in c.old_boxes if self.side == 0 else c.new_boxes:
                self.boxes.setdefault(page, []).append((c, QRectF(x0, y0, x1 - x0, y1 - y0)))
        self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self.viewport())
        for i in self.visible():
            rect = self._page_rect(i)
            k = rect.width() / self.document.pages[i].size[0]
            for change, box in self.boxes.get(i, ()):
                r = QRectF(rect.x() + box.x() * k, rect.y() + box.y() * k, box.width() * k, box.height() * k)
                color = QColor(COLORS[change.kind])
                if change.kind != "visual":
                    fill = QColor(color)
                    fill.setAlpha(80)
                    p.fillRect(r, fill)
                if change is self.current or change.kind == "visual":
                    p.setPen(QPen(color, 2.4 if change is self.current else 1.4))
                    p.drawRect(r.adjusted(-2, -2, 2, 2))

    def show_box(self, page: int, box: Optional[QRectF]) -> None:
        if not 0 <= page < len(self._tops):
            return
        scale = self._sizes[page][1] / self.document.pages[page].size[1]
        y = box.center().y() * scale if box is not None else 0
        self.verticalScrollBar().setValue(round(self._tops[page] + y - self.viewport().height() * 0.35))
        if box is not None:
            x = box.center().x() * scale
            bar = self.horizontalScrollBar()
            bar.setValue(round(x - self.viewport().width() / 2))


class OverlayCanvas(CompareCanvas):
    """Her sayfa çifti için iki sürümün üst üste bindirilmiş görüntüsü."""

    def __init__(self, document: PdfDocument, renderer: RenderService, result: Result, old, new, parent=None):
        super().__init__(document, renderer, 1, parent)
        self.pairs = result.pairs
        self.pictures: dict[tuple, tuple[int, QImage]] = {}
        self.thread_ = OverlayThread(old, new, self)
        self.thread_.ready.connect(self._drawn)
        self.thread_.start()

    def _request(self) -> None:  # bu görünümün sayfaları ortak çizim hizmetinden gelmez
        if not self.isVisible() or not self._tops:
            return
        shown = self.visible()
        order = [*shown, *(i for i in (shown.stop, shown.start - 1) if 0 <= i < len(self.pairs))]
        near = {self.pairs[i] for i in range(max(0, shown.start - 3), min(len(self.pairs), shown.stop + 3))}
        self.pictures = {k: v for k, v in self.pictures.items() if k in near}
        self.thread_.wanted = [(self.pairs[i], w) for i in order
                               if (w := self._pixels(i)) != self.pictures.get(self.pairs[i], (0,))[0]]

    def _pixels(self, i: int) -> int:
        return max(16, min(3000, round(self._sizes[i][0] * self.devicePixelRatioF())))

    def _drawn(self, pair, width: int, image: QImage) -> None:
        self.pictures[pair] = width, image
        self.viewport().update()

    def _image_for(self, i: int, ref, width: int):
        return None

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for i in self.visible():
            _, image = self.pictures.get(self.pairs[i], (0, None))
            rect = self._page_rect(i)
            if image is None or image.isNull():
                p.setPen(theme.color("sub"))
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, T_("Hazırlanıyor…") if image is None else T_("Çizilemedi"))
                continue
            # Sürümlerin sayfa boyları farklıysa görüntü daha uzundur; en, ölçüyü belirler.
            p.save()
            p.setClipRect(rect)
            p.drawImage(QRectF(rect.x(), rect.y(), rect.width(), rect.width() * image.height() / image.width()), image)
            p.restore()
            if self.current and self.current.kind == "visual":
                for change, box in self.boxes.get(i, ()):
                    if change is self.current:
                        k = rect.width() / self.document.pages[i].size[0]
                        p.setPen(QPen(QColor(COLORS["visual"]), 2.4))
                        p.drawRect(QRectF(rect.x() + box.x() * k, rect.y() + box.y() * k, box.width() * k,
                                          box.height() * k))

    def stop(self) -> None:
        self.thread_.requestInterruption()
        self.thread_.wait()


class CompareView(QWidget):
    """Ayrı pencere. `load(yol)` dosyayı açar (şifre sorar, hata gösterir), olmazsa None döner."""
    closed = Signal()

    def __init__(self, renderer: RenderService, load: Callable[[str], Optional[Source]], folder: Callable[[], str],
                 may_read: Callable[[PdfDocument], bool] = lambda document: True,
                 show_report: Optional[Callable[[bytes, str], None]] = None, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle(T_("İki PDF Karşılaştır - {0}").format(APP_NAME))
        self.setMinimumSize(1120, 600)
        self.resize(1320, 820)
        self.setAcceptDrops(True)
        self.renderer, self._load, self._folder, self._may_read = renderer, load, folder, may_read
        self._show_report = show_report or (lambda data, title: None)
        self.documents: list[Optional[PdfDocument]] = [None, None]
        self.canvases: list[Optional[CompareCanvas]] = [None, None]
        self.overlay: Optional[OverlayCanvas] = None
        self.result: Optional[Result] = None
        self.thread_: Optional[CompareThread] = None
        self._old_threads: set = set()
        self._syncing = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        bar = QFrame(objectName="Ribbon")
        bar.setFixedHeight(48)
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 0, 10, 0)
        row.setSpacing(4)
        self.new_button = Button(T_("Yeni Karşılaştırma"), "compare", "BrandButton")
        self.new_button.setToolTip(T_("İki belgeyi de kaldırır, yeni iki PDF seçersin"))
        self.new_button.clicked.connect(self.start_new)
        row.addWidget(self.new_button)
        self.swap_button = Button(T_("Eski / Yeni Yer Değiştir"), "convert", "RibbonButton")
        self.swap_button.setToolTip(T_("Belgeleri ters sırada eklediysen düzeltir"))
        self.swap_button.clicked.connect(self.swap)
        row.addWidget(self.swap_button)
        row.addSpacing(6)
        row.addWidget(separator())
        row.addSpacing(6)
        self.modes = {}
        group = QButtonGroup(self)
        for key, text, icon in (("side", T_("Yan Yana"), "side-by-side"), ("overlay", T_("Görsel Fark"), "overlay")):
            button = Button(text, icon, "RibbonButton")
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, k=key: self.set_mode(k))
            group.addButton(button)
            self.modes[key] = button
            row.addWidget(button)
        row.addSpacing(6)
        row.addWidget(separator())
        row.addSpacing(6)
        out, into = IconButton("minus", T_("Uzaklaştır (Ctrl -)"), 30, 16), IconButton("plus", T_("Yakınlaştır (Ctrl +)"), 30, 16)
        self.zoom = QLabel("", objectName="Sub", alignment=Qt.AlignmentFlag.AlignCenter)
        self.zoom.setMinimumWidth(48)
        width = IconButton("fit-width", T_("Genişliğe sığdır (Ctrl 0)"), 30, 18)
        out.clicked.connect(lambda: self._zoom(1 / 1.2))
        into.clicked.connect(lambda: self._zoom(1.2))
        width.clicked.connect(lambda: self._zoom(0))
        for w in (out, self.zoom, into, width):
            row.addWidget(w)
        row.addStretch(1)
        self.legend = QLabel(T_("<span style=\"color:{0}\">■</span> silinen &nbsp; <span style=\"color:{1}\">■</span> eklenen &nbsp; <span style=\"color:{2}\">□</span> resim veya çizim").format(COLORS["removed"], COLORS["added"], COLORS["visual"]), objectName="Sub")
        row.addWidget(self.legend)
        row.addSpacing(10)
        self.report_button = Button(T_("Rapor Oluştur"), "file", "PrimaryButton")
        self.report_button.setToolTip(T_("Farkları işaretlenmiş yeni bir PDF hazırlar ve ana pencerede açar"))
        self.report_button.clicked.connect(self._make_report)
        row.addWidget(self.report_button)
        root.addWidget(bar)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        self.center = QStackedWidget()
        sides = QWidget()
        sides.setLayoutDirection(Qt.LayoutDirection.LeftToRight)  # eski belge her dilde solda
        both = QHBoxLayout(sides)
        both.setContentsMargins(0, 0, 0, 0)
        both.setSpacing(2)
        self.slots, self.heads = [], []
        for side in (0, 1):
            column = QVBoxLayout()
            column.setSpacing(0)
            head = Button(NAMES[side], "file", "RibbonButton")
            head.setToolTip(T_("Başka dosya seç"))
            head.clicked.connect(lambda _=False, s=side: self._choose(s))
            self.heads.append(head)
            column.addWidget(head)
            slot = QStackedWidget()
            empty = DropSlot(NAMES[side])
            empty.clicked.connect(lambda s=side: self._choose(s))
            slot.addWidget(empty)
            self.slots.append(slot)
            column.addWidget(slot, 1)
            both.addLayout(column, 1)
        self.center.addWidget(sides)
        split.addWidget(self.center)

        panel = QFrame(objectName="Drawer")
        panel.setMinimumWidth(250)
        side_box = QVBoxLayout(panel)
        side_box.setContentsMargins(12, 12, 12, 12)
        side_box.setSpacing(8)
        side_box.addWidget(QLabel(T_("Farklar"), objectName="Section"))
        self.status = QLabel(T_("Karşılaştırmak için iki PDF seç."), objectName="Sub")
        self.status.setWordWrap(True)
        side_box.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        side_box.addWidget(self.bar)
        self.cancel = Button(T_("İptal"))
        self.cancel.clicked.connect(self._cancel)
        self.cancel.hide()
        side_box.addWidget(self.cancel, 0, Qt.AlignmentFlag.AlignLeft)
        self.again = Button(T_("Yeniden Karşılaştır"), "compare")
        self.again.clicked.connect(self._compare)
        self.again.hide()
        side_box.addWidget(self.again, 0, Qt.AlignmentFlag.AlignLeft)
        side_box.addWidget(TipLine("compare"))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setAccessibleName(T_("Fark listesi"))
        self.tree.itemClicked.connect(self._jump)
        self.tree.itemActivated.connect(self._jump)
        side_box.addWidget(self.tree, 1)
        split.addWidget(panel)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setSizes([980, 340])
        root.addWidget(split, 1)
        for keys, fn in (("Ctrl++", lambda: self._zoom(1.2)), ("Ctrl+=", lambda: self._zoom(1.2)),
                         ("Ctrl+-", lambda: self._zoom(1 / 1.2)), ("Ctrl+0", lambda: self._zoom(0))):
            QShortcut(QKeySequence(keys), self, fn)
        self.set_mode("side")
        self._buttons()

    # ---- belge seçme
    def _choose(self, side: int) -> None:
        path, _ = QFileDialog.getOpenFileName(self, NAMES[side], self._folder(), "PDF (*.pdf)")
        if path:
            self.open_path(side, path)

    def open_path(self, side: int, path: str) -> None:
        source = self._load(path)
        if source:
            document = PdfDocument(source, path=path)
            if self._may_read(document):
                self.set_document(side, document)

    def set_document(self, side: int, document: PdfDocument) -> None:
        self._reset()
        self._take_out(side)
        self.documents[side] = document
        canvas = CompareCanvas(document, self.renderer, side)
        self.canvases[side] = canvas
        self.slots[side].addWidget(canvas)
        self.slots[side].setCurrentWidget(canvas)
        canvas.view_changed.connect(lambda c=canvas: self._follow(c))
        self.heads[side].setText(T_(" {0}: {1}   •   Değiştir").format(T_("Eski") if side == 0 else T_("Yeni"), document.title).replace("&", "&&"))
        self._buttons()
        if all(self.documents):
            QTimer.singleShot(0, self, lambda: all(self.documents) and self._compare())
        else:
            self.status.setText(T_("Şimdi {0} sürümü seç.").format('eski' if side else 'yeni'))

    def _take_out(self, side: int) -> None:
        old, self.canvases[side], self.documents[side] = self.canvases[side], None, None
        if old:
            self.renderer.request(id(old), [])
            self.slots[side].removeWidget(old)
            old.deleteLater()
        self.slots[side].setCurrentIndex(0)
        self.heads[side].setText(f" {NAMES[side]}")

    def _buttons(self) -> None:
        self.new_button.setEnabled(any(self.documents))
        self.swap_button.setEnabled(all(self.documents))

    def start_new(self) -> None:
        """Pencereyi kapatmadan iki yeni belgeyle baştan başlar."""
        self._reset()
        for side in (0, 1):
            self._take_out(side)
        self.status.setText(T_("Karşılaştırmak için iki PDF seç."))
        self._buttons()
        self._show_zoom()

    def swap(self) -> None:
        old, new = self.documents
        if old and new:
            self.start_new()
            self.set_document(0, new)
            self.set_document(1, old)

    def dragEnterEvent(self, event):
        if any(p.lower().endswith(".pdf") for p in dropped_paths(event.mimeData())):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dropEvent(self, event):
        paths = [p for p in dropped_paths(event.mimeData()) if p.lower().endswith(".pdf")]
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        if len(paths) >= 2:
            targets = [(0, paths[0]), (1, paths[1])]
        else:  # bırakıldığı yarıya
            targets = [(int(event.position().x() > self.center.width() / 2), paths[0])]
        QTimer.singleShot(0, self, lambda: [self.open_path(side, path) for side, path in targets])

    # ---- karşılaştırma
    def _pages(self):
        return [d.pages for d in self.documents]

    def _reset(self) -> None:
        self._stop()
        self.result = None
        if self.overlay:
            self.overlay.stop()
            self.center.removeWidget(self.overlay)
            self.overlay.deleteLater()
            self.overlay = None
        self.tree.clear()
        for canvas in self.canvases:
            if canvas:
                canvas.current = None
                canvas.set_changes(())
        self.set_mode("side")

    def _stop(self) -> None:
        if self.thread_:
            thread, self.thread_ = self.thread_, None
            thread.requestInterruption()
            if thread.isRunning():
                self._old_threads.add(thread)
                thread.finished.connect(lambda: self._old_threads.discard(thread))
        self.bar.hide()
        self.cancel.hide()
        self.again.hide()

    def _cancel(self) -> None:
        self._stop()
        self.status.setText(T_("Karşılaştırma iptal edildi."))
        self.again.show()

    def _compare(self) -> None:
        self._reset()
        self.status.setText(T_("Karşılaştırılıyor…"))
        self.bar.setRange(0, 0)
        self.bar.show()
        self.cancel.show()
        thread = CompareThread(*self._pages())
        thread.progress.connect(lambda n, total: self.thread_ is thread and (self.bar.setRange(0, total),
                                                                             self.bar.setValue(n)))
        thread.done.connect(lambda result: self.thread_ is thread and self._show(result))
        thread.failed.connect(lambda text: self.thread_ is thread and self._failed(text))
        self.thread_ = thread
        thread.start()

    def _failed(self, text: str) -> None:
        self._stop()
        self.status.setText(T_("Karşılaştırılamadı: {0}").format(text))
        self.again.show()

    def _show(self, result: Result) -> None:
        self._stop()
        self.result = result
        for canvas in self.canvases:
            canvas.set_changes(result.changes)
        text = summary(result.changes)
        pages = sum(bool(result.of_pair(pair)) for pair in result.pairs)
        self.status.setText((T_("{0} sayfada değişiklik var: {1}.").format(pages, text) if text else T_("İki belge arasında fark yok."))
                            + (T_(" Bazı sayfalarda okunabilen yazı yok; onların yalnızca görüntüsü karşılaştırıldı.")
                               if result.unread else ""))
        for pair in result.pairs:
            changes = result.of_pair(pair)
            if not changes:
                continue
            head = QTreeWidgetItem([f"{page_title(pair)}: {summary(changes)}"])
            font = head.font(0)
            font.setBold(True)
            head.setFont(0, font)
            head.setToolTip(0, head.text(0))
            head.setData(0, Qt.ItemDataRole.UserRole, (pair, None))
            for change in changes:
                item = QTreeWidgetItem([f"{SIGNS[change.kind]} {change.text}"])
                item.setToolTip(0, change.text)
                item.setForeground(0, QColor(COLORS[change.kind]))
                item.setData(0, Qt.ItemDataRole.UserRole, (pair, change))
                head.addChild(item)
            self.tree.addTopLevelItem(head)
        self.tree.expandAll()
        self.set_mode("side")
        self.tree.setFocus()
        self._follow(self.canvases[0])

    # ---- görünüm
    def set_mode(self, mode: str) -> None:
        ready = self.result is not None
        for button in self.modes.values():
            button.setEnabled(ready)
        self.report_button.setEnabled(ready and bool(self.result.changes))
        self.modes[mode].setChecked(True)
        if mode == "overlay" and ready:
            if self.overlay is None:
                old, new = self._pages()
                pages = [new[b] if b is not None else old[a] for a, b in self.result.pairs]
                document = PdfDocument(self.documents[1].base, pages, title="fark")
                self.overlay = OverlayCanvas(document, self.renderer, self.result, old, new)
                index = {pair: n for n, pair in enumerate(self.result.pairs)}
                for c in self.result.changes:
                    if c.kind == "visual":
                        self.overlay.boxes.setdefault(index[(c.old_page, c.new_page)], []).extend(
                            (c, QRectF(x0, y0, x1 - x0, y1 - y0)) for x0, y0, x1, y1 in c.new_boxes)
                self.overlay.view_changed.connect(self._show_zoom)
                self.center.addWidget(self.overlay)
            at = self._pair_at(self.canvases[1].current_page(), 1)
            self.center.setCurrentWidget(self.overlay)
            QTimer.singleShot(0, self.overlay, lambda: self.overlay and self.overlay.go_to(at))
        else:
            self.center.setCurrentIndex(0)
        self._show_zoom()

    def _pair_at(self, page: int, side: int) -> int:
        return next((n for n, pair in enumerate(self.result.pairs) if pair[side] == page), 0)

    def _active(self) -> list[CompareCanvas]:
        if self.overlay and self.center.currentWidget() is self.overlay:
            return [self.overlay]
        return [c for c in self.canvases if c]

    def _show_zoom(self) -> None:
        active = self._active()
        self.zoom.setText(f"%{round(active[0].zoom * 100)}" if active else "")

    def _zoom(self, factor: float) -> None:
        for canvas in self._active()[:1 if self.result else 2]:  # öbürü zaten izler
            if factor:
                canvas.set_zoom(max(MIN_ZOOM, min(MAX_ZOOM, canvas.zoom * factor)))
            else:
                canvas.set_fit("width")
        if not factor:
            for canvas in self._active()[1:]:
                canvas.set_fit("width")
        self._show_zoom()

    def _follow(self, canvas: CompareCanvas) -> None:
        """Bir taraf kaydırılınca veya yakınlaştırılınca öbürü, eşleşen sayfanın aynı yerine gider."""
        self._show_zoom()
        other = self.canvases[1 - canvas.side] if canvas in self.canvases else None
        if self._syncing or other is None or not canvas._tops or not other._tops:
            return
        self._syncing = True
        try:
            if canvas.fit != other.fit or not canvas.fit and abs(canvas.zoom - other.zoom) > 1e-6:
                other.fit, other.zoom = canvas.fit, canvas.zoom
                other.relayout()
            middle = canvas.viewport().height() * 0.35
            page, part = canvas._anchor(middle)
            target = self._partner(page, canvas.side)
            if target is not None:
                other._restore((target, max(0.0, min(1.0, part))), middle)
            across, wide = canvas.horizontalScrollBar(), other.horizontalScrollBar()
            if across.maximum():
                wide.setValue(round(wide.maximum() * across.value() / across.maximum()))
        finally:
            self._syncing = False

    def _partner(self, page: int, side: int) -> Optional[int]:
        if not self.result:
            return page
        at, step = self._pair_at(page, side), 0
        pairs = self.result.pairs
        for step in range(len(pairs)):  # karşılığı olmayan sayfada en yakın komşu
            for n in (at - step, at + step):
                if 0 <= n < len(pairs) and pairs[n][1 - side] is not None:
                    return pairs[n][1 - side]
        return None

    def _jump(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        pair, change = item.data(0, Qt.ItemDataRole.UserRole)
        self._syncing = True
        try:
            for canvas in self._active():
                canvas.current = change
                if canvas is self.overlay:
                    boxes = change and (change.new_boxes or change.old_boxes)
                    page = self.result.pairs.index(tuple(pair))
                else:
                    boxes = change and (change.old_boxes if canvas.side == 0 else change.new_boxes)
                    page = pair[canvas.side]
                    if boxes is not None and not boxes:  # yalnızca öbür sürümde var: aynı yüksekliği göster
                        boxes = change.new_boxes or change.old_boxes
                    if page is None:
                        page = self._partner(pair[1 - canvas.side], 1 - canvas.side)
                        boxes = None
                if page is not None:
                    x0, y0, x1, y1 = boxes[0] if boxes else (0, 0, 0, 0)
                    canvas.show_box(page, QRectF(x0, y0, x1 - x0, y1 - y0) if boxes else None)
                canvas.viewport().update()
        finally:
            self._syncing = False

    # ---- rapor
    def _make_report(self) -> None:
        old, new = self.documents
        result, pages, titles = self.result, self._pages(), (old.title, new.title)
        try:
            data = run_busy(self, T_("Rapor hazırlanıyor…"), lambda report: report_bytes(result, *pages, titles, report),
                            progress=True)
        except InterruptedError:
            return
        except Exception as exc:
            show_error(self, T_("Rapor hazırlanamadı: {0}").format(exc))
            return
        self._show_report(data, T_("{0} - karşılaştırma.pdf").format(new.title.rsplit('.', 1)[0]))

    def sources(self) -> set[int]:
        """Çizim önbelleğinde tutulması gereken sayfalar."""
        return {p.face[0] for d in self.documents if d for p in d.pages}

    def closeEvent(self, event):
        if self.property("busy"):
            event.ignore()
            return
        self._stop()
        for thread in list(self._old_threads):
            thread.wait()
        if self.overlay:
            self.overlay.stop()
        for canvas in self.canvases:
            if canvas:
                self.renderer.request(id(canvas), [])
        event.accept()
        self.closed.emit()
