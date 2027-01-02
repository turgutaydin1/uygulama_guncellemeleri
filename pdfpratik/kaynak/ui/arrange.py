"""Menüleri Düzenle: düğmeler tutulup sürüklenerek yer değiştirir. Bu sırada hiçbiri iş yapmaz."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from core.lang import T_
from ui.theme import theme
from ui.widgets import Button, IconLabel


@dataclass
class Row:
    """Kendi içinde sıralanan bir dizi. `items`: sıradaki her parça; `fixed`: yeri değişmeyenler (çizgi, boşluk)."""
    name: str
    vertical: bool
    items: list[tuple[str, QWidget]]
    fixed: set[str] = field(default_factory=set)


class Surface(QWidget):
    """Menünün üstünü örten saydam katman: tıklamayı düğmelere geçirmez, sürüklemeyi kendisi yapar."""
    moved = Signal(str, str, object)  # dizi, parça, hangisinin önüne (None: sona)

    def __init__(self, host: QWidget, rows: Callable[[], list[Row]], area=None):
        super().__init__(host)
        self._host, self._rows, self._area = host, rows, area
        self._over: tuple[str, str] | None = None
        self._drag: dict | None = None
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAccessibleName(T_("Menüleri Düzenle"))
        host.installEventFilter(self)
        self.setGeometry(host.rect())
        self.show()
        self.raise_()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self.setGeometry(self._host.rect())
            self.raise_()
            self.update()
        return False

    def _rect(self, widget: QWidget) -> QRect:
        return QRect(widget.mapTo(self._host, QPoint(0, 0)), widget.size())

    def _hit(self, pos: QPoint) -> tuple[Row, str, QWidget] | None:
        """İçteki dizi önce gelir: düğmenin üstündeysen düğme, başlığındaysan bütün grup tutulur."""
        for row in self._rows():
            for key, widget in row.items:
                if key not in row.fixed and widget.isVisible() and self._rect(widget).contains(pos):
                    return row, key, widget
        return None

    def _target(self, pos: QPoint) -> tuple[str | None, QRect] | None:
        """Bırakılınca hangisinin önüne girer ve çizgi nerede görünür?"""
        if not self.rect().adjusted(-30, -30, 30, 30).contains(pos):
            return None  # menünün dışına bırakmak vazgeçmektir
        row = next(r for r in self._rows() if r.name == self._drag["row"])
        back = self.layoutDirection() == Qt.LayoutDirection.RightToLeft and not row.vertical
        seen = [(k, self._rect(w)) for k, w in row.items if w.isVisible() and k != self._drag["key"]]
        if not seen:
            return None

        def passed(rect: QRect) -> bool:
            if row.vertical:
                return pos.y() > rect.center().y()
            return pos.x() < rect.center().x() if back else pos.x() > rect.center().x()

        n = sum(passed(r) for _, r in seen)
        side = seen[min(n, len(seen) - 1)][1]
        end = n == len(seen)
        if row.vertical:
            line = QRect(side.left(), (side.bottom() + 1 if end else side.top()) - 1, side.width(), 3)
        else:
            right = end != back
            line = QRect((side.right() + 1 if right else side.left()) - 1, side.top(), 3, side.height())
        return (None if end else seen[n][0]), line

    def mousePressEvent(self, event):
        hit = self._hit(event.position().toPoint())
        if event.button() != Qt.MouseButton.LeftButton or not hit:
            return
        row, key, widget = hit
        at = self._rect(widget)
        self._drag = {"row": row.name, "key": key, "grip": event.position().toPoint() - at.topLeft(), "from": at,
                      "picture": widget.grab(), "start": event.position().toPoint(), "pos": event.position().toPoint(), "on": False}
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.update()

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        if self._drag:
            self._drag["pos"] = pos
            self._drag["on"] = self._drag["on"] or (pos - self._drag["start"]).manhattanLength() > 5
            if self._area:
                self._area.ensureVisible(pos.x(), pos.y(), 0, 30)
        else:
            hit = self._hit(pos)
            self._over = (hit[0].name, hit[1]) if hit else None
            self.setCursor(Qt.CursorShape.OpenHandCursor if hit else Qt.CursorShape.ArrowCursor)
        self.update()

    def mouseReleaseEvent(self, event):
        drag = self._drag
        target = self._target(event.position().toPoint()) if drag and drag["on"] else None
        self._drag = None
        self._over = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.update()
        if target:
            self.moved.emit(drag["row"], drag["key"], target[0])

    def leaveEvent(self, event):
        self._over = None
        self.update()

    def wheelEvent(self, event):
        event.ignore()  # sol sütun kayabilsin

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        brand, action = theme.color("brand"), theme.color("action")
        faint = QColor(brand)
        faint.setAlpha(120)
        for row in self._rows():
            for key, widget in row.items:
                if key in row.fixed or not widget.isVisible():
                    continue
                box = QRectF(self._rect(widget)).adjusted(1, 1, -1, -1)
                over = self._over == (row.name, key) and not self._drag
                p.setPen(QPen(brand if over else faint, 1.6 if over else 1, Qt.PenStyle.SolidLine if over else Qt.PenStyle.DashLine))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(box, 6, 6)
        if self._drag and self._drag["on"]:
            veil = QColor(theme.color("bg"))
            veil.setAlpha(190)
            p.fillRect(self._drag["from"], veil)
            target = self._target(self._drag["pos"])
            if target:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(action)
                p.drawRoundedRect(QRectF(target[1]), 1.5, 1.5)
            picture: QPixmap = self._drag["picture"]
            at = QPointF(self._drag["pos"] - self._drag["grip"])
            size = picture.deviceIndependentSize()
            p.setOpacity(0.9)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.color("card"))
            p.drawRoundedRect(QRectF(at, size), 6, 6)
            p.drawPixmap(at, picture)
            p.setOpacity(1)
            p.setPen(QPen(action, 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(at, size), 6, 6)


class ArrangeBar(QFrame):
    """Düzenleme sırasında üst menünün altında duran şerit."""

    def __init__(self):
        super().__init__(objectName="PreviewBar")
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 8, 12, 8)
        row.setSpacing(8)
        row.addWidget(IconLabel("move", 22))
        text = QLabel(T_("Düğmeyi tutup istediğin yere sürükle. Soldaki bir grubu taşımak için başlığından tut. Düğmeler bu sırada çalışmaz."))
        text.setWordWrap(True)
        row.addWidget(text, 1)
        self.reset = Button(T_("İlk Haline Döndür"), "revert")
        self.cancel = Button(T_("Vazgeç"))
        self.save = Button(T_("Kaydet"), "save", "PrimaryButton")
        for button in (self.reset, self.cancel, self.save):
            row.addWidget(button)
