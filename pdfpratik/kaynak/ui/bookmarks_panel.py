"""Sayfanın solundaki yer imleri paneli."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout)

from core import bookmarks
from core.pdf_document import PdfDocument
from ui.widgets import Button, IconButton
from core.lang import T_

WIDTH = 270
PLACE = Qt.ItemDataRole.UserRole


class BookmarksPanel(QFrame):
    closed = Signal()
    chosen = Signal(int, float)   # sayfa uid, sayfadaki yükseklik
    add_requested = Signal()

    def __init__(self, document: PdfDocument, parent=None):
        super().__init__(parent)
        self.setObjectName("SidePanel")
        self.document = document
        self._shown: list | None = None
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 8, 8, 10)
        box.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(QLabel(T_("Yer İmleri"), objectName="Section"), 1)
        close = IconButton("close", T_("Kapat"), 28, 15)
        close.clicked.connect(self.closed)
        head.addWidget(close)
        box.addLayout(head)
        self.add = Button(T_("Bu Sayfaya Yer İmi Ekle"), "plus", "BrandButton")
        self.add.clicked.connect(self.add_requested)
        box.addWidget(self.add)
        self.tree = QTreeWidget()
        self.tree.setObjectName("Bookmarks")
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(1)
        self.tree.setIndentation(16)
        self.tree.setAccessibleName(T_("Yer imleri"))
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed)
        self.tree.itemClicked.connect(self._go)
        self.tree.itemActivated.connect(self._go)
        self.tree.currentItemChanged.connect(lambda *_: self._sync())
        self.tree.itemChanged.connect(self._renamed)
        box.addWidget(self.tree, 1)
        self.empty = QLabel(T_("Bu belgede yer imi yok. Yer imi, uzun belgede bir bölüme tek tıkla gitmeni sağlar."),
                            objectName="Sub")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop)
        box.addWidget(self.empty, 1)
        row = QHBoxLayout()
        self.rename = Button(T_("Adını Değiştir"), "text-edit")
        self.rename.clicked.connect(self.edit_current)
        self.remove = Button(T_("Sil"), "trash")
        self.remove.clicked.connect(self._remove)
        row.addWidget(self.rename, 1)
        row.addWidget(self.remove)
        box.addLayout(row)
        document.pages_changed.connect(self.refresh)
        self.refresh()

    def set_locked(self, locked: bool) -> None:
        for button in (self.add, self.rename, self.remove):
            button.setVisible(not locked)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers if locked
                                  else QAbstractItemView.EditTrigger.EditKeyPressed)

    def refresh(self) -> None:
        entries = [(ref.uid, k, mark, n) for n, ref in enumerate(self.document.pages, 1)
                   for k, mark in enumerate(bookmarks.marks_of(ref))]
        if entries == self._shown:
            return
        current = self.tree.currentItem().data(0, PLACE)[:2] if self.tree.currentItem() else None
        folded = {i.data(0, PLACE)[:2] for i in self._items() if i.childCount() and not i.isExpanded()}
        self._shown = entries
        self.tree.blockSignals(True)
        self.tree.clear()
        parents: list[tuple[int, QTreeWidgetItem]] = []
        for uid, k, mark, number in entries:
            while parents and parents[-1][0] >= mark.level:
                parents.pop()
            item = QTreeWidgetItem(parents[-1][1] if parents else self.tree.invisibleRootItem(), [mark.title])
            item.setData(0, PLACE, (uid, k, mark.y))
            item.setToolTip(0, T_("{0}\nSayfa {1}").format(mark.title, number))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            item.setSizeHint(0, QSize(0, 30))
            parents.append((mark.level, item))
        for item in self._items():
            item.setExpanded(item.data(0, PLACE)[:2] not in folded)
            if item.data(0, PLACE)[:2] == current:
                self.tree.setCurrentItem(item)
        self.tree.blockSignals(False)
        self.tree.setVisible(bool(entries))
        self.empty.setVisible(not entries)
        self._sync()

    def _items(self) -> list[QTreeWidgetItem]:
        found, queue = [], [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while queue:
            item = queue.pop(0)
            found.append(item)
            queue += [item.child(i) for i in range(item.childCount())]
        return found

    def select(self, uid: int, k: int) -> None:
        for item in self._items():
            if item.data(0, PLACE)[:2] == (uid, k):
                self.tree.setCurrentItem(item)
                self.tree.scrollToItem(item)

    def edit_current(self) -> None:
        if self.tree.currentItem():
            self.tree.editItem(self.tree.currentItem(), 0)

    def _sync(self) -> None:
        on = self.tree.currentItem() is not None
        self.rename.setEnabled(on)
        self.remove.setEnabled(on)

    def _go(self, item: QTreeWidgetItem) -> None:
        uid, _, y = item.data(0, PLACE)
        self.chosen.emit(uid, y)

    def _renamed(self, item: QTreeWidgetItem) -> None:
        uid, k, _ = item.data(0, PLACE)
        title = item.text(0).strip()
        if title:
            bookmarks.rename(self.document, uid, k, title)
        self._shown = None  # boş bırakılan ad eski haline dönsün
        self.refresh()

    def _remove(self) -> None:
        item = self.tree.currentItem()
        if item:
            uid, k, _ = item.data(0, PLACE)
            bookmarks.remove(self.document, uid, k)
