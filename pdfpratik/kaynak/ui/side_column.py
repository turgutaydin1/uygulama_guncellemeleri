"""Okuma ekranının solundaki sütun: her satırda tek işlev, her grup kendi çerçevesinde."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from core.menu_order import arranged
from ui import icons
from ui.theme import theme

WIDTH = 214
ROW, ROW_TIGHT = 31, 24  # satır yüksekliği: ferah, pencere kısaysa sıkı


class SideRow(QPushButton):
    """Simgesi ve tam adıyla tek işlev."""

    def __init__(self, icon: str, text: str, tip: str = "", checkable: bool = True):
        super().__init__("  " + text.replace("&", "&&"))
        self._icon = icon
        self.setObjectName("SideRow")
        self.setAccessibleName(text)
        self.setToolTip(tip or text)
        self.setCheckable(checkable)
        self.setFixedHeight(ROW)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIconSize(QSize(25, 25))
        theme.changed.connect(self._refresh)
        self._refresh()

    def _refresh(self) -> None:
        self.setIcon(icons.icon(self._icon, 25))


class SideCard(QFrame):
    def __init__(self, title: str, key: str = ""):
        super().__init__()
        self.key = key
        self.rows: dict[str, QWidget] = {}  # yeri değişebilen satırlar, ilk sırasıyla
        self.order: list[str] = []
        self.setObjectName("SideCard")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(5, 4, 5, 3)
        self.box.setSpacing(0)
        self.title = QLabel(title, objectName="SideTitle")
        self.box.addWidget(self.title)

    def add(self, widget: QWidget, key: str) -> QWidget:
        self.box.addWidget(widget)
        self.rows[key] = widget
        self.order.append(key)
        return widget

    def arrange(self, saved) -> None:
        self.order = arranged(list(self.rows), saved)
        for widget in self.rows.values():
            self.box.removeWidget(widget)
        for key in self.order:
            self.box.addWidget(self.rows[key])


class SideColumn(QScrollArea):
    """Kartları alt alta dizer; pencere kısaysa kayar."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SideColumn")
        self.cards: dict[str, SideCard] = {}
        self.order: list[str] = []
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget(objectName="SideInner")
        self.box = QVBoxLayout(inner)
        self.box.setContentsMargins(8, 5, 6, 5)
        self.box.setSpacing(5)
        self.box.addStretch(1)
        self.setWidget(inner)
        self.setFixedWidth(WIDTH)
        inner.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.LayoutRequest:
            self._fit()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        """Satırlar yer varsa ferah durur; hepsi sığmıyorsa kaydırmak gerekmesin diye sıkışır."""
        inner = self.widget()
        rows = [r for r in inner.findChildren(SideRow) if r.isVisibleTo(inner)]
        if not rows:
            return
        rest = self.box.sizeHint().height() - sum(r.height() for r in rows)
        height = max(ROW_TIGHT, min(ROW, (self.height() - rest) // len(rows)))
        for row in rows:
            if row.height() != height:
                row.setFixedHeight(height)
                row.setIconSize(QSize(min(25, height - 2), min(25, height - 2)))

    def add(self, card: SideCard) -> None:
        self.box.insertWidget(self.box.count() - 1, card)
        self.cards[card.key] = card
        self.order.append(card.key)

    def put(self, card: SideCard, on: bool) -> None:
        """Yeri değişebilen kartı sütunun başına koyar veya sütundan çıkarır."""
        if on and card.key not in self.cards:
            self.cards = {card.key: card, **self.cards}
        elif not on and self.cards.pop(card.key, None):
            self.box.removeWidget(card)

    def arrange(self, menus: dict) -> None:
        """Kartların ve içlerindeki satırların sırası. `menus`: ayarlardaki düzen."""
        self.order = arranged(list(self.cards), menus.get("side"))
        for card in self.cards.values():
            self.box.removeWidget(card)
            card.arrange(menus.get(f"side:{card.key}"))
        for n, key in enumerate(self.order):
            self.box.insertWidget(n, self.cards[key])
