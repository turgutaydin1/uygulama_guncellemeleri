"""Düzenle & İşaretle: okuyucunun üzerine sayfa içi düzenleme, işaretleme ve alan seçme ekler."""
from __future__ import annotations

from dataclasses import replace
from html import escape

from PySide6.QtCore import QElapsedTimer, QEvent, QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPolygonF,
                           QShortcut, QTransform)
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QColorDialog, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QMenu, QPlainTextEdit, QSlider, QSpinBox, QTextEdit, QToolTip, QVBoxLayout, QWidget)

from core import bookmarks, editor_engine as ee, links, settings
from core.editor_engine import (ImageEdit, Mapper, MarkupEdit, NoteChange, NoteEdit, PageText, RedactEdit, ShapeEdit,
                                TextEdit)
from core.blank import NAME as BLANK
from core.forms import FormEdit
from core.pdf_document import IMAGE_EXTS, MUPDF_LOCK, PageRef, PdfError
from core.picture import prepare
from ui import icons
from ui.bookmarks_panel import WIDTH as PANEL, BookmarksPanel
from ui.form_layer import FormLayer
from ui.reader import Reader, ReaderCanvas, ViewBar
from ui.side_column import WIDTH as COLUMN, SideCard, SideColumn, SideRow
from ui.signature_drawer import MIME, SignatureDrawer
from ui.theme import theme
from ui.widgets import Button, Dialog, IconButton, add_shadow, run_busy, separator, show_error
from core.lang import T_

HIGHLIGHTS = ("#FDE047", "#86EFAC", "#67E8F9", "#F9A8D4", "#FDBA74")
COLORS = ("#0F172A", "#DC2626", "#EA580C", "#16A34A", "#0891B2", "#7C3AED")

# araç: (ikon, ad, ipucu)
TOOLS = {
    "select": ("pointer", T_("Seç"), T_("Yazıyı sürükleyerek seç. Eklediğin nesneyi tıkla, taşı veya Delete ile sil.")),
    "text": ("text-add", T_("Yazı Ekle"), T_("Yazmak istediğin yere tıkla.")),
    "replace": ("text-edit", T_("Yazıyı Değiştir"), T_("Değiştireceğin satıra tıkla veya yazıyı sürükleyerek seç.")),
    "deltext": ("text-delete", T_("Yazı Sil"), T_("Sileceğin yazının üzerinde sürükle.")),
    "image": ("image-add", T_("Resim Ekle"), T_("Resmini seç, sayfaya gelir. Tutup taşı, köşesinden büyüt veya küçült.")),
    "swap": ("swap", T_("Bul ve Değiştir"), T_("Bir kelimeyi bütün belgede bulur, yerine yenisini yazar.")),
    "seal": ("seal", T_("Damga Ekle"), T_("ONAYLANDI, ÖDENDİ, ASLI GİBİDİR gibi hazır damga veya kendi yazın.")),
    "erase": ("erase", T_("Alan Sil"), T_("Silinecek alanı çerçeve içine al.")),
    "blackout": ("blackout", T_("Karart"), T_("Gizlenecek alanı çerçeve içine al. İçindekiler dosyadan gerçekten silinir.")),
    "whiteout": ("whiteout", T_("Beyazla Kapat"), T_("Kapatılacak alanı çerçeve içine al. Üstü beyaz olur, altındaki dosyadan gerçekten silinir.")),
    "highlight": ("highlight", T_("Vurgula"), T_("Yazının üzerinde sürükle.")),
    "underline": ("underline", T_("Altını Çiz"), T_("Yazının üzerinde sürükle.")),
    "strikeout": ("strikeout", T_("Üstünü Çiz"), T_("Yazının üzerinde sürükle.")),
    "squiggly": ("squiggly", T_("Dalgalı Alt Çizgi"), T_("Yazının üzerinde sürükle.")),
    "rect": ("shape-rect", T_("Dikdörtgen"), T_("Sürükleyerek çiz.")),
    "ellipse": ("shape-ellipse", T_("Elips"), T_("Sürükleyerek çiz.")),
    "line": ("shape-line", T_("Çizgi"), T_("Sürükleyerek çiz.")),
    "arrow": ("shape-arrow", T_("Ok"), T_("Okun başından ucuna doğru sürükle.")),
    "ink": ("pen", T_("Serbest Kalem"), T_("Basılı tutup çiz.")),
    "note": ("note", T_("Not Ekle"), T_("Notu koyacağın yere tıkla.")),
    "area": ("area", T_("Alan Seç"), T_("Kırpmak, kaydetmek veya her yerde kapatmak istediğin alanı çerçeve içine al.")),
}
GROUPS = ((T_("Seçim"), ("select", "area")), (T_("Yazı ve resim"), ("text", "replace", "swap", "deltext", "image", "seal")),
          (T_("Silme ve karartma"), ("erase", "blackout", "whiteout")),
          (T_("Metni işaretleme"), ("highlight", "underline", "strikeout", "squiggly")),
          (T_("Şekil ve çizim"), ("rect", "ellipse", "line", "arrow", "ink")), (T_("Not"), ("note",)))
MARKUPS = ("highlight", "underline", "strikeout", "squiggly")
COVERS = {"blackout": (0.0, 0.0, 0.0), "whiteout": (1.0, 1.0, 1.0)}
PAGE_EDGE = 57.0  # yazının sayfa kenarına uzaklığı: 2 cm
TEXT_TOOLS = (*MARKUPS, "deltext", "replace")
SHAPES = ("rect", "ellipse", "line", "arrow", "ink")


def to_rgb(color: str) -> ee.Color:
    c = QColor(color)
    return c.redF(), c.greenF(), c.blueF()


def to_hex(color: ee.Color) -> str:
    return QColor.fromRgbF(*color).name()


# --------------------------------------------------------------------- araç çubuğu

class Swatch(QAbstractButton):
    def __init__(self, color: str, tip: str, parent=None):
        super().__init__(parent)
        self.color = color
        self.setCheckable(True)
        self.setFixedSize(20, 26)
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(self.rect().center()) + QPointF(0.5, 0.5)
        if self.isChecked() or self.hasFocus():
            p.setPen(QPen(theme.color("text"), 1.6))
            p.drawEllipse(center, 9, 9)
        p.setPen(QPen(theme.color("line"), 1))
        p.setBrush(QColor(self.color))
        p.drawEllipse(center, 6.5, 6.5)


def ask_color(widget, now: str) -> str | None:
    color = QColorDialog.getColor(QColor(now), widget.window(), T_("Renk Seç"),
                                  QColorDialog.ColorDialogOption.DontUseNativeDialog)
    return color.name() if color.isValid() else None


class SwatchRow(QFrame):
    picked = Signal(str)
    RECENT = 3  # yanında duracak, kullanıcının seçtiği son renkler
    NAMES = {"#FDE047": T_("Sarı"), "#86EFAC": T_("Yeşil"), "#67E8F9": T_("Turkuaz"), "#F9A8D4": T_("Pembe"),
             "#FDBA74": T_("Turuncu"), "#0F172A": T_("Siyah"), "#DC2626": T_("Kırmızı"), "#EA580C": T_("Turuncu"),
             "#16A34A": T_("Yeşil"), "#0891B2": T_("Turkuaz"), "#7C3AED": T_("Mor")}

    def __init__(self, colors, custom: bool, parent=None):
        super().__init__(parent)
        self.setObjectName("SwatchRow")
        self._narrow = False
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self._row = row
        self.group = QButtonGroup(self)
        self.buttons = []
        for color in colors:
            self._add(color, self.NAMES.get(color, color))
        if custom:
            self.more = IconButton("plus", T_("Başka renk seç"), 24, 14)
            self.more.clicked.connect(self._choose)
            row.addWidget(self.more)
        self.extras = []

    def set_narrow(self) -> None:
        self._narrow = True
        for button in self.buttons:
            button.setFixedSize(18, 24)

    def _add(self, color: str, tip: str) -> Swatch:
        button = Swatch(color, tip)
        if self._narrow:
            button.setFixedSize(18, 24)
        button.clicked.connect(lambda _=False, b=button: self.picked.emit(b.color))
        self.group.addButton(button)
        self.buttons.append(button)
        self._row.insertWidget(len(self.buttons) - 1, button)
        return button

    def set_current(self, color: str) -> None:
        for button in self.buttons:
            if button.color.lower() == color.lower():
                button.setChecked(True)
                return
        if len(self.extras) < self.RECENT:
            button = self._add(color, T_("Seçtiğin renk"))
        else:  # en eski seçilenin yerine geçer
            button = self.extras.pop(0)
            button.color = color
            button.update()
        self.extras.append(button)
        button.setChecked(True)

    def _choose(self) -> None:
        checked = self.group.checkedButton()
        color = ask_color(self, checked.color if checked else "#000000")
        if color:
            self.set_current(color)
            self.picked.emit(color)


class ChoiceButton(Button):
    """Küçük açılır liste."""
    picked = Signal(object)

    def __init__(self, options, tip: str, icon_name=None, width: int = 0):
        self._list = QMenu()
        super().__init__("", icon_name, "RibbonButton", self._list)
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        for text, value in options:
            self._list.addAction(text, lambda t=text, v=value: (self.show_value(t), self.picked.emit(v)))
        if width:
            self.setFixedWidth(width)

    def show_value(self, text: str) -> None:
        self.setText(f" {text}" if self._name else text)


class StyleControls(QFrame):
    """Yazı tipi, punto, renk, kalınlık… Hem araç çubuğunda hem nesnenin yanında aynısı durur."""
    changed = Signal(str, object)

    def __init__(self, parent=None, vertical: bool = False):
        super().__init__(parent)
        self.setObjectName("SwatchRow")
        self.family = ChoiceButton([(f, f) for f in ee.font_families()], T_("Yazı tipi"), width=126)
        self.size = QSpinBox(minimum=4, maximum=300, value=14)
        self.size.setKeyboardTracking(False)
        self.size.setFixedWidth(62)
        self.size.setToolTip(T_("Punto"))
        self.size.setAccessibleName(T_("Punto"))
        self.bold = self._toggle("bold", T_("Kalın"), "bold")
        self.italic = self._toggle("italic", T_("İtalik"), "italic")
        self.aligns = {}
        align_group = QButtonGroup(self)
        for value, tip in (("left", T_("Sola hizala")), ("center", T_("Ortala")), ("right", T_("Sağa hizala"))):
            button = IconButton(f"align-{value}", tip, 28, 17)
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, v=value: self.changed.emit("align", v))
            align_group.addButton(button)
            self.aligns[value] = button
        self.width_choice = ChoiceButton([(f"{n} px", float(n)) for n in range(1, 7)], T_("Çizgi kalınlığı"), width=66)
        self.fill = ChoiceButton([(T_("Dolgu yok"), None), *((T_("Dolgu: {0}").format(SwatchRow.NAMES[c].lower()), c)
                                                         for c in COLORS[1:])], T_("Dolgu rengi"), width=134)
        self.fill.menu().addAction(T_("Başka renk…"), self._choose_fill)
        self._fill_now = "#FDE047"
        self.colors = SwatchRow(COLORS, custom=True)
        self.highlights = SwatchRow(HIGHLIGHTS, custom=True)
        self.family.picked.connect(lambda v: self.changed.emit("family", v))
        self.size.valueChanged.connect(lambda v: self.changed.emit("size", float(v)))
        self.width_choice.picked.connect(lambda v: self.changed.emit("width", v))
        self.fill.picked.connect(lambda v: self.changed.emit("fill", v and to_rgb(v)))
        self.colors.picked.connect(lambda v: self.changed.emit("color", to_rgb(v)))
        self.highlights.picked.connect(lambda v: self.changed.emit("color", to_rgb(v)))
        self._groups = {
            "text": [self.family, self.size, self.bold, self.italic, *self.aligns.values(), self.colors],
            "highlight": [self.highlights],
            "markup": [self.colors],
            "shape": [self.width_choice, self.fill, self.colors],
            "line": [self.width_choice, self.colors],
        }
        everything = (self.family, self.size, self.bold, self.italic, *self.aligns.values(),
                      self.width_choice, self.fill, self.colors, self.highlights)
        lines = ((self.family,), (self.size, self.bold, self.italic), tuple(self.aligns.values()), (self.width_choice,),
                 (self.fill,), (self.colors,), (self.highlights,)) if vertical else (everything,)
        box = QVBoxLayout(self)
        box.setContentsMargins(*((8, 1, 0, 4) if vertical else (0, 0, 0, 0)))
        box.setSpacing(1 if vertical else 0)
        for widgets in lines:
            row = QHBoxLayout()
            row.setSpacing(0)
            for w in widgets:
                row.addWidget(w)
            if vertical:
                row.addStretch(1)
            box.addLayout(row)
        if vertical:
            for swatches in (self.colors, self.highlights):
                swatches.set_narrow()

    def _choose_fill(self) -> None:
        color = ask_color(self, self._fill_now)
        if color:
            self.changed.emit("fill", to_rgb(color))

    def _toggle(self, icon_name: str, tip: str, key: str) -> IconButton:
        button = IconButton(icon_name, tip, 28, 17)
        button.setCheckable(True)
        button.clicked.connect(lambda on: self.changed.emit(key, on))
        return button

    def show_style(self, group: str | None, style: dict) -> None:
        shown = self._groups.get(group, [])
        for widgets in self._groups.values():
            for w in widgets:
                w.setVisible(w in shown)
        if group is None:
            return
        color = to_hex(style["color"])
        (self.highlights if group == "highlight" else self.colors).set_current(color)
        if group == "text":
            self.family.show_value(style["family"])
            self.size.blockSignals(True)
            self.size.setValue(round(style["size"]))
            self.size.blockSignals(False)
            self.bold.setChecked(style["bold"])
            self.italic.setChecked(style["italic"])
            self.aligns[style["align"]].setChecked(True)
        if "width" in style:
            self.width_choice.show_value(f"{style['width']:g} px")
        if group == "shape":
            fill = style["fill"] and to_hex(style["fill"]).upper()
            self._fill_now = fill or self._fill_now
            self.fill.show_value(T_("Dolgu: {0}").format(SwatchRow.NAMES.get(fill, T_("renkli")).lower()) if fill else T_("Dolgu yok"))


class EditToolbar(QObject):
    """Düzenle & İşaretle araçları: her satırda bir araç. Seçili aracın ayarları hemen altında açılır.
    Kartları sol sütunda ötekilerle birlikte durur; yalnızca düzenlerken görünür."""
    tool_picked = Signal(str)
    style_picked = Signal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._on = False
        self.cards: list[SideCard] = []
        self.buttons: dict[str, SideRow] = {}
        self._cards: dict[str, SideCard] = {}
        group = QButtonGroup(self)
        for title, tools in GROUPS:
            card = SideCard(title, f"tools:{tools[0]}")
            for tool in tools:
                icon_name, name, hint = TOOLS[tool]
                button = SideRow(icon_name, name, f"{name}: {hint}")
                button.clicked.connect(lambda _=False, t=tool: self.tool_picked.emit(t))
                group.addButton(button)
                self.buttons[tool] = card.add(button, tool)
                self._cards[tool] = card
            self.cards.append(card)
        self.controls = StyleControls(vertical=True)
        self.controls.changed.connect(self.style_picked)
        self._under = ""

    def setVisible(self, on: bool) -> None:
        self._on = on
        for card in self.cards:
            card.setVisible(on)

    def isVisible(self) -> bool:
        return self._on

    def moved(self) -> None:
        """Satırların sırası değişti: ayarlar yine seçili aracın altına girsin."""
        self._under = ""

    def show_context(self, tool: str, group: str | None, style: dict) -> None:
        self.buttons[tool].setChecked(True)
        if tool != self._under:
            self._under = tool
            card = self._cards[tool]
            card.box.insertWidget(card.box.indexOf(self.buttons[tool]) + 1, self.controls)
        self.controls.show_style(group, style)
        self.controls.setVisible(group is not None)


# --------------------------------------------------------------------- yüzen parçalar

class InlineEditor(QTextEdit):
    """Sayfanın üzerinde, sonucun duracağı yerde açılan yazı kutusu."""
    cancelled = Signal()
    committed = Signal()

    def __init__(self, parent, edit: TextEdit):
        super().__init__(parent)
        self.edit = edit
        self.setAcceptRichText(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)
        self.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        self.setAccessibleName(T_("Yazı"))
        self.setPlainText(edit.text)
        self.textChanged.connect(self._changed)
        self._scale = 1.0
        self._at = QPointF()

    def _changed(self) -> None:
        self.edit = replace(self.edit, text=self.toPlainText())
        self.place(self._at, self._scale)

    def place(self, at: QPointF, scale: float) -> None:
        self._at, self._scale = at, scale
        e = self.edit
        self.setStyleSheet(
            f"QTextEdit {{ background-color: transparent; color: {to_hex(e.color)}; font-family: '{e.family}'; "
            f"font-size: {max(1, round(e.size * scale))}px; font-weight: {700 if e.bold else 400}; "
            f"font-style: {'italic' if e.italic else 'normal'}; border: 1px dashed {theme.hex('brand')}; "
            "border-radius: 0px; padding: 0px; }")
        align = {"left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
                 "right": Qt.AlignmentFlag.AlignRight}[e.align]
        option = self.document().defaultTextOption()
        if option.alignment() != align:
            option.setAlignment(align)
            self.document().setDefaultTextOption(option)
        if e.width:
            self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        _, w, h = e.layout()
        self.setGeometry(round(at.x()) - 1, round(at.y()) - 1,
                         round(max(w, e.size * 3) * scale) + (4 if e.width else 26), round(h * scale) + 10)

    def restyle(self, **changes) -> None:
        self.edit = replace(self.edit, **changes)
        self.place(self._at, self._scale)
        if not isinstance(QApplication.focusWidget(), QSpinBox):  # punto yazılırken imleci çalma
            self.setFocus()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) \
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.committed.emit()
        else:
            super().keyPressEvent(event)


class AreaMenu(QFrame):
    crop = Signal(str)
    export = Signal(str)
    copy = Signal(str)
    cover = Signal(str)
    everywhere = Signal()
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("FloatingPanel")
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 6, 6, 6)
        row.setSpacing(2)
        self.menus = []
        for text, icon_name, signal, items in (
            (T_("Kırp"), "crop", self.crop, ((T_("Bu sayfayı"), "page"), (T_("Tüm sayfaları"), "all"),
                                         (T_("Sayfa aralığını…"), "range"))),
            (T_("Farklı Kaydet"), "save-as", self.export, ((T_("PDF (yeni sekmede aç)"), "pdf"), ("Word (.docx)", "docx"),
                                                       ("Excel (.xlsx)", "xlsx"), (T_("Resim PNG (.png)"), "png"),
                                                       (T_("Resim JPG (.jpg)"), "jpg"))),
            (T_("Kopyala"), "copy", self.copy, ((T_("Görüntü olarak"), "image"), (T_("Metin olarak"), "text"))),
        ):
            menu = QMenu(self)
            for label, value in items:
                menu.addAction(label, lambda s=signal, v=value: s.emit(v))
            self.menus.append(menu)
            row.addWidget(Button(text, icon_name, "RibbonButton", menu))
        self.covers = {}
        for tool, tip in (("blackout", T_("Siyahla kapatır, altındaki dosyadan gerçekten silinir")),
                          ("whiteout", T_("Beyazla kapatır, altındaki dosyadan gerçekten silinir")),
                          ("erase", T_("Siler, yerini zeminin rengiyle doldurur"))):
            button = self.covers[tool] = Button(TOOLS[tool][1], TOOLS[tool][0], "RibbonButton")
            button.setToolTip(tip)
            button.clicked.connect(lambda _=False, t=tool: self.cover.emit(t))
            row.addWidget(button)
        self.every = Button(T_("Her Yerde Kapat"), "everywhere", "RibbonButton")
        self.every.setToolTip(T_("Bu alanı veya simgeyi bütün sayfalarda siler"))
        self.every.clicked.connect(self.everywhere)
        row.addWidget(self.every)
        close = IconButton("close", T_("Kapat (Esc)"), 28, 15)
        close.clicked.connect(self.closed)
        row.addWidget(close)
        add_shadow(self)
        self.hide()


class StarterBar(QFrame):
    """Boş sayfanın üstünde duran satır: buradan yazı, resim, imza ve başka dosyanın sayfaları eklenir."""
    picked = Signal(str)
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ModeStrip")
        self.setFixedHeight(56)
        row = QHBoxLayout(self)
        row.setContentsMargins(18, 0, 10, 0)
        row.setSpacing(8)
        row.addWidget(QLabel(T_("Bu boş sayfaya ne eklemek istersin?"), objectName="Section"))
        row.addSpacing(6)
        self.buttons = {}
        for key, text, icon, kind, tip in (
                ("write", T_("Yazı Yaz"), "text-add", "PrimaryButton", T_("Sayfanın başından yazmaya başlar")),
                ("image", T_("Resim Ekle"), "image-add", "BrandButton", T_("Bilgisayarındaki resmi sayfaya koyar")),
                ("paste", T_("Kopyaladığımı Yapıştır"), "copy", "", T_("Kopyaladığın yazıyı veya resmi sayfaya koyar (Ctrl+V)")),
                ("sign", T_("İmza Ekle"), "sign", "", T_("İmza ve kaşe çekmecesini açar")),
                ("file", T_("Dosyadan Ekle"), "file", "", T_("Word, Excel, PDF veya resim dosyasını bu sayfadan sonra ekler"))):
            button = Button(text, icon, kind) if kind else Button(text, icon)
            button.setToolTip(tip)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda _=False, k=key: self.picked.emit(k))
            self.buttons[key] = button
            row.addWidget(button)
        row.addStretch(1)
        close = IconButton("close", T_("Bu satırı kapat"), 28, 15)
        close.clicked.connect(self.closed)
        row.addWidget(close)
        self.hide()


class SelectionBar(QFrame):
    """Yazı seçilince yanında çıkan düğmeler."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("FloatingPanel")
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 5, 6, 5)
        row.setSpacing(4)
        self.copy = Button(T_("Kopyala"), "copy", "PrimaryButton")
        self.copy.setToolTip(T_("Seçtiğin yazıyı kopyalar (Ctrl+C)"))
        self.page = Button(T_("Sayfanın Tamamını Seç"), "select", "RibbonButton")
        self.whole = Button(T_("Bütün Belgeyi Kopyala"), "copy", "RibbonButton")
        self.whole.setToolTip(T_("Belgedeki bütün yazıyı kopyalar"))
        self.page.setToolTip(T_("Sayfadaki bütün yazıyı seçer (Ctrl+A)"))
        self.close_button = IconButton("close", T_("Seçimi bırak (Esc)"), 28, 15)
        for button in (self.copy, self.page, self.whole, self.close_button):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            row.addWidget(button)
        add_shadow(self)
        self.hide()


class MoveGrip(Button):
    """Basılı tutup sürükleyince yazıyı taşıyan düğme."""
    moved = Signal(QPointF)
    dropped = Signal()

    def __init__(self):
        super().__init__(T_("Taşı"), "move", "RibbonButton")
        self.setToolTip(T_("Basılı tut ve sürükle"))
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self._last = None

    def mousePressEvent(self, event):
        self._last = event.globalPosition()

    def mouseMoveEvent(self, event):
        if self._last is not None:
            now = event.globalPosition()
            delta, self._last = now - self._last, now
            self.moved.emit(delta)

    def mouseReleaseEvent(self, event):
        self._last = None
        self.dropped.emit()


class ObjectBar(QFrame):
    """Seçili nesnenin veya yazılan yazının hemen yanında duran ayarlar."""
    strength_wanted = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("FloatingPanel")
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 5, 6, 5)
        row.setSpacing(2)
        self.grip = MoveGrip()
        self.controls = StyleControls()
        self.edit = Button(T_("Düzenle"), "text-edit", "RibbonButton")
        self.spread = Button(T_("Öteki Sayfalara da Koy"), "pages", "RibbonButton")
        self.back = Button(T_("Arka Plan Yap"), "image", "RibbonButton")
        self.back.setToolTip(T_("Resim sayfayı kaplar ve yazıların arkasına geçer"))
        self.fade = QWidget(objectName="Fade")
        self.fade.setStyleSheet("QWidget#Fade { background: transparent; }")
        fade = QHBoxLayout(self.fade)
        fade.setContentsMargins(8, 0, 8, 0)
        self.strength = QSlider(Qt.Orientation.Horizontal, minimum=10, maximum=100, value=100)
        self.strength.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.strength.setFixedWidth(130)
        self.strength.setAccessibleName(T_("Resmin koyuluğu"))
        self.share = QLabel("%100", objectName="Sub")
        self.share.setMinimumWidth(38)
        self.strength.valueChanged.connect(self._strength_moved)
        self.strength.sliderReleased.connect(lambda: self.strength_wanted.emit(self.strength.value()))
        for w in (QLabel(T_("Resmin koyuluğu")), self.strength, self.share):
            fade.addWidget(w)
        self.remove = Button(T_("Sil"), "trash", "RibbonButton")
        for w in (self.grip, self.controls, self.edit, self.fade, self.spread, self.back, self.remove):
            row.addWidget(w)
        add_shadow(self)
        self.hide()

    def _strength_moved(self, value: int) -> None:
        self.share.setText(f"%{value}")
        if not self.strength.isSliderDown():  # sürüklerken değil, bırakınca: tek adımda geri alınsın
            self.strength_wanted.emit(value)

    def show_strength(self, value: int) -> None:
        if not self.strength.isSliderDown():
            self.strength.blockSignals(True)
            self.strength.setValue(value)
            self.strength.blockSignals(False)
            self.share.setText(f"%{value}")


class FormBar(QFrame):
    """Form kutusuna tıklayınca üstte beliren yazı ayarları. Yazı kutusundan odağı almaz."""

    def __init__(self, parent, layer):
        super().__init__(parent)
        self.setObjectName("FloatingPanel")
        self.layer = layer
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 5, 10, 5)
        row.setSpacing(3)
        self.family = ChoiceButton([(f, f) for f in ee.font_families()], T_("Yazı tipi"), width=140)
        self.smaller = IconButton("minus", T_("Yazıyı küçült"), 28, 16)
        self.size = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.size.setFixedWidth(34)
        self.size.setToolTip(T_("Punto"))
        self.bigger = IconButton("plus", T_("Yazıyı büyüt"), 28, 16)
        self.bold = IconButton("bold", T_("Kalın"), 28, 17)
        self.bold.setCheckable(True)
        self.colors = SwatchRow(COLORS, custom=True)
        self.auto = Button(T_("Kutuya Sığdır"), "fit-page", "RibbonButton")
        self.auto.setToolTip(T_("Yazının boyunu kutuya göre kendiliğinden ayarlar"))
        self.every = Button(T_("Hepsine Uygula"), "pages", "RibbonButton")
        self.every.setToolTip(T_("Bu yazı tipini, boyu ve rengi bütün yazı kutularına verir"))
        for w in (self.family, separator(), self.smaller, self.size, self.bigger, self.bold, separator(), self.colors,
                  separator(), self.auto, self.every):
            row.addWidget(w)
        self.family.picked.connect(lambda v: layer.set_look("family", v))
        self.smaller.clicked.connect(lambda: layer.grow(-1))
        self.bigger.clicked.connect(lambda: layer.grow(1))
        self.bold.clicked.connect(lambda on: layer.set_look("bold", on))
        self.colors.picked.connect(lambda v: layer.set_look("color", to_rgb(v)))
        self.auto.clicked.connect(lambda: layer.set_look("size", 0.0))
        self.every.clicked.connect(layer.same_everywhere)
        add_shadow(self)
        self.hide()

    def refresh(self) -> None:
        style, size = self.layer.look()
        self.family.show_value(style.family)
        self.size.setText(f"{size:.0f}")
        self.bold.setChecked(style.bold)
        self.colors.set_current(to_hex(style.color) if any(style.color) else "#0F172A")
        for w in self.findChildren(QWidget):
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)


class NoteDialog(Dialog):
    def __init__(self, parent, text: str, existing: bool):
        super().__init__(parent, T_("Not"), "note")
        self.edit = QPlainTextEdit(text)
        self.edit.setPlaceholderText(T_("Notunu yaz"))
        self.edit.setAccessibleName(T_("Not"))
        self.edit.setMinimumHeight(110)
        self.body.addWidget(self.edit)
        if existing:
            self.add_button(T_("Notu Sil"), "delete")
        self.add_button(T_("Vazgeç"), None)
        self.add_button(T_("Tamam"), "save", "BrandButton", True)
        self.edit.setFocus()


# --------------------------------------------------------------------- tuval

class EditorCanvas(ReaderCanvas):
    context_changed = Signal()
    no_text = Signal()
    link_clicked = Signal(object)
    paste_wanted = Signal()
    area_changed = Signal()
    message = Signal(str)

    def __init__(self, document, renderer, parent=None):
        super().__init__(document, renderer, parent)
        self.editing = False
        self.form_there: bool | None = None
        self.tool = "select"
        self.styles = {
            "text": {"family": ee.font_families()[0], "size": 14.0, "bold": False, "italic": False,
                     "align": "left", "color": to_rgb("#0F172A")},
            "highlight": {"color": to_rgb(HIGHLIGHTS[0])},
            "markup": {"color": to_rgb("#DC2626")},
            "shape": {"color": to_rgb("#EA580C"), "width": 2.0, "fill": None},
        }
        self.picked: tuple[int, int] | None = None   # seçili nesne: sayfa uid, düzenleme sırası
        self.text_range: tuple[int, int, int] | None = None  # sayfa uid, ilk ve son harf
        self.area: tuple[int, QRectF] | None = None  # sayfa uid, N dikdörtgeni
        self.editor: InlineEditor | None = None
        self._editor_uid = 0
        self._editor_index: int | None = None
        self._editor_erase: RedactEdit | None = None
        self._editor_patch: list[tuple[QRectF, QImage]] = []  # değiştirilen yazının altındaki temiz zemin
        self._drag: dict | None = None
        self._clock, self._paint_ms = QElapsedTimer(), 0
        self._clock.start()
        self.form = FormLayer(self)
        self._link, self._link_from = None, QPointF()
        self.may_copy = lambda: True  # belgeyi koruyan kişinin kopyalama izni
        self._texts: dict[int, PageText] = {}
        self._notes: dict[int, list] = {}
        self.viewport().setMouseTracking(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        document.pages_changed.connect(self._edited)
        self.view_changed.connect(self._place_editor)

    # ---- yardımcılar
    def ref_at(self, i: int) -> PageRef:
        return self.document.pages[i]

    def mapper(self, uid: int) -> Mapper | None:
        i = self.document.index_of(uid)
        if i < 0:
            return None
        rect = self._page_rect(i)
        return Mapper(self.ref_at(i), rect.width() / self.ref_at(i).size[0], rect.left(), rect.top())

    def _page_under(self, pos: QPointF) -> int:
        return next((i for i in self.visible() if self._page_rect(i).contains(pos)), -1)

    def _inside(self, uid: int, pos: QPointF) -> QPointF:
        rect = self._page_rect(self.document.index_of(uid))
        return QPointF(min(max(pos.x(), rect.left()), rect.right()), min(max(pos.y(), rect.top()), rect.bottom()))

    def text_of(self, uid: int) -> PageText:
        ref = self.document.page(uid)
        # Vurgu ve şekil yazıyı değiştirmez; onlardan sonra sayfa yeniden okunmasın.
        key = (ref.source.id, ref.index, ref.crop, tuple(e for e in ref.edits if not isinstance(
            e, (MarkupEdit, ShapeEdit, ImageEdit, NoteEdit, NoteChange))))
        if key not in self._texts:
            if len(self._texts) > 12:
                self._texts.clear()
            self._texts[key] = PageText(ref)
        return self._texts[key]

    def notes_on(self, uid: int) -> list:
        ref = self.document.page(uid)
        key = (ref.source.id, ref.index, ref.crop, tuple((i, e) for i, e in enumerate(ref.edits) if isinstance(
            e, (NoteEdit, NoteChange, RedactEdit))))
        if key not in self._notes:
            if len(self._notes) > 40:
                self._notes.clear()
            self._notes[key] = ee.notes_of(ref)
        return self._notes[key]

    def set_edits(self, uid: int, edits) -> None:
        self.document.set_edits(uid, edits)
        self.viewport().repaint()  # sayfa arkada yeniden çizilirken sonuç hemen görünsün

    def _follow(self) -> None:
        """Sürüklerken anında çizer. Windows yoğun fare hareketinde `update` isteklerini sona bırakır."""
        if self._clock.elapsed() < 2 * self._paint_ms + 6:
            self.viewport().update()
            return
        self.viewport().repaint()

    def add(self, uid: int, *edits) -> None:
        self.set_edits(uid, self.document.page(uid).edits + edits)

    def _edited(self) -> None:
        if self.picked:
            ref = self.document.page(self.picked[0])
            if not ref or self.picked[1] >= len(ref.edits):
                self.picked = None
        for name in ("text_range", "area"):
            value = getattr(self, name)
            if value and not self.document.page(value[0]):
                setattr(self, name, None)
        self.text_range = None
        self.form_there = None  # eklenen sayfalarda form olabilir
        self.context_changed.emit()
        self.area_changed.emit()

    def picked_edit(self):
        if not self.picked:
            return None
        ref = self.document.page(self.picked[0])
        return ref.edits[self.picked[1]] if ref and self.picked[1] < len(ref.edits) else None

    # ---- araç ve stil
    def set_editing(self, on: bool) -> None:
        if not on:
            self.flush()
            self.clear_selection()
        self.editing = on
        self._update_cursor(None)
        self.context_changed.emit()

    def clear_selection(self) -> None:
        self.picked = self.text_range = self.area = self._drag = None
        self.viewport().update()
        self.context_changed.emit()
        self.area_changed.emit()

    def set_tool(self, tool: str) -> None:
        self.flush()
        if self.text_range and tool in TEXT_TOOLS:  # seçili yazıya tek tıkla uygula
            uid, a, b = self.text_range
            self.tool = "select"
            self._apply_to_text(tool, uid, a, b)
            return
        self.clear_selection()
        self.tool = tool
        self._update_cursor(None)
        self.context_changed.emit()

    def style_group(self) -> str | None:
        edit = self.editor.edit if self.editor else self.picked_edit()
        kind = edit.kind if isinstance(edit, (ShapeEdit, MarkupEdit)) else None
        if isinstance(edit, TextEdit) or edit is None and self.tool in ("text", "replace"):
            return "text"
        tool = kind or self.tool
        if tool == "highlight":
            return "highlight"
        if tool in MARKUPS:
            return "markup"
        if tool in ("rect", "ellipse"):
            return "shape"
        return "line" if tool in SHAPES else None

    def style(self) -> dict:
        group = self.style_group()
        if group is None:
            return {}
        edit = self.editor.edit if self.editor else self.picked_edit()
        base = self.styles["shape" if group == "line" else group]
        return {k: getattr(edit, k) for k in base} if edit is not None else dict(base)

    def set_style(self, key: str, value) -> None:
        group = self.style_group()
        if group is None:
            return
        self.styles["shape" if group == "line" else group][key] = value
        if self.editor:
            self.editor.restyle(**{key: value})
        elif self.picked:
            uid, n = self.picked
            edits = list(self.document.page(uid).edits)
            edits[n] = replace(edits[n], **{key: value})
            self.set_edits(uid, edits)
        self.context_changed.emit()

    # ---- yazı kutusu
    def open_editor(self, uid: int, edit: TextEdit, index: int | None = None,
                    erase: RedactEdit | None = None, patch=()) -> None:
        self.flush()
        self.picked = None
        self.editor = InlineEditor(self.viewport(), edit)
        self._editor_uid, self._editor_index, self._editor_erase = uid, index, erase
        self._editor_patch = list(patch)
        self.editor.committed.connect(self.flush)
        self.editor.cancelled.connect(self.cancel_editor)
        self._place_editor()
        self.editor.show()
        self.editor.setFocus()
        self.editor.selectAll() if edit.text else None
        self.context_changed.emit()

    def _place_editor(self) -> None:
        if self.editor:
            m = self.mapper(self._editor_uid)
            if m is None:
                self.cancel_editor()
                return
            ref = self.document.page(self._editor_uid)
            scale = self._page_rect(self.document.index_of(self._editor_uid)).width() / ref.size[0]
            e = self.editor.edit
            corner = m.to_screen(QPointF(e.x, e.y))
            self.editor.place(corner, scale)

    def cancel_editor(self) -> None:
        if self.editor:
            editor, self.editor = self.editor, None
            self._editor_patch = []
            editor.hide()
            editor.deleteLater()
            self.setFocus()
            self.viewport().update()
            self.context_changed.emit()

    def flush(self) -> None:
        """Açık yazı kutusunu sayfaya işler."""
        if not self.editor:
            return
        edit, uid, index, erase = self.editor.edit, self._editor_uid, self._editor_index, self._editor_erase
        original = self.editor.property("original")
        self.cancel_editor()
        ref = self.document.page(uid)
        if ref is None:
            return
        edits = list(ref.edits)
        if index is not None:
            if edit.text.strip():
                edits[index] = edit
            else:
                del edits[index]
        elif erase:
            if edit == original:
                return  # hiçbir şey değişmedi
            edits.append(erase)
            if edit.text.strip():
                edits.append(edit)
        elif edit.text.strip():
            edits.append(edit)
        self.set_edits(uid, edits)
        if edit.text.strip():  # yazı seçili kalsın: hemen taşınabilsin ve ayarları değiştirilebilsin
            self.tool = "select"
            self.picked = (uid, index if index is not None else len(edits) - 1)
            self._update_cursor(None)
            self.context_changed.emit()

    def move_editor(self, delta: QPointF) -> None:
        """Yazarken taşıma."""
        if self.editor:
            m = self.mapper(self._editor_uid)
            e = self.editor.edit
            at = m.to_page(self._inside(self._editor_uid, m.to_screen(QPointF(e.x, e.y)) + delta))
            self.editor.edit = replace(e, x=at.x(), y=at.y())
            self._place_editor()
            self.context_changed.emit()

    def nudge(self, delta: QPointF) -> None:
        """Seçili nesneyi ekranda `delta` kadar gösterir; bırakınca `drop_nudge` işler."""
        if not self.picked:
            return
        uid = self.picked[0]
        if not self._drag:
            start = self.mapper(uid).to_screen(ee.bounds(self.picked_edit())).center()
            self._drag = {"kind": "move", "uid": uid, "start": start, "now": start, "moved": True}
        self._drag["now"] = self._inside(uid, self._drag["now"] + delta)
        self._follow()

    def drop_nudge(self) -> None:
        d, self._drag = self._drag, None
        if d and self.picked:
            change = self._delta(d["uid"], d)
            self._change_picked(lambda e: ee.moved(e, *change))
        self.context_changed.emit()

    def edit_picked(self) -> None:
        e = self.picked_edit()
        if isinstance(e, TextEdit):
            self.open_editor(self.picked[0], e, self.picked[1])

    def object_rect(self) -> QRectF | None:
        """Yanında ayar çubuğu duracak nesnenin ekrandaki yeri."""
        if self.editor:
            return QRectF(self.editor.geometry())
        e = self.picked_edit()
        box = ee.bounds(e) if e is not None else None
        return self.mapper(self.picked[0]).to_screen(box) if box is not None else None

    def _new_text(self, uid: int, pos: QPointF) -> None:
        ref = self.document.page(uid)
        style = self.styles["text"]
        edit = TextEdit(0, 0, "", angle=ref.rotation, **style)
        scale = self._page_rect(self.document.index_of(uid)).width() / ref.size[0]
        # Tıklanan nokta ilk satırın ortasına gelsin.
        at = self.mapper(uid).to_page(pos - QPointF(0, edit.baseline * 0.65 * scale))
        self.open_editor(uid, replace(edit, x=at.x(), y=at.y()))

    def write_page(self) -> None:
        """Bakılan sayfanın başından yazmaya başlar; yazı kenar boşluklarına gelince alt satıra geçer."""
        self.flush()
        ref = self.ref_at(min(self.current_page(), len(self.document.pages) - 1))
        top = PAGE_EDGE
        for e in ref.edits:  # önceki yazı ve resimlerin altından devam et
            box = ee.bounds(e)
            if box is not None and box.bottom() + 12 < ref.size[1] - PAGE_EDGE:
                top = max(top, box.bottom() + 12)
        self.tool = "text"
        self.open_editor(ref.uid, TextEdit(PAGE_EDGE, top, "", width=ref.size[0] - 2 * PAGE_EDGE, angle=ref.rotation,
                                           **self.styles["text"]))

    def paste_text(self, text: str) -> list[TextEdit]:
        """Kopyalanmış yazıyı sayfaya koyar. Sığmayan bölümü, konacağı yeni sayfalar için parçalar halinde döndürür."""
        self.flush()
        ref = self.ref_at(min(self.current_page(), len(self.document.pages) - 1))
        edit = TextEdit(PAGE_EDGE, PAGE_EDGE, text, width=ref.size[0] - 2 * PAGE_EDGE, angle=ref.rotation, **self.styles["text"])
        for e in ref.edits:
            box = ee.bounds(e)
            if box is not None and box.bottom() + 12 < ref.size[1] * 0.7:
                edit = replace(edit, y=max(edit.y, box.bottom() + 12))
        rest, first = [row[2] for row in edit.layout()[0]], True
        parts = []
        while rest:
            room = ref.size[1] - PAGE_EDGE - (edit.y if first else PAGE_EDGE)
            count = max(1, int((room - edit.size * 0.3) / (edit.size * edit.leading)))
            parts.append(replace(edit, y=edit.y if first else PAGE_EDGE, text="\n".join(rest[:count])))
            rest, first = rest[count:], False
        return parts if len(parts) > 1 else [edit]  # sığdıysa satırlar bölünmeden kalsın

    def _replace_text(self, uid: int, a: int, b: int) -> None:
        page = self.text_of(uid)
        ref = self.document.page(uid)
        a, b = min(a, b), max(a, b)
        lines = [ln for ln in page.lines if ln.last >= a and ln.first <= b]
        first = lines[0]
        if first.direction != self._upright(ref):
            self.message.emit(T_("Yan veya ters duran yazı değiştirilemiyor. Önce sayfayı döndür."))
            return
        leading = 1.2
        if len(lines) > 1:
            step = abs(QPointF(*lines[1].origin).x() - lines[0].origin[0]) + abs(lines[1].origin[1] - lines[0].origin[1])
            leading = max(0.8, min(3.0, step / first.size))
        low = first.font.lower()
        edit = TextEdit(0, 0, page.text(a, b), ee.closest_family(first.font, first.flags), round(first.size, 2),
                        first.color, bool(first.flags & 16) or "bold" in low,
                        bool(first.flags & 2) or "italic" in low or "oblique" in low, angle=ref.rotation,
                        leading=leading)
        box = page.boxes(a, a)[0][1]
        m = Mapper(ref, 1)
        start, base = m.to_screen(box), m.to_screen(QPointF(*first.origin))
        at = m.to_page(QPointF(start.left(), base.y() - edit.baseline))
        edit = replace(edit, x=at.x(), y=at.y())
        patch = [(r, QImage.fromData(ee.clean_patch(ref, r.getCoords()))) for _, r in page.boxes(a, b)]
        self.open_editor(uid, edit, None, ee.erase_text(ref, page, a, b), patch)
        self.editor.setProperty("original", edit)

    @staticmethod
    def _upright(ref: PageRef) -> tuple[int, int]:
        """Ekranda soldan sağa okunan yazının N yönü."""
        return {0: (1, 0), 90: (0, -1), 180: (-1, 0), 270: (0, 1)}[ref.rotation]

    # ---- seçim bulma
    def _backdrop_of(self, uid: int) -> int | None:
        return next((n for n, e in enumerate(self.document.page(uid).edits) if getattr(e, "behind", False)), None)

    def _object_at(self, uid: int, pos: QPointF) -> int | None:
        m = self.mapper(uid)
        edits = self.document.page(uid).edits
        for n in range(len(edits) - 1, -1, -1):
            e = edits[n]
            box = ee.bounds(e)
            if box is None or isinstance(e, NoteEdit) or getattr(e, "behind", False):
                continue
            screen = m.to_screen(box)
            if not screen.adjusted(-7, -7, 7, 7).contains(pos):
                continue
            if isinstance(e, ShapeEdit):
                if not e.fill and e.kind in ("rect", "ellipse") and screen.adjusted(9, 9, -9, -9).contains(pos):
                    continue  # içi boş şeklin ortasına tıklamak altındaki yazıyı seçer
                if e.kind in ("line", "arrow", "ink") and not self._near_path(m, e, pos):
                    continue
            return n
        return None

    @staticmethod
    def _near_path(m: Mapper, e: ShapeEdit, pos: QPointF) -> bool:
        points = [m.to_screen(QPointF(*p)) for p in e.points]
        for a, b in zip(points, points[1:]):
            d = b - a
            length = d.x() ** 2 + d.y() ** 2
            t = 0 if not length else max(0, min(1, ((pos.x() - a.x()) * d.x() + (pos.y() - a.y()) * d.y()) / length))
            if (pos - a - d * t).manhattanLength() < 11:
                return True
        return False

    def _note_at(self, pos: QPointF):
        i = self._page_under(pos)
        if i < 0:
            return None
        uid = self.ref_at(i).uid
        m = self.mapper(uid)
        for note in reversed(self.notes_on(uid)):
            if m.to_screen(note.box).adjusted(-3, -3, 3, 3).contains(pos):
                return uid, note
        return None

    def _handles(self) -> list[tuple[str, QPointF]]:
        e = self.picked_edit()
        if not isinstance(e, (ShapeEdit, TextEdit, ImageEdit)) or getattr(e, "behind", False):
            return []
        m = self.mapper(self.picked[0])
        if isinstance(e, ShapeEdit) and e.kind in ("line", "arrow"):
            return [("p0", m.to_screen(QPointF(*e.points[0]))), ("p1", m.to_screen(QPointF(*e.points[1])))]
        r = m.to_screen(ee.bounds(e)).adjusted(-4, -4, 4, 4)
        if isinstance(e, TextEdit):
            return [("w", QPointF(r.right(), r.center().y()))] if e.angle == self.document.page(self.picked[0]).rotation else []
        return [("tl", r.topLeft()), ("tr", r.topRight()), ("bl", r.bottomLeft()), ("br", r.bottomRight())]

    # ---- fare
    def focusNextPrevChild(self, forward: bool) -> bool:
        return False if self.form.focused or self.form.editor else super().focusNextPrevChild(forward)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.editor:
            on_object = self.editing and (i := self._page_under(event.position())) >= 0 \
                and self._object_at(self.ref_at(i).uid, event.position()) is not None
            if not on_object and self.form.press(event.position()):
                return
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        pos = event.position()
        if not self.editing:  # okurken de yazı seçilip kopyalanabilir
            self.setFocus()
            self.clear_selection()
            self.context_changed.emit()
            i = self._page_under(pos)
            self._link = self._link_at(pos)
            if i >= 0:
                self._start_text(self.ref_at(i).uid, pos, reach=0)
            self._link_from = pos
            return
        was_open = self.editor is not None
        self.flush()
        self.setFocus()
        if was_open:  # yazı kutusunun dışına tıklamak yalnızca yazıyı bitirir; yazı seçili kalır
            return
        i = self._page_under(pos)
        for name, point in self._handles():
            if (point - pos).manhattanLength() < 12:
                self._drag = {"kind": "resize", "uid": self.picked[0], "start": pos, "now": pos, "handle": name}
                return
        if i < 0:
            self.clear_selection()
            return
        uid = self.ref_at(i).uid
        note = self._note_at(pos)
        if note and self.tool in ("select", "note"):
            self._drag = {"kind": "note", "uid": uid, "start": pos, "now": pos, "note": note[1]}
            return
        if self.tool == "select":
            n = self._object_at(uid, pos)
            self.text_range = self.area = None
            self.picked = (uid, n) if n is not None else None
            self.context_changed.emit()
            self.area_changed.emit()
            if n is not None:
                self._drag = {"kind": "move", "uid": uid, "start": pos, "now": pos}
            elif not self._start_text(uid, pos, reach=0) and (back := self._backdrop_of(uid)) is not None:
                self.picked = (uid, back)  # boş yere tıklanınca arka plan seçilir: silinebilsin, ötekilere konabilsin
                self.context_changed.emit()
            self.viewport().update()
        elif self.tool == "text":
            n = self._object_at(uid, pos)
            if n is not None and isinstance(self.document.page(uid).edits[n], TextEdit):
                self.picked = (uid, n)  # sürüklerse taşınır, tıklarsa düzenlenir
                self._drag = {"kind": "move", "uid": uid, "start": pos, "now": pos, "edit": True}
            else:
                self._new_text(uid, pos)
        elif self.tool in TEXT_TOOLS:
            if not self._start_text(uid, pos, reach=30):
                self.message.emit(T_("Burada seçilebilir yazı yok. Taranmış sayfada “Alan Sil” aracını kullan."))
        elif self.tool == "note":
            self._drag = {"kind": "newnote", "uid": uid, "start": pos, "now": pos}
        else:
            self.area = None
            self.area_changed.emit()
            self._drag = {"kind": "draw", "uid": uid, "start": pos, "now": pos, "path": [pos]}

    def _start_text(self, uid: int, pos: QPointF, reach: float) -> bool:
        p = self.mapper(uid).to_page(pos)
        c = self.text_of(uid).char_at(p.x(), p.y(), reach)
        if c < 0:
            return False
        self._drag = {"kind": "text", "uid": uid, "start": pos, "now": pos, "first": c}
        self.text_range = None
        return True

    def mouseMoveEvent(self, event):
        pos = event.position()
        d = self._drag
        if not d:
            self._hover(pos, event.globalPosition().toPoint())
            return super().mouseMoveEvent(event)
        d["now"] = pos = self._inside(d["uid"], pos)
        d["moved"] = d.get("moved") or (pos - d["start"]).manhattanLength() > 4
        if d["kind"] == "text" and d["moved"]:
            p = self.mapper(d["uid"]).to_page(pos)
            c = self.text_of(d["uid"]).char_at(p.x(), p.y(), 10000)
            self.text_range = (d["uid"], min(d["first"], c), max(d["first"], c))
        elif d["kind"] == "draw" and self.tool == "ink" and (pos - d["path"][-1]).manhattanLength() > 2:
            d["path"].append(pos)
        self._follow()

    def _link_at(self, pos: QPointF):
        i = self._page_under(pos)
        if i < 0:
            return None
        ref = self.ref_at(i)
        p = self.mapper(ref.uid).to_page(pos)
        return links.at(ref, p.x(), p.y())

    def mouseReleaseEvent(self, event):
        link, self._link = self._link, None
        if link and event.button() == Qt.MouseButton.LeftButton and (event.position() - self._link_from).manhattanLength() < 5:
            self._drag = None
            self.link_clicked.emit(link)
            return
        d, self._drag = self._drag, None
        if not d or event.button() != Qt.MouseButton.LeftButton:
            self._drag = d if event.button() != Qt.MouseButton.LeftButton else None
            return super().mouseReleaseEvent(event)
        uid, moved = d["uid"], d.get("moved")
        self.viewport().update()
        if d["kind"] == "note":
            self._finish_note(d, moved)
        elif d["kind"] == "newnote":
            self._ask_note(uid, d["start"])
        elif d["kind"] == "text" and (not self.editing or self.tool == "select"):
            self.context_changed.emit()
        elif d["kind"] == "text":
            self._finish_text(d, moved)
        elif d["kind"] == "move" and not moved and d.get("edit"):
            self.edit_picked()
        elif d["kind"] == "move" and moved:
            delta = self._delta(uid, d)
            self._change_picked(lambda e: ee.moved(e, *delta))
            self.tool = "select"
            self.context_changed.emit()
        elif d["kind"] == "resize" and moved:
            self._change_picked(lambda e: self._resized(e, d))
        elif d["kind"] == "draw" and moved:
            self._finish_draw(d)

    def _delta(self, uid: int, d: dict) -> tuple[float, float]:
        m = self.mapper(uid)
        v = m.to_page(d["now"]) - m.to_page(d["start"])
        return v.x(), v.y()

    def _change_picked(self, change) -> None:
        uid, n = self.picked
        edits = list(self.document.page(uid).edits)
        edits[n] = change(edits[n])
        self.set_edits(uid, edits)

    def _resized(self, e, d: dict):
        m = self.mapper(d["uid"])
        now = m.to_page(d["now"])
        if isinstance(e, TextEdit):
            left = m.to_screen(ee.bounds(e)).left()
            scale = m.to_screen(QRectF(0, 0, 1, 1)).width()
            return replace(e, width=max(e.size * 2, (d["now"].x() - 4 - left) / scale))
        if d["handle"] in ("p0", "p1"):
            points = list(e.points)
            points[int(d["handle"][1])] = (now.x(), now.y())
            return replace(e, points=tuple(points))
        r = m.to_screen(ee.bounds(e))
        fixed = {"tl": r.bottomRight(), "tr": r.bottomLeft(), "bl": r.topRight(), "br": r.topLeft()}[d["handle"]]
        new = QRectF(fixed, d["now"]).normalized()
        new.setSize(new.size().expandedTo(QRectF(0, 0, 4, 4).size()))
        if isinstance(e, ImageEdit):  # imza ve kaşe esnetilmez
            width = max(new.width(), new.height() * r.width() / r.height(), 12)
            height = width * r.height() / r.width()
            new = QRectF(fixed.x() - (width if "l" in d["handle"] else 0),
                         fixed.y() - (height if "t" in d["handle"] else 0), width, height)
        return ee.resized(e, m.to_page(new))

    def _finish_text(self, d: dict, moved: bool) -> None:
        uid = d["uid"]
        page = self.text_of(uid)
        if not moved:
            if self.tool == "replace":
                line = page.line_of(d["first"])
                self._replace_text(uid, line.first, line.last)
                return
            a, b = page.word_at(d["first"])
        elif self.text_range:
            _, a, b = self.text_range
        else:
            return
        self._apply_to_text(self.tool, uid, a, b)

    def _apply_to_text(self, tool: str, uid: int, a: int, b: int) -> None:
        page = self.text_of(uid)
        self.text_range = None
        if tool == "replace":
            self._replace_text(uid, a, b)
        elif tool == "deltext":
            self.add(uid, ee.erase_text(self.document.page(uid), page, a, b))
        else:
            group = "highlight" if tool == "highlight" else "markup"
            self.add(uid, MarkupEdit(tool, page.quads(a, b), self.styles[group]["color"]))
        self.viewport().update()

    def _finish_draw(self, d: dict) -> None:
        uid, tool, m = d["uid"], self.tool, self.mapper(d["uid"])
        box = m.to_page(QRectF(d["start"], d["now"]).normalized())
        if tool in ("line", "arrow", "ink"):
            path = [d["start"], d["now"]] if tool != "ink" else [*d["path"], d["now"]]
            points = tuple((p.x(), p.y()) for p in map(m.to_page, path))
        else:
            if min(box.width(), box.height()) < 3:
                return
            points = ((box.left(), box.top()), (box.right(), box.bottom()))
        if tool == "area":
            self.area = (uid, box)
            self.area_changed.emit()
        elif tool == "erase" or tool in COVERS:
            self._cover(uid, box, tool)
        else:
            style = self.styles["shape"]
            fill = style["fill"] if tool in ("rect", "ellipse") else None
            self.add(uid, ShapeEdit(tool, points, style["color"], style["width"], fill))
            if tool != "ink":  # çizer çizmez taşınabilsin
                self.tool = "select"
                self.picked = (uid, len(self.document.page(uid).edits) - 1)
                self._update_cursor(None)
                self.context_changed.emit()

    def mouseDoubleClickEvent(self, event):
        e = self.picked_edit()
        if self.editing and self.tool == "select" and isinstance(e, TextEdit):
            self._drag = None
            self.open_editor(self.picked[0], e, self.picked[1])
        elif event.button() == Qt.MouseButton.LeftButton and (not self.editing or self.tool == "select") \
                and self._select_word(event.position()):
            return
        else:
            self.mousePressEvent(event)

    # ---- yazı kopyalama
    def _select_word(self, pos: QPointF) -> bool:
        i = self._page_under(pos)
        if i < 0 or self.form.at(pos):
            return False
        uid = self.ref_at(i).uid
        p = self.mapper(uid).to_page(pos)
        c = self.text_of(uid).char_at(p.x(), p.y())
        if c < 0:
            return False
        self.text_range = (uid, *self.text_of(uid).word_at(c))
        self._drag = None
        self.context_changed.emit()
        self.viewport().update()
        return True

    def select_page(self) -> None:
        """Bakılan sayfadaki bütün yazıyı seçer."""
        self.flush()
        uid = self.text_range[0] if self.text_range else self.ref_at(self.current_page()).uid
        count = len(self.text_of(uid).chars)
        if not count:
            self.no_text.emit()
            return
        if self.editing and self.tool != "select":
            self.set_tool("select")
        self.picked = self.area = None
        self.text_range = (uid, 0, count - 1)
        self.setFocus()
        self.context_changed.emit()
        self.viewport().update()

    def copy_selection(self) -> None:
        if self.text_range and self.may_copy():
            uid, a, b = self.text_range
            self._to_clipboard(self.text_of(uid).flowing(a, b), T_("Seçtiğin yazı kopyalandı."))

    def _cover(self, uid: int, box: QRectF, tool: str) -> None:
        ref = self.document.page(uid)
        gone = (RedactEdit((box.getCoords(),), COVERS[tool]) if tool in COVERS
                else ee.erase_area(ref, box.getCoords()))
        # Tamamı silinen alanda kalan kendi nesnelerimiz de gitsin.
        keep = tuple(e for e in ref.edits if (b := ee.bounds(e)) is None or not box.contains(b))
        self.set_edits(uid, (*keep, gone))

    def cover_area(self, tool: str) -> None:
        """Alan Seç ile seçilen yeri siyahla, beyazla veya zemin rengiyle kapatır."""
        if self.area:
            uid, box = self.area
            self.clear_selection()
            self.area_changed.emit()
            self._cover(uid, box, tool)

    def copy_page(self) -> None:
        """Seçmeye gerek kalmadan, bakılan sayfanın bütün yazısını kopyalar."""
        self.flush()
        page = self.current_page()
        text = self.text_of(self.ref_at(page).uid).flowing()
        if not text:
            self.no_text.emit()
        elif self.may_copy():
            self._to_clipboard(text, T_("{0}. sayfanın yazısı kopyalandı.").format(page + 1))

    def copy_all(self) -> None:
        self.flush()
        if not self.may_copy():
            return
        pages = self.document.pages

        def work(report):
            texts = []
            for n, ref in enumerate(pages):
                report(n, len(pages))
                texts.append(PageText(ref).flowing())
            return texts
        try:
            texts = run_busy(self.window(), T_("Yazılar toplanıyor…"), work, progress=True)
        except InterruptedError:
            return
        if any(texts):
            self._to_clipboard("\n\n".join(filter(None, texts)), T_("Belgedeki bütün yazı kopyalandı."))
        else:
            self.no_text.emit()

    def _to_clipboard(self, text: str, done: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self.message.emit(T_("{0} İstediğin yerde Ctrl+V ile yapıştır.").format(done))

    def contextMenuEvent(self, event):
        if self.editor:
            return
        menu = QMenu(self)
        clip = QGuiApplication.clipboard().mimeData()
        if clip and (clip.hasImage() or clip.hasUrls()):
            menu.addAction(icons.icon("image-add", 18), T_("Kopyaladığım Resmi Yapıştır"), self.paste_wanted)
            menu.addSeparator()
        if self.text_range:
            menu.addAction(icons.icon("copy", 18), T_("Seçili Yazıyı Kopyala"), self.copy_selection)
            menu.addSeparator()
        menu.addAction(icons.icon("select", 18), T_("Sayfadaki Bütün Yazıyı Seç"), self.select_page)
        menu.addAction(icons.icon("copy", 18), T_("Sayfanın Yazısını Kopyala"), self.copy_page)
        menu.addAction(icons.icon("copy", 18), T_("Belgenin Yazısını Kopyala"), self.copy_all)
        menu.exec(event.globalPos())

    # ---- imza, kaşe ve resim
    def pick_last(self, uid: int) -> None:
        """Sayfaya en son konan nesneyi seçer: hemen tutulup taşınabilsin."""
        self.tool, self.text_range, self.area = "select", None, None
        self.picked = (uid, len(self.document.page(uid).edits) - 1)
        self.setFocus()
        self.context_changed.emit()
        self.viewport().update()

    def place_image(self, data: bytes, pos: QPointF | None = None, large: bool = False) -> None:
        self.flush()
        pos = pos or QPointF(self.viewport().rect().center())
        i = self._page_under(pos)
        if i < 0:
            i = self.current_page()
            pos = self._page_rect(i).intersected(QRectF(self.viewport().rect())).center()
        ref = self.ref_at(i)
        image = QImage.fromData(data)
        if image.isNull():
            return
        width = ref.size[0] * 0.5 if large else min(150.0, ref.size[0] * 0.4)
        height, tallest = width * image.height() / image.width(), ref.size[1] * (0.45 if large else 0.3)
        if height > tallest:
            width, height = width * tallest / height, tallest
        scale = self._page_rect(i).width() / ref.size[0]
        page = self._page_rect(i)
        x = min(max(pos.x() - width * scale / 2, page.left()), page.right() - width * scale)
        y = min(max(pos.y() - height * scale / 2, page.top()), page.bottom() - height * scale)
        at = self.mapper(ref.uid).to_page(QPointF(x, y))
        self.add(ref.uid, ImageEdit(at.x(), at.y(), width, height, data, ref.rotation))
        self.tool, self.text_range, self.area = "select", None, None
        self.picked = (ref.uid, len(self.document.page(ref.uid).edits) - 1)
        self.setFocus()
        self.context_changed.emit()
        self.viewport().update()

    def dragEnterEvent(self, event):
        event.accept() if event.mimeData().hasFormat(MIME) else event.ignore()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event):
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()
            self.place_image(bytes(event.mimeData().data(MIME)), event.position())
        else:
            event.ignore()

    # ---- notlar
    def _ask_note(self, uid: int, pos: QPointF) -> None:
        dialog = NoteDialog(self.window(), "", False)
        dialog.exec()
        text = dialog.edit.toPlainText().strip()
        if dialog.choice == "save" and text:
            p = self.mapper(uid).to_page(pos)
            self.add(uid, NoteEdit(p.x(), p.y(), text))

    def _finish_note(self, d: dict, moved: bool) -> None:
        uid, note = d["uid"], d["note"]
        edits = list(self.document.page(uid).edits)
        if moved:
            if note.edit is not None:
                edits[note.edit] = ee.moved(edits[note.edit], *self._delta(uid, d))
                self.set_edits(uid, edits)
            return
        dialog = NoteDialog(self.window(), note.text, True)
        dialog.exec()
        text = dialog.edit.toPlainText().strip()
        if dialog.choice is None or dialog.choice == "save" and (text == note.text or not text):
            return
        if note.edit is not None:
            if dialog.choice == "delete":
                del edits[note.edit]
            else:
                edits[note.edit] = replace(edits[note.edit], text=text)
        else:
            edits = [e for e in edits if not (isinstance(e, NoteChange) and e.index == note.existing)]
            edits.append(NoteChange(note.existing, None if dialog.choice == "delete" else text))
        self.set_edits(uid, edits)

    def _hover(self, pos: QPointF, where) -> None:
        note = self._note_at(pos)
        if note:
            QToolTip.showText(where, f"<p style='white-space:pre-wrap'>{escape(note[1].text)}</p>", self.viewport())
        link = self._link_at(pos) if not self.editing and not note else None
        if link:
            QToolTip.showText(where, link.url or T_("Belgede bu yere git"), self.viewport())
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            return
        self._update_cursor(pos, note is not None)

    def _update_cursor(self, pos: QPointF | None, on_note: bool = False) -> None:
        shape = Qt.CursorShape.ArrowCursor
        hit = self.form.at(pos) if pos is not None else None
        if hit:
            shape = Qt.CursorShape.PointingHandCursor if hit[1].kind in ("check", "radio", "combo", "list") \
                else Qt.CursorShape.IBeamCursor
        elif self.editing:
            i = self._page_under(pos) if pos is not None else -1
            if on_note:
                shape = Qt.CursorShape.PointingHandCursor
            elif self.tool == "text" and i >= 0 and (n := self._object_at(self.ref_at(i).uid, pos)) is not None \
                    and isinstance(self.ref_at(i).edits[n], TextEdit):
                shape = Qt.CursorShape.SizeAllCursor
            elif self.tool in ("text", *TEXT_TOOLS):
                shape = Qt.CursorShape.IBeamCursor
            elif self.tool != "select":
                shape = Qt.CursorShape.CrossCursor
            elif i >= 0:
                uid = self.ref_at(i).uid
                handle = next((n for n, p in self._handles() if (p - pos).manhattanLength() < 12), None)
                if handle:
                    shape = {"tl": Qt.CursorShape.SizeFDiagCursor, "br": Qt.CursorShape.SizeFDiagCursor,
                             "tr": Qt.CursorShape.SizeBDiagCursor, "bl": Qt.CursorShape.SizeBDiagCursor,
                             "w": Qt.CursorShape.SizeHorCursor}.get(handle, Qt.CursorShape.CrossCursor)
                elif self._object_at(uid, pos) is not None:
                    shape = Qt.CursorShape.SizeAllCursor
                else:
                    p = self.mapper(uid).to_page(pos)
                    if self.text_of(uid).char_at(p.x(), p.y()) >= 0:
                        shape = Qt.CursorShape.IBeamCursor
        elif self._drag or pos is not None and self._over_known_text(pos):
            shape = Qt.CursorShape.IBeamCursor
        self.viewport().setCursor(shape)

    def _over_known_text(self, pos: QPointF) -> bool:
        i = self._page_under(pos)
        if i < 0:
            return False
        uid = self.ref_at(i).uid
        p = self.mapper(uid).to_page(pos)
        if not MUPDF_LOCK.acquire(blocking=False):  # sayfa çizilirken fare takılmasın
            return False
        try:
            return self.text_of(uid).char_at(p.x(), p.y()) >= 0
        finally:
            MUPDF_LOCK.release()

    # ---- klavye
    def keyPressEvent(self, event):
        key = event.key()
        if self.form.key(event):
            return
        if self.editing and key == Qt.Key.Key_Escape:
            if self._drag or self.picked or self.text_range or self.area:
                self.clear_selection()
            else:
                self.set_tool("select")
        elif self.editing and key == Qt.Key.Key_Delete:
            self.delete_selected()
        elif key == Qt.Key.Key_C and event.modifiers() & Qt.KeyboardModifier.ControlModifier and self.text_range:
            self.copy_selection()
        elif key == Qt.Key.Key_V and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.paste_wanted.emit()
        elif key == Qt.Key.Key_A and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.select_page()
        elif key == Qt.Key.Key_Escape and self.text_range:
            self.clear_selection()
        else:
            super().keyPressEvent(event)

    def delete_selected(self) -> None:
        if self.picked:
            uid, n = self.picked
            self.picked = None
            edits = list(self.document.page(uid).edits)
            del edits[n]
            self.set_edits(uid, edits)
        elif self.text_range:
            self._apply_to_text("deltext", *self.text_range)

    # ---- çizim
    def paintEvent(self, event):
        started = self._clock.elapsed()
        super().paintEvent(event)
        self.form_there = self.form_there if self.form_there is not None else self.form.exists()
        if any(self._pending.values()) or self.editing or self.form_there or self.text_range:
            p = QPainter(self.viewport())
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.form_there:
                self.form.paint(p)
            for i, edits in self._pending.items():
                for e in edits:
                    self._paint_edit(p, self.ref_at(i), e)
            if self.editing or self.text_range:
                self._paint_tools(p)
            p.end()
        self._paint_ms = self._clock.elapsed() - started
        self._clock.restart()

    def _paint_edit(self, p: QPainter, ref: PageRef, e) -> None:
        """Sayfa görüntüsü yenilenene kadar düzenlemeyi doğrudan ekrana çizer."""
        m = self.mapper(ref.uid)
        p.save()
        p.setClipRect(self._page_rect(self.document.index_of(ref.uid)))
        if isinstance(e, MarkupEdit):
            self._paint_markup(p, m, e)
        elif isinstance(e, ShapeEdit):
            self._preview(p, m, e)
        elif isinstance(e, TextEdit):
            self._preview_text(p, m, e, ref)
        elif isinstance(e, FormEdit):
            self.form.paint_values(p, ref, e)
        elif isinstance(e, ImageEdit):
            if e.behind:  # yazılar kaybolup geri gelmesin
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
            p.drawImage(m.to_screen(ee.bounds(e)), self._upright_image(e, ref))
        elif isinstance(e, RedactEdit):
            for k, (x0, y0, x1, y1) in enumerate(e.boxes):
                box = m.to_screen(QRectF(QPointF(x0, y0), QPointF(x1, y1)))
                if k < len(e.patches):
                    p.drawImage(box, QImage.fromData(e.patches[k]).transformed(QTransform().rotate(ref.rotation)))
                elif e.fill:
                    p.fillRect(box, QColor.fromRgbF(*e.fill))
        p.restore()

    @staticmethod
    def _paint_markup(p: QPainter, m: Mapper, e: MarkupEdit) -> None:
        color = QColor.fromRgbF(*e.color)
        p.save()
        for quad in e.quads:
            tl, tr, bl, br = (m.to_screen(QPointF(*q)) for q in quad)
            if e.kind == "highlight":
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(color)
                p.drawPolygon(QPolygonF([tl, tr, br, bl]))
                continue
            high = max(1.0, (bl - tl).manhattanLength())
            p.setPen(QPen(color, max(1.0, high / 14)))
            up = 0.45 if e.kind == "strikeout" else 0.1
            a, b = bl + (tl - bl) * up, br + (tr - br) * up
            if e.kind != "squiggly":
                p.drawLine(a, b)
                continue
            steps = max(2, round((b - a).manhattanLength() / max(2.0, high / 7)))
            p.drawPolyline(QPolygonF([a + (b - a) * k / steps + (bl - tl) * (0.05 if k % 2 else -0.03)
                                      for k in range(steps + 1)]))
        p.restore()

    def _paint_tools(self, p: QPainter) -> None:
        brand = theme.color("brand")
        if self.editor and self._editor_patch:
            m = self.mapper(self._editor_uid)
            turn = self.document.page(self._editor_uid).rotation
            for box, image in self._editor_patch:
                p.drawImage(m.to_screen(box), image.transformed(QTransform().rotate(turn)) if turn else image)
        if self.text_range:
            uid, a, b = self.text_range
            m = self.mapper(uid)
            if self.editing and self.tool in MARKUPS:  # sürüklerken sonuç nasıl olacaksa öyle görünsün
                group = "highlight" if self.tool == "highlight" else "markup"
                self._paint_markup(p, m, MarkupEdit(self.tool, self.text_of(uid).quads(a, b),
                                                    self.styles[group]["color"]))
            else:
                tint = QColor(brand)
                tint.setAlpha(85)
                for _, box in self.text_of(uid).boxes(a, b):
                    p.fillRect(m.to_screen(box), tint)
        dash = QPen(brand, 1.4, Qt.PenStyle.DashLine)
        e = self.picked_edit()
        d = self._drag
        if e is not None:
            m = self.mapper(self.picked[0])
            shown = e
            if d and d.get("moved") and d["kind"] == "move":
                shown = ee.moved(e, *self._delta(d["uid"], d))
            elif d and d.get("moved") and d["kind"] == "resize":
                shown = self._resized(e, d)
            if isinstance(shown, ShapeEdit) and shown is not e:
                self._preview(p, m, shown)
            p.setPen(dash)
            p.setBrush(Qt.BrushStyle.NoBrush)
            if isinstance(shown, TextEdit) and shown is not e:
                self._preview_text(p, m, shown, self.document.page(self.picked[0]))
            if isinstance(shown, ImageEdit) and shown is not e:
                p.setOpacity(0.5)
                p.drawImage(m.to_screen(ee.bounds(shown)), self._upright_image(shown, self.document.page(self.picked[0])))
                p.setOpacity(1)
            if not (isinstance(shown, ShapeEdit) and shown.kind in ("line", "arrow")):
                p.drawRect(m.to_screen(ee.bounds(shown)).adjusted(-4, -4, 4, 4))
            if shown is e:
                p.setPen(QPen(brand, 1.6))
                p.setBrush(Qt.GlobalColor.white)
                for _, point in self._handles():
                    p.drawEllipse(point, 4.5, 4.5)
        if d and d.get("moved") and d["kind"] == "note" and d["note"].edit is not None:
            p.setPen(dash)
            p.drawRect(self.mapper(d["uid"]).to_screen(d["note"].box).translated(d["now"] - d["start"]))
        if d and d["kind"] == "draw":
            m = self.mapper(d["uid"])
            if self.tool in SHAPES:
                path = d["path"] if self.tool == "ink" else [d["start"], d["now"]]
                points = tuple((q.x(), q.y()) for q in map(m.to_page, path))
                s = self.styles["shape"]
                self._preview(p, m, ShapeEdit(self.tool, points, s["color"], s["width"],
                                              s["fill"] if self.tool in ("rect", "ellipse") else None))
            else:
                self._frame(p, QRectF(d["start"], d["now"]).normalized(), self.tool == "erase" or self.tool in COVERS)
        elif self.area:
            self._frame(p, self.mapper(self.area[0]).to_screen(self.area[1]), False)

    @staticmethod
    def _preview_text(p: QPainter, m: Mapper, e: TextEdit, ref: PageRef) -> None:
        scale = m.to_screen(QRectF(0, 0, 1, 1)).width()
        font = QFont(e.family)
        font.setPixelSize(max(1, round(e.size * scale)))
        font.setBold(e.bold)
        font.setItalic(e.italic)
        p.save()
        p.translate(m.to_screen(QPointF(e.x, e.y)))
        p.rotate(ref.rotation - e.angle)
        p.setFont(font)
        p.setPen(QColor.fromRgbF(*e.color))
        for x, y, line in e.layout()[0]:
            p.drawText(QPointF(x * scale, y * scale), line)
        p.restore()

    @staticmethod
    def _upright_image(e: ImageEdit, ref: PageRef) -> QImage:
        return QImage.fromData(e.data).transformed(QTransform().rotate(ref.rotation - e.angle))

    @staticmethod
    def _frame(p: QPainter, rect: QRectF, erase: bool) -> None:
        color = theme.color("action" if erase else "brand")
        fill = QColor(color)
        fill.setAlpha(38)
        p.setPen(QPen(color, 1.6, Qt.PenStyle.DashLine))
        p.setBrush(fill)
        p.drawRect(rect)

    @staticmethod
    def _preview(p: QPainter, m: Mapper, e: ShapeEdit) -> None:
        scale = m.to_screen(QRectF(0, 0, 1, 1)).width()
        color = QColor.fromRgbF(*e.color)
        p.setPen(QPen(color, e.width * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        points = [m.to_screen(QPointF(*q)) for q in e.points]
        if e.kind in ("rect", "ellipse"):
            if e.fill:
                fill = QColor.fromRgbF(*e.fill)
                fill.setAlphaF(ee.FILL_OPACITY)
                p.setBrush(fill)
            rect = QRectF(points[0], points[1]).normalized()
            p.drawRect(rect) if e.kind == "rect" else p.drawEllipse(rect)
        elif e.kind == "ink":
            path = QPainterPath(points[0])
            for a, b in zip(points[1:], points[2:]):
                path.quadTo(a, (a + b) / 2)
            path.lineTo(points[-1])
            p.drawPath(path)
        elif e.kind == "arrow":
            left, tip, right, neck = (m.to_screen(QPointF(*q)) for q in ee.arrow_head(*e.points, e.width))
            p.drawLine(points[0], neck)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawPolygon(QPolygonF([left, tip, right]))
        else:
            p.drawLine(points[0], points[1])


# --------------------------------------------------------------------- görünüm

class ReaderView(Reader):
    canvas_class = EditorCanvas
    message = Signal(str)
    crop_requested = Signal(str)
    export_requested = Signal(str)
    copy_requested = Signal(str)
    extra_picked = Signal(str)    # Bul ve Değiştir, Damga Ekle
    strength_wanted = Signal(int)  # arka planın koyuluğu
    back_wanted = Signal()        # seçili resim sayfanın arka planı olsun
    spread_wanted = Signal()      # seçili nesne öteki sayfalara da konsun
    starter_picked = Signal(str)  # boş sayfaya ne ekleneceği
    no_text = Signal()  # kopyalanacak yazı yok: sayfa taranmış
    ocr_requested = Signal()
    everywhere_requested = Signal()
    tool_changed = Signal(str)
    side_changed = Signal()

    def __init__(self, document, renderer, parent=None):
        self.drawer = self.banner = self.panel = self.column = self.starter = None
        super().__init__(document, renderer, parent)
        self.drawer = SignatureDrawer(self)
        self.drawer.hide()
        self.banner = QFrame(self, objectName="ModeStrip")
        self.banner.setFixedHeight(44)
        row = QHBoxLayout(self.banner)
        row.setContentsMargins(18, 0, 10, 0)
        self.banner_text = QLabel()
        row.addWidget(self.banner_text, 1)
        run = Button(T_("Metni Tanı"), "ocr", "BrandButton")
        run.clicked.connect(self.ocr_requested)
        row.addWidget(run)
        self.banner_run = run
        hide = IconButton("close", T_("Kapat"), 28, 15)
        hide.clicked.connect(lambda: self.show_banner(False))
        row.addWidget(hide)
        self.banner.hide()
        self.starter = StarterBar(self)
        self.starter.picked.connect(self.starter_picked)
        self.starter.closed.connect(self._close_starter)
        self._starter_off = False
        self.column = SideColumn(self)
        self.panel = BookmarksPanel(document, self)
        self.panel.hide()
        self.bare = False
        self.place = "bottom"
        self.panel.closed.connect(lambda: self.show_bookmarks(False))
        self.panel.chosen.connect(self._go_to_mark)
        self.panel.add_requested.connect(self.add_bookmark)
        QShortcut(QKeySequence("Ctrl+B"), self, lambda: self.show_bookmarks(self.panel.isHidden()),
                  context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.toolbar = EditToolbar(self)
        for card in self.toolbar.cards:
            self.column.add(card)
        self.toolbar.setVisible(False)
        self.area_menu = AreaMenu(self)
        self.object_bar = ObjectBar(self)
        self.selection_bar = SelectionBar(self)
        c = self.canvas
        self.form_bar = FormBar(self, c.form)
        c.form.chosen.connect(self._place_form)
        c.form.message.connect(self.message)
        c.view_changed.connect(self._place_form)
        c.context_changed.connect(self._place_form)
        self.selection_bar.copy.clicked.connect(c.copy_selection)
        self.selection_bar.page.clicked.connect(c.select_page)
        self.selection_bar.whole.clicked.connect(c.copy_all)
        self.selection_bar.close_button.clicked.connect(lambda: (c.clear_selection(), c.context_changed.emit()))
        c.context_changed.connect(self._place_selection)
        c.view_changed.connect(self._place_selection)
        c.no_text.connect(self.no_text)
        self.toolbar.tool_picked.connect(self._pick_tool)
        self.toolbar.style_picked.connect(c.set_style)
        c.context_changed.connect(self._sync_toolbar)
        c.view_changed.connect(self._place_bar)
        c.view_changed.connect(self._sync_starter)
        document.pages_changed.connect(self._sync_starter)
        bar = self.object_bar
        bar.controls.changed.connect(c.set_style)
        bar.grip.moved.connect(lambda d: c.move_editor(d) if c.editor else c.nudge(d))
        bar.grip.dropped.connect(lambda: None if c.editor else c.drop_nudge())
        bar.edit.clicked.connect(c.edit_picked)
        bar.remove.clicked.connect(self._remove_object)
        bar.spread.clicked.connect(self.spread_wanted)
        bar.back.clicked.connect(self.back_wanted)
        bar.strength_wanted.connect(self.strength_wanted)
        c.message.connect(self.message)
        c.area_changed.connect(self._place_menu)
        c.view_changed.connect(self._place_menu)
        self.area_menu.crop.connect(self.crop_requested)
        self.area_menu.export.connect(self.export_requested)
        self.area_menu.copy.connect(self.copy_requested)
        self.area_menu.cover.connect(c.cover_area)
        self.area_menu.everywhere.connect(self.everywhere_requested)
        self.area_menu.closed.connect(c.clear_selection)
        self.drawer.placed.connect(c.place_image)
        self.drawer.closed.connect(lambda: self.show_drawer(False))
        document.state_changed.connect(self._sync_toolbar)
        self._sync_toolbar()
        self.place_view()
        for part in (self, self.canvas, self.canvas.viewport()):
            part.setMouseTracking(True)
            part.installEventFilter(self)
        self.canvas.verticalScrollBar().valueChanged.connect(self.view_bar.wake)

    def _pick_tool(self, tool: str) -> None:
        self.tool_changed.emit(tool)
        if tool in ("swap", "seal"):  # kendi penceresi olan işler
            self.canvas.flush()
            self.extra_picked.emit(tool)
            self._sync_toolbar()
            return
        if tool != "image":
            self.canvas.set_tool(tool)
            return
        kinds = " ".join(f"*{e}" for e in sorted(IMAGE_EXTS))
        path, _ = QFileDialog.getOpenFileName(self.window(), T_("Eklenecek Resmi Seç"), "", T_("Resim ({0})").format(kinds))
        if path:
            try:
                self.canvas.place_image(prepare(path), large=True)
            except PdfError as exc:
                show_error(self.window(), str(exc))
        self._sync_toolbar()  # vazgeçilirse önceki araç seçili kalsın

    def top_space(self) -> int:
        return sum(w.height() for w in (self.banner, self.starter) if w and not w.isHidden())

    def _close_starter(self) -> None:
        self._starter_off = True
        self._sync_starter()

    def _sync_starter(self) -> None:
        """Boş sayfaya bakılırken üstte ne eklenebileceği görünür."""
        c = self.canvas
        pages = self.document.pages
        on = c.editing and not self._starter_off and bool(pages) \
            and pages[min(c.current_page(), len(pages) - 1) if c._tops else 0].source.name == BLANK
        if on == self.starter.isHidden():
            self.starter.setVisible(on)
            self.resizeEvent(None)

    def side_space(self) -> int:
        return self._drawer_space() + (COLUMN if self.column and self.place == "right" and not self.bare else 0)

    def _drawer_space(self) -> int:
        return self.drawer.width() if self.drawer and not self.drawer.isHidden() else 0

    def bottom_space(self) -> int:
        return ViewBar.STRIP if self.column and self.place == "bottom" and not self.bare else 0

    def _floor(self) -> int:
        """Yüzen çubukların inebileceği en alt yer: sayfa çubuğuna binmesinler."""
        return self.height() - self.bottom_space()

    def view_shown(self) -> bool:
        return self.column is not None and not self.bare

    def column_shown(self) -> bool:
        """Okurken sol taraf boş kalır: sütun yalnızca içinde bir şey varken durur."""
        return not self.bare and (self.canvas.editing or self.place == "left")

    def place_view(self) -> None:
        """Sayfa çubuğunu ayarlardaki yerine koyar: altta, solda veya sağda."""
        bar, self.place = self.view_bar, settings.view_place()
        self.column.put(bar, self.place == "left")
        if self.place != "left":
            bar.setParent(self)
        bar.lay(self.place == "bottom")
        self.column.arrange(settings.menus())
        bar.hides = settings.view_hides()
        bar.wake()
        self.resizeEvent(None)

    def showEvent(self, event):
        super().showEvent(event)
        self.view_bar.wake()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.MouseMove, QEvent.Type.Wheel, QEvent.Type.KeyPress):
            self.view_bar.wake()
        return super().eventFilter(watched, event)

    def paintEvent(self, event):
        QPainter(self).fillRect(self.rect(), theme.color("canvas"))  # çubuğun arkası, sayfanın çevresiyle aynı renk

    def left_space(self) -> int:
        if self.column is None or self.bare:
            return 0
        return (COLUMN if self.column_shown() else 0) + (0 if self.panel.isHidden() else PANEL)

    def set_bare(self, on: bool) -> None:
        """Tam ekranda sol sütun ve paneller gizlenir."""
        if on:
            self.show_bookmarks(False)
        self.bare = on
        self.view_bar.setVisible(not on)
        self.resizeEvent(None)

    def show_bookmarks(self, on: bool) -> None:
        self.panel.setVisible(on)
        self.resizeEvent(None)
        self.side_changed.emit()

    def _go_to_mark(self, uid: int, y: float) -> None:
        c = self.canvas
        i = self.document.index_of(uid)
        if i < 0:
            return
        c.go_to(i)
        if c.fit != "page":  # tek sayfa görünümünde sayfa zaten bütün görünür
            ref = self.document.pages[i]
            top = c.mapper(uid).to_screen(QRectF(ref.crop[0] if ref.crop else 0, y, 1, 1)).top()
            if 0 < top - 24 < c._sizes[i][1]:
                c.verticalScrollBar().setValue(round(c.verticalScrollBar().value() + top - 24))
        c.view_changed.emit()

    def add_bookmark(self) -> None:
        """Bakılan sayfaya yer imi ekler; adını sayfanın ilk satırından önerir."""
        c = self.canvas
        self.flush()
        page = min(c.current_page(), len(self.document.pages) - 1)
        uid = self.document.pages[page].uid
        rows = [line for line in c.text_of(uid).text(0, len(c.text_of(uid).chars) - 1).splitlines() if line.strip()] \
            if c.text_of(uid).chars else []
        title = " ".join(rows[0].split())[:60] if rows else T_("Sayfa {0}").format(page + 1)
        k = bookmarks.add(self.document, uid, title)
        self.show_bookmarks(True)
        self.panel.select(uid, k)
        self.panel.edit_current()

    def show_form_banner(self) -> None:
        self.show_banner(True)
        self.banner_text.setText(T_("Bu belgede doldurulabilir form var. Mavi kutulara tıklayıp yaz, Tab ile sonrakine geç."))
        self.banner_run.hide()

    def show_banner(self, on: bool) -> None:
        self.banner_text.setText(T_("Bu belge taranmış görünüyor; yazıları seçilemez ve aranamaz."))
        self.banner_run.show()
        self.banner.setVisible(on)
        self.resizeEvent(None)

    def show_drawer(self, on: bool) -> None:
        if on:
            self.drawer.refresh()
        self.drawer.setVisible(on)
        self.resizeEvent(None)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        left = self.left_space()
        self.column.setVisible(self.column_shown())
        self.column.setGeometry(0, 0, COLUMN, self.height())
        self.panel.setGeometry(left - PANEL, 0, PANEL, self.height())
        self.banner.setGeometry(left, 0, self.width() - self.side_space() - left, self.banner.height())
        shown = 0 if self.banner.isHidden() else self.banner.height()
        self.starter.setGeometry(left, shown, self.width() - self.side_space() - left, self.starter.height())
        self.drawer.setGeometry(self.width() - self.drawer.width(), 0, self.drawer.width(), self.height())
        self._place_view_bar()
        self._place_menu()

    def _place_view_bar(self) -> None:
        bar = self.view_bar
        if self.place == "left":
            return
        bar.layout().activate()
        size, right = bar.sizeHint(), self.width() - self._drawer_space()
        if self.place == "right":
            bar.setGeometry(right - COLUMN + 6, 8, COLUMN - 14, size.height())
        else:
            left, width = self.left_space(), min(size.width(), right - self.left_space())
            bar.setGeometry(left + (right - left - width) // 2, self.height() - (ViewBar.STRIP + size.height()) // 2, width, size.height())
        bar.raise_()

    def arrange(self, menus: dict) -> None:
        self.column.arrange(menus)
        self.toolbar.moved()
        self._sync_toolbar()

    def set_editing(self, on: bool) -> None:
        if on == self.canvas.editing:
            return
        self.canvas.set_editing(on)
        self.view_bar.wake()
        self.toolbar.setVisible(on)
        if not on:
            self.drawer.hide()
        self.resizeEvent(None)
        self._sync_starter()

    def flush(self) -> None:
        self.canvas.form.commit()
        self.canvas.flush()

    def _sync_toolbar(self) -> None:
        c = self.canvas
        self.toolbar.show_context(c.tool, c.style_group(), c.style())
        self._place_bar()

    def _remove_object(self) -> None:
        c = self.canvas
        if c.editor:
            index = c._editor_index
            uid = c._editor_uid
            c.cancel_editor()
            if index is None:
                return
            c.picked = (uid, index)
        c.delete_selected()

    def _place_bar(self) -> None:
        c, bar = self.canvas, self.object_bar
        rect = c.object_rect() if c.editing else None
        if rect is None:
            bar.hide()
            return
        edit = c.editor.edit if c.editor else c.picked_edit()
        behind = getattr(edit, "behind", False)
        movable = not isinstance(edit, MarkupEdit) and not behind
        bar.controls.show_style(c.style_group(), c.style())
        bar.controls.setVisible(c.style_group() is not None)
        bar.grip.setVisible(movable)
        bar.edit.setVisible(isinstance(edit, TextEdit) and not c.editor)
        bar.spread.setVisible(isinstance(edit, (TextEdit, ImageEdit)) and not c.editor and len(c.document.pages) > 1)
        bar.fade.setVisible(behind)
        if behind:
            bar.show_strength(edit.strength)
        bar.back.setVisible(isinstance(edit, ImageEdit) and not behind)
        bar.remove.setText(T_("Arka Planı Kaldır") if behind else T_("Sil"))
        bar.layout().activate()
        bar.resize(bar.layout().sizeHint())
        rect = rect.translated(self.left_space(), self.top_space())
        right = self.width() - self.side_space() - 18
        if rect.bottom() < self.top_space() or rect.top() > self._floor():
            bar.hide()
            return
        y = rect.top() - bar.height() - 12
        if y < self.top_space() + 6:
            y = self.top_space() + 10 if behind else min(rect.bottom() + 12, self._floor() - bar.height() - 8)
        if not bar.grip._last:  # sürüklerken çubuk elinin altından kaymasın
            bar.move(round(max(8, min(right - bar.width(), rect.left() - 6))), round(y))
        bar.show()
        bar.raise_()

    def _place_form(self) -> None:
        """Yazı ayarları sayfanın üstünde durur; kutu oradaysa altına iner. Sayfa yerinden oynamaz."""
        bar, hit = self.form_bar, self.canvas.form.target()
        if not hit or self.bare:
            bar.hide()
            return
        bar.refresh()
        bar.layout().activate()
        bar.resize(bar.layout().sizeHint())
        rect = self.canvas.form._rect(*hit).translated(self.left_space(), self.top_space())
        y = self.top_space() + 8
        if rect.top() < y + bar.height() + 8 and rect.bottom() > y:
            y = rect.bottom() + 12
        left, right = self.left_space(), self.width() - self.side_space()
        bar.move(round(max(left + 8, (left + right - bar.width()) / 2)), round(y))
        bar.show()
        bar.raise_()

    def _place_selection(self) -> None:
        c, bar = self.canvas, self.selection_bar
        m = c.mapper(c.text_range[0]) if c.text_range and not c._drag and not c.editor else None
        rects = [m.to_screen(box) for _, box in c.text_of(c.text_range[0]).boxes(*c.text_range[1:])] if m else []
        rects = [r.translated(self.left_space(), self.top_space()) for r in rects]
        if not rects or rects[-1].bottom() < self.top_space() or rects[0].top() > self._floor():
            bar.hide()
            return
        bar.adjustSize()
        first, last = rects[0], rects[-1]
        y = last.bottom() + 10
        if y + bar.height() > self._floor() - 8:
            y = first.top() - bar.height() - 10
        y = max(self.top_space() + 8, min(self._floor() - bar.height() - 8, y))
        x = max(self.left_space() + 8, min(self.width() - self.side_space() - bar.width() - 22, last.left()))
        bar.move(round(x), round(y))
        bar.show()
        bar.raise_()

    def _place_menu(self) -> None:
        area = self.canvas.area
        if not area or not self.canvas.editing or self.canvas._drag:
            self.area_menu.hide()
            return
        m = self.canvas.mapper(area[0])
        if m is None:
            return
        rect = m.to_screen(area[1]).translated(self.left_space(), self.top_space())
        self.area_menu.adjustSize()
        w, h = self.area_menu.width(), self.area_menu.height()
        y = rect.bottom() + 10
        if y + h > self._floor() - 10:
            y = rect.top() - h - 10
        y = max(self.top_space() + 8, min(self._floor() - h - 10, y))
        x = max(10, min(self.width() - w - 22, rect.center().x() - w / 2))
        self.area_menu.move(round(x), round(y))
        self.area_menu.show()
        self.area_menu.raise_()

    def event(self, event):
        if event.type() == QEvent.Type.Hide:
            self.flush()
        return super().event(event)
