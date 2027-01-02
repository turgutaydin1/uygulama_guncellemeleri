"""Kâğıdın dört köşesini fareyle ayarlama penceresi."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ui.theme import theme
from ui.widgets import Button
from core.lang import T_

FULL = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))


class CornerBoard(QWidget):
    def __init__(self, image: QImage, corners):
        super().__init__()
        self.image, self.corners = image, [tuple(c) for c in corners]
        self._held = -1
        self.setMinimumSize(520, 460)
        self.setMouseTracking(True)
        self.setAccessibleName(T_("Kâğıdın köşeleri"))

    def frame(self) -> QRectF:
        room = QRectF(self.rect()).adjusted(18, 18, -18, -18)
        k = min(room.width() / self.image.width(), room.height() / self.image.height())
        r = QRectF(0, 0, self.image.width() * k, self.image.height() * k)
        r.moveCenter(QRectF(self.rect()).center())
        return r

    def points(self) -> list[QPointF]:
        r = self.frame()
        return [QPointF(r.x() + x * r.width(), r.y() + y * r.height()) for x, y in self.corners]

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), theme.color("canvas"))
        r = self.frame()
        p.drawImage(r, self.image)
        points = self.points()
        p.setPen(QPen(QColor("#EA580C"), 2.4))
        p.setBrush(QColor(234, 88, 12, 28))
        p.drawPolygon(QPolygonF(points))
        for n, q in enumerate(points):
            p.setBrush(QColor("#EA580C") if n == self._held else Qt.GlobalColor.white)
            p.drawEllipse(q, 9, 9)
        if self._held >= 0:  # tutulan köşenin çevresi büyütülür: tam yerine konabilsin
            q = points[self._held]
            x, y = (q.x() - r.x()) / r.width() * self.image.width(), (q.y() - r.y()) / r.height() * self.image.height()
            half = self.image.width() / r.width() * 28
            glass = QRectF(12 if q.x() > self.width() / 2 else self.width() - 152, 12, 140, 140)
            p.fillRect(glass, Qt.GlobalColor.black)
            p.drawImage(glass, self.image, QRectF(x - half, y - half, half * 2, half * 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(glass)
            p.drawLine(glass.center() - QPointF(12, 0), glass.center() + QPointF(12, 0))
            p.drawLine(glass.center() - QPointF(0, 12), glass.center() + QPointF(0, 12))

    def _near(self, pos: QPointF) -> int:
        far = [(q - pos).manhattanLength() for q in self.points()]
        n = min(range(4), key=far.__getitem__)
        return n if far[n] < 34 else -1

    def mousePressEvent(self, event):
        self._held = self._near(event.position())
        self.update()

    def mouseMoveEvent(self, event):
        if self._held < 0:
            self.setCursor(Qt.CursorShape.OpenHandCursor if self._near(event.position()) >= 0 else Qt.CursorShape.ArrowCursor)
            return
        r = self.frame()
        self.corners[self._held] = (max(0.0, min(1.0, (event.position().x() - r.x()) / r.width())),
                                    max(0.0, min(1.0, (event.position().y() - r.y()) / r.height())))
        self.update()

    def mouseReleaseEvent(self, event):
        self._held = -1
        self.update()

    def sound(self) -> bool:
        """Köşeler çaprazlaşmamış ve kâğıt çok küçük değil mi?"""
        c, turns, area = self.corners, [], 0.0
        for i in range(4):
            (ax, ay), (bx, by), (dx, dy) = c[i], c[(i + 1) % 4], c[(i + 2) % 4]
            turns.append((bx - ax) * (dy - by) - (by - ay) * (dx - bx))
            area += (ax * by - bx * ay) / 2
        return all(t > 1e-4 for t in turns) and area > 0.02


class CornerDialog(QDialog):
    """Kapanınca `corners` köşeleri taşır; bütün resim istenirse None."""

    def __init__(self, parent, image: QImage, corners, found):
        super().__init__(parent)
        self.setWindowTitle(T_("Kenarları Ayarla"))
        self.resize(820, 720)
        self.corners = corners
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(10)
        box.addWidget(QLabel(T_("Turuncu noktaları tutup kâğıdın dört köşesine sürükle."), objectName="Section"))
        self.board = CornerBoard(image, corners or found or FULL)
        box.addWidget(self.board, 1)
        row = QHBoxLayout()
        auto, whole = Button(T_("Kendiliğinden Bul"), "search"), Button(T_("Resmin Tamamı"), "fit-page")
        auto.setEnabled(found is not None)
        auto.clicked.connect(lambda: self._put(found))
        whole.clicked.connect(lambda: self._put(FULL))
        cancel, self.go = Button(T_("Vazgeç")), Button(T_("Tamam"), "corners", "PrimaryButton")
        cancel.clicked.connect(self.reject)
        self.go.clicked.connect(self._finish)
        row.addWidget(auto)
        row.addWidget(whole)
        self.note = QLabel("", objectName="Warning")
        row.addWidget(self.note, 1)
        row.addWidget(cancel)
        row.addWidget(self.go)
        for button in (auto, whole, cancel):
            button.setAutoDefault(False)
        self.go.setDefault(True)
        box.addLayout(row)

    def _put(self, corners) -> None:
        self.board.corners = [tuple(c) for c in corners]
        self.board.update()

    def _finish(self) -> None:
        if not self.board.sound():
            self.note.setText(T_("Köşeler birbirine karışmış, düzelt."))
            return
        now = tuple(self.board.corners)
        self.corners = None if now == FULL else now
        self.accept()
