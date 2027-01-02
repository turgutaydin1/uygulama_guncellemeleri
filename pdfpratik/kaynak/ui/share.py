"""Paylaş düğmeleri: üst menü, kaydedildi penceresi ve sağ tık menüsü için ortak."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QWidget

from shiboken6 import isValid

from core import share
from core.config import ICONS_DIR
from core.share import BY_KEY, TARGETS, Target
from ui import icons
from ui.paste_card import PasteCard
from ui.widgets import Dialog, ask, show_error
from core.lang import T_

_card: PasteCard | None = None  # aynı anda tek kart durur


@lru_cache(maxsize=16)
def _own(key: str) -> QPixmap | None:
    """Kurulu uygulamanın simgesi ya da assets/icons/paylas klasörüne konmuş resim."""
    for ext in ("png", "svg", "ico"):
        path = ICONS_DIR / "paylas" / f"{key}.{ext}"
        if path.exists():
            pixmap = QIcon(str(path)).pixmap(QSize(64, 64))
            if not pixmap.isNull():
                return pixmap
    image = share.app_icon(BY_KEY[key]) if BY_KEY[key].protocol else None
    return QPixmap.fromImage(image) if image else None


def target_icon(target: Target, size: int = 20) -> QIcon:
    pixmap = _own(target.key)
    return QIcon(pixmap) if pixmap else icons.icon(target.icon, size)


def send(parent, key: str, paths, notify=None) -> bool:
    """Paylaşımı başlatır. Dosyayı kendisi alamayan uygulamalarda yardımcı kartı açar."""
    global _card
    target = BY_KEY[key]
    try:
        if share.too_big(key, paths) and ask(
                parent, T_("Dosya 25 MB'tan büyük, e-posta hizmetleri genellikle kabul etmez. Önce Sıkıştır ile küçültebilirsin."),
                [(T_("Vazgeç"), None, "PlainButton"), (T_("Yine de Devam Et"), True, "PrimaryButton")], "warning") is None:
            return False
        pasted = share.send(key, paths)
    except (share.ShareError, OSError) as exc:
        show_error(parent, str(exc))
        return False
    if pasted:
        if _card is not None and isValid(_card):
            _card.close()
        _card = PasteCard(key, target.name, [Path(p) for p in paths])
        _card.show()
    if notify:
        if pasted:
            notify(T_("{0} açılıyor. Kişiyi seç, sonra karttaki Dosyayı Ekle'ye bas.").format(target.name))
        elif key == "copy":
            notify(T_("Dosya kopyalandı. İstediğin yere Ctrl+V ile yapıştır."))
    return True


class ShareRow(QWidget):
    """Yan yana simgeli paylaşma düğmeleri."""

    def __init__(self, paths, parent=None, done=None):
        super().__init__(parent)
        self.paths = list(paths)
        self.note = QLabel("", objectName="Sub")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.buttons = {}
        for target in TARGETS:
            if target.key == "windows" and len(self.paths) > 1:
                continue
            button = QToolButton(objectName="ShareButton")
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setIcon(target_icon(target, 28))
            button.setIconSize(QSize(28, 28))
            button.setText({"windows": "Windows", "copy": T_("Kopyala")}.get(target.key, target.name))
            button.setToolTip(target.name)
            button.setAccessibleName(T_("Paylaş: {0}").format(target.name))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedSize(76, 62)
            button.clicked.connect(lambda _=False, k=target.key: self._send(k, done))
            row.addWidget(button)
            self.buttons[target.key] = button
        row.addStretch(1)
        self.wide = len(self.buttons) * 82 + 110  # pencerenin en az genişliği

    def _send(self, key: str, done) -> None:
        if send(self.window(), key, self.paths, self.note.setText) and done and key != "copy":
            done()


class ShareDialog(Dialog):
    """Dosyayı açmadan paylaşma penceresi."""

    def __init__(self, parent, paths):
        super().__init__(parent, T_("Paylaş"), "share")
        paths = [Path(p) for p in paths]
        title = f"“{paths[0].name}”" if len(paths) == 1 else T_("{0} dosya").format(len(paths))
        head = QLabel(T_("{0} nasıl paylaşılsın?").format(title), objectName="Section", textFormat=Qt.TextFormat.PlainText)
        head.setWordWrap(True)
        self.body.addWidget(head)
        self.row = ShareRow(paths, done=self.accept)
        self.setMinimumWidth(self.row.wide)
        self.body.addWidget(self.row)
        self.body.addWidget(self.row.note)
        self.add_button(T_("Kapat"), None)


