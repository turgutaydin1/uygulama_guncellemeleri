"""Ekran 3: kesintisiz dikey kaydırmalı PDF okuyucu + Ctrl+F arama."""
from __future__ import annotations

from bisect import bisect_right

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (QAbstractScrollArea, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout,
                               QWidget)

from core.pdf_document import PdfDocument
from core.renderer import RenderService, clamp_width
from core.search import SearchThread
from ui import icons
from ui.side_column import SideCard, SideRow
from ui.theme import theme
from ui.widgets import IconButton, add_shadow, separator
from core.lang import T_

GAP = 16
PT = 96 / 72
MIN_ZOOM, MAX_ZOOM = 0.1, 5.0


class ReaderCanvas(QAbstractScrollArea):
    view_changed = Signal()

    def __init__(self, document: PdfDocument, renderer: RenderService, parent=None):
        super().__init__(parent)
        self.document, self.renderer = document, renderer
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)  # sayfa düzeni dile göre ters dönmez
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.zoom = 1.0
        self.fit = "page"  # page (varsayılan), width; boşsa kullanıcının seçtiği oran
        self.hits: dict[int, list[QRectF]] = {}
        self.current_hit: tuple[int, int] | None = None
        self._tops: list[int] = []
        self._sizes: list[tuple[int, int]] = []
        self._width = self._height = self._wheel = 0
        self._shown: dict[int, tuple] = {}    # sayfa uid -> (son doğru görüntü, o andaki PageRef)
        self._pending: dict[int, tuple] = {}  # sayfa sırası -> görüntüsü henüz hazır olmayan düzenlemeler
        self._request_timer = QTimer(self, singleShot=True, interval=40)
        self._request_timer.timeout.connect(self._request)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.horizontalScrollBar().valueChanged.connect(self._scrolled)
        renderer.ready.connect(self._ready)
        document.pages_changed.connect(self.relayout)
        theme.changed.connect(self.viewport().update)

    # ---- yerleşim
    def _fit_zoom(self) -> float:
        view = self.viewport().size()
        if self.fit == "page":
            now = min(self.current_page(), len(self.document.pages) - 1) if self._tops else 0
            w, h = self.document.pages[now].size
            zoom = min((view.width() - 2 * GAP) / (w * PT), (view.height() - 2 * GAP) / (h * PT))
        else:
            zoom = (view.width() - 2 * GAP) / (max(p.size[0] for p in self.document.pages) * PT)
        return max(MIN_ZOOM, min(MAX_ZOOM, zoom))

    def set_fit(self, mode: str) -> None:
        """Genişliğe veya sayfaya sığdırır; pencere boyutu değişince de sığmayı sürdürür."""
        page = self.current_page()
        self.fit = mode
        self.relayout()
        self.go_to(page)

    def go_to(self, page: int) -> None:
        if self._tops:
            page = max(0, min(len(self._tops) - 1, page))
            self.verticalScrollBar().setValue(self._tops[page] - GAP)

    def step_page(self, direction: int) -> None:
        """Önceki veya sonraki sayfanın başına gider; sığdırma açıksa yeni sayfanın boyuna da uyar."""
        self.show_page(self.current_page() + direction)

    def show_page(self, page: int) -> None:
        page = max(0, min(len(self._tops) - 1, page))
        self.go_to(page)
        if self.fit == "page" and abs(self._fit_zoom() - self.zoom) > 1e-4:
            self.relayout()
            self.go_to(page)

    def relayout(self) -> None:
        if self.fit:
            self.zoom = self._fit_zoom()
        self._sizes = [(max(1, round(p.size[0] * PT * self.zoom)), max(1, round(p.size[1] * PT * self.zoom)))
                       for p in self.document.pages]
        self._tops, y = [], GAP
        for _, h in self._sizes:
            self._tops.append(y)
            y += h + GAP
        self._height = y
        self._width = max(w for w, _ in self._sizes) + 2 * GAP
        view = self.viewport().size()
        v, h = self.verticalScrollBar(), self.horizontalScrollBar()
        v.setRange(0, max(0, self._height - view.height()))
        v.setPageStep(view.height())
        v.setSingleStep(60)
        h.setRange(0, max(0, self._width - view.width()))
        h.setPageStep(view.width())
        h.setSingleStep(60)
        self.viewport().update()
        self._request_timer.start()
        self.view_changed.emit()

    def resizeEvent(self, event):
        anchor = self._anchor(0)
        self.relayout()
        self._restore(anchor, 0)

    def _page_rect(self, i: int) -> QRectF:
        w, h = self._sizes[i]
        total = max(self._width, self.viewport().width())
        x = (total - w) // 2 - self.horizontalScrollBar().value()
        return QRectF(x, self._tops[i] - self.verticalScrollBar().value(), w, h)

    def _page_at(self, y: float) -> int:
        return max(0, bisect_right(self._tops, y) - 1)

    def visible(self) -> range:
        top = self.verticalScrollBar().value()
        return range(self._page_at(top), min(len(self._tops), self._page_at(top + self.viewport().height()) + 1))

    def current_page(self) -> int:
        bar = self.verticalScrollBar()
        if bar.maximum() and bar.value() == bar.maximum():
            return len(self._tops) - 1
        return self._page_at(bar.value() + self.viewport().height() * 0.4)

    # ---- yakınlaştırma
    def _anchor(self, y: float):
        if not self._tops:
            return None
        pos = self.verticalScrollBar().value() + y
        i = self._page_at(pos)
        return i, (pos - self._tops[i]) / self._sizes[i][1]

    def _restore(self, anchor, y: float) -> None:
        if anchor and anchor[0] < len(self._tops):
            i, part = anchor
            self.verticalScrollBar().setValue(round(self._tops[i] + part * self._sizes[i][1] - y))

    def set_zoom(self, zoom: float, at: QPointF | None = None) -> None:
        at = at or QPointF(self.viewport().rect().center())
        zoom = max(MIN_ZOOM, min(MAX_ZOOM, zoom))
        anchor, old = self._anchor(at.y()), self.zoom
        hbar = self.horizontalScrollBar()
        x = hbar.value() + at.x()
        self.fit, self.zoom = "", zoom
        self.relayout()
        self._restore(anchor, at.y())
        hbar.setValue(round(x * zoom / old - at.x()))
        self._request_timer.start(120)  # tekerlek dönerken ara boyutları çizme

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.set_zoom(self.zoom * 1.0015 ** event.angleDelta().y(), event.position())
            event.accept()
        elif self.fit == "page" and event.angleDelta().y():  # tek sayfa görünümü: tekerlek sayfa çevirir
            turn = event.angleDelta().y()
            if turn * self._wheel < 0:
                self._wheel = 0
            self._wheel += turn
            steps = int(self._wheel / 120)
            if steps:
                self._wheel -= steps * 120
                self.step_page(-steps)
            event.accept()
        else:
            super().wheelEvent(event)

    def keyPressEvent(self, event):
        bar = self.verticalScrollBar()
        key = event.key()
        if key == Qt.Key.Key_Home:
            bar.setValue(0)
        elif key == Qt.Key.Key_End:
            bar.setValue(bar.maximum())
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and not self.horizontalScrollBar().maximum():
            self.step_page(1 if key == Qt.Key.Key_Right else -1)
        elif self.fit == "page" and key in (Qt.Key.Key_PageDown, Qt.Key.Key_Down, Qt.Key.Key_Space):
            self.step_page(1)
        elif self.fit == "page" and key in (Qt.Key.Key_PageUp, Qt.Key.Key_Up):
            self.step_page(-1)
        elif key == Qt.Key.Key_Space:
            bar.triggerAction(bar.SliderAction.SliderPageStepAdd)
        else:
            super().keyPressEvent(event)

    # ---- çizim
    def _scrolled(self) -> None:
        self.viewport().update()
        if not self._request_timer.isActive():
            self._request_timer.start(40)
        self.view_changed.emit()

    def _target(self, i: int) -> int:
        ref = self.document.pages[i]
        return clamp_width(ref, round(ref.base_size[0] * PT * self.zoom * self.devicePixelRatioF()))

    def _request(self) -> None:
        if not self.isVisible() or not self._tops:
            self.renderer.request(id(self), [])
            return
        shown = list(self.visible())
        around = [i for i in (shown[-1] + 1, shown[0] - 1, shown[-1] + 2) if 0 <= i < len(self._tops)]
        self.renderer.request(id(self), [(self.document.pages[i], self._target(i)) for i in shown + around])

    def showEvent(self, event):
        super().showEvent(event)
        self._request_timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.renderer.request(id(self), [])

    def _ready(self, source: int, index: int) -> None:
        if self.isVisible() and any(
            self.document.pages[i].face == (source, index) for i in self.visible()
        ):
            self.viewport().update()

    def paintEvent(self, event):
        p = QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), theme.color("canvas"))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self._pending.clear()
        for i in self.visible():
            ref, rect = self.document.pages[i], self._page_rect(i)
            p.fillRect(rect.adjusted(0, 2, 2, 3), QColor(0, 0, 0, 38))
            p.fillRect(rect, Qt.GlobalColor.white)
            width = self._target(i)
            image = self._image_for(i, ref, width)
            bw, bh = (rect.height(), rect.width()) if ref.rotation % 180 else (rect.width(), rect.height())
            p.save()
            p.translate(rect.center())
            p.rotate(ref.rotation)
            p.translate(-bw / 2, -bh / 2)
            if image is not None:
                p.drawImage(QRectF(0, 0, bw, bh), image)
            self._paint_hits(p, i, bw / ref.base_size[0])
            p.restore()

    def _image_for(self, i: int, ref, width: int):
        """Son hali hazır değilse önceki görüntüyü verir; eksik kalan düzenlemeleri `_pending` içine yazar."""
        image = self.renderer.get(ref, width)
        if image is None or image.isNull():
            image = self.renderer.current(ref, width)
        if image is not None:
            if len(self._shown) > 8:
                self._shown = {k: v for k, v in self._shown.items()
                               if k in {self.document.pages[n].uid for n in self.visible()}}
            self._shown[ref.uid] = image, ref
            return image
        image, old = self._shown.get(ref.uid, (None, None))
        if old and (old.source, old.index, old.crop) == (ref.source, ref.index, ref.crop):
            self._pending[i] = tuple(e for e in ref.edits if e not in old.edits)
            return image
        return self.renderer.nearest(ref, width)

    def _paint_hits(self, p: QPainter, i: int, scale: float) -> None:
        uid = self.document.pages[i].uid
        for n, r in enumerate(self.hits.get(uid, ())):
            color = QColor("#EA580C" if self.current_hit == (uid, n) else "#0891B2")
            color.setAlpha(110 if self.current_hit == (uid, n) else 60)
            p.fillRect(QRectF(r.x() * scale, r.y() * scale, r.width() * scale, r.height() * scale), color)

    def reveal_hit(self) -> None:
        if not self.current_hit:
            return
        uid, n = self.current_hit
        i = self.document.index_of(uid)
        if i < 0:
            return
        ref, r = self.document.pages[i], self.hits[uid][n]
        bw, bh = ref.base_size
        cx, cy = r.center().x(), r.center().y()
        x, y = {0: (cx, cy), 90: (bh - cy, cx), 180: (bw - cx, bh - cy), 270: (cy, bw - cx)}[ref.rotation]
        scale = PT * self.zoom
        view = self.viewport()
        top = self._tops[i] + y * scale - self.verticalScrollBar().value()
        if not 90 < top < view.height() - 60:
            self.verticalScrollBar().setValue(round(self._tops[i] + y * scale - view.height() * 0.4))
        left = self._page_rect(i).x() + x * scale
        if not 40 < left < view.width() - 40:
            bar = self.horizontalScrollBar()
            bar.setValue(round(bar.value() + left - view.width() / 2))
        view.update()


class ViewBar(SideCard):
    """Sayfa numarası ve yakınlaştırma: ikisi de yazılabilir. Altta tek sıra, yanlarda kart olarak durur."""
    STRIP = 46       # altta ayrılan yer: çubuk sayfaya binmez
    REST = 3000      # fare bu kadar durunca gizlenir (ms)
    PRESETS = (50, 75, 100, 125, 150, 200, 300, 400)

    def __init__(self, canvas: ReaderCanvas, parent=None):
        super().__init__(T_("Sayfa görünümü"), "view")
        self.setParent(parent)
        self.canvas = canvas
        self.page = QLineEdit(alignment=Qt.AlignmentFlag.AlignCenter)
        self.page.setFixedSize(34, 25)
        self.page.setToolTip(T_("Sayfa numarasını yazıp Enter'a bas"))
        self.page.setAccessibleName(T_("Sayfa numarası"))
        self.page.returnPressed.connect(self._go)
        self.total = QLabel(objectName="Sub")
        self.previous = IconButton(icons.before(), T_("Önceki sayfa (sol ok)"), 25, 15)
        self.previous.clicked.connect(lambda: self._turn(-1))
        self.next = IconButton(icons.after(), T_("Sonraki sayfa (sağ ok)"), 25, 15)
        self.next.clicked.connect(lambda: self._turn(1))
        self.out = IconButton("minus", T_("Uzaklaştır (Ctrl -)"), 25, 15)
        self.out.clicked.connect(lambda: self.step(-1))
        self.zoom = QComboBox()
        self.zoom.setEditable(True)
        self.zoom.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.zoom.setCompleter(None)
        self.zoom.setFixedSize(70, 25)
        self.zoom.setMaxVisibleItems(12)
        self.zoom.setToolTip(T_("Listeden seç veya istediğin yüzdeyi yazıp Enter'a bas"))
        self.zoom.setAccessibleName(T_("Yakınlaştırma yüzdesi"))
        for n in self.PRESETS:
            self.zoom.addItem(f"%{n}", n)
        self.zoom.activated.connect(lambda i: self._set(self.zoom.itemData(i)))
        self.zoom.lineEdit().returnPressed.connect(self._typed)
        self.into = IconButton("plus", T_("Yakınlaştır (Ctrl +)"), 25, 15)
        self.into.clicked.connect(lambda: self.step(1))
        self.width_button = SideRow("fit-width", T_("Genişliğe Sığdır"), T_("Genişliğe sığdır, kesintisiz kaydır (Ctrl 2)"))
        self.page_button = SideRow("fit-page", T_("Tam Sayfa"), T_("Tam sayfa: ekrana sığar, tekerlek sayfa sayfa ilerler (Ctrl 0)"))
        for button, mode in ((self.width_button, "width"), (self.page_button, "page")):
            button.clicked.connect(lambda _=False, m=mode: self.fit(m))
        self.add(self.page_button, "page")
        self.add(self.width_button, "width")
        keep = self.sizePolicy()
        keep.setRetainSizeWhenHidden(True)  # gizlenince yeri boş kalır, hiçbir şey kaymaz
        self.setSizePolicy(keep)
        self._lines = QFrame()
        self._rest = QTimer(self, singleShot=True, interval=self.REST)
        self._rest.timeout.connect(self._sleep)
        self.hides = False
        self.lay(False)

    def lay(self, across: bool) -> None:
        """Düğmeleri tek sıraya veya alt alta dizer."""
        old, self._lines = self._lines, QFrame()
        rows = list(self.rows.values())
        self.title.setVisible(not across)
        self.box.setContentsMargins(*((8, 3, 8, 3) if across else (5, 4, 5, 3)))
        if across:
            row = QHBoxLayout(self._lines)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(3)
            for w in (self.previous, self.page, self.total, self.next, separator(), self.out, self.zoom, self.into, separator(), *rows):
                row.addWidget(w)
            self.box.insertWidget(1, self._lines)
        else:
            lines = QVBoxLayout(self._lines)
            lines.setContentsMargins(0, 0, 0, 0)
            lines.setSpacing(0)
            for text, widgets in ((T_("Sayfa"), (self.previous, self.page, self.total, self.next)), (T_("Boyut"), (self.out, self.zoom, self.into))):
                row = QHBoxLayout()
                row.setContentsMargins(8, 2, 3, 2)
                row.setSpacing(2)
                row.addWidget(QLabel(text, objectName="SideText"), 1)
                for w in widgets:
                    row.addWidget(w)
                lines.addLayout(row)
            self.box.insertWidget(1, self._lines)
            for w in rows:
                self.box.addWidget(w)
        for w in (self.previous, self.page, self.total, self.next, self.out, self.zoom, self.into, *rows):
            w.show()  # başka bir kutuya taşınan düğme gizlenmiş olur
        self._lines.show()
        for w in rows:
            w.setFixedHeight(31)
            w.setIconSize(QSize(20, 20) if across else QSize(25, 25))
            bold = QFont(w.font())
            bold.setPixelSize(13)
            bold.setBold(True)  # seçilince kalınlaşır, çubuk oynamasın
            w.setMinimumWidth(QFontMetrics(bold).horizontalAdvance(w.text()) + 46 if across else 0)
        old.hide()
        old.deleteLater()

    def wake(self) -> None:
        """Fare oynadı veya sayfa değişti: çubuk görünür, bir süre sonra yine gizlenir."""
        if self.canvas.parentWidget().view_shown():
            self.show()
            if self.hides:
                self._rest.start()

    def _sleep(self) -> None:
        busy = self.underMouse() or self.page.hasFocus() or self.zoom.lineEdit().hasFocus() or self.zoom.view().isVisible()
        if busy:
            self._rest.start()
        elif self.hides:
            self.hide()

    def refresh(self) -> None:
        c = self.canvas
        if not self.page.hasFocus():
            self.page.setText(str(c.current_page() + 1))
        self.total.setText(f"/ {len(c.document.pages)}")
        if not self.zoom.lineEdit().hasFocus():
            self.zoom.setEditText(f"%{round(c.zoom * 100)}")
        now = c.current_page() if c._tops else 0
        self.previous.setEnabled(now > 0)
        self.next.setEnabled(now < len(c.document.pages) - 1)
        self.width_button.setChecked(c.fit == "width")
        self.page_button.setChecked(c.fit == "page")

    def _turn(self, direction: int) -> None:
        self.canvas.step_page(direction)
        self._done()

    def _done(self) -> None:
        self.canvas.setFocus()
        self.refresh()

    def _set(self, percent: float) -> None:
        self.canvas.set_zoom(percent / 100)
        self._done()

    def _typed(self) -> None:
        digits = "".join(ch for ch in self.zoom.currentText() if ch.isdigit())
        if digits:
            self.canvas.set_zoom(int(digits[:4]) / 100)
        self._done()

    def _go(self) -> None:
        if self.page.text().strip().isdigit():
            self.canvas.go_to(int(self.page.text()) - 1)
        self._done()

    def fit(self, mode: str) -> None:
        self.canvas.set_fit(mode)
        self._done()

    def step(self, direction: int) -> None:
        now = round(self.canvas.zoom * 100)
        steps = (10, 25, *self.PRESETS, 500)
        self._set(next((n for n in steps if n > now), 500) if direction > 0
                  else next((n for n in reversed(steps) if n < now), 10))


class SearchBar(QFrame):
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("FloatingPanel")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 8, 8)
        row.setSpacing(4)
        self.edit = QLineEdit(placeholderText=T_("Belgede ara"))
        self.edit.setFixedWidth(220)
        self.edit.setAccessibleName(T_("Belgede ara"))
        self.count = QLabel("", objectName="Sub", alignment=Qt.AlignmentFlag.AlignCenter)
        self.count.setMinimumWidth(74)
        self.previous = IconButton("chevron-up", T_("Önceki (Shift+Enter)"))
        self.next = IconButton("chevron-down", T_("Sonraki (Enter)"))
        close = IconButton("close", T_("Kapat (Esc)"), 28, 16)
        close.clicked.connect(self.closed)
        for w in (self.edit, self.count, self.previous, self.next, close):
            row.addWidget(w)
        add_shadow(self)
        self.adjustSize()


class Reader(QWidget):
    canvas_class = ReaderCanvas

    def __init__(self, document: PdfDocument, renderer: RenderService, parent=None):
        super().__init__(parent)
        self.document = document
        self.canvas = self.canvas_class(document, renderer, self)
        self.view_bar = ViewBar(self.canvas, self)
        self.canvas.view_changed.connect(self._update_view_bar)

        self.search = SearchBar(self)
        self.search.hide()
        self._thread: SearchThread | None = None
        self._old: list[SearchThread] = []
        self._delay = QTimer(self, singleShot=True, interval=250)
        self._delay.timeout.connect(self._start_search)
        self.search.edit.textChanged.connect(lambda: self._delay.start())
        self.search.next.clicked.connect(lambda: self._step(1))
        self.search.previous.clicked.connect(lambda: self._step(-1))
        self.search.closed.connect(self.close_search)
        ctx = Qt.ShortcutContext.WidgetWithChildrenShortcut
        for keys, fn in (("Return", lambda: self._step(1)), ("Enter", lambda: self._step(1)),
                         ("Shift+Return", lambda: self._step(-1)), ("Esc", self.close_search)):
            QShortcut(QKeySequence(keys), self.search, fn, context=ctx)
        document.pages_changed.connect(self._pages_changed)
        for keys, fn in (("Ctrl++", lambda: self.view_bar.step(1)), ("Ctrl+=", lambda: self.view_bar.step(1)),
                         ("Ctrl+-", lambda: self.view_bar.step(-1)), ("Ctrl+0", lambda: self.view_bar.fit("page")),
                         ("Ctrl+1", lambda: self.view_bar._set(100)), ("Ctrl+2", lambda: self.view_bar.fit("width"))):
            QShortcut(QKeySequence(keys), self, fn, context=ctx)

    def top_space(self) -> int:
        """Okuma alanının üstünde ayrılan yer (düzenleme araç çubuğu)."""
        return 0

    def side_space(self) -> int:
        """Sağda ayrılan yer (imza çekmecesi)."""
        return 0

    def left_space(self) -> int:
        """Solda ayrılan yer (yer imleri)."""
        return 0

    def bottom_space(self) -> int:
        """Altta ayrılan yer (sayfa çubuğu)."""
        return 0

    def view_shown(self) -> bool:
        return True

    def resizeEvent(self, event):
        top, side = self.top_space(), self.side_space()
        self.canvas.setGeometry(self.rect().adjusted(self.left_space(), top, -side, -self.bottom_space()))
        self.search.move(self.width() - side - self.search.width() - 28, top + 14)
        self._update_view_bar()

    def _update_view_bar(self) -> None:
        self.view_bar.refresh()

    # ---- arama
    def open_search(self) -> None:
        self.search.show()
        self.search.raise_()
        self.search.edit.setFocus()
        self.search.edit.selectAll()
        if self.search.edit.text().strip() and not self.canvas.hits:
            self._start_search()

    def close_search(self) -> None:
        self._stop_search()
        self._delay.stop()
        self.search.hide()
        self.canvas.hits, self.canvas.current_hit = {}, None
        self.canvas.viewport().update()
        self.canvas.setFocus()

    def _pages_changed(self) -> None:
        if self.search.isVisibleTo(self) and self.search.edit.text().strip():
            self._delay.start()

    def _stop_search(self) -> None:
        if self._thread:
            thread, self._thread = self._thread, None
            thread.requestInterruption()
            if thread.isRunning():
                self._old.append(thread)
                thread.finished.connect(lambda t=thread: t in self._old and self._old.remove(t))

    def _start_search(self) -> None:
        self._stop_search()
        self.canvas.hits, self.canvas.current_hit = {}, None
        self.canvas.viewport().update()
        needle = self.search.edit.text().strip()
        if not needle:
            self.search.count.setText("")
            return
        self.search.count.setText(T_("Aranıyor…"))
        thread = SearchThread(self.document.pages, needle)
        thread.found.connect(lambda uid, hits, t=thread: self._found(t, uid, hits))
        thread.finished.connect(lambda t=thread: self._finished(t))
        self._thread = thread
        thread.start()

    def _found(self, thread, uid: int, hits: list) -> None:
        if thread is not self._thread:
            return
        self.canvas.hits[uid] = hits
        here = self.document.index_of(uid)
        if self.canvas.current_hit is None and here >= self.canvas.visible().start:
            self.canvas.current_hit = (uid, 0)
            self.canvas.reveal_hit()
        self.canvas.viewport().update()
        self._show_count()

    def _finished(self, thread) -> None:
        if thread is not self._thread:
            return
        if self.canvas.hits and self.canvas.current_hit is None:
            self.canvas.current_hit = self._flat()[0]
            self.canvas.reveal_hit()
        self._show_count()

    def _flat(self) -> list[tuple[int, int]]:
        hits = self.canvas.hits
        return [(p.uid, n) for p in self.document.pages for n in range(len(hits.get(p.uid, ())))]

    def _show_count(self) -> None:
        flat = self._flat()
        if not flat:
            self.search.count.setText(T_("Bulunamadı"))
        elif self.canvas.current_hit in flat:
            self.search.count.setText(f"{flat.index(self.canvas.current_hit) + 1} / {len(flat)}")
        else:
            self.search.count.setText(str(len(flat)))

    def _step(self, delta: int) -> None:
        flat = self._flat()
        if not flat:
            return
        now = flat.index(self.canvas.current_hit) if self.canvas.current_hit in flat else -delta
        self.canvas.current_hit = flat[(now + delta) % len(flat)]
        self.canvas.reveal_hit()
        self._show_count()

    def shutdown(self) -> None:
        self._delay.stop()
        self._stop_search()
        for thread in list(self._old):
            thread.wait()
