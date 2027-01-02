"""Ekran 2: Sayfa Masası — sayfa görselleriyle doğrudan çalışma alanı."""
from __future__ import annotations

from functools import partial

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import (QAbstractScrollArea, QFrame, QHBoxLayout, QLabel, QToolTip,
                               QVBoxLayout, QWidget)

from core.pdf_document import PdfDocument
from core.renderer import RenderService, page_image
from ui import icons
from ui.page_look import PageLook
from ui.theme import theme
from ui.widgets import Button, IconButton, add_shadow, separator
from core.lang import T_

CARD_W, CARD_H = 184, 254
FOOT = 30
GAP = 40
MARGIN = 28
BTN = 30
BUTTONS = (("rotate", T_("Döndür")), ("trash", T_("Sil")), ("zoom-in", T_("Büyüt")))


def dropped_paths(mime) -> list[str]:
    return [u.toLocalFile() for u in mime.urls() if u.isLocalFile()] if mime.hasUrls() else []


class DeskCanvas(QAbstractScrollArea):
    selection_changed = Signal()
    rotate_requested = Signal(object)
    delete_requested = Signal(object)
    files_dropped = Signal(list, int)
    look_requested = Signal(int)

    def __init__(self, document: PdfDocument, renderer: RenderService, parent=None):
        super().__init__(parent)
        self.document, self.renderer = document, renderer
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)  # sayfa düzeni dile göre ters dönmez
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().setMouseTracking(True)
        self.viewport().setAcceptDrops(True)
        self.setAcceptDrops(True)
        self.selected: set[int] = set()
        self.implicit = False  # seçimi program yaptı: bakılan sayfa
        self._order = [p.uid for p in document.pages]
        self._cols = 1
        self._left = MARGIN
        self._anchor: int | None = None
        self._hover = -1
        self._hover_button = -1
        self._press: tuple | None = None
        self._dragging = False
        self._band, self._band_from, self._band_keep = False, None, set()
        self._drag_uids: list[int] = []
        self._drop_gap = -1
        self._pos = QPointF()
        self._inside = False
        self._scroll_timer = QTimer(self, interval=16)
        self._scroll_timer.timeout.connect(self._auto_scroll)
        self._request_timer = QTimer(self, singleShot=True, interval=30)
        self._request_timer.timeout.connect(self._request)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)
        renderer.ready.connect(self._ready)
        document.pages_changed.connect(self._pages_changed)
        theme.changed.connect(self.viewport().update)

    # ---- yerleşim
    @property
    def count(self) -> int:
        return len(self.document.pages)

    def relayout(self) -> None:
        width = self.viewport().width()
        self._cols = max(1, (width - 2 * MARGIN + GAP) // (CARD_W + GAP))
        used = min(self._cols, max(self.count, 1)) * (CARD_W + GAP) - GAP
        self._left = max(MARGIN, (width - used) // 2)
        rows = (self.count + self._cols - 1) // self._cols
        height = 2 * MARGIN + rows * (CARD_H + GAP) - GAP + 64  # alt çubuk için pay
        bar = self.verticalScrollBar()
        bar.setRange(0, max(0, height - self.viewport().height()))
        bar.setPageStep(self.viewport().height())
        bar.setSingleStep(70)
        self._update_hover()
        self.viewport().update()
        self._request_timer.start()

    def resizeEvent(self, event):
        self.relayout()

    def card_rect(self, i: int) -> QRectF:
        row, col = divmod(i, self._cols)
        return QRectF(self._left + col * (CARD_W + GAP),
                      MARGIN + row * (CARD_H + GAP) - self.verticalScrollBar().value(), CARD_W, CARD_H)

    def _visible(self) -> range:
        top = self.verticalScrollBar().value() - MARGIN
        step = CARD_H + GAP
        first = max(0, top // step) * self._cols
        last = (max(0, top + self.viewport().height()) // step + 1) * self._cols
        return range(first, min(self.count, last))

    def _page_rect(self, i: int) -> QRectF:
        card = self.card_rect(i).adjusted(12, 12, -12, -FOOT)
        w, h = self.document.pages[i].size
        scale = min(card.width() / w, card.height() / h)
        pw, ph = max(4.0, w * scale), max(4.0, h * scale)
        return QRectF(card.center().x() - pw / 2, card.center().y() - ph / 2, pw, ph)

    def _button_rects(self, i: int) -> list[QRectF]:
        card = self.card_rect(i)
        x = card.center().x() - (len(BUTTONS) * (BTN + 6) - 6) / 2
        return [QRectF(x + k * (BTN + 6), card.bottom() - FOOT - BTN - 4, BTN, BTN) for k in range(len(BUTTONS))]

    def _index_at(self, pos: QPointF) -> int:
        for i in self._visible():
            if self.card_rect(i).contains(pos):
                return i
        return -1

    def _insert_gap_at(self, pos: QPointF) -> int:
        y = pos.y() + self.verticalScrollBar().value() - MARGIN + GAP / 2
        rows = (self.count + self._cols - 1) // self._cols
        row = int(max(0, min(rows - 1, y // (CARD_H + GAP))))
        col = round((pos.x() - self._left + GAP / 2) / (CARD_W + GAP))
        return min(self.count, row * self._cols + max(0, min(self._cols, col)))

    def _gap_line(self, gap: int, pos: QPointF | None = None) -> tuple[float, float, float]:
        """Aralık çizgisinin x, üst ve alt noktaları."""
        after_previous = gap > 0 and (gap == self.count or gap % self._cols != 0)
        if gap > 0 and gap % self._cols == 0 and pos is not None:
            # Satır sonu/başı aynı aralıktır: çizgi farenin bulunduğu satırda görünsün.
            previous = self.card_rect(gap - 1)
            after_previous = after_previous or previous.top() - GAP / 2 <= pos.y() <= previous.bottom() + GAP / 2
        if after_previous:
            card = self.card_rect(gap - 1)
            return card.right() + GAP / 2, card.top(), card.bottom()
        card = self.card_rect(gap)
        return card.left() - GAP / 2, card.top(), card.bottom()

    # ---- durum
    def _pages_changed(self) -> None:
        alive = {p.uid for p in self.document.pages}
        selected = self.selected & alive
        gone = bool(self.selected) and not selected
        if gone and self.document.pages:  # silinenin yerine gelen sayfa seçili görünsün
            at = min((i for i, u in enumerate(self._order) if u in self.selected), default=0)
            selected, self.implicit = {self.document.pages[min(at, len(self.document.pages) - 1)].uid}, True
        self._order = [p.uid for p in self.document.pages]
        changed, self.selected = selected != self.selected, selected
        self.relayout()
        if changed:
            self.selection_changed.emit()

    @property
    def chosen(self) -> set[int]:
        """Kullanıcının kendi seçtikleri; programın seçili gösterdiği sayfa sayılmaz."""
        return set() if self.implicit else self.selected

    def set_selection(self, uids, implicit: bool = False) -> None:
        self.selected = set(uids)
        self.implicit = implicit
        self.viewport().update()
        self.selection_changed.emit()

    def selected_in_order(self) -> list[int]:
        return [p.uid for p in self.document.pages if p.uid in self.selected]

    def reveal(self, i: int) -> None:
        card = self.card_rect(i)
        bar = self.verticalScrollBar()
        if card.top() < 0:
            bar.setValue(round(bar.value() + card.top() - MARGIN))
        elif card.bottom() > self.viewport().height() - 70:
            bar.setValue(round(bar.value() + card.bottom() - self.viewport().height() + 80))

    # ---- fare
    def _update_hover(self) -> None:
        if self._dragging or not self._inside:
            index = button = -1
        else:
            index = self._index_at(self._pos)
            button = -1
            if index >= 0:
                button = next((k for k, r in enumerate(self._button_rects(index)) if r.contains(self._pos)), -1)
        if (index, button) != (self._hover, self._hover_button):
            self._hover, self._hover_button = index, button
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if button >= 0 else Qt.CursorShape.ArrowCursor)
            self.viewport().update()

    def mousePressEvent(self, event):
        self._pos, self._inside = event.position(), True
        self._update_hover()
        if event.button() == Qt.MouseButton.LeftButton:
            uid = self.document.pages[self._hover].uid if self._hover >= 0 else None
            self._press = (self._pos, uid, self._hover_button)
            self._band_from = self._pos + QPointF(0, self.verticalScrollBar().value()) if uid is None else None
            self._band_keep = set(self.selected) if event.modifiers() & Qt.KeyboardModifier.ControlModifier else set()

    def mouseMoveEvent(self, event):
        self._pos, self._inside = event.position(), True
        if self._press and not self._dragging and self._press[1] is not None and self._press[2] < 0:
            if (self._pos - self._press[0]).manhattanLength() > 10:
                uid = self._press[1]
                self._drag_uids = self.selected_in_order() if uid in self.selected else [uid]
                self._dragging = True
                self._update_hover()
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                self._scroll_timer.start()
        if self._dragging:
            self._drop_gap = self._insert_gap_at(self._pos)
            self.viewport().update()
        elif self._press and self._band_from is not None and (self._band or (self._pos - self._press[0]).manhattanLength() > 8):
            self._band = True
            self._scroll_timer.start()
            self._stretch_band()
        else:
            self._update_hover()

    def _band_rect(self) -> QRectF:
        return QRectF(self._band_from - QPointF(0, self.verticalScrollBar().value()), self._pos).normalized()

    def _stretch_band(self) -> None:
        """Boş yerden sürükleyince çizilen çerçevenin değdiği sayfaları seçer."""
        band = self._band_rect()
        chosen = self._band_keep | {p.uid for i, p in enumerate(self.document.pages) if self.card_rect(i).intersects(band)}
        if chosen != self.selected:
            self.set_selection(chosen)
        self.viewport().update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self._press:
            return
        self._pos = event.position()
        _, uid, button = self._press
        self._press = None
        if self._band:
            self._band = False
            self._scroll_timer.stop()
            self.viewport().update()
            return
        if self._dragging:
            uids, target = self._drag_uids, self._drop_gap
            self._end_drag()
            self.document.move(uids, target)
            return
        self._update_hover()
        index = self.document.index_of(uid) if uid is not None else -1
        if index < 0:
            if self.selected:
                self.set_selection(())
            return
        if index != self._hover or button != self._hover_button:
            return
        if button == 0:
            self.rotate_requested.emit([uid])
        elif button == 1:
            self.delete_requested.emit([uid])
        elif button == 2:
            self.look_requested.emit(index)
        else:
            self._click(index, uid, event.modifiers())

    def mouseDoubleClickEvent(self, event):
        self._pos, self._inside = event.position(), True
        self._update_hover()
        if event.button() == Qt.MouseButton.LeftButton and self._hover >= 0 and self._hover_button < 0:
            self._press = None
            self.look_requested.emit(self._hover)
        else:
            self.mousePressEvent(event)

    def look(self) -> None:
        """Seçili sayfayı, seçim yoksa farenin üstündekini büyütür."""
        chosen = self.selected_in_order()
        index = self.document.index_of(chosen[0]) if chosen else self._hover
        if index >= 0:
            self.look_requested.emit(index)

    def _click(self, index: int, uid: int, modifiers) -> None:
        anchor = self.document.index_of(self._anchor) if self._anchor is not None else -1
        if modifiers & Qt.KeyboardModifier.ShiftModifier and anchor >= 0:
            low, high = sorted((anchor, index))
            self.set_selection(p.uid for p in self.document.pages[low:high + 1])
            return
        self._anchor = uid
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            self.set_selection(self.selected ^ {uid})
        else:
            self.set_selection({uid})

    def select_current(self, uid: int) -> None:
        """Seçili sayfa yoksa bakılan sayfa seçili sayılır."""
        if len(self.chosen) < 2:
            self._anchor = uid
            self.set_selection({uid}, implicit=True)

    def _end_drag(self) -> None:
        self._dragging = False
        self._drag_uids = []
        self._drop_gap = -1
        self._scroll_timer.stop()
        self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        self.viewport().update()

    def _auto_scroll(self) -> None:
        edge, y, height = 60, self._pos.y(), self.viewport().height()
        delta = (y - edge) / 3 if y < edge else (y - height + edge) / 3 if y > height - edge else 0
        if delta:
            bar = self.verticalScrollBar()
            bar.setValue(round(bar.value() + max(-28, min(28, delta))))
            if self._band:
                self._stretch_band()
                return
            self._drop_gap = self._insert_gap_at(self._pos)
            self.viewport().update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            if self._dragging:
                self._press = None
                self._end_drag()
            elif self.selected:
                self.set_selection(())
        elif event.key() == Qt.Key.Key_Space:
            self.look()
        elif event.key() == Qt.Key.Key_Delete and self.selected:
            self.delete_requested.emit(self.selected_in_order())
        elif event.key() == Qt.Key.Key_A and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.set_selection(p.uid for p in self.document.pages)
        else:
            super().keyPressEvent(event)

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.Leave:
            self._inside = False
            self._update_hover()
        elif event.type() == QEvent.Type.ToolTip:
            text = ""
            if self._hover_button >= 0:
                text = BUTTONS[self._hover_button][1]
            QToolTip.showText(event.globalPos(), text, self.viewport())
            return True
        return super().viewportEvent(event)

    # ---- dışarıdan dosya bırakma
    def dragEnterEvent(self, event):
        if dropped_paths(event.mimeData()):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self._scroll_timer.start()

    def dragMoveEvent(self, event):
        self._pos = event.position()
        self._drop_gap = self._insert_gap_at(self._pos)
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.viewport().update()

    def dragLeaveEvent(self, event):
        self._end_drag()

    def dropEvent(self, event):
        paths, gap = dropped_paths(event.mimeData()), self._insert_gap_at(event.position())
        self._end_drag()
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        # Gezgin'in sürüklemesi bitsin, dosyalar sonra okunsun.
        QTimer.singleShot(0, self, lambda: self.files_dropped.emit(paths, gap))

    # ---- çizim
    def _scrolled(self) -> None:
        self._update_hover()
        self.viewport().update()
        if not self._request_timer.isActive():
            self._request_timer.start()

    def _thumb_width(self, i: int) -> int:
        """Kart boyutunun iki katı: her ekran ölçeğinde keskin, ama önbellekte tek kopya."""
        w, h = self.document.pages[i].base_size
        side = max(CARD_W, CARD_H) * 2
        return max(16, round(side * min(1.0, w / h)))

    def _request(self) -> None:
        if not self.isVisible():
            self.renderer.request(id(self), [])
            return
        shown = self._visible()
        extra = range(shown.stop, min(self.count, shown.stop + 2 * self._cols))
        self.renderer.request(
            id(self), [(self.document.pages[i], self._thumb_width(i)) for i in (*shown, *extra)])

    def showEvent(self, event):
        super().showEvent(event)
        self._request_timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.renderer.request(id(self), [])

    def _ready(self, source: int, index: int) -> None:
        if self.isVisible():
            self.viewport().update()

    def _draw_page(self, p: QPainter, i: int, rect: QRectF) -> None:
        ref = self.document.pages[i]
        p.fillRect(rect, Qt.GlobalColor.white)
        width = self._thumb_width(i)
        image = self.renderer.get(ref, width)
        if image is None or image.isNull():
            image = self.renderer.nearest(ref, width)
        if image is not None:
            bw, bh = (rect.height(), rect.width()) if ref.rotation % 180 else (rect.width(), rect.height())
            p.save()
            p.translate(rect.center())
            p.rotate(ref.rotation)
            p.drawImage(QRectF(-bw / 2, -bh / 2, bw, bh), image)
            p.restore()
        p.setPen(QPen(QColor(15, 23, 42, 40), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(rect)

    def paintEvent(self, event):
        p = QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), theme.color("canvas"))
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        dragged = set(self._drag_uids)
        for i in self._visible():
            uid = self.document.pages[i].uid
            p.setOpacity(0.35 if uid in dragged else 1.0)
            self._draw_card(p, i, uid in self.selected)
        p.setOpacity(1.0)
        if self._drop_gap >= 0:
            x, top, bottom = self._gap_line(self._drop_gap, self._pos)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.color("brand"))
            p.drawRoundedRect(QRectF(x - 2.5, top, 5, bottom - top), 2.5, 2.5)
        if self._dragging:
            self._draw_ghost(p)
        if self._band:
            tint = QColor(theme.color("brand"))
            tint.setAlpha(45)
            p.setPen(QPen(theme.color("brand"), 1.4))
            p.setBrush(tint)
            p.drawRect(self._band_rect())

    def _draw_card(self, p: QPainter, i: int, selected: bool) -> None:
        card = self.card_rect(i)
        hover = i == self._hover
        p.setBrush(theme.color("card"))
        p.setPen(QPen(theme.color("brand" if selected or hover else "line"), 2.5 if selected else 1))
        p.drawRoundedRect(card, 12, 12)
        self._draw_page(p, i, self._page_rect(i))
        foot = QRectF(card.left(), card.bottom() - FOOT + 2, card.width(), FOOT - 4)
        p.setPen(theme.color("brand" if selected else "sub"))
        font = QFont(self.font())
        font.setBold(selected)
        p.setFont(font)
        p.drawText(foot, Qt.AlignmentFlag.AlignCenter, str(i + 1))
        if hover:
            dpr = self.devicePixelRatioF()
            for k, rect in enumerate(self._button_rects(i)):
                hot = k == self._hover_button
                p.setPen(QPen(theme.color("brand" if hot else "line"), 1.5))
                p.setBrush(theme.color("bg" if hot else "card"))
                p.drawEllipse(rect)
                pm = icons.pixmap(BUTTONS[k][0], 17, dpr)
                p.drawPixmap(rect.topLeft() + QPointF(6.5, 6.5), pm)

    def _draw_ghost(self, p: QPainter) -> None:
        i = self.document.index_of(self._press[1]) if self._press else -1
        if i < 0:
            return
        rect = self._page_rect(i)
        rect.moveCenter(self._pos + QPointF(16, 20))
        n = len(self._drag_uids)
        p.setOpacity(0.85)
        for k in range(min(n, 3) - 1, 0, -1):
            p.setPen(QPen(theme.color("line"), 1))
            p.setBrush(theme.color("card"))
            p.drawRect(rect.translated(6 * k, 6 * k))
        self._draw_page(p, i, rect)
        p.setOpacity(1.0)
        if n > 1:
            badge = QRectF(rect.right() - 16, rect.top() - 14, 32, 28)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.color("action"))
            p.drawRoundedRect(badge, 14, 14)
            p.setPen(theme.color("on_accent"))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(n))


class FloatingBar(QFrame):
    """Sayfa seçilince çıkan hap biçimli yüzen çubuk."""

    look = Signal()
    duplicate = Signal()
    rotate = Signal()
    delete = Signal()
    new_pdf = Signal()
    convert = Signal()
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("FloatingBar")
        self.setFixedHeight(46)
        row = QHBoxLayout(self)
        row.setContentsMargins(20, 5, 10, 5)
        row.setSpacing(4)
        self.label = QLabel()
        self.label.setStyleSheet("font-weight: 600;")
        row.addWidget(self.label)
        row.addSpacing(8)
        row.addWidget(separator())
        for text, icon, signal in ((T_("Büyüt"), "zoom-in", self.look), (T_("Döndür"), "rotate", self.rotate), (T_("Çoğalt"), "duplicate", self.duplicate), (T_("Sil"), "trash", self.delete),
                                   (T_("Seçilenlerden Yeni PDF"), "new-pdf", self.new_pdf),
                                   (T_("Dönüştür…"), "convert", self.convert)):
            button = Button(text, icon, "RibbonButton")
            button.clicked.connect(signal)
            row.addWidget(button)
        close = IconButton("close", T_("Kapat (Esc)"), 32, 16)
        close.clicked.connect(self.closed)
        row.addWidget(close)
        add_shadow(self, 28, 60)
        self.hide()

    def refresh(self, selected: int) -> None:
        self.label.setText(T_("{0} sayfa seçili").format(selected))
        self.setVisible(selected > 0)
        self.layout().activate()
        self.setFixedWidth(self.layout().sizeHint().width())
        self.reposition()
        self.raise_()

    def reposition(self) -> None:
        parent = self.parentWidget()
        self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 20)


class PageDesk(QWidget):
    add_files = Signal()
    add_blank = Signal()
    equalize_requested = Signal()
    new_pdf_requested = Signal(list)
    convert_requested = Signal()

    def __init__(self, document: PdfDocument, renderer: RenderService, parent=None):
        super().__init__(parent)
        self.document = document
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.strip = QFrame(objectName="ModeStrip")
        self.strip.setFixedHeight(48)
        row = QHBoxLayout(self.strip)
        row.setContentsMargins(20, 0, 16, 0)
        self.strip_text = QLabel(objectName="Sub")
        row.addWidget(self.strip_text, 1)
        self.all_button = Button(T_("Hepsini Seç"), "select")
        self.all_button.setToolTip(T_("Bütün sayfaları seçer (Ctrl+A)"))
        self.all_button.clicked.connect(self._toggle_all)
        row.addWidget(self.all_button)
        self.equal_button = Button(T_("Boyutları Eşitle"), "fit-page")
        self.equal_button.setToolTip(T_("Farklı boydaki sayfaları aynı kâğıt boyuna getirir"))
        self.equal_button.clicked.connect(self.equalize_requested)
        row.addWidget(self.equal_button)
        self.blank_button = Button(T_("Boş Sayfa Ekle"), "blank-page")
        self.blank_button.clicked.connect(self.add_blank)
        row.addWidget(self.blank_button)
        self.add_button = Button(T_("Dosya Ekle"), "plus", "BrandButton")
        self.add_button.clicked.connect(self.add_files)
        row.addWidget(self.add_button)
        box.addWidget(self.strip)
        self.canvas = DeskCanvas(document, renderer, self)
        box.addWidget(self.canvas, 1)
        self.bar = FloatingBar(self)

        c = self.canvas
        c.selection_changed.connect(self._refresh_bar)
        self.bar.closed.connect(self._close_bar)
        self.bar.new_pdf.connect(lambda: self.new_pdf_requested.emit(c.selected_in_order()))
        self.bar.convert.connect(self._convert_these)
        self.look = PageLook(self, lambda: len(document.pages), lambda i: document.pages[i].size,
                             lambda i, width: partial(page_image, document.pages[i], width, False), quick=self._quick)
        c.look_requested.connect(self._enlarge)
        self.look.closed.connect(c.setFocus)
        self.bar.look.connect(c.look)
        document.pages_changed.connect(self.look.refresh)
        self.set_mode("edit")

    def _enlarge(self, i: int) -> None:
        c = self.canvas
        start = c._page_rect(i).toRect()
        start.moveTopLeft(c.viewport().mapTo(self, start.topLeft()))
        self.look.open_at(i, start)

    def _quick(self, i: int):
        ref = self.document.pages[i]
        image = self.canvas.renderer.nearest(ref, self.canvas._thumb_width(i))
        return image.transformed(QTransform().rotate(ref.rotation)) if image is not None and ref.rotation else image

    def set_mode(self, mode: str) -> None:
        self.strip_text.setText(T_("Eklemek istediğin dosyayı iki sayfanın arasına sürükleyip bırak ya da Dosya Ekle'ye bas. Birden çok sayfayı Ctrl veya Shift ile tıklayarak ya da fareyle çevreleyerek seç, büyütmek için çift tıkla.") if mode == "merge" else
                                T_("Birden çok sayfayı Ctrl veya Shift ile tıklayarak ya da fareyle çevreleyerek seç. Sürükleyerek yerini değiştir, büyütmek için çift tıkla."))
        self.canvas.viewport().update()

    def insert_position(self) -> int:
        chosen = [i for i, p in enumerate(self.document.pages) if p.uid in self.canvas.chosen]
        return chosen[-1] + 1 if chosen else len(self.document.pages)

    def _refresh_bar(self) -> None:
        self.bar.refresh(len(self.canvas.selected))
        full = len(self.canvas.selected) == len(self.document.pages)
        self.all_button.setText(T_(" Seçimi Kaldır") if full else T_(" Hepsini Seç"))

    def _toggle_all(self) -> None:
        full = len(self.canvas.selected) == len(self.document.pages)
        self.canvas.set_selection(() if full else [p.uid for p in self.document.pages])
        self.canvas.setFocus()

    def _convert_these(self) -> None:
        self.canvas.set_selection(self.canvas.selected)  # çubuktan basıldı: seçili sayfalar çevrilir
        self.convert_requested.emit()

    def _close_bar(self) -> None:
        self.canvas.set_selection(())
        self.canvas.setFocus()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.bar.reposition()
