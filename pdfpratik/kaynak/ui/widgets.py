"""Ortak küçük bileşenler: ikonlu düğmeler, bildirim, diyaloglar, arka plan işi."""
from __future__ import annotations

import os
import subprocess
import sys
from html import escape
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QEventLoop, QPoint, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFontMetrics, QPainter
from PySide6.QtWidgets import (QDialog, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
                               QLineEdit, QProgressBar, QPushButton, QToolButton, QVBoxLayout,
                               QWidget)

from core.page_ranges import parse_ranges
from core.version import APP_NAME
from ui import icons
from ui.theme import theme
from core.lang import T_


class IconButton(QToolButton):
    def __init__(self, name: str, tip: str, size: int = 28, icon_size: int = 18, parent=None):
        super().__init__(parent)
        self._name, self._icon_size = name, icon_size
        self._mono: Optional[str] = None  # renkli zeminde tek renk: temadaki renk adı
        self.setFixedSize(size, size)
        self.setIconSize(icons.qsize(icon_size))
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        theme.changed.connect(self._refresh)
        self._refresh()

    def set_icon(self, name: str, tip: Optional[str] = None) -> None:
        self._name = name
        if tip:
            self.setToolTip(tip)
            self.setAccessibleName(tip)
        self._refresh()

    def _refresh(self) -> None:
        self.setIcon(icons.icon(self._name, self._icon_size, self._mono and theme.hex(self._mono)))

    def set_mono(self, color: Optional[str]) -> None:
        if color != self._mono:
            self._mono = color
            self._refresh()


class Button(QPushButton):
    """`kind`: RibbonButton, PrimaryButton, BrandButton veya PlainButton."""

    def __init__(self, text: str, name: Optional[str] = None, kind: str = "PlainButton",
                 menu=None, parent=None):
        super().__init__(f" {text}" if name else text, parent)
        self.setAccessibleName(text)
        self._name, self._kind = name, kind
        self.setObjectName(kind)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(icons.qsize(18))
        if menu is not None:
            self.setProperty("hasMenu", True)
            self.setMenu(menu)
        theme.changed.connect(self._refresh)
        self._refresh()

    def _refresh(self) -> None:
        if self._name:
            accent = self._kind in ("PrimaryButton", "BrandButton")
            self.setIcon(icons.icon(self._name, 18, theme.hex("on_accent") if accent else None))

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.menu():
            p = QPainter(self)
            pm = icons.pixmap("chevron-down", 12, self.devicePixelRatioF())
            p.drawPixmap(QPoint(self.width() - 19, (self.height() - 12) // 2), pm)


class BigButton(QToolButton):
    """Üst menü düğmesi: simgenin altında tam adı, gerekirse iki satır. Dar pencerede yalnızca simge kalır."""

    def __init__(self, text: str, name: str, tip: str = "", menu=None, primary: bool = False):
        super().__init__()
        plain = text.replace("\n", " ")
        # tek satırlık adlar da iki satırlıklarla aynı hizadan başlasın
        self.label, self._name, self._primary = text if "\n" in text else f"{text}\n ", name, primary
        self.setObjectName("BigPrimary" if primary else "BigButton")
        self.setAccessibleName(plain)
        self.setToolTip(tip or plain)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(icons.qsize(24))
        if menu is not None:
            self.setMenu(menu)
            self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        theme.changed.connect(self._refresh)
        self._refresh()
        self.set_wide(True)

    def _refresh(self) -> None:
        self.setIcon(icons.icon(self._name, 24, theme.hex("on_accent") if self._primary else None))

    def set_wide(self, on: bool) -> None:
        self.setText(self.label.replace("&", "&&") if on else "")
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon if on else Qt.ToolButtonStyle.ToolButtonIconOnly)
        font = self.font()
        font.setPixelSize(12)
        font.setBold(True)  # seçilince kalınlaşan yazı da sığsın
        lines = [QFontMetrics(font).horizontalAdvance(line) for line in self.label.split("\n")]
        self.setFixedSize(max(50, max(lines) + 10 + (8 if self.menu() else 0)) if on else 32, 70 if on else 48)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.menu():
            p = QPainter(self)
            pm = icons.pixmap("chevron-down", 11, self.devicePixelRatioF())
            p.drawPixmap(QPoint(self.width() // 2 + 15, 13 if self.text() else 18), pm)


class RowButton(QToolButton):
    """Üst menüde simgesi solda, adı sağda duran düğme (Sayfa Düzenle ve işlevleri)."""

    def __init__(self, text: str, name: str, tip: str = "", size: int = 18, checkable: bool = False):
        super().__init__()
        self.label, self._name, self._size = text, name, size
        self.setCheckable(checkable)
        self.setObjectName("RowButton")
        self.setAccessibleName(text)
        self.setToolTip(tip or text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(icons.qsize(size))
        self.setFixedHeight(33)
        theme.changed.connect(self._refresh)
        self._refresh()
        self.set_wide(True)

    def _refresh(self) -> None:
        self.setIcon(icons.icon(self._name, self._size))

    def set_wide(self, on: bool) -> None:
        self.setText(self.label.replace("&", "&&") if on else "")
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if on else Qt.ToolButtonStyle.ToolButtonIconOnly)
        font = self.font()
        font.setPixelSize(12)
        font.setBold(self.isCheckable())  # seçilince kalınlaşan yazı da sığsın
        self.setFixedWidth(QFontMetrics(font).horizontalAdvance(self.label) + self._size + 14 if on else self._size + 12)


class IconLabel(QLabel):
    def __init__(self, name: str, size: int, parent=None):
        super().__init__(parent)
        self._name, self._size = name, size
        self.setFixedSize(size, size)
        theme.changed.connect(self._refresh)
        self._refresh()

    def _refresh(self) -> None:
        self.setPixmap(icons.pixmap(self._name, self._size, self.devicePixelRatioF()))


def add_shadow(widget: QWidget, blur: int = 24, alpha: int = 50) -> None:
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(0, 4)
    effect.setColor(QColor(0, 0, 0, alpha))
    widget.setGraphicsEffect(effect)


def separator(height: int = 20) -> QFrame:
    line = QFrame(objectName="VSep")
    line.setFixedSize(1, height)
    return line


class Toast(QLabel):
    """Pencerenin altında kısa süre beliren, işi bölmeyen bildirim."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text: str) -> None:
        self.setText(text)
        self.setWordWrap(False)
        self.adjustSize()
        limit = self.parentWidget().width() - 80
        if self.width() > limit:
            self.setWordWrap(True)
            self.setFixedWidth(limit)
            self.adjustSize()
        else:
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)
        self.reposition()
        self.show()
        self.raise_()
        self._timer.start(max(2600, 65 * len(text)))

    def reposition(self) -> None:
        parent = self.parentWidget()
        self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 84)


# ------------------------------------------------------------------ diyaloglar

class Dialog(QDialog):
    def __init__(self, parent, title: str, icon_name: str, text: str = ""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(420)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(18)
        head = QHBoxLayout()
        head.setSpacing(16)
        head.addWidget(IconLabel(icon_name, 36), 0, Qt.AlignmentFlag.AlignTop)
        self.body = QVBoxLayout()
        self.body.setSpacing(10)
        if text:
            label = QLabel(text)
            label.setWordWrap(True)
            self.body.addWidget(label)
        head.addLayout(self.body, 1)
        root.addLayout(head)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(8)
        self.buttons.addStretch(1)
        root.addLayout(self.buttons)
        self.choice = None

    def add_button(self, text: str, value, kind: str = "PlainButton", default=False) -> Button:
        button = Button(text, kind=kind)
        button.setAutoDefault(default)
        button.setDefault(default)
        button.clicked.connect(lambda: self._choose(value))
        self.buttons.addWidget(button)
        return button

    def _choose(self, value) -> None:
        self.choice = value
        self.accept()


def show_error(parent, text: str) -> None:
    dialog = Dialog(parent, APP_NAME, "warning", text)
    dialog.add_button(T_("Tamam"), True, "BrandButton", True)
    dialog.exec()


def ask(parent, text: str, options: list[tuple[str, object, str]], icon_name="question"):
    """Son seçenek varsayılandır. Pencere kapatılırsa None döner."""
    dialog = Dialog(parent, APP_NAME, icon_name, text)
    for i, (label, value, kind) in enumerate(options):
        dialog.add_button(label, value, kind, i == len(options) - 1)
    dialog.exec()
    return dialog.choice


def open_in_system(path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def show_in_folder(path) -> None:
    """Klasörü açar; Windows'ta dosyayı seçili gösterir."""
    path = os.path.normpath(str(path))
    if sys.platform == "win32" and os.path.isfile(path):
        subprocess.Popen(f'explorer /select,"{path}"')
    else:
        open_in_system(path if os.path.isdir(path) else os.path.dirname(path))


def show_saved(parent, paths: list, note: str = "") -> None:
    """Kaydedilen dosyayı veya klasörünü açmayı önerir."""
    first = Path(paths[0])
    several = len(paths) > 1
    title = T_("{0} dosya kaydedildi").format(len(paths)) if several else T_("“{0}” kaydedildi").format(first.name)
    dialog = Dialog(parent, APP_NAME, "select")
    head = QLabel(title, objectName="Section", textFormat=Qt.TextFormat.PlainText)
    head.setWordWrap(True)
    dialog.body.addWidget(head)
    color = theme.hex("brand")
    link = QLabel(T_("Klasör: <a style=\"color:{0}\" href=\"folder\">{1}</a>").format(color, escape(os.path.normpath(first.parent))))
    link.setWordWrap(True)
    link.setToolTip(T_("Klasörü aç"))
    link.linkActivated.connect(lambda _: (show_in_folder(first), dialog.accept()))
    dialog.body.addWidget(link)
    if note:
        text = QLabel(note, objectName="Sub")
        text.setWordWrap(True)
        dialog.body.addWidget(text)
    from ui.share import ShareRow
    dialog.body.addSpacing(4)
    dialog.body.addWidget(QLabel(T_("Hemen paylaş"), objectName="Section"))
    dialog.share = ShareRow(paths, done=dialog.accept)
    dialog.setMinimumWidth(dialog.share.wide)
    dialog.body.addWidget(dialog.share)
    dialog.body.addWidget(dialog.share.note)
    dialog.add_button(T_("Kapat"), None)
    dialog.add_button(T_("Klasörü Aç"), "folder", "BrandButton" if several else "PlainButton", several)
    if not several:
        dialog.add_button(T_("Dosyayı Aç"), "open", "BrandButton", True)
    dialog.exec()
    if dialog.choice == "open":
        open_in_system(first)
    elif dialog.choice == "folder":
        show_in_folder(first)


def ask_password(parent, name: str, wrong: bool, text: str = "") -> Optional[str]:
    text = text or (T_("Şifre yanlış, tekrar dene.") if wrong else T_("“{0}” şifreli. Açmak için şifresini yaz.").format(name))
    dialog = Dialog(parent, T_("Şifre Gerekli"), "lock", text)
    edit = QLineEdit()
    edit.setEchoMode(QLineEdit.EchoMode.Password)
    edit.setAccessibleName(T_("Şifre"))
    dialog.body.addWidget(edit)
    dialog.add_button(T_("Vazgeç"), None)
    dialog.add_button(T_("Aç"), True, "BrandButton", True)
    edit.setFocus()
    dialog.exec()
    return edit.text() if dialog.choice else None


# -------------------------------------------------------------- arka plan işi

class _Report:
    """`rapor(yapılan, toplam)`; uzun süren tek adımlar `rapor.stopped()` ile vazgeçmeyi izler."""

    def __init__(self, call: Callable):
        self._call = call

    def __call__(self, done: int, total: int) -> None:
        self._call(done, total)


class _Job(QThread):
    progress = Signal(int, int)

    def __init__(self, fn: Callable, with_progress: bool, parent=None):
        super().__init__(parent)
        self.fn, self.with_progress = fn, with_progress
        self.value, self.error = None, None

    def _report(self, done: int, total: int) -> None:
        if self.isInterruptionRequested():
            raise InterruptedError
        self.progress.emit(done, total)

    def run(self) -> None:
        try:
            if self.with_progress:
                report = _Report(self._report)
                report.stopped = self.isInterruptionRequested
                self.value = self.fn(report)
            else:
                self.value = self.fn()
        except Exception as exc:
            self.error = exc


class _Busy(QDialog):
    def __init__(self, parent, text: str, cancel: Optional[Callable] = None):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setModal(True)
        self._text, self._cancel = text, cancel
        box = QVBoxLayout(self)
        box.setContentsMargins(28, 22, 28, 22)
        box.setSpacing(14)
        self.label = QLabel(text)
        box.addWidget(self.label)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedWidth(280)
        box.addWidget(self.bar)
        if cancel:
            self.button = Button(T_("Vazgeç"))
            self.button.clicked.connect(self.reject)
            box.addWidget(self.button, 0, Qt.AlignmentFlag.AlignRight)

    def show_progress(self, done: int, total: int) -> None:
        self.bar.setRange(0, total)
        self.bar.setValue(done)
        self.label.setText(f"{self._text}  {done + 1} / {total}")

    def reject(self) -> None:  # pencere, iş gerçekten bitince kapanır
        if self._cancel:
            self.button.setEnabled(False)
            self.label.setText(T_("Durduruluyor…"))
            self._cancel()


def run_busy(parent, text: str, fn: Callable, progress: bool = False):
    """İşi arka planda çalıştırır; uzarsa ilerleme penceresi gösterir. Hata aynen yükselir.

    `progress=True` ise `fn(rapor)` çağrılır, pencere sayfa sayısını ve Vazgeç düğmesini
    gösterir; vazgeçilirse InterruptedError yükselir.
    """
    job = _Job(fn, progress)
    loop = QEventLoop()
    job.finished.connect(loop.quit)
    busy = _Busy(parent, text, job.requestInterruption if progress else None)
    job.progress.connect(busy.show_progress)
    timer = QTimer(singleShot=True)
    timer.timeout.connect(busy.show)
    window = parent.window() if parent else None
    if window:
        window.setProperty("busy", True)
    job.start()
    if progress:
        busy.show()
    else:
        timer.start(300)
    # Kısa işlerde kullanıcı girdisi kuyrukta bekler, böylece araya tıklama giremez.
    if not job.isFinished():
        loop.exec(QEventLoop.ProcessEventsFlag.AllEvents if progress
                  else QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
    job.wait()
    timer.stop()
    busy.hide()
    busy.deleteLater()
    if window:
        window.setProperty("busy", False)
    if job.error:
        raise job.error
    return job.value


def ask_range(parent, count: int) -> Optional[list[int]]:
    dialog = Dialog(parent, T_("Sayfa Aralığı"), "pages", T_("Hangi sayfalar? Belge {0} sayfa.").format(count))
    edit = QLineEdit(placeholderText=T_("örnek: 1-3, 5"))
    edit.setAccessibleName(T_("Sayfa aralığı"))
    dialog.body.addWidget(edit)
    dialog.add_button(T_("Vazgeç"), None)
    ok = dialog.add_button(T_("Tamam"), True, "BrandButton", True)
    ok.setEnabled(False)
    edit.textChanged.connect(lambda t: ok.setEnabled(parse_ranges(t, count) is not None))
    edit.setFocus()
    dialog.exec()
    return parse_ranges(edit.text(), count) if dialog.choice else None
