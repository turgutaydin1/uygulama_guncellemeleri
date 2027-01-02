"""Seçilen alanı veya simgeyi bütün sayfalarda kapatma penceresi."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QButtonGroup, QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QRadioButton, QVBoxLayout

from core import areas
from core.pdf_document import MUPDF_LOCK, Source
from core.renderer import render
from ui.page_look import PageLook
from ui.tips import TipLine
from ui.widgets import Button, run_busy, show_error
from core.lang import T_

THUMB = QSize(132, 84)


class AreaDialog(QDialog):
    """Kapanınca `chosen` kapatılacak yerleri, `black` rengi taşır."""

    def __init__(self, parent, source: Source, page: int, box: areas.Box):
        super().__init__(parent)
        self.setWindowTitle(T_("Her Yerde Kapat"))
        self.resize(640, 620)
        self.source, self.page, self.area = source, page, box
        self.chosen: list[areas.Spot] = []
        self.black = False
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 20)
        root.setSpacing(10)
        root.addWidget(TipLine("area"))
        root.addWidget(QLabel(T_("Seçtiğin alan nerelerde kapatılsın?"), objectName="Section"))
        modes = QButtonGroup(self)
        self.same = QRadioButton(T_("Her sayfada aynı yerde (alt bilgi, sayfa köşesi gibi)"), checked=True)
        self.alike = QRadioButton(T_("Benzer görüntü nerede varsa (başka yerlerdeki aynı simge de)"))
        self.only = QRadioButton(T_("Yalnızca seçtiğim yerde"))
        for button in (self.same, self.alike, self.only):
            modes.addButton(button)
            root.addWidget(button)
            button.toggled.connect(lambda on: on and self._find())
        row = QHBoxLayout()
        self.found = QLabel("", objectName="Section")
        row.addWidget(self.found, 1)
        self.toggle = Button(T_("Hiçbirini Seçme"))
        self.toggle.setAutoDefault(False)
        self.toggle.clicked.connect(self._toggle_all)
        row.addWidget(self.toggle)
        root.addLayout(row)
        self.list = QListWidget()
        self.list.setAccessibleName(T_("Kapatılacak yerler"))
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setIconSize(THUMB)
        self.list.setGridSize(QSize(THUMB.width() + 38, THUMB.height() + 36))
        self.list.itemChanged.connect(self._count)
        root.addWidget(self.list, 1)
        self.list.setToolTip(T_("Sayfanın tamamını görmek için çift tıkla"))
        self.look = PageLook(self, self.list.count, self._size, self._large,
                             lambda i: f"{self.list.item(i).text()}   •   {i + 1}")
        self.list.itemDoubleClicked.connect(lambda item: self.look.open_at(self.list.row(item)))
        self.note = QLabel("", objectName="Sub")
        self.note.setWordWrap(True)
        root.addWidget(self.note)
        row = QHBoxLayout()
        row.addWidget(QLabel(T_("Kapatma rengi:")))
        colors = QButtonGroup(self)
        self.blend, self.dark = QRadioButton(T_("Sayfa rengi"), checked=True), QRadioButton(T_("Siyah"))
        for button in (self.blend, self.dark):
            colors.addButton(button)
            row.addWidget(button)
        row.addStretch(1)
        self.go = Button(T_("Kapat ve Göster"), "everywhere", "PrimaryButton")
        self.go.setDefault(True)
        self.go.clicked.connect(self._finish)
        row.addWidget(self.go)
        root.addLayout(row)
        self._find()

    def _find(self) -> None:
        self.note.setText("")
        try:
            if self.alike.isChecked():
                spots = run_busy(self, T_("Benzerleri aranıyor…"),
                                 lambda report: areas.look_alikes(self.source, self.page, self.area, report), progress=True)
            elif self.same.isChecked():
                spots = areas.same_place(self.source, self.page, self.area)
            else:
                spots = [areas.Spot(self.page, self.area)]
        except InterruptedError:
            self.same.setChecked(True)
            return
        except areas.PlainArea:
            self.note.setText(T_("Seçtiğin alanda aranacak bir şekil yok. Simgeyi veya yazıyı içine alacak biçimde seç."))
            spots = []
        except Exception as exc:
            show_error(self, T_("Aranamadı: {0}").format(exc))
            spots = []
        dpr = self.devicePixelRatioF()
        self.list.blockSignals(True)
        self.list.clear()
        for spot in spots:
            image = areas.thumbnail(self.source, spot, round(THUMB.width() * dpr), round(THUMB.height() * dpr))
            image.setDevicePixelRatio(dpr)
            item = QListWidgetItem(QIcon(QPixmap.fromImage(image)), T_("Sayfa {0}").format(spot.page + 1))
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if spot.sure else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, spot)
            self.list.addItem(item)
        self.list.blockSignals(False)
        unsure = sum(not s.sure for s in spots)
        if unsure:
            self.note.setText(T_("{0} yer tam benzemediği için işaretsiz geldi. Resmine bak, doğruysa işaretle.").format(unsure))
        self._count()

    def _spot(self, i: int) -> areas.Spot:
        return self.list.item(i).data(Qt.ItemDataRole.UserRole)

    def _size(self, i: int) -> tuple[float, float]:
        with MUPDF_LOCK:
            rect = self.source.doc[self._spot(i).page].rect
        return rect.width, rect.height

    def _large(self, i: int, width: int):
        """Sayfanın tamamı; kapatılacak yer turuncu çerçeveli."""
        source, spot, k = self.source, self._spot(i), width / self._size(i)[0]

        def work():
            image = render(source, spot.page, width)
            x0, y0, x1, y1 = (v * k for v in spot.box)
            p = QPainter(image)
            p.setPen(QPen(QColor("#EA580C"), max(2, width // 400)))
            p.drawRect(QRectF(x0, y0, x1 - x0, y1 - y0))
            p.end()
            return image
        return work

    def _checked(self) -> list[areas.Spot]:
        items = (self.list.item(i) for i in range(self.list.count()))
        return [i.data(Qt.ItemDataRole.UserRole) for i in items if i.checkState() == Qt.CheckState.Checked]

    def _count(self) -> None:
        chosen = len(self._checked())
        self.found.setText(T_("{0} yer bulundu, {1} seçili").format(self.list.count(), chosen))
        self.toggle.setText(T_("Hiçbirini Seçme") if chosen else T_("Hepsini Seç"))
        self.go.setEnabled(chosen > 0)

    def _toggle_all(self) -> None:
        state = Qt.CheckState.Unchecked if self._checked() else Qt.CheckState.Checked
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(state)
        self.list.blockSignals(False)
        self._count()

    def _finish(self) -> None:
        self.chosen, self.black = self._checked(), self.dark.isChecked()
        self.accept()
