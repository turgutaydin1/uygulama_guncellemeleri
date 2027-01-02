"""Kullanım Kılavuzu penceresi: solda konular ve arama, sağda resimli anlatım."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QScrollArea,
                               QTextBrowser, QVBoxLayout, QWidget)

from core.config import ASSETS_DIR
from core.guide import BY_KEY, TOPICS, Topic, text_of
from core.search import tr_lower
from core.version import APP_NAME
from ui import icons
from ui.theme import theme
from core.lang import T_, current

IMAGES = ASSETS_DIR / "guide"


def picture_path(name: str):
    """Türkçede Türkçe, öteki dillerde İngilizce resim."""
    english = IMAGES / "en" / f"{name}.png"
    return english if current().code != "tr" and english.exists() else IMAGES / f"{name}.png"


def page_html(topic: Topic, width: int) -> str:
    brand, action, sub, line = (theme.hex(k) for k in ("brand", "action", "sub", "line"))
    out = [f'<h2 style="margin-bottom:4px">{escape(topic.title)}</h2>',
           f'<p style="color:{sub}; margin-top:0px">{escape(topic.what)}</p>']
    picture = picture_path(topic.image)
    if topic.image and picture.exists():
        size = QImage(str(picture)).size() / 2  # resimler iki kat çözünürlüktedir
        shown = min(width, size.width())
        out.append(T_("<p><a href=\"resim:{0}\"><img src=\"{1}\" width=\"{2}\" height=\"{3}\"></a><br><span style=\"color:{4}; font-size:12px\">Büyütmek için resme tıkla.</span></p>").format(topic.image, picture.as_uri(), shown, round(size.height() * shown / max(1, size.width())), sub))
    if topic.marks:
        out.append('<h3>' + T_("Resimdeki numaralar") + '</h3><table cellspacing="0" cellpadding="5">')
        out += [f'<tr><td width="30" align="center" valign="top"><b style="color:{action}">{n}</b></td>'
                f'<td>{escape(text)}</td></tr>' for n, text in enumerate(topic.marks, 1)]
        out.append("</table>")
    if topic.steps:
        out.append(T_("<h3>Nasıl yapılır?</h3><ol>") + "".join(f'<li style="margin-bottom:6px">{escape(s)}</li>'
                                                          for s in topic.steps) + "</ol>")
    if topic.table:
        out.append('<table cellspacing="0" cellpadding="7">')
        out += [f'<tr><td valign="top" style="border-bottom:1px solid {line}"><b style="color:{brand}">{escape(a)}</b></td>'
                f'<td style="border-bottom:1px solid {line}">{escape(b)}</td></tr>' for a, b in topic.table]
        out.append("</table>")
    if topic.notes:
        out.append("<h3>" + T_("Bilmen iyi olur") + "</h3><ul>" + "".join(f'<li style="margin-bottom:6px">{escape(s)}</li>'
                                                           for s in topic.notes) + "</ul>")
    return "".join(out)


class GuideView(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Window)
        self.setWindowTitle(T_("Kullanım Kılavuzu - {0}").format(APP_NAME))
        self.setMinimumSize(820, 560)
        self.resize(1180, 800)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 14, 14, 14)
        row.setSpacing(12)
        left = QVBoxLayout()
        self.search = QLineEdit(placeholderText=T_("Kılavuzda ara: imza, küçült, parola…"))
        self.search.setAccessibleName(T_("Kılavuzda ara"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        left.addWidget(self.search)
        self.list = QListWidget(objectName="GuideList")
        self.list.setAccessibleName(T_("Konular"))
        self.list.setIconSize(icons.qsize(20))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for topic in TOPICS:
            item = QListWidgetItem(icons.icon(topic.icon, 20), topic.title)
            item.setData(Qt.ItemDataRole.UserRole, topic.key)
            item.setToolTip(topic.title)
            self.list.addItem(item)
        self.list.currentItemChanged.connect(self._show)
        left.addWidget(self.list, 1)
        self.empty = QLabel(T_("Bu kelimeyle bir konu bulunamadı."), objectName="Sub")
        self.empty.hide()
        left.addWidget(self.empty)
        side = QWidget()
        side.setLayout(left)
        side.setFixedWidth(340)
        left.setContentsMargins(0, 0, 0, 0)
        row.addWidget(side)
        self.page = QTextBrowser(objectName="GuidePage")
        self.page.setOpenLinks(False)
        self.page.anchorClicked.connect(lambda url: self._enlarge(url.path() or url.toString().split(":", 1)[-1]))
        row.addWidget(self.page, 1)
        self._late = QTimer(self, singleShot=True, interval=120)
        self._late.timeout.connect(lambda: self._show(keep=True))
        theme.changed.connect(self._recolor)
        self.list.setCurrentRow(0)

    def open_topic(self, key: str) -> None:
        if key in BY_KEY:
            self.search.clear()
            self.list.setCurrentRow([t.key for t in TOPICS].index(key))

    def _recolor(self) -> None:
        for n, topic in enumerate(TOPICS):
            self.list.item(n).setIcon(icons.icon(topic.icon, 20))
        self._show(keep=True)

    def _show(self, *_, keep: bool = False) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        at = self.page.verticalScrollBar().value() if keep else 0
        self.page.setHtml(page_html(BY_KEY[item.data(Qt.ItemDataRole.UserRole)], max(320, self.page.viewport().width() - 40)))
        self.page.verticalScrollBar().setValue(at)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._late.start()

    def _filter(self, text: str) -> None:
        words = tr_lower(text).split()
        first = None
        for n, topic in enumerate(TOPICS):
            body = tr_lower(text_of(topic))
            fits = all(w in body for w in words)
            self.list.item(n).setHidden(not fits)
            if fits and (first is None or words and all(w in tr_lower(topic.title) for w in words)
                         and not all(w in tr_lower(TOPICS[first].title) for w in words)):
                first = n
        self.empty.setVisible(first is None)
        if first is not None and words:
            self.list.setCurrentRow(first)

    def _enlarge(self, name: str) -> None:
        picture = QPixmap(str(picture_path(name)))
        if picture.isNull():
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(T_("Resim"))
        box = QVBoxLayout(dialog)
        box.setContentsMargins(0, 0, 0, 0)
        area = QScrollArea()
        label = QLabel()
        screen = self.screen().availableSize()
        picture.setDevicePixelRatio(1.4)
        label.setPixmap(picture)
        area.setWidget(label)
        box.addWidget(area)
        size = picture.deviceIndependentSize()
        dialog.resize(min(round(size.width()) + 6, screen.width() - 60), min(round(size.height()) + 6, screen.height() - 90))
        dialog.exec()
