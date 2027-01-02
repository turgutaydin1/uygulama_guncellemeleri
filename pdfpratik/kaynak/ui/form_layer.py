"""Sayfa üzerinde PDF formu doldurma: alanları gösterir, tıklananı yerinde düzenletir."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QLineEdit, QMenu, QPlainTextEdit

from core import forms
from core.forms import Field, FieldStyle
from ui.theme import theme
from core.lang import T_


class _Line(QLineEdit):
    pass


class _Area(QPlainTextEdit):
    def __init__(self, parent):
        super().__init__(parent)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)

    def inset(self, side: int, top: int) -> None:
        self.setViewportMargins(side, top, side, 0)


def qt_font(style: FieldStyle, pixels: float) -> QFont:
    font = QFont(style.family)
    font.setBold(style.bold)
    font.setPixelSize(max(4, round(pixels)))
    return font


class FormLayer(QObject):
    """EditorCanvas'ın form işleri. Araç seçiliyken (yazı, vurgu…) form alanları tıklamaya karışmaz."""
    chosen = Signal()          # başka bir kutuya geçildi veya kutunun görünüşü değişti
    message = Signal(str)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.allowed = lambda: True
        self.editor = None
        self._place: tuple[int, int] | None = None  # sayfa uid, alan sırası
        self.focused: tuple[int, int] | None = None
        self._closing = False
        self._placing = False
        canvas.view_changed.connect(self.place)
        canvas.document.pages_changed.connect(self.chosen)

    @property
    def active(self) -> bool:
        c = self.canvas
        return not c.editing or c.tool == "select"

    def fields(self, uid: int) -> tuple[Field, ...]:
        ref = self.canvas.document.page(uid)
        return forms.fields_of(ref.source, ref.index) if ref else ()

    def exists(self) -> bool:
        return any(forms.has_form(s) for s in {p.source for p in self.canvas.document.pages})

    def _field(self, place) -> Field | None:
        return next((f for f in self.fields(place[0]) if f.index == place[1]), None) if place else None

    def _rect(self, uid: int, field: Field) -> QRectF:
        x0, y0, x1, y1 = field.box
        return self.canvas.mapper(uid).to_screen(QRectF(QPointF(x0, y0), QPointF(x1, y1)))

    def at(self, pos: QPointF) -> tuple[int, Field] | None:
        if not self.active:
            return None
        i = self.canvas._page_under(pos)
        if i < 0:
            return None
        uid = self.canvas.ref_at(i).uid
        for f in reversed(self.fields(uid)):
            if self._rect(uid, f).adjusted(-2, -2, 2, 2).contains(pos):
                return uid, f
        return None

    # ---- fare ve klavye
    def press(self, pos: QPointF) -> bool:
        self.commit()
        hit = self.at(pos)
        if hit is None:
            self.focused = None
            self.chosen.emit()
            return False
        if not self.allowed():
            return True
        self.open(*hit)
        return True

    def open(self, uid: int, f: Field, toggle: bool = True) -> None:
        self.focused = (uid, f.index)
        self.chosen.emit()
        value = forms.values_of(self.canvas.document.page(uid))[f.index]
        if f.kind == "check":
            if toggle:
                self._store(uid, f, "" if value else "1")
        elif f.kind == "radio":
            if toggle and not value:
                self._store(uid, f, "1")
        elif f.kind in ("combo", "list") and not f.editable:
            if toggle:
                self._menu(uid, f, value)
        else:
            self._edit(uid, f, value)
        self.canvas.viewport().update()

    def _menu(self, uid: int, f: Field, value: str) -> None:
        menu = QMenu(self.canvas)
        for key, text in f.choices:
            action = menu.addAction(text.replace("&", "&&") or " ")
            action.setCheckable(True)
            action.setChecked(key == value)
            action.triggered.connect(lambda _=False, k=key: self._store(uid, f, k))
        rect = self._rect(uid, f)
        menu.popup(self.canvas.viewport().mapToGlobal(rect.bottomLeft().toPoint()))
        self.menu = menu

    def _edit(self, uid: int, f: Field, value: str) -> None:
        editor = _Area(self.canvas.viewport()) if f.wraps else _Line(self.canvas.viewport())
        editor.setObjectName("FormEditor")
        editor.setAccessibleName(f.name or T_("Form alanı"))
        text = f.shown(value)
        if f.wraps:
            editor.setPlainText(text)
            editor.selectAll()
            editor.textChanged.connect(lambda: self._typed(editor, f.limit))
        else:
            if f.secret:
                editor.setEchoMode(QLineEdit.EchoMode.Password)
            if f.limit:
                editor.setMaxLength(f.limit)
            editor.setText(text)
            editor.selectAll()
        editor.installEventFilter(self)
        self.editor, self._place = editor, (uid, f.index)
        self.place()
        editor.show()
        editor.setFocus()

    def _typed(self, editor, limit: int) -> None:
        if self._placing or editor is not self.editor:
            return
        text = editor.toPlainText()
        if limit and len(text) > limit:
            at = editor.textCursor().position()
            self._placing = True
            editor.setPlainText(text[:limit])
            self._placing = False
            cursor = editor.textCursor()
            cursor.setPosition(min(at, limit))
            editor.setTextCursor(cursor)
        self.place()
        self.chosen.emit()

    def place(self) -> None:
        f = self._field(self._place) if self.editor else None
        if f is None or self._placing:
            return
        self._placing = True
        try:
            self._fit(f)
        finally:
            self._placing = False

    def _fit(self, f: Field) -> None:
        """Kutu yerine oturur; yazı, kaydedilince alacağı boyda ve satırlarda görünür."""
        rect = self._rect(self._place[0], f).toAlignedRect()
        self.editor.setGeometry(rect.adjusted(-1, -1, 1, 1))
        scale = self.canvas.mapper(self._place[0]).to_screen(QRectF(0, 0, 100, 100)).width() / 100
        style = forms.style_of(self.canvas.document.page(self._place[0]), f)
        area = isinstance(self.editor, _Area)
        text = self.editor.toPlainText() if area else self.editor.text()
        size, lines = forms.arranged(f, text, style)
        ink = QColor.fromRgbF(*style.color).name()
        # Programın genel yazı ayarı setFont'u ezer; bu yüzden kutunun kendi biçimine yazılır.
        look = (f"#FormEditor {{ color: {ink}; font-family: '{style.family}'; font-size: {max(4, round(size * scale))}px;"
                f" font-weight: {'bold' if style.bold else 'normal'}; }}")
        if self.editor.styleSheet() != look:
            self.editor.setStyleSheet(look)
        self.editor.ensurePolished()
        if area:
            tall = f.multiline and f.box[3] - f.box[1] > forms.SMALL_BOX
            free = self.editor.height() - 4 - len(lines) * self.editor.fontMetrics().lineSpacing()
            self.editor.inset(max(0, round(3 * scale) - 3), 2 if tall else max(0, free // 2))
            self.editor.verticalScrollBar().setValue(0)

    def eventFilter(self, watched, event) -> bool:
        if watched is not self.editor or self._closing:
            return False
        if event.type() == QEvent.Type.FocusOut and event.reason() != Qt.FocusReason.PopupFocusReason:
            self.commit()
        elif event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                self.step(-1 if key == Qt.Key.Key_Backtab else 1)
                return True
            if key == Qt.Key.Key_Escape:
                self.cancel()
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and isinstance(watched, _Line):
                self.commit()
                self.canvas.setFocus()
                return True
        return False

    # ---- yazının görünüşü
    def target(self) -> tuple[int, Field] | None:
        """Yazı tipi, boyu ve rengi değiştirilecek kutu: en son tıklanan."""
        f = self._field(self.focused)
        return (self.focused[0], f) if f and f.styled and self.active else None

    def look(self) -> tuple[FieldStyle, float]:
        """Seçili kutunun görünüşü ve yazının şu anki gerçek boyu."""
        uid, f = self.target()
        ref = self.canvas.document.page(uid)
        style = forms.style_of(ref, f)
        text = forms.values_of(ref)[f.index]
        if self.editor and self._place == self.focused:
            text = self.editor.toPlainText() if isinstance(self.editor, _Area) else self.editor.text()
        return style, forms.arranged(f, text, style)[0]

    def set_look(self, key: str, value) -> None:
        hit = self.target()
        if hit:
            self._dress(hit[1], replace(self.look()[0], **{key: value}))

    def grow(self, step: int) -> None:
        """Yazıyı bir punto büyütür veya küçültür; kutuya sığandan büyük yapmaz."""
        hit = self.target()
        if not hit:
            return
        style, now = self.look()
        wanted = max(4.0, float(round(now) + step))
        trial = replace(style, size=wanted)
        text = forms.values_of(self.canvas.document.page(hit[0]))[hit[1].index]
        if self.editor and self._place == self.focused:
            text = self.editor.toPlainText() if isinstance(self.editor, _Area) else self.editor.text()
        if step > 0 and forms.arranged(hit[1], text, trial)[0] <= now:
            self.message.emit(T_("Yazı bu kutuya daha büyük sığmıyor."))
            return
        self._dress(hit[1], trial)

    def same_everywhere(self) -> None:
        if self.target():
            self._dress(None, self.look()[0])
            self.message.emit(T_("Bütün kutulara uygulandı."))

    def _dress(self, f: Field | None, style: FieldStyle) -> None:
        if not self.allowed():
            return
        document = self.canvas.document
        found = forms.restyle(document.pages, document.page(self.focused[0]), f, style)
        if found:
            self.canvas.picked = None
            document.set_many_edits(found)
        self.place()
        self.chosen.emit()
        self.canvas.viewport().update()

    def key(self, event) -> bool:
        """Açık kutu yokken: Tab ile gezme, boşlukla işaretleme."""
        f = self._field(self.focused)
        if f is None or not self.active:
            return False
        if event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self.step(-1 if event.key() == Qt.Key.Key_Backtab else 1)
        elif event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.allowed():
            self.open(self.focused[0], f)
        else:
            return False
        return True

    def step(self, direction: int) -> None:
        """Sonraki veya önceki alana geçer; gerekiyorsa sayfayı kaydırır."""
        start = self._place or self.focused
        self.commit()
        places = [(p.uid, f) for p in self.canvas.document.pages for f in self.fields(p.uid)]
        keys = [(uid, f.index) for uid, f in places]
        if start not in keys:
            return
        uid, f = places[(keys.index(start) + direction) % len(places)]
        rect = self._rect(uid, f)
        view = self.canvas.viewport().rect()
        if rect.top() < 20 or rect.bottom() > view.height() - 20:
            bar = self.canvas.verticalScrollBar()
            bar.setValue(round(bar.value() + rect.center().y() - view.height() / 2))
        self.canvas.setFocus()
        self.open(uid, f, toggle=False)

    # ---- saklama
    def _take(self):
        editor, place = self.editor, self._place
        self.editor = self._place = None
        self._closing = True
        text = editor.toPlainText() if isinstance(editor, _Area) else editor.text()
        editor.hide()
        editor.deleteLater()
        self._closing = False
        return place, text

    def cancel(self) -> None:
        if self.editor:
            self._take()
            self.canvas.setFocus()

    def commit(self) -> None:
        if not self.editor:
            return
        place, text = self._take()
        f = self._field(place)
        if f:
            self._store(place[0], f, next((k for k, t in f.choices if t == text), text))

    def _store(self, uid: int, f: Field, value: str) -> None:
        document = self.canvas.document
        found = forms.changes(document.pages, document.page(uid), f, value)
        if found:
            self.canvas.picked = None  # form en alta girer, nesne sıraları kayar
            document.set_many_edits(found)
            self.canvas.viewport().update()

    # ---- çizim
    def paint(self, p: QPainter) -> None:
        if not self.active:
            return
        tint = QColor(theme.color("brand"))
        tint.setAlpha(28)
        for i in self.canvas.visible():
            uid = self.canvas.ref_at(i).uid
            for f in self.fields(uid):
                rect = self._rect(uid, f)
                p.fillRect(rect, tint)
                if self.focused == (uid, f.index):
                    p.setPen(QPen(theme.color("brand"), 2))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRect(rect.adjusted(-2, -2, 2, 2))

    def paint_values(self, p: QPainter, ref, edit) -> None:
        """Sayfa yeniden çizilene kadar yazılanları doğrudan ekranda gösterir."""
        shown = {f.index: f for f in self.fields(ref.uid)}
        styles = dict(edit.styles)
        for index, value in edit.values:
            f = shown.get(index)
            if f is None:
                continue
            whole = self._rect(ref.uid, f)
            rect = whole.adjusted(2, 2, -2, -2)
            p.fillRect(rect, Qt.GlobalColor.white)
            scale = whole.height() / max(f.box[3] - f.box[1], 1)
            if f.kind in ("check", "radio", "list"):
                p.setFont(qt_font(FieldStyle(), min(rect.height() * 0.68, 14 * scale)))
                p.setPen(Qt.GlobalColor.black)
                text = f.shown(value) if f.kind == "list" else "✓" if value else ""
                p.drawText(rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)
                continue
            style = styles.get(index, f.style)
            size, lines = forms.arranged(f, value, style)
            high = f.box[3] - f.box[1]
            base = high - forms.first_line(len(lines), size, high, f.multiline)
            p.setFont(qt_font(style, size * scale))
            p.setPen(QColor.fromRgbF(*style.color))
            for n, line in enumerate(lines):
                p.drawText(QPointF(whole.left() + 3 * scale, whole.top() + (base + n * size * 1.2) * scale), line)
