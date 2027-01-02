"""Tema: QSS dosyalarını uygular, elle çizilen alanlara renkleri verir."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from core import settings
from core.config import STYLES_DIR, SVG_ICONS_DIR

COLORS = {
    "light": dict(bg="#FAF8F5", canvas="#EFECE6", card="#FFFFFF", brand="#0891B2",
                  action="#EA580C", text="#0F172A", sub="#475569", line="#E2DDD5", on_accent="#FFFFFF"),
    "dark": dict(bg="#111827", canvas="#0B0F19", card="#1E293B", brand="#22D3EE",
                 action="#FB923C", text="#F8FAFC", sub="#94A3B8", line="#334155", on_accent="#0F172A"),
}


class _Theme(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.name = "light"

    def color(self, key: str) -> QColor:
        return QColor(COLORS[self.name][key])

    def hex(self, key: str) -> str:
        return COLORS[self.name][key]

    def apply(self, name: str) -> None:
        self.name = name
        app = QApplication.instance()
        pal = QPalette()
        role = QPalette.ColorRole
        for r, key in ((role.Window, "bg"), (role.Base, "card"), (role.Button, "card"),
                       (role.WindowText, "text"), (role.Text, "text"), (role.ButtonText, "text"),
                       (role.Highlight, "brand"), (role.HighlightedText, "on_accent"),
                       (role.PlaceholderText, "sub"), (role.Link, "brand")):
            pal.setColor(r, self.color(key))
        app.setPalette(pal)
        qss = (STYLES_DIR / f"{name}.qss").read_text(encoding="utf-8")
        app.setStyleSheet(qss.replace("@SVG@", SVG_ICONS_DIR.as_posix()))
        self.changed.emit()

    def toggle(self) -> None:
        self.set("dark" if self.name == "light" else "light")

    def set(self, name: str) -> None:
        settings.set_theme(name)
        if name != self.name:
            self.apply(name)


theme = _Theme()
