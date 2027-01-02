"""Filigran, sayfa numarası, üst ve alt bilgi penceresi; sağda canlı önizleme."""
from __future__ import annotations

from functools import partial
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QScrollArea, QSizePolicy, QSlider, QSpinBox, QVBoxLayout, QWidget)

from core.backdrop import FULL, free_share
from core.page_ranges import parse_ranges
from core.pdf_document import MUPDF_LOCK, Source
from core.stamp import NUMBERS, PLACES, Stamp, preview
from ui import icons
from ui.backdrop_picker import BackdropPicker
from ui.reader_view import SwatchRow
from ui.page_look import PageLook
from ui.tips import TipLine
from ui.widgets import Button, IconButton, show_error
from core.lang import T_

ANGLES = ((T_("Eğik"), 45), (T_("Düz"), 0), (T_("Dikey"), 90))


def blank_page() -> Source:
    import pymupdf
    with MUPDF_LOCK:
        doc = pymupdf.open()
        doc.new_page()
        data = doc.tobytes()
        doc.close()
    return Source(data, "")


class _Drawer(QThread):
    """Son istenen önizlemeyi çizer; arada değişen ayarlar atlanır."""
    ready = Signal(object)

    def __init__(self, job, parent=None):
        super().__init__(parent)
        self.job, self.closed = job, False

    def run(self) -> None:
        try:
            ref, stamp = self.job[0], self.job[3]
            self.closed = bool(stamp.back) and free_share(ref) < FULL
            self.ready.emit(preview(*self.job))
        except Exception:
            self.ready.emit(QImage())


class StampDialog(QDialog):
    """Kapanınca `stamp` seçilen ayarları taşır. `pages` boşsa (toplu işlem) örnek sayfa gösterilir."""

    def __init__(self, parent, pages=(), name: str = T_("Belge"), page: int = 0, stamp: Stamp | None = None,
                 finish: str = T_("Ekle ve Göster")):
        super().__init__(parent)
        self.setWindowTitle(T_("Filigran ve Sayfa Numarası"))
        self.resize(1000, 700)
        self.batch = not pages
        self.pages = list(pages) or blank_page().refs()
        self.name, self.page = name, page
        self.total = len(self.pages) if pages else 10
        self.stamp = stamp or Stamp()
        self._image: bytes | None = self.stamp.image
        self._drawer: _Drawer | None = None
        self._again = False
        self._timer = QTimer(self, singleShot=True, interval=150)
        self._timer.timeout.connect(self._draw)

        root = QHBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(18)
        inner = QWidget()
        box = QVBoxLayout(inner)
        box.setContentsMargins(0, 0, 10, 0)
        box.setSpacing(8)
        box.addWidget(TipLine("stamp"))
        self._watermark_part(box)
        self._back_part(box)
        self._number_part(box)
        self._lines_part(box)
        self._pages_part(box)
        box.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(inner)
        area.setFixedWidth(430)
        root.addWidget(area)

        right = QVBoxLayout()
        self.view = QLabel(alignment=Qt.AlignmentFlag.AlignCenter, objectName="StampPreview")
        self.view.setMinimumSize(300, 380)
        self.view.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.view.setAccessibleName(T_("Önizleme"))
        right.addWidget(self.view, 1)
        self.look = PageLook(self, lambda: len(self.pages), lambda i: self.pages[i].size, self._large)
        self.look_stamp = self.stamp
        turn = QHBoxLayout()
        self.up = IconButton(icons.before(), T_("Önceki sayfa"))
        self.down = IconButton(icons.after(), T_("Sonraki sayfa"))
        self.where = QLabel("", objectName="Sub", alignment=Qt.AlignmentFlag.AlignCenter)
        self.up.clicked.connect(lambda: self._turn(-1))
        self.down.clicked.connect(lambda: self._turn(1))
        turn.addStretch(1)
        for w in (self.up, self.where, self.down):
            turn.addWidget(w)
            w.setVisible(not self.batch)
        self.enlarge = Button(T_("Büyüt"), "zoom-in", "RibbonButton")
        self.enlarge.setAutoDefault(False)
        self.enlarge.clicked.connect(self._enlarge)
        turn.addWidget(self.enlarge)
        turn.addStretch(1)
        right.addLayout(turn)
        self.note = QLabel("", objectName="Warning")
        self.note.setWordWrap(True)
        right.addWidget(self.note)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = Button(T_("Vazgeç"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.go = Button(finish, "watermark", "PrimaryButton")
        self.go.setAutoDefault(False)
        self.go.clicked.connect(self._finish)
        row.addWidget(cancel)
        row.addWidget(self.go)
        right.addLayout(row)
        root.addLayout(right, 1)
        self._changed()

    # ---- bölümler
    @staticmethod
    def _combo(items, current, name: str) -> QComboBox:
        combo = QComboBox()
        for key, text in items:
            combo.addItem(text, key)
        combo.setCurrentIndex(max(0, combo.findData(current)))
        combo.setAccessibleName(name)
        return combo

    def _slider(self, low: int, high: int, value: int, name: str) -> tuple[QSlider, QHBoxLayout]:
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        slider.setRange(low, high)
        slider.setValue(value)
        slider.setAccessibleName(name)
        label = QLabel(f"%{value}", objectName="Sub")
        label.setMinimumWidth(38)
        slider.valueChanged.connect(lambda v: (label.setText(f"%{v}"), self._changed()))
        row = QHBoxLayout()
        row.addWidget(slider, 1)
        row.addWidget(label)
        return slider, row

    def _colors(self, colors, current) -> SwatchRow:
        row = SwatchRow(colors, True)
        row.set_current(QColor.fromRgbF(*current).name())
        row.value = current

        def pick(color: str) -> None:
            c = QColor(color)
            row.value = (c.redF(), c.greenF(), c.blueF())
            self._changed()
        row.picked.connect(pick)
        return row

    def _section(self, box, text: str, on: bool) -> tuple[QCheckBox, QWidget, QFormLayout]:
        check = QCheckBox(text, checked=on, objectName="SectionCheck")
        body = QWidget()
        form = QFormLayout(body)
        form.setContentsMargins(24, 0, 0, 6)
        form.setVerticalSpacing(8)
        body.setVisible(on)
        check.toggled.connect(lambda v: (body.setVisible(v), self._changed()))
        box.addWidget(check)
        box.addWidget(body)
        return check, body, form

    def _watermark_part(self, box) -> None:
        s = self.stamp
        self.mark, _, form = self._section(box, T_("Filigran"), bool(s.text or s.image) or s.empty)
        self._mark_touched = not s.empty
        self.text = QComboBox()
        self.text.setEditable(True)
        self.text.addItems([T_("TASLAK"), T_("GİZLİDİR"), T_("KOPYA"), T_("ÖRNEKTİR"), T_("İPTAL")])
        self.text.setEditText(s.text or T_("TASLAK"))
        self.text.setAccessibleName(T_("Filigran yazısı"))
        self.text.editTextChanged.connect(self._changed)
        form.addRow(T_("Yazı"), self.text)
        logo = QHBoxLayout()
        self.pick = Button(T_("Yazı yerine logo seç…"), "image")
        self.pick.setAutoDefault(False)
        self.pick.clicked.connect(self._choose_logo)
        self.drop = IconButton("close", T_("Logoyu kaldır"), 26, 14)
        self.drop.clicked.connect(lambda: self._set_logo(None))
        logo.addWidget(self.pick)
        logo.addWidget(self.drop)
        logo.addStretch(1)
        form.addRow(T_("Logo"), logo)
        self.scale, row = self._slider(10, 100, s.scale, T_("Filigran boyutu"))
        form.addRow(T_("Boyut"), row)
        self.opacity, row = self._slider(5, 100, s.opacity, T_("Filigran koyuluğu"))
        form.addRow(T_("Koyuluk"), row)
        self.angle = self._combo([(a, t) for t, a in ANGLES], s.angle, T_("Filigran yönü"))
        self.angle.currentIndexChanged.connect(self._changed)
        form.addRow(T_("Yön"), self.angle)
        self.color = self._colors(("#808080", "#DC2626", "#0891B2", "#EA580C", "#0F172A"), s.color)
        form.addRow(T_("Renk"), self.color)
        self.behind = QCheckBox(T_("Sayfadaki yazıların arkasında dursun"), checked=s.behind)
        self.behind.setToolTip(T_("Taranmış sayfalarda işaretleme: sayfa resmi filigranı örter"))
        self.behind.toggled.connect(self._changed)
        form.addRow("", self.behind)
        self._set_logo(self._image)

    def _back_part(self, box) -> None:
        self.back_on, _, form = self._section(box, T_("Arka plan"), bool(self.stamp.back))
        self.back = BackdropPicker(self.stamp.back)
        self.back.changed.connect(self._changed)
        form.addRow(self.back)
        hint = QLabel(T_("Bütün sayfayı kaplar, yazıların arkasında kalır."), objectName="Sub")
        hint.setWordWrap(True)
        form.addRow(hint)
        self.text.editTextChanged.connect(self._mark_used)
        self.mark.clicked.connect(self._mark_used)
        self.back_on.toggled.connect(self._back_toggled)

    def _mark_used(self) -> None:
        self._mark_touched = True

    def _back_toggled(self, on: bool) -> None:
        """Yalnızca arka plan isteyenin sayfasına, hiç dokunmadığı hazır "TASLAK" yazısı da konmasın."""
        if on and not self._mark_touched and not self._image:
            self.mark.setChecked(False)

    def _number_part(self, box) -> None:
        s = self.stamp
        self.number, _, form = self._section(box, T_("Sayfa numarası"), bool(s.number))
        self.style_ = self._combo(NUMBERS, s.number or NUMBERS[0][0], T_("Numara biçimi"))
        self.number_place = self._combo(PLACES, s.number_place, T_("Numaranın yeri"))
        self.first = QSpinBox()
        self.first.setRange(1, 99999)
        self.first.setValue(s.first_number)
        self.first.setAccessibleName(T_("İlk sayfanın numarası"))
        for label, w in ((T_("Biçim"), self.style_), (T_("Yeri"), self.number_place), (T_("İlk numara"), self.first)):
            form.addRow(label, w)
        self.style_.currentIndexChanged.connect(self._changed)
        self.number_place.currentIndexChanged.connect(self._changed)
        self.first.valueChanged.connect(self._changed)

    def _lines_part(self, box) -> None:
        lines = list(self.stamp.lines)
        top = next((x for x in lines if x[0].startswith("ust")), ("ust-orta", ""))
        low = next((x for x in lines if x[0].startswith("alt")), ("alt-sol", ""))
        self.lines, _, form = self._section(box, T_("Üst ve alt bilgi"), bool(lines))
        self.top, self.low = QLineEdit(top[1]), QLineEdit(low[1])
        self.top.setPlaceholderText(T_("örnek: Yıllık Rapor"))
        self.low.setPlaceholderText(T_("örnek: {tarih}"))
        self.top_place = self._combo(PLACES[:3], top[0], T_("Üst bilginin yeri"))
        self.low_place = self._combo(PLACES[3:], low[0], T_("Alt bilginin yeri"))
        for label, edit, place in ((T_("Üst bilgi"), self.top, self.top_place), (T_("Alt bilgi"), self.low, self.low_place)):
            edit.setAccessibleName(label)
            row = QHBoxLayout()
            row.addWidget(edit, 1)
            row.addWidget(place)
            form.addRow(label, row)
            edit.textChanged.connect(self._changed)
            place.currentIndexChanged.connect(self._changed)
        hint = QLabel(T_("{tarih} yazarsan bugünün tarihi, {dosya} yazarsan dosya adı gelir."), objectName="Sub")
        hint.setWordWrap(True)
        form.addRow("", hint)

    def _pages_part(self, box) -> None:
        form = QFormLayout()
        form.setVerticalSpacing(8)
        self.size_ = QSpinBox()
        self.size_.setRange(6, 36)
        self.size_.setValue(round(self.stamp.size))
        self.size_.setSuffix(T_(" punto"))
        self.size_.setAccessibleName(T_("Numara ve bilgi yazısının boyu"))
        self.size_.valueChanged.connect(self._changed)
        form.addRow(T_("Numara / bilgi boyu"), self.size_)
        self.ink = self._colors(("#333333", "#DC2626", "#0891B2", "#EA580C"), self.stamp.ink)
        form.addRow(T_("Numara / bilgi rengi"), self.ink)
        self.range = QLineEdit(placeholderText=T_("boş: bütün sayfalar, örnek: 2-10"))
        self.range.setAccessibleName(T_("Hangi sayfalar"))
        if self.stamp.pages is not None:
            self.range.setText(", ".join(str(n + 1) for n in sorted(self.stamp.pages)))
        self.range.textChanged.connect(self._changed)
        if not self.batch:
            form.addRow(T_("Hangi sayfalar"), self.range)
        box.addSpacing(4)
        box.addLayout(form)

    # ---- davranış
    def _choose_logo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, T_("Logo Seç"), str(Path.home()), T_("Resim (*.png *.jpg *.jpeg *.bmp *.webp)"))
        if not path:
            return
        image = QImage(path)
        if image.isNull():
            show_error(self, T_("Bu resim açılamadı."))
            return
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        self._set_logo(bytes(buffer.data()))

    def _set_logo(self, data: bytes | None) -> None:
        self._image = data
        self.drop.setVisible(data is not None)
        self.pick.setText(T_(" Logo seçildi, değiştir…") if data else T_(" Yazı yerine logo seç…"))
        self.text.setEnabled(data is None)
        if hasattr(self, "go"):
            self._changed()

    def wanted(self) -> Stamp | None:
        """Formdaki ayarlar; sayfa aralığı yanlış yazılmışsa None."""
        chosen = None
        if self.range.text().strip() and not self.batch:
            chosen = parse_ranges(self.range.text(), self.total)
            if chosen is None:
                return None
        mark, lines = self.mark.isChecked(), []
        if self.lines.isChecked():
            lines = [(p.currentData(), e.text()) for p, e in ((self.top_place, self.top), (self.low_place, self.low))
                     if e.text().strip()]
        return Stamp(text=self.text.currentText() if mark and not self._image else "", image=self._image if mark else None,
                     scale=self.scale.value(), opacity=self.opacity.value(), angle=self.angle.currentData(),
                     color=self.color.value, behind=self.behind.isChecked(),
                     number=self.style_.currentData() if self.number.isChecked() else "",
                     number_place=self.number_place.currentData(), first_number=self.first.value(),
                     lines=tuple(lines), size=float(self.size_.value()), ink=self.ink.value,
                     pages=frozenset(chosen) if chosen is not None else None,
                     back=self.back.value() if self.back_on.isChecked() else None)

    def _changed(self) -> None:
        if not hasattr(self, "go"):
            return
        stamp = self.wanted()
        self.note.setText(T_("Sayfa aralığını “1-3, 5” gibi yaz. Belge {0} sayfa.").format(self.total) if stamp is None else
                          T_("Sayfa numarası ile bilgi yazısı aynı yerde. Birinin yerini değiştir.") if stamp.clash else "")
        self.go.setEnabled(stamp is not None and not stamp.empty and not stamp.clash
                           and not (self.back_on.isChecked() and self.back.waiting))
        if stamp is not None:
            self._timer.start()

    def _turn(self, step: int) -> None:
        self.page = max(0, min(len(self.pages) - 1, self.page + step))
        self._draw()

    def _draw(self) -> None:
        self.where.setText(T_("Sayfa {0} / {1}").format(self.page + 1, self.total))
        self.up.setEnabled(self.page > 0)
        self.down.setEnabled(self.page < len(self.pages) - 1)
        if self._drawer and self._drawer.isRunning():
            self._again = True
            return
        stamp = self.wanted()
        if stamp is None:
            return
        ref = self.pages[self.page]
        w, h = ref.size
        room = self.view.size() * self.devicePixelRatioF()
        width = max(60, round(min(room.width(), room.height() * w / h)))
        self._drawer = _Drawer((ref, self.page, self.total, stamp, self.name, width), self)
        self._drawer.ready.connect(self._show)
        self._drawer.finished.connect(self._drawn)
        self._drawer.start()

    def _enlarge(self) -> None:
        stamp = self.wanted()
        if stamp is not None:
            self.look_stamp = stamp
            self.look.open_at(self.page)

    def _large(self, i: int, width: int):
        return partial(preview, self.pages[i], i, self.total, self.look_stamp, self.name, width)

    def _show(self, image: QImage) -> None:
        if not image.isNull():
            image.setDevicePixelRatio(self.devicePixelRatioF())
            self.view.setPixmap(QPixmap.fromImage(image))
            full = T_("Bu sayfanın zemini dolu (taranmış veya boyalı); arka plan burada görünmez.")
            if self._drawer and self._drawer.closed:
                self.note.setText(self.note.text() or full)
            elif self.note.text() == full:
                self.note.setText("")
        else:
            self.note.setText(T_("Önizleme çizilemedi. Ayarlardan birini değiştirip yeniden dene."))

    def _drawn(self) -> None:
        if self._again:
            self._again = False
            self._draw()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._timer.start()

    def _finish(self) -> None:
        self.stamp = self.wanted()
        self.accept()

    def done(self, result: int) -> None:
        self._timer.stop()
        self.look.wait()
        self._again = False
        if self._drawer:
            self._drawer.wait()
        super().done(result)
