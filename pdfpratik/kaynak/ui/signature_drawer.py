"""İmza ve kaşe çekmecesi: çiz veya resimden ekle, sayfaya sürükle."""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QBuffer, QByteArray, QMimeData, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from core import signatures
from core.pdf_document import IMAGE_EXTS, PdfError
from ui.theme import theme
from ui.widgets import Button, Dialog, IconButton, ask, show_error
from core.lang import T_

MIME = "application/x-pdfpratik-imza"
WIDTH = 236


class Pad(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setFixedSize(480, 200)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAccessibleName(T_("İmza alanı"))
        self.color = QColor("#1E3A8A")
        self.strokes: list[list[QPointF]] = []

    def mousePressEvent(self, event):
        self.strokes.append([event.position()])

    def mouseMoveEvent(self, event):
        if self.strokes and (event.position() - self.strokes[-1][-1]).manhattanLength() > 1.5:
            self.strokes[-1].append(event.position())
            self.update()

    def mouseReleaseEvent(self, event):
        self.update()
        self.changed.emit()

    def draw(self, p: QPainter) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(self.color, 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        for stroke in self.strokes:
            if len(stroke) == 1:
                p.drawPoint(stroke[0])
                continue
            path = QPainterPath(stroke[0])
            for a, b in zip(stroke[1:], stroke[2:]):
                path.quadTo(a, (a + b) / 2)
            path.lineTo(stroke[-1])
            p.drawPath(path)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.GlobalColor.white)
        p.setPen(QPen(QColor("#CBD5E1"), 1))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.drawLine(40, 150, 440, 150)
        self.draw(p)

    def png(self) -> bytes:
        image = QImage(self.size() * 4, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        p.scale(4, 4)
        self.draw(p)
        p.end()
        raw = QByteArray()
        buffer = QBuffer(raw)
        buffer.open(QBuffer.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        return signatures.trim(Image.open(io.BytesIO(raw.data())).convert("RGBA"))


class DrawDialog(Dialog):
    def __init__(self, parent):
        super().__init__(parent, T_("İmza Çiz"), "sign", T_("İmzanı fareyle veya kalemle çiz."))
        self.pad = Pad()
        self.body.addWidget(self.pad)
        row = QHBoxLayout()
        for text, color in ((T_("Mavi"), "#1E3A8A"), (T_("Siyah"), "#0F172A")):
            button = Button(text, kind="RibbonButton")
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setAutoDefault(False)
            button.setChecked(color == "#1E3A8A")
            button.clicked.connect(lambda _=False, c=color: self._color(c))
            row.addWidget(button)
        clear = Button(T_("Temizle"), "clean", "RibbonButton")
        clear.setAutoDefault(False)
        clear.clicked.connect(self._clear)
        row.addStretch(1)
        row.addWidget(clear)
        self.body.addLayout(row)
        self.add_button(T_("Vazgeç"), None)
        self.ok = self.add_button(T_("Kaydet"), True, "BrandButton", True)
        self.ok.setEnabled(False)
        self.pad.changed.connect(lambda: self.ok.setEnabled(True))

    def _color(self, color: str) -> None:
        self.pad.color = QColor(color)
        self.pad.update()

    def _clear(self) -> None:
        self.pad.strokes.clear()
        self.pad.update()
        self.ok.setEnabled(False)


class Item(QFrame):
    placed = Signal(object)
    removed = Signal(object)

    def __init__(self, path: Path):
        super().__init__()
        self.path = path
        self.setObjectName("Card")
        self.setFixedHeight(92)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(T_("Sayfaya sürükle veya tıkla"))
        self.setAccessibleName(T_("Kayıtlı imza"))
        self.pixmap = QPixmap(str(path))
        self._start: QPoint | None = None
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 6, 6, 6)
        row.addStretch(1)
        remove = IconButton("trash", T_("Bu imzayı sil"), 26, 14)
        remove.clicked.connect(lambda: self.removed.emit(self.path))
        row.addWidget(remove, 0, Qt.AlignmentFlag.AlignTop)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(8, 8, -36, -8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(Qt.GlobalColor.white)  # koyu temada da kâğıttaki gibi görünsün
        p.drawRoundedRect(area, 6, 6)
        size = self.pixmap.size().scaled(area.adjusted(6, 6, -6, -6).size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
        target = QRectF(0, 0, size.width(), size.height())
        target.moveCenter(area.center())
        p.drawPixmap(target, self.pixmap, QRectF(self.pixmap.rect()))

    def mousePressEvent(self, event):
        self._start = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self._start is None or (event.position().toPoint() - self._start).manhattanLength() < 10:
            return
        self._start = None
        mime = QMimeData()
        mime.setData(MIME, self.path.read_bytes())
        drag = QDrag(self)
        drag.setMimeData(mime)
        ghost = self.pixmap.scaled(170, 90, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        drag.setPixmap(ghost)
        drag.setHotSpot(ghost.rect().center())
        drag.exec(Qt.DropAction.CopyAction)

    def mouseReleaseEvent(self, event):
        if self._start is not None:
            self._start = None
            self.placed.emit(self.path.read_bytes())


class SignatureDrawer(QFrame):
    placed = Signal(object)
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Drawer")
        self.setFixedWidth(WIDTH)
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 10, 10, 14)
        box.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(QLabel(T_("İmza ve Kaşe"), objectName="Section"), 1)
        close = IconButton("close", T_("Kapat"), 28, 15)
        close.clicked.connect(self.closed)
        head.addWidget(close)
        box.addLayout(head)
        draw = Button(T_("İmza Çiz"), "sign", "BrandButton")
        draw.clicked.connect(self._draw)
        photo = Button(T_("Resimden Ekle"), "image")
        photo.setToolTip(T_("Beyaz kâğıttaki imza veya kaşe fotoğrafı; zemini saydamlaştırılır"))
        photo.clicked.connect(self._photo)
        box.addWidget(draw)
        box.addWidget(photo)
        self.hint = QLabel(objectName="Sub")
        self.hint.setWordWrap(True)
        box.addWidget(self.hint)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        self.items = QVBoxLayout(inner)
        self.items.setContentsMargins(0, 0, 4, 0)
        self.items.setAlignment(Qt.AlignmentFlag.AlignTop)
        area.setWidget(inner)
        box.addWidget(area, 1)
        self.refresh()

    def refresh(self) -> None:
        while self.items.count():
            widget = self.items.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        paths = signatures.saved()
        for path in paths:
            item = Item(path)
            item.placed.connect(self.placed)
            item.removed.connect(self._remove)
            self.items.addWidget(item)
        self.hint.setText(T_("Sayfada istediğin yere sürükle.") if paths
                          else T_("İmzan yalnızca bu bilgisayarda saklanır."))

    def _draw(self) -> None:
        dialog = DrawDialog(self.window())
        dialog.exec()
        if dialog.choice and dialog.pad.strokes:
            signatures.add(dialog.pad.png())
            self.refresh()

    def _photo(self) -> None:
        kinds = " ".join(f"*{e}" for e in sorted(IMAGE_EXTS))
        path, _ = QFileDialog.getOpenFileName(self.window(), T_("İmza veya Kaşe Resmi Seç"), str(Path.home()),
                                              T_("Resim ({0})").format(kinds))
        if path:
            self.add_photo(path)

    def add_photo(self, path) -> None:
        try:
            signatures.add(signatures.from_photo(path))
        except PdfError as exc:
            show_error(self.window(), str(exc))
        self.refresh()

    def _remove(self, path: Path) -> None:
        if ask(self.window(), T_("Bu imza kalıcı olarak silinsin mi?"),
               [(T_("Vazgeç"), None, "PlainButton"), (T_("Sil"), True, "PrimaryButton")], "trash"):
            signatures.remove(path)
            self.refresh()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setPen(theme.color("line"))
        p.drawLine(0, 0, 0, self.height())
