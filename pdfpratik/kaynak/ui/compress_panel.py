"""Canlı sıkıştırma paneli: 3 hazır profil, sürekli kaydırıcı, aynı sayfanın öncesi ve sonrası."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QSlider, QVBoxLayout, QWidget

from core.compressor import DEFAULT, LOSSLESS, PROFILES, CompressThread, settings_at
from core.pdf_document import PdfDocument
from ui.home_page import Clickable
from ui.theme import theme
from ui.tips import TipLine
from ui.widgets import Button, IconButton
from core.lang import T_, keep

ZOOM = 2.0   # önizlemede bir punto kaç piksel
KEEP = 4     # bellekte tutulan bitmiş sonuç sayısı


def size_text(n: int) -> str:
    return keep(f"{n / 1048576:.1f} MB".replace(".", ",") if n >= 1048576 else f"{max(1, round(n / 1024))} KB")


class Pane(QWidget):
    """İki bölme aynı anda, aynı noktayı gösterir."""
    dragged = Signal(QPointF)

    def __init__(self, title: str):
        super().__init__()
        self.title = title
        self.image: QImage | None = None
        self.offset = QPointF(0, 0)
        self.message = ""
        self.stale = False
        self._last = None
        self.setMinimumSize(320, 300)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setAccessibleName(title)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), theme.color("canvas"))
        if self.image:
            size = self.image.deviceIndependentSize()
            x = -self.offset.x() if size.width() > self.width() else (self.width() - size.width()) / 2
            y = -self.offset.y() if size.height() > self.height() else (self.height() - size.height()) / 2
            p.setOpacity(0.35 if self.stale else 1)
            p.drawImage(QPointF(x, y), self.image)
            p.setOpacity(1)
        text = self.message or self.title
        box = QRectF(10, 10, p.fontMetrics().horizontalAdvance(text) + 22, 26)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(theme.color("line"))
        p.setBrush(theme.color("card"))
        p.drawRoundedRect(box, 13, 13)
        p.setPen(theme.color("text"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def mousePressEvent(self, event):
        self._last = event.position()

    def mouseMoveEvent(self, event):
        if self._last is not None:
            self.dragged.emit(self._last - event.position())
            self._last = event.position()

    def mouseReleaseEvent(self, event):
        self._last = None


class ProfileCard(Clickable):
    """Hazır profil: adı, ayarı ve bu belgedeki boyutu."""

    def __init__(self, name: str, about: str, dpi: int, quality: int, at: int):
        super().__init__()
        self.at = at
        self.setObjectName("Profile")
        self.setAccessibleName(name)
        self.setToolTip(T_("Resimler {0} DPI, JPEG kalitesi %{1}").format(dpi, quality))
        box = QHBoxLayout(self)
        box.setContentsMargins(14, 7, 14, 7)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(QLabel(name, objectName="CardTitle"))
        texts.addWidget(QLabel(f"{about} • {dpi} DPI", objectName="CardSub"))
        box.addLayout(texts, 1)
        self.size = QLabel("…", objectName="CardTitle")
        box.addWidget(self.size)

    def set_chosen(self, on: bool) -> None:
        if self.property("chosen") != on:
            self.setProperty("chosen", on)
            self.style().unpolish(self)
            self.style().polish(self)


class CompressPanel(QDialog):
    """Kapanınca `output` sıkıştırılmış dosyayı taşır; kaydetme, açılan önizleme sekmesinden yapılır."""

    def __init__(self, parent, document: PdfDocument, page: int):
        super().__init__(parent)
        self.document, self.page = document, page
        self.setWindowTitle(T_("Sıkıştır"))
        self.resize(980, 700)
        self.before: bytes | None = None
        self.output: bytes | None = None
        self.results: dict[int, bytes] = {}   # kaydırıcı yeri -> sonuç
        self.facts: dict[int, dict] = {}
        self.guesses: dict[int, int] = {}
        self.percent: dict[int, int] = {}
        self.images: dict = {}                # (yer veya None, sayfa) -> görüntü
        self.at = DEFAULT                     # hesabı istenen yer; kaydırıcı durunca güncellenir
        self.waiting = False                  # düğmeye basıldı, hesabın bitmesi bekleniyor

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 18)
        box.setSpacing(12)
        panes = QHBoxLayout()
        panes.setSpacing(2)
        self.left, self.right = Pane(T_("Öncesi")), Pane(T_("Sonrası"))
        for pane in (self.left, self.right):
            pane.dragged.connect(self._pan)
            panes.addWidget(pane)
        box.addLayout(panes, 1)

        tip = QHBoxLayout()
        tip.setContentsMargins(24, 0, 24, 0)
        tip.addWidget(TipLine("compress"))
        box.addLayout(tip)
        row = QHBoxLayout()
        row.setContentsMargins(24, 0, 24, 0)
        self.back = IconButton("chevron-up", T_("Önceki sayfa"), 28, 15)
        self.next = IconButton("chevron-down", T_("Sonraki sayfa"), 28, 15)
        self.counter = QLabel(objectName="Sub")
        self.back.clicked.connect(lambda: self._turn(-1))
        self.next.clicked.connect(lambda: self._turn(1))
        for w in (self.back, self.counter, self.next):
            row.addWidget(w)
        row.addStretch(1)
        self.sizes = QLabel(objectName="DropTitle")
        row.addWidget(self.sizes)
        box.addLayout(row)

        cards = QHBoxLayout()
        cards.setContentsMargins(24, 0, 24, 0)
        cards.setSpacing(10)
        self.cards = [ProfileCard(*p) for p in PROFILES]
        for card in self.cards:
            card.clicked.connect(lambda c=card: self.slider.setValue(c.at))
            cards.addWidget(card, 1)
        box.addLayout(cards)

        slide = QHBoxLayout()
        slide.setContentsMargins(24, 0, 24, 0)
        slide.setSpacing(12)
        self.slider = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=LOSSLESS, value=DEFAULT)
        self.slider.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.slider.setPageStep(10)
        self.slider.setMinimumHeight(26)
        self.slider.setAccessibleName(T_("Sıkıştırma ayarı"))
        slide.addWidget(QLabel(T_("Küçük dosya"), objectName="Sub"))
        slide.addWidget(self.slider, 1)
        slide.addWidget(QLabel(T_("Yüksek kalite"), objectName="Sub"))
        box.addLayout(slide)

        info = QVBoxLayout()
        info.setContentsMargins(24, 0, 24, 0)
        self.explain = QLabel(wordWrap=True)
        self.explain.setMinimumHeight(36)
        self.explain.setAlignment(Qt.AlignmentFlag.AlignTop)
        info.addWidget(self.explain)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        policy = self.bar.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.bar.setSizePolicy(policy)
        info.addWidget(self.bar)
        box.addLayout(info)

        foot = QHBoxLayout()
        foot.setContentsMargins(24, 0, 24, 0)
        foot.setSpacing(8)
        foot.addStretch(1)
        cancel = Button(T_("Vazgeç"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.go = Button(T_("Sıkıştır ve Göster"), "compress", "PrimaryButton")
        self.go.setDefault(True)
        self.go.clicked.connect(self._finish)
        for w in (cancel, self.go):
            foot.addWidget(w)
        box.addLayout(foot)

        self._pause = QTimer(self, singleShot=True, interval=300)
        self._pause.timeout.connect(self._settled)
        self.slider.valueChanged.connect(self._moved)
        self.thread = CompressThread(document.pages, document.base, self.at, page, ZOOM * self.devicePixelRatioF(), self)
        for name, slot in (("prepared", self._prepared), ("estimated", self._estimated), ("done", self._done),
                           ("progress", self._progress), ("drawn", self._drawn), ("failed", self._failed)):
            getattr(self.thread, name).connect(slot)
        self.thread.start()
        self._refresh()

    # ---- hesap
    def _moved(self, _value: int) -> None:
        self.waiting = False
        self._pause.start()
        self._refresh()

    def _settled(self) -> None:
        self.at = self.thread.wanted = self.slider.value()
        self._refresh()

    def _prepared(self, data: bytes) -> None:
        self.before = data
        self._refresh()

    def _estimated(self, at: int, size: int) -> None:
        self.guesses[at] = size
        self._refresh()

    def _drawn(self, at, page: int, image: QImage) -> None:
        image.setDevicePixelRatio(self.devicePixelRatioF())
        if len(self.images) > 20:
            wanted = {(None, self.page), (self.at, self.page)}
            self.images = {k: v for k, v in self.images.items() if k in wanted}
            self.thread._shown.intersection_update(wanted)
        self.images[(at, page)] = image
        self._refresh()

    def _done(self, at: int, data: bytes, facts: dict) -> None:
        self.results[at], self.facts[at] = data, facts
        self.guesses[at] = len(data)
        for old in [k for k in self.results if k != at][:max(0, len(self.results) - KEEP)]:
            del self.results[old]
            self.thread.results.discard(old)
        if self.waiting and at == self.slider.value():
            self.waiting = False
            if len(data) < len(self.before):
                self._finish()
                return
        self._refresh()

    def _progress(self, at: int, percent: int) -> None:
        self.percent[at] = percent
        self._refresh()

    def _failed(self, text: str) -> None:
        self.waiting = False
        self.go.setEnabled(False)
        self.bar.hide()
        self.explain.setText(T_("Sıkıştırılamadı: {0}").format(text))

    # ---- görünüm
    def _refresh(self) -> None:
        at = self.slider.value()
        dpi, quality = settings_at(at)
        data, before = self.results.get(at), self.before
        self.counter.setText(T_("Sayfa {0} / {1}").format(self.page + 1, len(self.document.pages)))
        self.back.setEnabled(self.page > 0)
        self.next.setEnabled(self.page < len(self.document.pages) - 1)
        for card in self.cards:
            card.set_chosen(card.at == at)
            size = self.guesses.get(card.at)
            card.size.setText(("" if card.at in self.results else "≈ ") + size_text(size) if size else "…")
        size = len(data) if data else self.guesses.get(at)
        saved = 100 - round(100 * size / len(before)) if size and before else None
        about = "" if data else "≈ "
        if before is None:
            self.sizes.setText(T_("Hazırlanıyor…"))
        elif saved is None:
            self.sizes.setText(f"{size_text(len(before))}  →  …")
        elif saved > 0:
            self.sizes.setText(T_("{0}  →  {1}{2}   (%{3} tasarruf)").format(size_text(len(before)), about, size_text(size), saved))
        elif data:
            self.sizes.setText(T_("{0}: bu ayarda küçülmüyor").format(size_text(len(before))))
        else:
            self.sizes.setText(f"{size_text(len(before))}  →  {about}{size_text(size)}")
        if dpi is None:
            what = T_("Resimlere dokunulmaz; yalnızca kullanılmayan yazı tipi ve nesneler atılır.")
        elif data and not self.facts[at]["changed"]:
            what = T_("{0} DPI, JPEG kalitesi %{1}. Bu belgede küçültülecek resim yok; yazılar aynen kalır.").format(dpi, quality)
        elif data:
            what = (T_("{0} DPI, JPEG kalitesi %{1}. {2} resim küçültüldü; yazılar ve çizimler aynen kalır.").format(dpi, quality, self.facts[at]['changed']))
        else:
            what = T_("{0} DPI, JPEG kalitesi %{1}. Yalnızca resimler küçülür; yazılar ve çizimler aynen kalır.").format(dpi, quality)
        if data:
            parts = self.facts[at]["contents"]
            what += "<br>" + T_("Kalan yer: ") + ", ".join(
                f"{name} {size_text(parts[key])}" for key, name in
                (("images", T_("resimler")), ("fonts", T_("yazı tipleri")), ("other", T_("yazı, çizgi ve sayfa düzeni")))
                if parts[key] > 1024) + "."
        elif self.waiting:
            what += T_("<br><b>Hazır olunca açılacak.</b>")
        self.explain.setText(what)
        self.bar.setValue(self.percent.get(at, 0))
        self.bar.setVisible(data is None)
        ready = before is not None and not self.waiting and not (data and saved is not None and saved <= 0)
        self.go.setEnabled(ready)
        self.left.image = self.images.get((None, self.page))
        # Yeni ayar hazır olana kadar son görüntü soluk durur, bölme boş kalmaz.
        self.right.image = self.images.get((at, self.page)) or self.right.image
        self.right.stale = (at, self.page) not in self.images
        self.left.title = T_("Öncesi") + (f"  {size_text(len(before))}" if before else "")
        self.right.title = T_("Sonrası") + (f"  {about}{size_text(size)}" if size else "")
        self.right.message = T_("Hazırlanıyor…") if self.right.stale else ""
        self.left.update()
        self.right.update()

    # ---- gezinme
    def _turn(self, step: int) -> None:
        self.page += step
        self.thread.page = self.page
        self.right.image = None
        self._refresh()

    def _pan(self, delta: QPointF) -> None:
        if not self.left.image:
            return
        size = self.left.image.deviceIndependentSize()
        now = self.left.offset + delta
        x = max(0.0, min(max(0.0, size.width() - self.left.width()), now.x()))
        y = max(0.0, min(max(0.0, size.height() - self.left.height()), now.y()))
        for pane in (self.left, self.right):
            pane.offset = QPointF(x, y)
            pane.update()

    def _finish(self) -> None:
        at = self.slider.value()
        if at not in self.results:
            self._pause.stop()
            self.at = self.thread.wanted = at
            self.waiting = True
            self._refresh()
            return
        self.output = self.results[at]
        self.accept()

    def done(self, result: int) -> None:
        self._pause.stop()
        self.thread.requestInterruption()
        for signal in (self.thread.prepared, self.thread.estimated, self.thread.done, self.thread.progress,
                       self.thread.drawn, self.thread.failed):
            signal.disconnect()
        if not self.thread.isFinished():
            self.setCursor(Qt.CursorShape.WaitCursor)
            self.thread.wait()
        super().done(result)
