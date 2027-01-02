"""Küçük sayfa resimlerini büyütüp gösterir. Kapanınca alttaki ekran olduğu gibi durur."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRect, QRectF, Qt, QThread, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from ui import icons
from ui.theme import theme
from ui.widgets import IconButton
from core.lang import T_

SIDE = 84
STEPS = (1.0, 1.5, 2.0, 3.0, 4.0)  # 1: sayfanın tamamı ekrana sığar


class _Painter(QThread):
    done = Signal(object, object)

    def __init__(self, work, key, parent):
        super().__init__(parent)
        self.work, self.key = work, key

    def run(self) -> None:
        try:
            image = self.work()
        except Exception:
            image = QImage()
        self.done.emit(self.key, image)


class _Sheet(QWidget):
    """Büyük sayfanın kendisi: tıklayınca yakınlaşır, sürükleyince kayar."""

    def __init__(self, look: "PageLook"):
        super().__init__(look)
        self.look = look
        self.image = QImage()
        self.zoom, self.offset = 1.0, QPointF()
        self._press = self._last = None

    def page_rect(self) -> QRectF:
        w, h = self.look.size_of(self.look.index)
        room = QRectF(self.rect()).adjusted(24, 6, -24, -22)
        k = min(room.width() / w, room.height() / h) * self.zoom
        rect = QRectF(0, 0, w * k, h * k)
        rect.moveCenter(QRectF(self.rect()).center() + self.offset)
        return rect

    def hold(self) -> None:
        """Yakınlaşmış sayfa ekranın dışına kaçmasın."""
        if self.look.isHidden() or self.look.index >= self.look.count():
            return
        r = self.page_rect()
        x, y = max(0.0, (r.width() - self.width()) / 2 + 24), max(0.0, (r.height() - self.height()) / 2 + 16)
        if r.width() <= self.width():
            x = 0.0
        if r.height() <= self.height():
            y = 0.0
        self.offset = QPointF(max(-x, min(x, self.offset.x())), max(-y, min(y, self.offset.y())))
        self.setCursor(Qt.CursorShape.OpenHandCursor if x or y else Qt.CursorShape.PointingHandCursor)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), theme.color("card"))
        r = self.page_rect()
        p.fillRect(r.adjusted(-1, -1, 1, 1), theme.color("line"))
        p.fillRect(r, Qt.GlobalColor.white)
        if not self.image.isNull():
            p.drawImage(r, self.image)

    def resizeEvent(self, event):
        self.hold()
        self.look._timer.start()

    def wheelEvent(self, event):
        turn = event.angleDelta().y()
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.look.step_zoom(1 if turn > 0 else -1)
        elif self.page_rect().height() > self.height() + 1:
            self.offset += QPointF(0, turn * 0.8)
            self.hold()
        elif turn:
            self.look.turn(-1 if turn > 0 else 1)
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = self._last = event.position()

    def mouseMoveEvent(self, event):
        if self._last is not None:
            self.offset += event.position() - self._last
            self._last = event.position()
            self.hold()

    def mouseReleaseEvent(self, event):
        press, self._press, self._last = self._press, None, None
        if press is None or (event.position() - press).manhattanLength() > 5:
            return
        if self.zoom > 1:
            self.look.set_zoom(1.0)
        else:
            self.offset = (QRectF(self.rect()).center() - press) * 2.0
            self.look.set_zoom(2.0)


class _Side(QToolButton):
    """Pencerenin yanında duran Önceki / Sonraki düğmesi."""

    def __init__(self, text: str, icon: str, tip: str, parent):
        super().__init__(parent)
        self.setObjectName("LookSide")
        self._icon = icon
        self.setText(text)
        self.setToolTip(tip)
        self.setAccessibleName(text)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setIconSize(icons.qsize(28))
        self.setFixedSize(SIDE, SIDE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        theme.changed.connect(self._refresh)
        self._refresh()

    def _refresh(self) -> None:
        self.setIcon(icons.icon(self._icon, 28))


class PageLook(QWidget):
    """`parent` üzerinde, ortada açılan büyütme penceresi. Alttaki ekran arkada, karartılmış görünür.

    `picture(sıra, genişlik)`, arka planda çalışıp QImage döndürecek işi verir. `quick(sıra)` varsa o an elde
    bulunan küçük görüntüdür; net hali çizilene kadar gösterilir.
    """
    closed = Signal()

    def __init__(self, parent: QWidget, count: Callable[[], int], size_of: Callable[[int], tuple[float, float]],
                 picture: Callable[[int, int], Callable[[], QImage]], name: Callable[[int], str] = lambda i: T_("Sayfa {0}").format(i + 1),
                 quick: Callable[[int], QImage | None] = lambda i: None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.count, self.size_of, self.picture, self.name, self.quick = count, size_of, picture, name, quick
        self.index = 0
        self._job: _Painter | None = None
        self._wanted = None
        self.panel = QFrame(self, objectName="LookPanel")
        box = QVBoxLayout(self.panel)
        box.setContentsMargins(2, 2, 2, 2)
        box.setSpacing(0)
        row = QHBoxLayout()
        row.setContentsMargins(16, 6, 8, 6)
        row.setSpacing(4)
        self.where = QLabel(objectName="Section")
        self.smaller = IconButton("minus", T_("Küçült"))
        self.larger = IconButton("plus", T_("Büyüt"))
        self.back = IconButton("close", T_("Kapat, küçük haline dön (Esc)"), 34, 18)
        self.smaller.clicked.connect(lambda: self.step_zoom(-1))
        self.larger.clicked.connect(lambda: self.step_zoom(1))
        self.back.clicked.connect(self.close_look)
        row.addWidget(self.where)
        row.addStretch(1)
        for w in (self.smaller, self.larger, self.back):
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            row.addWidget(w)
        box.addLayout(row)
        self.sheet = _Sheet(self)
        box.addWidget(self.sheet, 1)
        self.previous = _Side(T_("Önceki"), "chevron-left", T_("Önceki sayfa (sol ok)"), self)
        self.next = _Side(T_("Sonraki"), "chevron-right", T_("Sonraki sayfa (sağ ok)"), self)
        self.previous.clicked.connect(lambda: self.turn(-1))
        self.next.clicked.connect(lambda: self.turn(1))
        self._grow = QVariantAnimation(self, duration=170, startValue=0.0, endValue=1.0)
        self._grow.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._grow.valueChanged.connect(self._growing)
        self._from: QRect | None = None
        self._timer = QTimer(self, singleShot=True, interval=40)
        self._timer.timeout.connect(self._draw)
        parent.installEventFilter(self)
        self.hide()

    # ---- pencerenin yeri
    def _room(self) -> QRect:
        """Pencerenin son hali: sayfanın biçimine uyar, yakınlaşınca genişler."""
        side, edge = SIDE + 22, max(10, min(24, self.height() // 30))
        high, most = max(200, self.height() - 2 * edge), max(260, self.width() - 2 * side)
        if self.sheet.zoom > 1:
            wide = most
        else:
            w, h = self.size_of(self.index)
            wide = max(300, min(most, round((high - 82) * w / max(h, 1)) + 52))
        return QRect((self.width() - wide) // 2, edge, wide, high)

    def _place(self) -> None:
        room = self._room()
        self.panel.setGeometry(room)
        y = room.center().y() - SIDE // 2
        self.previous.move(room.left() - SIDE - 12, y)
        self.next.move(room.right() + 13, y)

    def _growing(self, value: float) -> None:
        room, start = self._room(), self._from
        if start is None or value >= 1:
            self._place()
            return
        mix = [round(a + (b - a) * value) for a, b in zip(start.getRect(), room.getRect())]
        self.panel.setGeometry(*mix)

    def paintEvent(self, event):
        QPainter(self).fillRect(self.rect(), QColor(15, 23, 42, 135))

    def mousePressEvent(self, event):
        if not self.panel.geometry().contains(event.position().toPoint()):
            self.close_look()  # pencerenin dışına tıklamak kapatır

    def wheelEvent(self, event):
        event.accept()  # alttaki ekran kaymasın

    def open_at(self, index: int, start: QRect | None = None) -> None:
        """`start`: küçük resmin yeri; pencere oradan büyüyerek açılır."""
        if not 0 <= index < self.count():
            return
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self._show(index)
        self.setFocus()
        self._from = start
        self._grow.stop()
        if start is not None:
            self.previous.move(-SIDE * 2, 0)
            self.next.move(-SIDE * 2, 0)
            self._grow.start()

    def close_look(self) -> None:
        if not self.isHidden():
            self._timer.stop()
            self._grow.stop()
            self._wanted = None
            self.hide()
            self.sheet.image = QImage()
            self.parentWidget().setFocus()
            self.closed.emit()

    def refresh(self) -> None:
        """Sayfalar altta değiştiyse (geri al, sil) yeniden çizer."""
        if self.isHidden():
            return
        if not self.count():
            self.close_look()
        else:
            self._show(min(self.index, self.count() - 1))

    def _show(self, index: int) -> None:
        self.index = index
        self.sheet.image = self.quick(index) or QImage()
        self.sheet.offset = QPointF()
        self.where.setText(f"{self.name(index)} / {self.count()}")
        self.previous.setEnabled(index > 0)
        self.next.setEnabled(index < self.count() - 1)
        self.set_zoom(1.0)

    def turn(self, step: int) -> None:
        if 0 <= self.index + step < self.count():
            self._show(self.index + step)

    def step_zoom(self, step: int) -> None:
        at = min(range(len(STEPS)), key=lambda i: abs(STEPS[i] - self.sheet.zoom))
        self.set_zoom(STEPS[max(0, min(len(STEPS) - 1, at + step))])

    def set_zoom(self, zoom: float) -> None:
        if zoom == 1.0:
            self.sheet.offset = QPointF()
        self.sheet.zoom = zoom
        if self._grow.state() != QVariantAnimation.State.Running:
            self._place()
        self.smaller.setEnabled(zoom > STEPS[0])
        self.larger.setEnabled(zoom < STEPS[-1])
        self.sheet.hold()
        self._timer.start()

    def _draw(self) -> None:
        if self.isHidden():
            return
        width = max(60, min(6000, round(self.sheet.page_rect().width() * self.devicePixelRatioF())))
        self._wanted = (self.index, width)
        if self._job is None:
            self._job = _Painter(self.picture(*self._wanted), self._wanted, self)
            self._job.done.connect(self._drawn)
            self._job.finished.connect(self._finished)
            self._job.start()

    def _drawn(self, key, image: QImage) -> None:
        if self._wanted and key[0] == self.index and not image.isNull():
            self.sheet.image = image
            self.sheet.update()

    def _finished(self) -> None:
        job, self._job = self._job, None
        if job:
            again = self._wanted and self._wanted != job.key
            job.deleteLater()
            if again:
                self._timer.start()

    def wait(self) -> None:
        self._wanted = None
        if self._job:
            self._job.wait()

    def eventFilter(self, watched, event):
        if watched is self.parentWidget():
            if event.type() == QEvent.Type.Resize:
                self.setGeometry(watched.rect())
            elif event.type() in (QEvent.Type.Close, QEvent.Type.Hide):
                self.wait()
            elif event.type() == QEvent.Type.Show and not self.isHidden():
                self._timer.start()
        return False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.isHidden():
            self._place()
            self._timer.start()

    def keyPressEvent(self, event):
        key, k = event.key(), Qt.Key
        if key in (k.Key_Escape, k.Key_Space, k.Key_Backspace, k.Key_Return, k.Key_Enter):
            self.close_look()
        elif key in (k.Key_Left, k.Key_Up, k.Key_PageUp):
            self.turn(-1)
        elif key in (k.Key_Right, k.Key_Down, k.Key_PageDown):
            self.turn(1)
        elif key in (k.Key_Plus, k.Key_Equal):
            self.step_zoom(1)
        elif key == k.Key_Minus:
            self.step_zoom(-1)
        # Delete gibi tuşlar alttaki seçime gitmesin; pencere de kapanmasın.
        event.accept()
