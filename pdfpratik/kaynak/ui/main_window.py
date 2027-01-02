"""Ana pencere: sekmeler, üst şerit ve ekranlar arası geçiş."""
from __future__ import annotations

import io
import os
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QPoint, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QMenu,
                               QSizePolicy, QStackedWidget, QTabBar, QVBoxLayout, QWidget)

from core import areas, form_maker, forms, placer, redactor, security, settings, share
from core.recovery import Recovery, left_behind
from core.blank import make as make_blank
from core.config import FROZEN, PORTABLE, UPDATES_ON
from core.tips import key_for_tool
from core.pdf_document import (ALL_EXTS, IMAGE_EXTS, MUPDF_LOCK, PDF_EXTS, PageRef, PasswordRequired, PdfDocument, PdfError,
                               Preview, Source, atomic_target, load_source, pdf_bytes, unique_path,
                               write_pdf)
from core.backdrop import closed
from core.editor_engine import ImageEdit, Mapper, PageText, region_source
from core.menu_order import arranged, moved
from core.picture import prepare
from core.placing import behind, image_at, same_place, with_backdrop
from core.replacer import edits_for, read_scans, unread
from core.resize import equalize, pictures, with_info
from core.exporter import FORMATS, export, image_targets, resolve_target
from core.ocr import is_scanned, looks_scanned, recognize
from core.stamp import apply as stamp_pages, closed_pages
from core.renderer import RenderService, clamp_width, render
from core.updater import UpdateCheck, sweep
from core.version import APP_NAME
from ui import icons
from ui.about_dialog import AboutDialog, UpdateDialog
from ui.area_dialog import AreaDialog
from ui.arrange import ArrangeBar, Row, Surface
from ui.batch_dialog import BatchDialog
from ui.blank_dialog import BlankDialog
from ui.convert_dialog import ConvertDialog, ResultDialog
from ui.compare_view import CompareView
from ui.compress_panel import CompressPanel, size_text
from ui.guide_view import GuideView
from ui.home_page import HomePage
from ui.page_desk import PageDesk, dropped_paths
from ui.printing import PrintDialog
from ui.info_dialog import EqualDialog, InfoDialog
from ui.reader_view import ReaderView
from ui.place_dialog import SpreadDialog
from ui.replace_dialog import ReplaceDialog
from ui.seal_dialog import SealDialog
from ui.scan_dialog import ScanDialog
from ui.security_dialog import SecurityDialog
from ui.settings_dialog import SettingsDialog
from ui.share import ShareDialog, send as send_file, target_icon
from ui.split_dialog import SplitDialog
from ui.stamp_dialog import StampDialog
from ui.support_dialog import SupportDialog
from ui.theme import theme
from ui.tips import TipCard
from ui.widgets import (BigButton, RowButton, Button, IconButton, IconLabel, Toast, ask, ask_password, ask_range, run_busy, separator,
                        show_error, show_saved)
from core.lang import T_

OPEN_FILTER = T_("PDF, Word, Excel, PowerPoint, Resim, Metin") + " (" + " ".join(f"*{e}" for e in sorted(ALL_EXTS)) + ")"


class DocumentView(QStackedWidget):
    def __init__(self, document: PdfDocument, renderer: RenderService, parent=None):
        super().__init__(parent)
        self.document = document
        self.mode = "read"
        self.reader = ReaderView(document, renderer)
        self.desk = PageDesk(document, renderer)
        self.addWidget(self.reader)
        self.addWidget(self.desk)

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.reader.set_editing(mode == "annotate")
        if mode in ("read", "annotate"):
            self.setCurrentWidget(self.reader)
            self.reader.canvas.setFocus()
        else:
            if self.currentWidget() is self.reader:
                pages = self.document.pages
                self.desk.canvas.select_current(pages[min(self.reader.canvas.current_page(), len(pages) - 1)].uid)
            self.desk.set_mode(mode)
            self.setCurrentWidget(self.desk)
            canvas = self.desk.canvas
            first = min((self.document.index_of(u) for u in canvas.selected), default=-1)
            QTimer.singleShot(0, canvas, lambda: canvas.reveal(first) if 0 <= first < len(self.document.pages) else None)
            self.desk.canvas.setFocus()


class PreviewBar(QFrame):
    """Yeni sekmede gösterilen işlem sonucunun üstünde: ne yapıldı ve nasıl kaydedilsin."""

    def __init__(self):
        super().__init__(objectName="PreviewBar")
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 8, 12, 8)
        row.setSpacing(8)
        row.addWidget(IconLabel("read", 22))
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.text, self.warning = QLabel(), QLabel(objectName="Warning")
        for label in (self.text, self.warning):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            texts.addWidget(label)
        row.addLayout(texts, 1)
        self.discard = Button(T_("Vazgeç"))
        self.overwrite = Button(T_("Üzerine Kaydet"), "save")
        self.save_as = Button(T_("Farklı Kaydet"), "save-as", "PrimaryButton")
        self.switch = Button("", "blackout")
        self.save_all = Button("", "batch", "PrimaryButton")
        for button in (self.switch, self.discard, self.overwrite, self.save_as, self.save_all):
            row.addWidget(button)
        self.hide()

    def show_preview(self, preview: Preview | None, untouched: bool = False, others: int = 1) -> None:
        self.setVisible(preview is not None)
        if preview:
            self.save_all.setVisible(others > 1)
            self.save_all.setText(T_(" {0} Dosyayı da Kaydet…").format(others))
            gap = "" if preview.text.endswith("\n") else " "
            self.text.setText(T_("{0}{1}Henüz kaydedilmedi; beğenirsen kaydet.").format(preview.text, gap))
            self.warning.setText(preview.warning)
            self.warning.setVisible(bool(preview.warning))
            self.overwrite.setVisible(preview.origin is not None)
            self.switch.setText(f" {preview.switch_text}")
            self.switch.setVisible(preview.switch is not None and untouched)  # üstünde çalışıldıysa emek kaybolmasın
            if preview.origin:
                self.overwrite.setToolTip(T_("“{0}” dosyasının yerine yazar").format(preview.origin.name))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QApplication.windowIcon())
        self.setMinimumSize(1080, 640)
        self.resize(1280, 820)
        self.setAcceptDrops(True)
        self.renderer = RenderService(self)
        self.views: list[DocumentView] = []
        self._full_from: tuple | None = None
        self.recovery = Recovery(self) if settings.recovery_on() else None

        root = QWidget()
        self.setCentralWidget(root)
        box = QVBoxLayout(root)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.convert_menu = self._menu(
            ("word", "Word (.docx)", None, lambda: self._convert("docx")),
            ("excel", "Excel (.xlsx)", None, lambda: self._convert("xlsx")),
            ("image", T_("Resim (JPG / PNG)"), None, lambda: self._convert("jpg")),
            None,
            ("image", T_("İçindeki Resimleri Al"), None, self._take_pictures),
        )
        self.save_as_menu = self._menu(
            ("file", "PDF (.pdf)", None, lambda: self.save_as("pdf")),
            ("word", "Word (.docx)", None, lambda: self.save_as("docx")),
            ("excel", "Excel (.xlsx)", None, lambda: self.save_as("xlsx")),
            ("image", T_("Resim JPG (.jpg)"), None, lambda: self.save_as("jpg")),
            ("image", T_("Resim PNG (.png)"), None, lambda: self.save_as("png")),
        )
        self.top_bar = self._build_top_bar()
        box.addWidget(self.top_bar)
        box.addWidget(self._build_ribbon())
        self.preview_bar = PreviewBar()
        self.preview_bar.save_as.clicked.connect(lambda: self.save_as())
        self.preview_bar.overwrite.clicked.connect(self._overwrite)
        self.preview_bar.discard.clicked.connect(self._discard)
        self.preview_bar.save_all.clicked.connect(self._save_group)
        self.preview_bar.switch.clicked.connect(lambda: self.view.document.preview.switch())
        box.addWidget(self.preview_bar)
        self.arrange_bar = ArrangeBar()
        self.arrange_bar.hide()
        self.arrange_bar.reset.clicked.connect(lambda: self._show_menus({}))
        self.arrange_bar.cancel.clicked.connect(lambda: self.end_arranging(False))
        self.arrange_bar.save.clicked.connect(lambda: self.end_arranging(True))
        box.addWidget(self.arrange_bar)
        self._arranging: dict | None = None
        self.stack = QStackedWidget()
        box.addWidget(self.stack, 1)
        self.home = HomePage()
        self.home.support_clicked.connect(lambda: SupportDialog(self).exec())
        self.home.open_clicked.connect(self.open_dialog)
        self.home.function_clicked.connect(self._home_function)
        self.home.recent_clicked.connect(self._open_recent)
        self.stack.addWidget(self.home)
        self.toast = Toast(root)
        self.tip = TipCard(root)
        self.tip.detail.connect(self.show_guide)
        self.tip.left = lambda: self.view.reader.left_space() if self.view and self.view.mode in ("read", "annotate") else 0
        self.tip.under = lambda: self.view.reader.bottom_space() if self.view and self.view.mode in ("read", "annotate") else 0
        self.guide: GuideView | None = None

        QShortcut(QKeySequence("Ctrl+W"), self, self._close_current)
        QShortcut(QKeySequence("F1"), self, self.show_guide)
        QShortcut(QKeySequence("F11"), self, self._full_screen)
        QShortcut(QKeySequence("Ctrl+H"), self, lambda: self.view and self._replace_words(self.view))
        self._leave = Button(T_("Tam Ekrandan Çık (Esc)"), "close")
        self._leave.setParent(self)
        self._leave.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._leave.clicked.connect(self._full_screen)
        self._leave.hide()
        self._leave_key = QShortcut(QKeySequence("Esc"), self, self._full_screen, enabled=False)
        QShortcut(QKeySequence("Ctrl+F"), self, self._search)
        QShortcut(QKeySequence("Ctrl+Z"), self, self._undo)
        QShortcut(QKeySequence("Ctrl+Y"), self, self._redo)
        theme.changed.connect(self._theme_changed)
        self._theme_changed()
        self.show_home()
        self._update_check = None
        self.compare: CompareView | None = None
        sweep()
        share.sweep()
        if FROZEN and PORTABLE:
            placer.clean()
        if UPDATES_ON and (settings.check_updates() or not settings.update_asked()):
            QTimer.singleShot(3000, self, self._check_updates)

    # ------------------------------------------------------------- arayüz
    def _menu(self, *items) -> QMenu:
        menu = QMenu(self)
        for item in items:
            if item is None:
                menu.addSeparator()
                continue
            name, text, keys, fn = item
            action = QAction(text, self)
            action.setProperty("svg", name)
            if keys:
                action.setShortcut(QKeySequence(keys))
            action.triggered.connect(lambda _=False, f=fn: f())
            menu.addAction(action)
        return menu

    def _build_top_bar(self) -> QFrame:
        bar = QFrame(objectName="TopBar")
        bar.setFixedHeight(36)
        row = QHBoxLayout(bar)
        row.setContentsMargins(6, 0, 6, 0)
        row.setSpacing(2)
        self.home_button = IconButton("home", T_("Ana Sayfa"), 32, 20)
        self.home_button.setCheckable(True)
        self.home_button.clicked.connect(self.show_home)
        row.addWidget(self.home_button)
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setFixedHeight(36)
        self.tabs.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tabs.tabBarClicked.connect(self._tab_clicked)
        self.tabs.currentChanged.connect(self._tab_changed)
        row.addWidget(self.tabs)
        add = IconButton("plus", T_("Dosya aç (Ctrl+O)"), 30, 16)
        add.clicked.connect(self.open_dialog)
        row.addWidget(add)
        row.addStretch(1)
        self.theme_button = IconButton("moon", T_("Karanlık tema"), 32, 18)
        self.theme_button.clicked.connect(theme.toggle)
        self.help_menu = self._menu(
            ("guide", T_("Kullanım Kılavuzu (F1)"), None, self.show_guide),
            ("tip", T_("İpuçlarını Yeniden Göster"), None, self._tips_again),
            None,
            ("info", T_("Hakkında ve İletişim"), None, self._about),
        )
        self.help_button = Button(T_("Yardım"), "guide", "RibbonButton")
        self.help_button.setToolTip(T_("Yardım: kılavuz, ipuçları, iletişim"))
        self.help_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.help_button.clicked.connect(lambda: self.help_menu.popup(
            self.help_button.mapToGlobal(QPoint(self.help_button.width() - self.help_menu.sizeHint().width(), self.help_button.height()))))
        settings_button = IconButton("settings", T_("Ayarlar"), 32, 18)
        settings_button.clicked.connect(self._settings)
        self.marks_button = Button(T_("Yer İmleri"), "bookmark", "RibbonButton")
        self.marks_button.setToolTip(T_("Yer imlerini aç, kapat (Ctrl+B)"))
        self.marks_button.setCheckable(True)
        self.marks_button.clicked.connect(self._bookmarks)
        self.full_button = Button(T_("Tam Ekran"), "fullscreen", "RibbonButton")
        self.full_button.setToolTip(T_("Yalnızca sayfa görünür (F11). Esc ile çıkılır."))
        self.full_button.clicked.connect(self._full_screen)
        for button in (self.marks_button, self.full_button):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for w in (self.marks_button, self.full_button, self.help_button, self.theme_button, settings_button):
            row.addWidget(w)
        return bar

    def _build_ribbon(self) -> QFrame:
        """Bütün işlevler tek sırada, tam adlarıyla. Hiçbiri başka bir menünün içinde saklı değildir."""
        self.ribbon = QFrame(objectName="Ribbon")
        self.ribbon.setFixedHeight(80)
        row = QHBoxLayout(self.ribbon)
        row.setContentsMargins(8, 0, 10, 0)
        row.setSpacing(1)
        self.file_menu = self._menu(
            ("open", T_("Aç…"), "Ctrl+O", self.open_dialog),
            ("new-pdf", T_("Boş PDF Oluştur…"), "Ctrl+N", self._new_blank),
            ("save", T_("Kaydet"), "Ctrl+S", lambda: self.save()),
            ("save-as", T_("Farklı Kaydet…"), "Ctrl+Shift+S", lambda: self.save_as()),
            ("print", T_("Yazdır…"), "Ctrl+P", self._print),
            ("info", T_("Belge Bilgileri…"), None, self._info),
            None,
            ("undo", T_("Geri Al"), None, self._undo),
            ("redo", T_("Yinele"), None, self._redo),
        )
        self.addActions(self.file_menu.actions())  # kısayollar menü kapalıyken de çalışsın
        self.share_menu = QMenu(self)
        for target in share.TARGETS:
            action = QAction(target.name, self)
            action.setData(target.key)
            action.triggered.connect(lambda _=False, k=target.key: self._share(k))
            self.share_menu.addAction(action)
        self.share_menu.aboutToShow.connect(self._share_icons)
        self.mode_buttons: dict[str, BigButton] = {}
        self.big: dict[str, BigButton] = {}

        def add(key: str, text: str, icon: str, run=None, tip: str = "", menu=None, mode: str = "", primary=False) -> None:
            button = BigButton(text, icon, tip, menu, primary)
            if mode:
                button.setCheckable(True)
                button.clicked.connect(lambda _=False, m=mode: self.set_mode(m))
                self.mode_buttons[mode] = button
            elif run:
                button.clicked.connect(lambda _=False: run())
            self.big[key] = button
            place(key, button)

        def place(key: str, widget: QWidget) -> None:
            self._top[key] = widget

        def line() -> None:
            holder = QWidget()
            holder.setFixedSize(7, 70)  # şeridin alt çizgisini örtmesin
            box = QHBoxLayout(holder)
            box.setContentsMargins(3, 0, 3, 0)
            box.addWidget(separator(44))
            place(f"line-{sum(k.startswith('line-') for k in self._top) + 1}", holder)

        self._top: dict[str, QWidget] = {}  # üst menünün parçaları, ilk sırasıyla
        add("file", T_("Dosya"), "file", menu=self.file_menu)
        add("blank", T_("Boş PDF\nOluştur"), "new-pdf", self._new_blank, T_("Boş PDF Oluştur (Ctrl+N)"))
        add("read", T_("Oku"), "read", mode="read")
        line()
        place("pages", self._page_group())
        line()
        add("annotate", T_("Düzenle &\nİşaretle"), "annotate", mode="annotate", tip=T_("Düzenle & İşaretle: yazı, vurgu, şekil, not"))
        line()
        add("convert", T_("Dönüştür"), "convert", menu=self.convert_menu)
        add("compare", T_("İki PDF\nKarşılaştır"), "compare", self._compare)
        add("everywhere", T_("Simge / Alan\nKapat"), "everywhere", self._pick_area, T_("Simge veya Alan Kapat: bütün sayfalarda"))
        add("form", T_("Form\nDoldur"), "form", self._fill_form)
        add("stamp", T_("Filigran ve\nNumara"), "watermark", self._stamp, T_("Filigran ve Sayfa Numarası"))
        add("clean", T_("Derin\nTemizlik"), "sanitize", lambda: self._security("clean"), T_("Derin Temizlik: gizli verileri sil"))
        line()
        add("redact", T_("Toplu\nKarartma"), "redact", lambda: self._security("redact"), T_("Toplu Karartma: kişisel bilgileri sil"))
        add("batch", T_("Toplu\nİşlem"), "batch", self._batch, T_("Toplu İşlem: çok dosyaya aynı iş"))
        add("compress", T_("Sıkıştır"), "compress", self._compress)
        add("sign", T_("İmzala"), "sign", self._sign)
        add("ocr", T_("Taranmışı\nMetne Çevir"), "ocr", self._ocr,
            T_("Taranmışı Metne Çevir (OCR): resimdeki yazıları tanır, seçilebilir ve aranabilir yapar"))
        line()
        add("lock", T_("Şifrele /\nKilit Aç"), "lock", lambda: self._security("encrypt"))
        line()
        add("scan", T_("Tarayıcıdan\nAl"), "scan", self._scan)
        gap = QWidget()
        gap.setFixedHeight(70)
        gap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        place("gap", gap)
        add("undo", T_("Geri Al"), "undo", self._undo, T_("Geri Al (Ctrl+Z): son değişikliği geri alır"))
        add("revert", T_("Orijinale\nDön"), "revert", self._revert, T_("Orijinale Dön: bütün değişiklikleri kaldırır"))
        add("search", T_("Ara"), "search", self._search, T_("Ara (Ctrl+F)"))
        add("save-as", T_("Farklı\nKaydet"), "save-as", menu=self.save_as_menu)
        add("share", T_("Paylaş"), "share", tip=T_("Paylaş: WhatsApp, Gmail, Outlook, Telegram ve diğerleri"), menu=self.share_menu)
        add("save", T_("Kaydet"), "save", lambda: self.save(), T_("Kaydet (Ctrl+S)"), primary=True)
        self.convert_button, self.save_button = self.big["convert"], self.big["save"]
        self.undo_button = self.big["undo"]
        self._arrange_ribbon(settings.menus())
        return self.ribbon

    def _arrange_ribbon(self, menus: dict) -> None:
        """Düğmeleri kullanıcının sırasına dizer. Dosya hep başta, Kaydet hep sonda kalır."""
        row = self.ribbon.layout()
        middle = [k for k in self._top if k not in ("file", "save")]
        self._top_order = ["file", *arranged(middle, menus.get("top")), "save"]
        while row.count():
            row.takeAt(0)
        for key in self._top_order:
            if key == "save":
                row.addSpacing(3)
            row.addWidget(self._top[key], 1 if key == "gap" else 0)

        def plain(key: str) -> bool:
            return not key.startswith("line-")

        last = "gap"
        for n, key in enumerate(self._top_order):  # yan yana iki çizgi, başta veya boşluğun yanında çizgi kalmasın
            if plain(key):
                last = key
                continue
            after = next(k for k in self._top_order[n + 1:] if plain(k))
            shown = last not in ("gap", "") and after not in ("gap", "save")
            self._top[key].setVisible(shown)
            if shown:
                last = ""
        self._page_order = arranged(list(self._page_buttons), menus.get("pages"))
        while self._page_row.count():
            self._page_row.takeAt(0)
        for n, key in enumerate(self._page_order):
            if n:
                self._page_row.addWidget(self._page_lines[n - 1])
            self._page_row.addWidget(self._page_buttons[key])

    def _page_group(self) -> QWidget:
        """Sayfa Düzenle: üstte adı, altında işlevleri yan yana, hep görünür."""
        box = QWidget()
        box.setFixedHeight(70)  # şeridin alt çizgisini örtmesin
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        title = RowButton(T_("Sayfa Düzenle (Masaüstü Pratik Yöntem)"), "pages", T_("Sayfa Düzenle: sırala, döndür, sil, ayrı PDF yap"), 24, checkable=True)
        title.clicked.connect(lambda: self.set_mode("edit"))
        self.mode_buttons["edit"] = self.big["edit"] = title
        column.addWidget(title, 0, Qt.AlignmentFlag.AlignLeft)
        row = self._page_row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self._page_buttons: dict[str, RowButton] = {}
        self._page_lines = []
        for key, text, icon, run, tip in (
            ("page-merge", T_("Birleştir"), "merge", lambda: self.set_mode("merge"), T_("Birleştir: bu belgeye başka dosya ekle")),
            ("page-split", T_("Böl"), "split-files", self._split, T_("Böl: belgeyi birkaç dosyaya ayır")),
            ("page-duplicate", T_("Çoğalt"), "duplicate", lambda: self._page_job("duplicate"), ""),
            ("page-rotate", T_("Döndür"), "rotate", lambda: self._page_job("rotate"), ""),
            ("page-delete", T_("Sayfa Sil"), "trash", lambda: self._page_job("delete"), ""),
            ("page-sort", T_("Yeniden Sırala"), "move", lambda: self._page_job("sort"), ""),
        ):
            if self._page_buttons:
                self._page_lines.append(separator(20))
            button = RowButton(text, icon, tip, checkable=key == "page-merge")
            if key == "page-merge":  # birleştirme ekranı açıkken seçili görünür
                self.mode_buttons["merge"] = button
            button.clicked.connect(lambda _=False, r=run: r())
            self.big[key] = self._page_buttons[key] = button
        column.addLayout(row)
        return box

    def _page_job(self, job: str) -> None:
        """Okurken ekrandaki sayfaya, Sayfa Düzenle'de seçili sayfalara uygular. Sayfayı ayrıca seçtirmez."""
        view = self.view
        if not view:
            return
        document, reader, canvas = view.document, view.reader, view.desk.canvas
        if len(document.pages) < 2 and job in ("sort", "delete"):  # ekran değişmeden söylenir
            self.notify(T_("Bu belge tek sayfa, sıralanacak bir şey yok.") if job == "sort" else
                        T_("Bu belge tek sayfa, silinirse belge boş kalır."))
            return
        on_desk = view.mode in ("edit", "merge")
        if job == "sort":
            if not on_desk:
                self.set_mode("edit")
            if view.mode in ("edit", "merge"):  # belge korumalıysa izin verilmemiş olabilir
                self.notify(T_("Sayfayı tutup istediğin yere sürükle, sırası değişir."))
            return
        if not self._allowed(document, security.MODIFY):
            return
        reader.flush()
        current = document.pages[min(reader.canvas.current_page(), len(document.pages) - 1)].uid
        if not on_desk:
            uids = [current]
        elif canvas.selected:
            uids = canvas.selected_in_order()
        else:  # seçim bırakılmış: hangi sayfaya uygulanacağı görünsün
            canvas.select_current(current if document.index_of(canvas._anchor) < 0 else canvas._anchor)
            uids = canvas.selected_in_order()
            if job == "delete":
                self.notify(T_("Seçili görünen sayfa silinecek. Doğruysa düğmeye yeniden bas."))
                return
        at = document.index_of(uids[0])
        if job == "rotate":
            document.rotate(uids)
            if not on_desk:
                reader.canvas.show_page(at)  # boyu değişen sayfa ekranda kalsın
        elif job == "delete":
            self._delete_pages(document, uids)
            if not on_desk:
                reader.canvas.show_page(at)
        else:
            copies = document.duplicate(uids)
            if on_desk:
                canvas.set_selection(copies)
            else:
                self.notify(T_("Sayfa çoğaltıldı. Kopyası hemen arkasında."))

    def _theme_changed(self) -> None:
        dark = theme.name == "dark"
        self.theme_button.set_icon("sun" if dark else "moon", T_("Aydınlık tema") if dark else T_("Karanlık tema"))
        for menu in (self.file_menu, self.convert_menu, self.save_as_menu, self.help_menu):
            for action in menu.actions():
                if action.property("svg"):
                    action.setIcon(icons.icon(action.property("svg"), 18))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_ribbon()
        if self._full_from is not None:
            self._place_leave()
        if self.toast.isVisible():
            self.toast.reposition()
        self.tip.reposition()

    def _fit_ribbon(self) -> None:
        """Bütün adlar sığıyorsa hepsi yazılı durur; pencere dar ise sondan başlayarak yalnızca simgesi kalır."""
        for button in self.big.values():
            button.set_wide(True)
        for key in ("undo", "revert", "search", "scan", "blank", "batch", "compare", "clean", "file", "sign", "stamp", "form", "compress", "ocr", "lock",
                    "everywhere", "redact", "save-as", "convert", "share", "read", "annotate", "page-sort", "page-split", "page-merge", "page-duplicate",
                    "page-rotate", "page-delete", "edit", "save"):
            if self.ribbon.layout().sizeHint().width() <= self.width():
                return
            self.big[key].set_wide(False)

    def _show_tip(self) -> None:
        self.tip.show_tip(self.view.mode if self.view else "")

    def show_guide(self, topic: str = "") -> None:
        if self.guide is None:
            self.guide = GuideView()
            self.guide.setWindowIcon(self.windowIcon())
        self.guide.open_topic(topic)
        self.guide.show()
        self.guide.raise_()
        self.guide.activateWindow()

    def notify(self, text: str) -> None:
        self.toast.show_message(text)

    def _restart(self) -> None:
        """Dil değişikliği için programı kapatıp yeniden açar. Kaydedilmemiş iş varsa önce sorulur."""
        from core import relaunch
        if not self.close():
            return  # kullanıcı vazgeçti: eski dil sürer, ayar kayıtlı kalır
        relaunch.start()

    def _about(self) -> None:
        AboutDialog(self).exec()

    def _tips_again(self) -> None:
        settings.reset_tips()
        settings.set_tips(True)
        self._show_tip()
        self.notify(T_("İpuçları yeniden gösterilecek."))

    def _settings(self) -> None:
        dialog = SettingsDialog(self)
        dialog.exec()
        if dialog.restart:
            QTimer.singleShot(0, self, self._restart)
            return
        if dialog.wanted == "guide":
            QTimer.singleShot(0, self, self.show_guide)
        elif dialog.wanted == "about":
            QTimer.singleShot(0, self, self._about)
        elif dialog.wanted == "menus":
            QTimer.singleShot(0, self, self.start_arranging)
        for view in self.views:
            view.reader.place_view()
        self._show_tip()
        self.home.refresh_recent()

    # ------------------------------------------------------------- sekmeler
    @property
    def view(self) -> DocumentView | None:
        current = self.stack.currentWidget()
        return current if isinstance(current, DocumentView) else None

    def show_home(self) -> None:
        self.home.refresh_recent()
        self.stack.setCurrentWidget(self.home)
        self._sync()
        self._show_tip()

    def _tab_clicked(self, index: int) -> None:
        if 0 <= index < len(self.views) and self.stack.currentWidget() is not self.views[index]:
            self._show(self.views[index])

    # ------------------------------------------------------------- menü düzeni
    def start_arranging(self) -> None:
        """Menüleri Düzenle: üst ve sol menüdeki düğmeler sürüklenerek yer değiştirir."""
        if self._arranging:
            return
        own = None
        if not self.view:  # menüler belge açıkken görünür: geçici boş sayfa
            sample = PdfDocument(make_blank((595, 842)), title=T_("Örnek sayfa"))
            sample.mark_throwaway()
            own = self._add_document(sample, "annotate")
        view = self.view
        view.reader.flush()
        before = (view, view.mode, own, not self.preview_bar.isHidden())
        view.set_mode("annotate")
        view.reader.canvas.set_tool("select")
        self._sync()
        if own:
            own.reader._close_starter()  # örnek sayfaya bir şey eklenmez
        r = view.reader
        sleeping = [w for w in (self.top_bar, r.canvas, r.banner, r.starter, r.drawer, r.view_bar) if w and w.isEnabled()]
        sleeping += [k for k in self.findChildren(QShortcut) if k.isEnabled()]
        sleeping += [a for m in (self.file_menu, self.convert_menu, self.save_as_menu, self.share_menu) for a in m.actions() if a.isEnabled()]
        for thing in sleeping:
            thing.setEnabled(False)
        leave = QShortcut(QKeySequence("Esc"), self, lambda: self.end_arranging(False))
        column = view.reader.column
        surfaces = (Surface(self.ribbon, self._top_rows), Surface(column.widget(), lambda: self._side_rows(column), column))
        self._arranging = {"before": before, "sleeping": sleeping, "leave": leave, "surfaces": surfaces, "menus": dict(settings.menus())}
        for surface in surfaces:
            surface.moved.connect(self._move_button)
        self.preview_bar.hide()
        self.tip.hide()
        self.arrange_bar.show()
        self.arrange_bar.save.setFocus()

    def _top_rows(self) -> list[Row]:
        fixed = {k for k in self._top if k.startswith("line-")} | {"gap"}
        return [Row("pages", False, [(k, self._page_buttons[k]) for k in self._page_order]),
                Row("top", False, [(k, self._top[k]) for k in self._top_order if k not in ("file", "save")], fixed)]

    @staticmethod
    def _side_rows(column) -> list[Row]:
        cards = [column.cards[k] for k in column.order]
        return [*(Row(f"side:{c.key}", True, [(k, c.rows[k]) for k in c.order]) for c in cards),
                Row("side", True, [(c.key, c) for c in cards])]

    def _move_button(self, name: str, key: str, before: str | None) -> None:
        rows = (*self._top_rows(), *self._side_rows(self.view.reader.column))
        order = [k for k, _ in next(r for r in rows if r.name == name).items]
        self._show_menus({**self._arranging["menus"], name: moved(order, key, before)})

    def _show_menus(self, menus: dict) -> None:
        if self._arranging:
            self._arranging["menus"] = menus
        self._arrange_ribbon(menus)
        for view in self.views:
            view.reader.arrange(menus)
        self._fit_ribbon()
        for surface in self._arranging["surfaces"] if self._arranging else ():
            surface.raise_()
            surface.update()

    def end_arranging(self, keep: bool) -> None:
        if not self._arranging:
            return
        state, self._arranging = self._arranging, None
        if keep:
            settings.set_menus(state["menus"])
        for surface in state["surfaces"]:
            surface.hide()
            surface.deleteLater()
        state["leave"].setEnabled(False)
        state["leave"].deleteLater()
        for thing in state["sleeping"]:
            thing.setEnabled(True)
        self.arrange_bar.hide()
        self._show_menus(settings.menus())
        view, mode, own, strip = state["before"]
        self.preview_bar.setVisible(strip)
        if own in self.views:
            self.close_view(own)
        elif view in self.views:
            view.set_mode(mode)
        self._sync()
        if keep:
            self.notify(T_("Menü düzenin kaydedildi."))

    def _tab_changed(self, index: int) -> None:
        if 0 <= index < len(self.views) and self.view:
            self._show(self.views[index])

    def _show(self, view: DocumentView) -> None:
        self.stack.setCurrentWidget(view)
        self.tabs.setCurrentIndex(self.views.index(view))
        view.set_mode(view.mode)
        self._sync()
        self._show_tip()

    def _sync(self) -> None:
        view = self.view
        self.ribbon.setVisible(view is not None)
        for button in (self.marks_button, self.full_button):
            button.setVisible(view is not None)
        self.marks_button.setChecked(view is not None and view.mode in ("read", "annotate") and not view.reader.panel.isHidden())
        self.home_button.setChecked(view is None)
        self.preview_bar.show_preview(view.document.preview if view else None,
                                      view is not None and view.document.finished_bytes is not None,
                                      len(self._group(view.document)) if view else 1)
        if self._full_from:  # tam ekranda yalnızca sayfa görünür
            self.ribbon.hide()
            self.preview_bar.hide()
        self.tabs.setVisible(bool(self.views))
        if self.tabs.property("home") != (view is None):
            self.tabs.setProperty("home", view is None)  # Ana Sayfa'dayken sekme seçili görünmesin
            self.tabs.style().unpolish(self.tabs)
            self.tabs.style().polish(self.tabs)
        for action in self.file_menu.actions()[2:]:
            action.setEnabled(view is not None)
        for i, v in enumerate(self.views):
            title = v.document.title.replace("&", "&&")
            self.tabs.setTabText(i, ("• " if v.document.dirty else "") + title)
            close = self.tabs.tabButton(i, QTabBar.ButtonPosition.RightSide)
            if close:  # açık sekme turuncu; üstündeki çarpı görünsün
                close.set_mono("on_accent" if v is view else None)
                close.setProperty("onAccent", v is view)
                close.style().unpolish(close)
                close.style().polish(close)
            self.tabs.setTabToolTip(i, str(v.document.path or v.document.title))
        if view:
            for mode, button in self.mode_buttons.items():
                button.setChecked(mode == view.mode)
            self._fit_ribbon()
            self.undo_button.setEnabled(view.document.can_undo)
            self.big["revert"].setEnabled(view.document.changed)
            self.save_button.setEnabled(view.document.dirty)
            self.setWindowTitle(f"{view.document.title} - {APP_NAME}")
        else:
            self.setWindowTitle(APP_NAME)

    def _add_document(self, document: PdfDocument, mode: str) -> DocumentView:
        view = DocumentView(document, self.renderer)
        desk = view.desk
        document.state_changed.connect(self._sync)
        desk.canvas.rotate_requested.connect(lambda uids: document.rotate(uids))
        desk.canvas.delete_requested.connect(lambda uids: self._delete_pages(document, uids))
        desk.canvas.files_dropped.connect(lambda paths, gap: self._insert(view, paths, gap))
        desk.bar.rotate.connect(lambda: document.rotate(desk.canvas.selected_in_order()))
        desk.bar.delete.connect(lambda: self._delete_pages(document, desk.canvas.selected_in_order()))
        desk.new_pdf_requested.connect(lambda uids: self._new_from_selection(document, uids))
        desk.convert_requested.connect(lambda: self._convert())
        desk.add_files.connect(lambda: self._add_files(view))
        reader = view.reader
        reader.message.connect(self.notify)
        reader.side_changed.connect(self._side_changed)
        reader.ocr_requested.connect(self._ocr)
        reader.no_text.connect(self._no_text)
        reader.canvas.link_clicked.connect(lambda link: self._follow_link(view, link))
        reader.canvas.paste_wanted.connect(lambda: self._paste(view))
        reader.extra_picked.connect(lambda what: self._replace_words(view) if what == "swap" else self._seal(view))
        reader.spread_wanted.connect(lambda: self._spread(view))
        reader.back_wanted.connect(lambda: self._make_backdrop(view))
        reader.strength_wanted.connect(lambda value: self._fade_backdrop(view, value))
        desk.equalize_requested.connect(lambda: self._equalize(view))
        reader.starter_picked.connect(lambda what: self._start_page(view, what))
        desk.add_blank.connect(lambda: self._add_blank(view))
        desk.bar.duplicate.connect(lambda: desk.canvas.set_selection(document.duplicate(desk.canvas.selected_in_order())))
        reader.canvas.form.allowed = lambda: self._may_fill(document)
        reader.panel.set_locked(not all(p.source.permits(security.MODIFY) for p in document.pages))
        reader.canvas.may_copy = lambda: self._allowed(document, security.COPY)
        reader.crop_requested.connect(lambda scope: self._crop(view, scope))
        reader.export_requested.connect(lambda fmt: self._export_area(view, fmt))
        reader.copy_requested.connect(lambda kind: self._copy_area(view, kind))
        reader.everywhere_requested.connect(lambda: self._close_everywhere(view))
        reader.tool_changed.connect(lambda tool: self.tip.show_tip(key_for_tool(tool)))
        self.views.append(view)
        self.stack.addWidget(view)
        view.mode = mode
        index = self.tabs.addTab(document.title)
        close = IconButton("close", T_("Sekmeyi kapat (Ctrl+W)"), 22, 12)
        close.clicked.connect(lambda: self.close_view(view))
        self.tabs.setTabButton(index, QTabBar.ButtonPosition.RightSide, close)
        self._show(view)
        QTimer.singleShot(400, view, lambda: self._suggest(view))
        if self.recovery:
            self.recovery.watch(document)
        return view

    def _close_current(self) -> None:
        if self.view:
            self.close_view(self.view)

    def close_view(self, view: DocumentView) -> bool:
        document = view.document
        view.reader.flush()
        if document.dirty:
            self._show(view)
            choice = ask(self, T_("“{0}” içindeki değişiklikler kaydedilsin mi?").format(document.title),
                         [(T_("Vazgeç"), None, "PlainButton"), (T_("Kaydetme"), "drop", "PlainButton"),
                          (T_("Kaydet"), "save", "PrimaryButton")])
            if choice is None or (choice == "save" and not self.save(announce=False)):
                return False
        self._remember_page(view)
        index = self.views.index(view)
        was_current = self.view is view
        self.views.pop(index)
        view.reader.shutdown()
        if self.recovery:
            self.recovery.release(document)
        self.renderer.request(id(view.reader.canvas), [])
        self.renderer.request(id(view.desk.canvas), [])
        self.tabs.blockSignals(True)
        self.tabs.removeTab(index)
        self.tabs.blockSignals(False)
        self.stack.removeWidget(view)
        view.deleteLater()
        self.renderer.forget({p.face[0] for v in self.views for p in v.document.pages}
                             | (self.compare.sources() if self.compare else set()))
        if was_current and self.views:
            self._show(self.views[min(index, len(self.views) - 1)])
        elif was_current:
            self.show_home()
        else:
            self._sync()
        return True

    def closeEvent(self, event):
        if self.property("busy"):
            event.ignore()
            return
        self.end_arranging(False)
        for view in list(self.views):
            if not self.close_view(view):
                event.ignore()
                return
        if self.compare and not self.compare.close():
            event.ignore()
            return
        if self.guide:
            self.guide.close()
        if self.recovery:
            self.recovery.close()
        self.renderer.shutdown()
        event.accept()

    # ------------------------------------------------------------- dosya açma
    def _load(self, path) -> Source | None:
        password = None
        while True:
            try:
                return run_busy(self, T_("Dosya açılıyor…"), lambda: load_source(path, password))
            except PasswordRequired as exc:
                password = ask_password(self, Path(path).name, exc.wrong)
                if password is None:
                    return None
            except PdfError as exc:
                show_error(self, str(exc))
                return None

    def _supported(self, paths) -> list[str]:
        good, other = [], 0
        for path in paths:
            ext = os.path.splitext(path)[1].lower()
            if ext in ALL_EXTS:
                good.append(path)
            else:
                other += 1
        if other:
            self.notify(T_("Bu dosya türü desteklenmiyor. PDF, Word, Excel, PowerPoint, resim veya metin dosyası seç."))
        return good

    def open_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, T_("Dosya Aç"), self._folder(), OPEN_FILTER)
        self.open_many(paths)

    def open_many(self, paths) -> None:
        """Farklı türde birkaç dosya birden gelirse ne istendiğini sorar."""
        paths = self._supported(paths)
        if len(paths) > 1 and any(os.path.splitext(p)[1].lower() not in PDF_EXTS for p in paths):
            choice = ask(self, T_("{0} dosya seçtin. Nasıl açılsın?").format(len(paths)),
                         [(T_("Vazgeç"), None, "PlainButton"), (T_("Ayrı Ayrı Sekmelerde"), "apart", "PlainButton"),
                          (T_("Hepsi Tek PDF Olsun"), "one", "PrimaryButton")])
            if choice == "one":
                self.merge_paths(paths)
            if choice != "apart":
                return
        self.open_paths(paths)

    def _folder(self) -> str:
        view = self.view
        if view and view.document.path:
            return str(view.document.path.parent)
        recent = settings.recent_files()
        return os.path.dirname(recent[0]) if recent else str(Path.home())

    def open_paths(self, paths, mode: str = "read") -> None:
        self.end_arranging(False)
        for path in self._supported(paths):
            self._open_one(path, mode)

    def _open_one(self, path: str, mode: str) -> DocumentView | None:
        path = os.path.abspath(path)
        for view in self.views:
            if view.document.path and os.path.normcase(str(view.document.path)) == os.path.normcase(path):
                view.mode = mode
                self._show(view)
                return view
        source = self._load(path)
        if source is None:
            return None
        if Path(path).suffix.lower() in PDF_EXTS:
            document = PdfDocument(source, path=path)
        else:
            document = PdfDocument(source, title=Path(path).stem + ".pdf")
        settings.add_recent(path)
        page = settings.last_page(path) if document.path and settings.resume_on() and mode in ("read", "annotate") else 0
        view = self._add_document(document, mode)
        if page:
            QTimer.singleShot(0, view, lambda: self._resume(view, page))
        return view

    def _open_recent(self, path: str) -> None:
        if not os.path.exists(path):
            settings.remove_recent(path)
            self.home.refresh_recent()
            self.notify(T_("Dosya bulunamadı, listeden kaldırıldı."))
            return
        self.open_paths([path])

    def _home_function(self, key: str) -> None:
        """Belge istemeyen işler hemen açılır; ötekiler önce dosyayı sorar, sonra o işi başlatır."""
        direct = {"compare": self._compare, "guide": self.show_guide, "batch": self._batch, "scan": self._scan,
                  "settings": self._settings, "topdf": self._pdf_from_file, "blank": self._new_blank,
                  "word": lambda: self._convert_from_home("docx"), "excel": lambda: self._convert_from_home("xlsx"),
                  "image": lambda: self._convert_from_home("jpg")}
        if key in direct:
            direct[key]()
        elif key == "merge":
            paths, _ = QFileDialog.getOpenFileNames(self, T_("Birleştirilecek Dosyaları Seç"),
                                                    self._folder(), OPEN_FILTER)
            self.merge_paths(paths)
        else:
            path, _ = QFileDialog.getOpenFileName(self, T_("PDF Seç"), self._folder(), OPEN_FILTER)
            if path:
                before = self.view
                self.open_paths([path], key if key in ("edit", "annotate") else "read")
                action = {"sign": self._sign, "lock": self._security, "compress": self._compress, "stamp": self._stamp,
                          "form": self._fill_form, "split": self._split, "ocr": self._ocr, "everywhere": self._pick_area,
                          "redact": lambda: self._security("redact"), "clean": lambda: self._security("clean")}.get(key)
                if action and self.view and (self.view is not before):
                    action()

    def _convert_from_home(self, fmt: str) -> None:
        path, _ = QFileDialog.getOpenFileName(self, T_("PDF Seç"), self._folder(), "PDF (*.pdf)")
        if path:
            before = self.view
            self.open_paths([path])
            if self.view and self.view is not before:
                self._convert(fmt)

    def _pdf_from_file(self) -> None:
        kinds = " ".join(f"*{e}" for e in sorted(ALL_EXTS - PDF_EXTS))
        paths, _ = QFileDialog.getOpenFileNames(self, T_("Dosya Seç"), self._folder(), T_("Word, Excel, PowerPoint, Resim, Metin ({0})").format(kinds))
        self._to_pdf(paths)

    def _to_pdf(self, paths) -> None:
        """Tek dosya sekmede açılır; birkaç dosyada tek PDF mi, ayrı ayrı mı diye sorulur."""
        if len(paths) > 1:
            self._batch(paths, "pdf")
        elif paths:
            self.open_paths(paths)
            self.notify(T_("PDF'e çevrildi, henüz kaydedilmedi. Beğenirsen Kaydet'e bas."))

    def merge_paths(self, paths) -> None:
        paths = self._supported(paths)
        if len(paths) == 1:
            self._open_one(paths[0], "merge")
            return
        sources = [s for s in map(self._load, paths) if s]
        if sources:
            pages = [ref for s in sources for ref in s.refs()]
            document = PdfDocument(sources[0], pages, title=T_("Birleştirilmiş.pdf"))
            self._add_document(document, "merge")
            self._warn_encryption(document)

    # ------------------------------------------------------------- sayfa işlemleri
    def set_mode(self, mode: str) -> None:
        if self.view:
            if mode == "read" or self._allowed(self.view.document, security.MODIFY):
                self.view.set_mode(mode)
                self._show_tip()
            self._sync()

    def _undo(self) -> None:
        if self.view:
            self.view.reader.flush()
            self.view.document.undo()

    def _revert(self) -> None:
        """Açıldığı andaki hale döner. Önce sorar; Geri Al ile bundan da vazgeçilebilir."""
        view = self.view
        if not view:
            return
        view.reader.flush()
        document = view.document
        if not document.changed:
            return
        options = [(T_("Vazgeç"), None, "PlainButton"), (T_("Bütün Belge"), "all", "PrimaryButton")]
        if view.mode in ("read", "annotate"):
            page = document.pages[min(view.reader.canvas.current_page(), len(document.pages) - 1)]
            if document.page_changed(page.uid):
                options.insert(1, (T_("Yalnızca Bu Sayfa"), page.uid, "PlainButton"))
        choice = ask(self, T_("Yaptığın değişiklikler kaldırılacak, belge ilk açtığın haline dönecek.\nYanlışlıkla yaparsan Geri Al ile değişikliklerin geri gelir."), options, "revert")
        if choice is None:
            return
        document.revert(None if choice == "all" else choice)
        self.notify(T_("Belge ilk açtığın haline döndü.") if choice == "all" else T_("Sayfa ilk açtığın haline döndü."))

    def _redo(self) -> None:
        if self.view:
            self.view.document.redo()

    # ------------------------------------------------------------- izinler, güvenlik
    def _allowed(self, document: PdfDocument, right: int) -> bool:
        """Belgeyi koruyan kişi izin vermediyse yönetici şifresini ister."""
        for source in dict.fromkeys(p.source for p in document.pages):
            wrong = False
            while not source.permits(right):
                what = {security.PRINT: T_("yazdırmaya"), security.COPY: T_("içeriğini kopyalamaya"),
                        security.MODIFY: T_("değiştirmeye")}[right]
                text = (T_("Yönetici şifresi yanlış, tekrar dene.") if wrong else
                        T_("Bu belgeyi koruyan kişi {0} izin vermemiş. Devam etmek için yönetici şifresini yaz.").format(what))
                password = ask_password(self, source.name, False, text)
                if password is None:
                    return False
                wrong = not source.unlock(password)
        return True

    def _security(self, first: str = "encrypt") -> None:
        view = self.view
        if not view:
            return
        view.reader.flush()
        document = view.document
        dialog = SecurityDialog(self, document, first)
        if not dialog.exec():
            return
        if not self._allowed(document, security.MODIFY):
            return
        if dialog.redaction:
            self._redact(document, *dialog.redaction)
            return
        protection, clean = dialog.protection, dialog.clean
        try:
            data = run_busy(self, T_("Hazırlanıyor…"), lambda: pdf_bytes(document.pages, document.base, protection, clean))
        except Exception as exc:
            show_error(self, T_("İşlem tamamlanamadı: {0}").format(exc))
            return
        password = protection.password or None if protection else document.base.password
        text = (T_("Sayfaların görünümü değişmedi. Silinen gizli bilgiler:\n") + "\n".join(f"•  {t}" for t in dialog.removed) + "\n" if clean
                else T_("Belge AES-256 ile şifrelendi.") if protection.password or protection.owner
                else T_("Belgenin parolası ve kısıtları kaldırıldı."))
        self._show_result(document, data, dialog.suffix, text, password=password)

    def _redact(self, document: PdfDocument, result: redactor.Scan, chosen, black: bool) -> None:
        count = len(chosen)
        self._show_closed(document, lambda dark: redactor.apply(result, chosen, dark), black,
                          (T_("{0} yer kalıcı olarak karartıldı.").format(count), T_("{0} yer kalıcı olarak silinip sayfa rengiyle kapatıldı.").format(count)),
                          "_karartilmis")

    def _show_closed(self, document: PdfDocument, make, black: bool, texts: tuple[str, str], suffix: str,
                     replaced: DocumentView | None = None) -> None:
        """Kapatma işini yapar ve yeni sekmede gösterir. `make(siyah mı)` redactor.Outcome döndürür."""
        try:
            done = run_busy(self, T_("Kapatılıyor ve iz kalmadığı denetleniyor…"), lambda: make(black))
        except Exception as exc:
            show_error(self, T_("Kapatılamadı: {0}").format(exc))
            return
        warnings = []
        if done.left:
            some = [f"“{s}”: {', '.join(where[:5])}{'…' if len(where) > 5 else ''}"
                    for s, where in list(done.left.items())[:3]]
            onpage = any(redactor.on_page(w) for where in done.left.values() for w in where)
            warnings.append((T_("DİKKAT: Sayfada karartılamayan yazı kaldı. ") if onpage else
                             T_("Sayfalarda görünen yazıların hepsi karartıldı, ama dosyanın içinde görünmeyen bir izi kaldı. "))
                            + T_("Yeri: {0}").format("; ".join(some)) + (T_(" ve diğerleri") if len(done.left) > 3 else "")
                            + T_(". Bu haliyle paylaşma."))
        if document.base.encrypted:
            warnings.append(T_("Asıl dosya parolalıydı, bu sonuç parolasızdır."))
        page = replaced.reader.canvas.current_page() if replaced else done.pages[0] if done.pages else 0
        if replaced:  # renk değiştirildi: eski sonuç sekmesinin yerine geçer
            replaced.document.mark_saved(None, replaced.document.pages)
            self.close_view(replaced)
        view = self._show_result(document, done.data, suffix, texts[0 if black else 1], " ".join(warnings))
        if view:
            preview = view.document.preview
            preview.switch_text = T_("Sayfa Rengi Yap") if black else T_("Siyah Yap")
            preview.switch = lambda: self._show_closed(document, make, not black, texts, suffix, view)
            self._sync()
            QTimer.singleShot(0, view, lambda: view.reader.canvas.go_to(page))

    def _pick_area(self) -> None:
        """Güvenlik menüsünden: alan seçme aracını açar."""
        self.set_mode("annotate")
        if self.view and self.view.mode == "annotate":
            self.view.reader.canvas.set_tool("area")
            self.tip.show_tip("area")
            self.notify(T_("Kapatmak istediğin simgeyi veya alanı çerçeve içine al, sonra “Her Yerde Kapat”a bas."))

    def _close_everywhere(self, view: DocumentView) -> None:
        document = view.document
        uid, box = view.reader.canvas.area
        page, shown = document.index_of(uid), areas.shown_box(document.page(uid), box)
        try:
            source = run_busy(self, T_("Hazırlanıyor…"), lambda: areas.plain_copy(document.pages, document.base))
        except Exception as exc:
            show_error(self, T_("Belge hazırlanamadı: {0}").format(exc))
            return
        dialog = AreaDialog(self, source, page, shown)
        if not dialog.exec():
            return
        view.reader.canvas.clear_selection()
        spots = dialog.chosen
        pages = len({s.page for s in spots})
        where = T_("{0} sayfada {1} yer").format(pages, len(spots))
        self._show_closed(document, lambda dark: areas.close_areas(source, spots, dark), dialog.black,
                          (T_("{0} siyahla kapatıldı.").format(where), T_("{0} silinip sayfa rengiyle kapatıldı.").format(where)), "_kapatilmis")

    def _show_result(self, document: PdfDocument, data: bytes, suffix: str, text: str, warning: str = "",
                     password: str | None = None) -> DocumentView | None:
        """İşlem sonucunu kaydetmeden yeni sekmede açar; kaydetme düğmeleri üstteki şerittedir."""
        name = f"{Path(document.title).stem}{suffix}.pdf"
        try:
            source = Source(data, name, password)
        except PdfError as exc:
            show_error(self, str(exc))
            return None
        origin = document.path or document.preview and document.preview.origin
        return self._add_document(PdfDocument(source, title=name, preview=Preview(text, origin, warning)), "read")

    def _show_report(self, data: bytes, title: str) -> None:
        self._add_document(PdfDocument(Source(data, title), title=title, preview=Preview(T_("Karşılaştırma raporu hazır."))),
                           "read")
        self.raise_()
        self.activateWindow()

    def _discard(self) -> None:
        view = self.view
        if view:
            others = [d for d in self._group(view.document) if d is not view.document]
            if others:
                choice = ask(self, T_("Bu işlemden {0} sonuç açık. Hangisinden vazgeçiyorsun?").format(len(others) + 1),
                             [(T_("Hiçbiri"), None, "PlainButton"), (T_("Hepsinden"), "all", "PlainButton"),
                              (T_("Yalnızca Bundan"), "this", "PrimaryButton")])
                if choice is None:
                    return
                if choice == "all":
                    for other in [v for v in self.views if v.document in others]:
                        other.document.mark_saved(None, other.document.pages)
                        self.close_view(other)
            origin = view.document.preview and view.document.preview.origin
            view.document.mark_saved(None, view.document.pages)  # vazgeçildi: kapatırken sorma
            self.close_view(view)
            back = next((v for v in self.views if origin and v.document.path == origin), None)
            if back:
                self._show(back)

    def _compare(self) -> None:
        if self.compare is None:
            self.compare = CompareView(self.renderer, self._load, self._folder,
                                       lambda document: self._allowed(document, security.COPY), self._show_report)
            self.compare.setWindowIcon(self.windowIcon())
            self.compare.closed.connect(self._compare_closed)
        view = self.view
        if view and self.compare.documents[0] is None and self._allowed(view.document, security.COPY):
            view.reader.flush()
            document = view.document
            self.compare.set_document(0, PdfDocument(document.base, document.pages, title=document.title))
        self.compare.show()
        self.compare.raise_()
        self.compare.activateWindow()

    def _compare_closed(self) -> None:
        if self.compare:
            self.compare.deleteLater()
            self.compare = None
            self.renderer.forget({p.face[0] for v in self.views for p in v.document.pages})

    # ------------------------------------------------------------- sıkıştır, imza, OCR
    def _compress(self) -> None:
        view = self.view
        if not view or not self._allowed(view.document, security.MODIFY):
            return
        view.reader.flush()
        document = view.document
        dialog = CompressPanel(self, document, min(view.reader.canvas.current_page(), len(document.pages) - 1))
        if not dialog.exec():
            return
        before, after = len(dialog.before), len(dialog.output)
        self._show_result(document, dialog.output, "_sikistirilmis",
                          T_("Sıkıştırıldı: {0} → {1} (%{2} tasarruf).").format(size_text(before), size_text(after), 100 - round(100 * after / before)), password=document.base.password)

    def _overwrite(self) -> None:
        """Önizlenen sonucu asıl dosyanın yerine yazar; asıl dosyanın sekmesi kapanır."""
        view = self.view
        path = view.document.preview.origin
        text = T_("“{0}” dosyasının üzerine bu sonuç yazılacak. Eski hali geri getirilemez.").format(path.name)
        old = next((v for v in self.views if v.document.path == path), None)
        if old and any(p.source.signed for p in old.document.pages):
            text += T_(" Belge dijital imzalı; imza geçersiz olur.")
        if ask(self, text, [(T_("Vazgeç"), None, "PlainButton"), (T_("Üzerine Kaydet"), True, "PrimaryButton")],
               "warning") is None:
            return
        view.reader.flush()
        if self._write(view.document, path, announce=False):
            if old:
                old.document.mark_saved(path, old.document.pages)
                self.close_view(old)
            show_saved(self, [path])

    def _sign(self) -> None:
        self.set_mode("annotate")
        if self.view and self.view.mode == "annotate":
            self.view.reader.show_drawer(True)
            self.tip.show_tip("sign")

    def _suggest(self, view: DocumentView) -> None:
        """Açılan belgeye göre üstte tek satırlık öneri: taranmışsa OCR, formsa nasıl doldurulacağı."""
        if view not in self.views:
            return
        if looks_scanned(view.document.pages):
            view.reader.show_banner(True)
        elif self._has_fields(view):
            view.reader.show_form_banner()

    @staticmethod
    def _has_fields(view: DocumentView) -> bool:
        return any(forms.fields_of(p.source, p.index) for p in view.document.pages[:60])

    def _may_fill(self, document: PdfDocument) -> bool:
        if all(p.source.permits(security.FORM) for p in document.pages):
            return True
        return self._allowed(document, security.MODIFY)

    # ------------------------------------------------------------- paylaşma
    def _share_icons(self) -> None:
        for action in self.share_menu.actions():
            action.setIcon(target_icon(share.BY_KEY[action.data()]))

    def _share(self, key: str) -> None:
        """Açık belgeyi paylaşır. Kaydedilmemiş değişiklik varsa son halinin kopyası gider, asıl dosya değişmez."""
        view = self.view
        if not view:
            return
        view.reader.flush()
        document = view.document
        path = document.path
        if document.dirty or path is None or not path.exists():
            if document.breaks_signature and ask(
                    self, T_("Bu belge dijital imzalı ve değiştirilmiş. Paylaşılan kopyada imza geçersiz olur. Devam edilsin mi?"),
                    [(T_("Vazgeç"), None, "PlainButton"), (T_("Yine de Paylaş"), True, "PrimaryButton")], "warning") is None:
                return
            pages, ready = document.pages, document.finished_bytes
            try:
                path = share.new_copy(Path(document.title).with_suffix(".pdf").name)
                run_busy(self, T_("Paylaşılacak kopya hazırlanıyor…"), lambda: path.write_bytes(
                    ready if ready is not None else pdf_bytes(pages, document.base)))
            except Exception as exc:
                show_error(self, T_("Paylaşılacak kopya hazırlanamadı: {0}").format(exc))
                return
            self._warn_encryption(document)
        send_file(self, key, [path], self.notify)

    # ------------------------------------------------------------- araçlar
    def _fill_form(self) -> None:
        view = self.view
        if not view:
            return
        self.set_mode("read")
        if self._has_fields(view):
            view.reader.show_form_banner()
            page = next(p for p in view.document.pages if forms.fields_of(p.source, p.index))
            view.reader.canvas.go_to(view.document.index_of(page.uid))
        else:
            self._make_form(view)

    def _make_form(self, view: DocumentView) -> None:
        """Kutuları yalnızca çizilmiş formu doldurulabilir bir kopyaya çevirir."""
        document = view.document
        if not self._allowed(document, security.MODIFY):
            return
        if ask(self, T_("Bu formun kutuları yalnızca çizilmiş, içine yazılacak alan hazırlanmamış.\n\nBoş kutuları ve onay kutucuklarını bulup doldurulabilir yapayım mı? Asıl dosyan değişmez."),
               [(T_("Vazgeç"), None, "PlainButton"), (T_("Evet, Doldurulabilir Yap"), True, "PrimaryButton")], "form") is None:
            return
        view.reader.flush()
        try:
            data, texts, checks = run_busy(self, T_("Boş kutular aranıyor…"), lambda report: form_maker.make(
                document.pages, document.base, report), progress=True)
        except InterruptedError:
            return
        except Exception as exc:
            show_error(self, T_("Kutular bulunamadı: {0}").format(exc))
            return
        if not data:
            self.notify(T_("Boş kutu bulunamadı. Üzerine yazmak için Düzenle & İşaretle → Yazı Ekle'yi kullan."))
            return
        shown = self._show_result(document, data, "_doldurulabilir", T_("{0} yazı kutusu ve {1} onay kutusu hazırlandı. Mavi yerlere tıklayıp doldur.").format(texts, checks), password=document.base.password)
        if shown:
            shown.reader.show_form_banner()

    def _bookmarks(self) -> None:
        if self.view:
            if self.view.mode not in ("read", "annotate"):
                self.set_mode("read")
                self.view.reader.show_bookmarks(True)
            else:
                self.view.reader.show_bookmarks(self.view.reader.panel.isHidden())
            self._sync()

    def _side_changed(self) -> None:
        self.tip.reposition()
        self._sync()

    def _stamp(self) -> None:
        view = self.view
        if not view or not self._allowed(view.document, security.MODIFY):
            return
        view.reader.flush()
        document = view.document
        name = Path(document.title).stem
        dialog = StampDialog(self, document.pages, name, min(view.reader.canvas.current_page(), len(document.pages) - 1))
        if not dialog.exec():
            return
        stamp = dialog.stamp
        try:
            full = run_busy(self, T_("Ekleniyor…"), lambda: closed_pages(document.pages, stamp))
            if full and not stamp.marks and len(full) == len(stamp.pages or document.pages):
                show_error(self, T_("Seçtiğin sayfaların zemini dolu (taranmış veya boyalı). Arka plan görünmeyeceği için eklenmedi."))
                return
            data = run_busy(self, T_("Ekleniyor…"), lambda: stamp_pages(document.pages, document.base, stamp, name))
        except Exception as exc:
            show_error(self, T_("Eklenemedi: {0}").format(exc))
            return
        parts = [T_("filigran") if stamp.text or stamp.image else "", T_("sayfa numarası") if stamp.number else "",
                 T_("üst/alt bilgi") if stamp.lines else "", T_("arka plan") if stamp.back else ""]
        warning = T_("Zemini dolu olduğu için arka plan şu sayfalarda görünmez: {0}").format(
            ", ".join(str(n + 1) for n in full[:12]) + ("…" if len(full) > 12 else "")) if full else ""
        what = ", ".join(p for p in parts if p)
        self._show_result(document, data, "_damgali", T_("{0} eklendi.").format(what[0].upper() + what[1:]), warning,
                          password=document.base.password)

    def _batch(self, paths=(), job: str = "") -> None:
        dialog = BatchDialog(self, paths, job, self._folder())
        if not dialog.exec() or not dialog.outputs:
            return
        if dialog.outputs[0].suffix.lower() != ".pdf":
            self._show_files(dialog.outputs)
            return
        documents = []
        for path, text in zip(dialog.outputs, dialog.notes):
            try:
                source = Source(path.read_bytes(), path.name, dialog.password or None)
            except (OSError, PdfError) as exc:
                show_error(self, str(exc))
                continue
            documents.append(PdfDocument(source, title=path.name, preview=Preview(text)))
        if len(documents) == 1 and dialog.combined:
            self._add_document(documents[0], "edit")  # sırası burada da değiştirilebilir
        elif documents:
            self._show_many(documents)

    def _scan(self) -> None:
        view = self.view
        target = None
        if view and all(p.source.permits(security.MODIFY) for p in view.document.pages):
            view.reader.flush()
            count = len(view.document.pages)
            target = view.document.title, count, min(view.reader.canvas.current_page(), count - 1)
        dialog = ScanDialog(self, target)
        if not dialog.exec():
            return
        if dialog.gap is not None and view:
            gap = dialog.gap
            source = Source(dialog.data, "Taranan.pdf")
            view.document.insert([source], gap)
            view.desk.canvas.reveal(gap)
            QTimer.singleShot(0, view, lambda: view.reader.canvas.go_to(gap))
            if dialog.ocr:
                self._ocr()
            self.notify(T_("{0} sayfa belgene eklendi. Geri Al ile vazgeçebilirsin.").format(source.page_count))
        else:
            view = self._add_document(PdfDocument(Source(dialog.data, "Taranan.pdf"), title="Taranan.pdf"), "read")
            if dialog.ocr:
                self._ocr()
            elif view:
                self.notify(T_("Taranan sayfalar yeni sekmede. Saklamak için Kaydet'e bas."))

    def run_job(self, action: str, paths: list) -> None:
        """Windows sağ tık menüsünden veya yeni açılan kopyadan gelen iş."""
        if self.isMinimized():
            self.showMaximized()
        self.raise_()
        self.activateWindow()
        paths = self._supported(paths)
        if not paths:
            return
        if action == "paylas":
            ShareDialog(self, paths).exec()
            return
        jobs = {"sikistir": "compress", "sifrele": "encrypt", "word": "docx", "excel": "xlsx", "resim": "jpg", "pdf": "pdf"}
        if action == "birlestir":
            self.merge_paths(paths)
        elif len(paths) > 1 and action in jobs:
            self._batch(paths, jobs[action])
        elif len(paths) > 1 and action == "yazdir":
            self.merge_paths(paths)
            self._print()
        else:
            view = [self._open_one(path, "read") for path in paths][-1]
            if view is None:
                return
            if action in ("word", "excel", "resim"):
                self._convert(jobs[action])
            elif action == "pdf":
                self.notify(T_("PDF'e çevrildi, henüz kaydedilmedi. Beğenirsen Kaydet'e bas."))
            elif action == "sikistir":
                self._compress()
            elif action == "sifrele":
                self._security("encrypt")
            elif action == "yazdir":
                self._print()

    def offer_recovery(self) -> None:
        """Program beklenmedik kapandıysa kaydedilmemiş işleri geri getirmeyi önerir."""
        saved = left_behind() if self.recovery else []
        if not saved:
            return
        names = "\n".join(f"•  {s.title}  ({s.when:%d.%m.%Y %H:%M})" for s in saved[:8])
        choice = ask(self, T_("Program beklenmedik biçimde kapanmış. Kaydedilmemiş {0} iş bulundu:\n\n{1}").format(len(saved), names)
                     + ("\n…" if len(saved) > 8 else ""),
                     [(T_("Şimdi Değil"), None, "PlainButton"), (T_("Sil"), "drop", "PlainButton"),
                      (T_("Geri Getir"), "back", "PrimaryButton")], "undo")
        if choice == "drop":
            for s in saved:
                s.forget()
        elif choice == "back":
            opened = []
            for s in saved:
                source = self._load(s.data)
                if source:
                    source.name = s.title
                    text = T_("Program kapanmadan önceki kaydedilmemiş işin geri getirildi.")
                    origin = s.origin if s.origin and s.origin.exists() else None
                    self._add_document(PdfDocument(source, title=s.title, preview=Preview(text, origin)), "read")
                    opened.append(s)
            self.recovery.adopt(opened)

    def _no_text(self) -> None:
        """Kopyalanacak yazı yoksa nedenini söyler ve çözümü önerir."""
        if ask(self, T_("Bu sayfada kopyalanacak yazı yok. Sayfa taranmışsa önce yazıların tanınması gerekir."),
               [(T_("Vazgeç"), None, "PlainButton"), (T_("Taranmışı Metne Çevir"), True, "PrimaryButton")], "ocr"):
            self._ocr()

    def _ocr(self) -> None:
        view = self.view
        if not view or not self._allowed(view.document, security.MODIFY):
            return
        view.reader.flush()
        document = view.document

        def work(report):
            found = {}
            for n, ref in enumerate(document.pages):
                report(n, len(document.pages))
                if is_scanned(ref):
                    layer = recognize(ref, report.stopped)
                    found[ref.uid] = (*ref.edits, layer) if layer else None
            return found

        try:
            found = run_busy(self, T_("Metin tanınıyor…"), work, progress=True)
        except InterruptedError:
            self.notify(T_("Vazgeçildi."))
            return
        except Exception as exc:
            show_error(self, str(exc) if isinstance(exc, PdfError) else T_("Metin tanınamadı: {0}").format(exc))
            return
        view.reader.show_banner(False)
        read = {uid: edits for uid, edits in found.items() if edits}
        if not found:
            self.notify(T_("Taranmış sayfa yok; bu belgenin yazıları zaten seçilebiliyor."))
        elif not read:
            self.notify(T_("Taranmış sayfalarda okunabilen yazı bulunamadı."))
        else:
            document.set_many_edits(read)
            self.notify(T_("{0} sayfanın yazısı tanındı. Artık aranabilir, seçilebilir ve Word'e aktarılabilir. Kalıcı olması için kaydet.").format(len(read)))

    def _check_updates(self) -> None:
        if QApplication.activeModalWidget():  # başka bir soru açıkken araya girmesin
            QTimer.singleShot(20000, self, self._check_updates)
            return
        if not settings.update_asked():
            on = ask(self, T_("Program açılırken yeni sürüm var mı diye baksın mı?\n\nBelgelerin hiçbir yere gönderilmez, yalnızca sürüm numarasına bakılır. Ayarlar'dan değiştirebilirsin."),
                     [(T_("Bakmasın"), "no", "PlainButton"), (T_("Evet, Baksın"), "yes", "PrimaryButton")], "update")
            if on is None:
                return
            settings.set_check_updates(on == "yes")
            if on != "yes":
                return
        self._update_check = UpdateCheck(self)
        self._update_check.result.connect(self._offer_update)
        self._update_check.start()

    def _offer_update(self, _message: str, release) -> None:
        """Açılıştaki denetim sessizdir: yalnızca yeni sürüm varsa pencere çıkar."""
        if not release or not (release.important or settings.update_reminder_due()):
            return
        if QApplication.activeModalWidget():
            QTimer.singleShot(20000, self, lambda: self._offer_update("", release))
            return
        UpdateDialog(self, release, self).exec()

    # ------------------------------------------------------------- alan seçimi
    def _crop(self, view: DocumentView, scope: str) -> None:
        uid, box = view.reader.canvas.area
        document = view.document
        pages = [document.page(uid)]
        if scope == "all":
            pages = list(document.pages)
        elif scope == "range":
            chosen = ask_range(self, len(document.pages))
            if chosen is None:
                return
            pages = [document.pages[i] for i in chosen]
        frame = Mapper(document.page(uid), 1).to_screen(box)
        crops, skipped = {}, 0
        for ref in pages:
            seen = frame.intersected(QRectF(0, 0, *ref.size))
            if min(seen.width(), seen.height()) < 10:
                skipped += 1
                continue
            crops[ref.uid] = Mapper(ref, 1).to_page(seen).getCoords()
        if not crops:
            self.notify(T_("Seçilen alan kırpmak için çok küçük."))
            return
        view.reader.canvas.clear_selection()
        document.set_crops(crops)
        text = T_("{0} sayfa kırpıldı. Geri almak için Ctrl+Z.").format(len(crops))
        self.notify(text + (T_(" Alan, {0} küçük sayfaya denk gelmedi.").format(skipped) if skipped else ""))

    def _area_page(self, view: DocumentView) -> PageRef | None:
        uid, box = view.reader.canvas.area
        try:
            return region_source(view.document.page(uid), box.getCoords()).refs()[0]
        except Exception as exc:
            show_error(self, T_("Seçilen alan alınamadı: {0}").format(exc))
            return None

    def _export_area(self, view: DocumentView, fmt: str) -> None:
        page = self._area_page(view) if self._allowed(view.document, security.COPY) else None
        if page is None:
            return
        stem = T_("{0} - alan").format(Path(view.document.title).stem)
        if fmt == "pdf":  # önce yeni sekmede gör, beğenirsen kaydet
            view.reader.canvas.clear_selection()
            self._add_document(PdfDocument(page.source, [page], title=f"{stem}.pdf"), "read")
            self.notify(T_("Seçtiğin alan yeni sekmede açıldı. Saklamak için Kaydet'e bas."))
            return
        target = self._ask_target(Path(self._folder()) / stem, fmt, 1)
        if not target:
            return
        area = PdfDocument(page.source, [page])
        if target[1] == "pdf":
            self._write_copy([page], area, target[0])
        else:
            self._export([page], area, *target)

    def _copy_area(self, view: DocumentView, kind: str) -> None:
        page = self._area_page(view) if self._allowed(view.document, security.COPY) else None
        if page is None:
            return
        if kind == "image":
            width = clamp_width(page, round(page.size[0] / 72 * 300))
            QApplication.clipboard().setImage(render(page.source, 0, width))
            self.notify(T_("Alan görüntü olarak kopyalandı."))
            return
        content = PageText(page)
        if not content.chars:
            self.notify(T_("Bu alanda kopyalanacak yazı yok."))
            return
        QApplication.clipboard().setText(content.flowing())
        self.notify(T_("Alandaki yazı kopyalandı."))

    def _search(self) -> None:
        if self.view:
            self.set_mode("read")
            self.view.reader.open_search()

    def _delete_pages(self, document: PdfDocument, uids) -> None:
        try:
            document.delete(uids)
        except PdfError as exc:
            self.notify(str(exc))
            return
        self.notify(T_("{0} sayfa silindi. Geri almak için Ctrl+Z.").format(len(uids)))

    def _add_files(self, view: DocumentView) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, T_("Eklenecek Dosyaları Seç"), self._folder(), OPEN_FILTER)
        self._insert(view, paths, view.desk.insert_position())

    def _insert(self, view: DocumentView, paths, gap: int) -> None:
        sources = [s for s in map(self._load, self._supported(paths)) if s]
        if not sources:
            return
        uids = view.document.insert(sources, gap)
        canvas = view.desk.canvas
        canvas.set_selection(uids)
        canvas.reveal(gap)
        self._warn_encryption(view.document)

    def _add_blank(self, view: DocumentView) -> None:
        """Boş sayfanın biçimini ve yerini sorar, sonra ekler."""
        document, canvas = view.document, view.desk.canvas
        gap = view.desk.insert_position()
        chosen = bool(canvas.chosen)
        dialog = BlankDialog(self, document.pages[max(0, gap - 1)].size, chosen)
        if not dialog.exec() or dialog.source is None:
            return
        gap = {"start": 0, "end": len(document.pages)}.get(dialog.place, gap)
        canvas.set_selection(document.insert([dialog.source], gap))
        canvas.reveal(gap)

    # ------------------------------------------------------------- bul ve değiştir, damga, bilgiler, boy, tam ekran
    def _replace_words(self, view: DocumentView) -> None:
        if not self._allowed(view.document, security.MODIFY):
            return
        view.reader.flush()
        document, canvas = view.document, view.reader.canvas
        start = ""
        if canvas.text_range:
            uid, a, b = canvas.text_range
            start = canvas.text_of(uid).flowing(a, b)
        try:
            scans = unread(document.pages)
            if scans:  # taranmış belgede yazılar görüntüden bir kez okunur
                run_busy(self, T_("Taranmış {0} sayfa okunuyor…").format(len(scans)), lambda report: read_scans(scans, report), progress=True)
        except InterruptedError:
            return
        except Exception as exc:
            show_error(self, T_("Taranmış sayfalar okunamadı: {0}").format(exc))
            return
        dialog = ReplaceDialog(self, document, start if len(start) < 60 and "\n" not in start else "")
        if not dialog.exec() or not dialog.chosen:
            return
        by_page: dict[int, list] = {}
        for hit in dialog.chosen:
            by_page.setdefault(hit.uid, []).append(hit)

        def work(report):
            changes = {}
            for n, (uid, hits) in enumerate(by_page.items()):
                report(n, len(by_page))
                ref = document.page(uid)
                changes[uid] = (*ref.edits, *edits_for(ref, hits, dialog.new, "" if dialog.case.isChecked() else dialog.old_edit.text().strip()))
            return changes
        try:
            changes = run_busy(self, T_("Değiştiriliyor…"), work, progress=True)
        except InterruptedError:
            return
        except Exception as exc:
            show_error(self, T_("Değiştirilemedi: {0}").format(exc))
            return
        document.set_many_edits(changes)
        if view.mode not in ("read", "annotate"):
            self.set_mode("annotate")
        canvas.go_to(dialog.chosen[0].page)
        self.notify(T_("{0} yer değişti. Beğenmezsen Geri Al'a bas, beğenirsen kaydet.").format(len(dialog.chosen)))

    def _seal(self, view: DocumentView) -> None:
        canvas, document = view.reader.canvas, view.document
        dialog = SealDialog(self, document, canvas.current_page())
        if not dialog.exec():
            return
        refs = [document.pages[n] for n in dialog.pages]
        document.set_many_edits({ref.uid: (*ref.edits, image_at(ref, dialog.data, dialog.shape, dialog.spot, dialog.share))
                                 for ref in refs})
        shown = document.pages[canvas.current_page()]
        if len(refs) == 1:
            canvas.pick_last(refs[0].uid)
            self.notify(T_("Damga kondu. Tutup taşı, köşesinden büyüt veya küçült."))
        else:
            if any(ref.uid == shown.uid for ref in refs):
                canvas.pick_last(shown.uid)
            self.notify(T_("Damga {0} sayfaya kondu. Beğenmezsen Geri Al'a bas, hepsi birden döner.").format(len(refs)))

    def _spread(self, view: DocumentView) -> None:
        """Seçili nesneyi öteki sayfalarda da aynı yere koyar."""
        canvas, document = view.reader.canvas, view.document
        edit = canvas.picked_edit()
        if edit is None:
            return
        source = document.page(canvas.picked[0])
        here = next(n for n, ref in enumerate(document.pages) if ref.uid == source.uid)
        dialog = SpreadDialog(self, len(document.pages), here)
        if not dialog.exec():
            return
        refs = [document.pages[n] for n in dialog.pages()]
        if getattr(edit, "behind", False):  # zemini dolu sayfada görünmez: oraya konmaz, söylenir
            full = [ref for ref in refs if closed(ref)]
            refs = [ref for ref in refs if ref not in full]
            if full:
                numbers = ", ".join(str(n + 1) for n, ref in enumerate(document.pages) if ref in full)
                show_error(self, T_("Zemini dolu olduğu için arka plan şu sayfalara konmadı: {0}").format(numbers))
            if not refs:
                return
        document.set_many_edits({ref.uid: with_backdrop(ref, behind(edit, source, ref)) if getattr(edit, "behind", False) else
                                 (*ref.edits, same_place(edit, source, ref)) for ref in refs})
        self.notify(T_("{0} sayfaya daha kondu. Beğenmezsen Geri Al'a bas, hepsi birden döner.").format(len(refs)))

    def _make_backdrop(self, view: DocumentView) -> None:
        """Seçili resmi sayfanın arka planı yapar."""
        canvas, document = view.reader.canvas, view.document
        edit = canvas.picked_edit()
        if not isinstance(edit, ImageEdit):
            return
        uid, place = canvas.picked
        ref = document.page(uid)
        if closed(ref, place):
            self.notify(T_("Bu sayfanın zemini dolu (taranmış veya boyalı); arka plan burada görünmez."))
            return
        canvas.picked = None
        document.set_edits(uid, with_backdrop(ref, behind(edit, ref, ref), place))
        canvas.pick_last(uid)
        self.notify(T_("Resim arka plan oldu. Beğenmezsen Geri Al'a bas."))

    def _fade_backdrop(self, view: DocumentView, value: int) -> None:
        canvas, document = view.reader.canvas, view.document
        edit = canvas.picked_edit()
        if not getattr(edit, "behind", False) or edit.strength == value:
            return
        uid, place = canvas.picked
        ref = document.page(uid)
        document.set_edits(uid, (*ref.edits[:place], behind(edit, ref, ref, value), *ref.edits[place + 1:]))
        canvas.picked = (uid, place)
        canvas.context_changed.emit()

    def _info(self) -> None:
        view = self.view
        if not view:
            return
        view.reader.flush()
        document = view.document
        with MUPDF_LOCK:
            info = dict(document.base.doc.metadata or {})
        size = document.path.stat().st_size if document.path and document.path.exists() else len(document.base.data)
        w, h = document.pages[0].size
        facts = [(T_("Dosya"), str(document.path or document.title)), (T_("Sayfa sayısı"), str(len(document.pages))),
                 (T_("Dosya boyutu"), size_text(size)), (T_("İlk sayfanın boyu"), EqualDialog._cm((w, h)))]
        dialog = InfoDialog(self, facts, info)
        if not dialog.exec() or not self._allowed(document, security.MODIFY):
            return
        self._result_of(document, T_("Hazırlanıyor…"), lambda: with_info(document.pages, document.base, dialog.info), "_bilgili",
                        T_("Belge bilgileri değişti. Sayfaların görünümü aynı."), document.base.password)

    def _equalize(self, view: DocumentView) -> None:
        document = view.document
        if not self._allowed(document, security.MODIFY):
            return
        dialog = EqualDialog(self, [p.size for p in document.pages])
        if dialog.exec():
            self._result_of(document, T_("Sayfalar eşitleniyor…"), lambda: equalize(document.pages, document.base, dialog.paper),
                            "_ayni_boy", T_("Bütün sayfalar aynı boya getirildi."))

    def _result_of(self, document: PdfDocument, busy: str, work, suffix: str, text: str, password: str | None = None) -> None:
        try:
            data = run_busy(self, busy, work)
        except Exception as exc:
            show_error(self, T_("İşlem tamamlanamadı: {0}").format(exc))
            return
        self._show_result(document, data, suffix, text, password=password)

    def _take_pictures(self) -> None:
        """Belgenin içindeki resimleri kendi kalitesinde çıkarır ve gösterir."""
        view = self.view
        if not view or not self._allowed(view.document, security.COPY):
            return
        view.reader.flush()
        document, folder = view.document, share.new_folder()
        try:
            files = run_busy(self, T_("Resimler alınıyor…"), lambda report: pictures(
                document.pages, document.base, folder, Path(document.title).stem, report), progress=True)
        except InterruptedError:
            return
        except Exception as exc:
            show_error(self, T_("Resimler alınamadı: {0}").format(exc))
            return
        if files:
            self._show_files(files)
        else:
            self.notify(T_("Bu belgenin içinde ayrı resim yok. Sayfayı resim yapmak için Dönüştür > Resim'i kullan."))

    def _full_screen(self) -> None:
        """Yalnızca sayfa görünür. F11, Esc veya köşedeki düğme eski haline döndürür."""
        view = self.view
        if self._full_from is None:
            if not view:
                return
            self._full_from = (view, view.mode, self.isMaximized(), not self.preview_bar.isHidden())
            view.reader.flush()
            self.set_mode("read")
            self.tip.hide()
            for w in (self.top_bar, self.ribbon, self.preview_bar):
                w.hide()
            view.reader.set_bare(True)
            self._leave_key.setEnabled(True)
            self.showFullScreen()
            self._leave.show()
            self._leave.raise_()
            view.reader.canvas.setFocus()
        else:
            view, mode, big, strip = self._full_from
            self._full_from = None
            self._leave_key.setEnabled(False)
            self._leave.hide()
            self.showMaximized() if big else self.showNormal()
            self.top_bar.show()
            self.ribbon.setVisible(self.view is not None)
            self.preview_bar.setVisible(strip)
            if view in self.views:
                view.reader.set_bare(False)
                if self.view is view:
                    self.set_mode(mode)
            self._sync()
        self._place_leave()

    def _place_leave(self) -> None:
        self._leave.adjustSize()
        self._leave.move(self.width() - self._leave.width() - 28, 14)

    def _new_blank(self) -> None:
        dialog = BlankDialog(self)
        if dialog.exec() and dialog.source:
            names = {v.document.title for v in self.views}
            title = next(t for n in range(1, 1000) if (t := T_("Yeni Belge.pdf") if n == 1 else T_("Yeni Belge {0}.pdf").format(n)) not in names)
            self._add_document(PdfDocument(dialog.source, title=title), "annotate")
            self.notify(T_("Boş belgen hazır. Üstteki düğmelerden ne ekleyeceğini seç."))

    def _follow_link(self, view: DocumentView, link) -> None:
        """Belge içi bağlantı sayfaya gider; internet adresi önce sorulur."""
        document, canvas = view.document, view.reader.canvas
        if link.url:
            if ask(self, T_("Bu bağlantı tarayıcında açılacak:\n\n{0}\n\nTanımadığın adresleri açma.").format(link.url),
                   [(T_("Vazgeç"), None, "PlainButton"), (T_("Aç"), True, "PrimaryButton")]):
                QDesktopServices.openUrl(QUrl(link.url))
            return
        source = document.pages[min(canvas.current_page(), len(document.pages) - 1)].source
        target = next((i for i, p in enumerate(document.pages) if p.source is source and p.index == link.page), None)
        if target is None:
            self.notify(T_("Bu bağlantının gittiği sayfa belgeden çıkarılmış."))
        else:
            canvas.go_to(target)

    def _paste(self, view: DocumentView) -> None:
        """Ctrl+V: panodaki resmi (ekran alıntısı veya kopyalanmış resim dosyası) sayfaya koyar."""
        clip = QApplication.clipboard().mimeData()
        paths = [u.toLocalFile() for u in clip.urls() if u.isLocalFile()] if clip.hasUrls() else []
        picture = next((p for p in paths if os.path.splitext(p)[1].lower() in IMAGE_EXTS), None)
        if picture is None and not clip.hasImage():
            if clip.hasText() and clip.text().strip():
                self._paste_text(view, clip.text())
            else:
                self.notify(T_("Kopyalanmış yazı veya resim yok. Önce kopyala, sonra yapıştır."))
            return
        if view.mode != "annotate":
            self.set_mode("annotate")
            if view.mode != "annotate":  # belge düzenlemeye kapalı
                return
        try:
            if picture is None:
                buffer = QBuffer()
                buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                QApplication.clipboard().image().save(buffer, "PNG")
                picture = io.BytesIO(bytes(buffer.data()))
            view.reader.canvas.place_image(prepare(picture), large=True)
        except PdfError as exc:
            show_error(self, str(exc))
            return
        self.notify(T_("Resim yapıştırıldı. Tutup taşı, köşesinden büyüt veya küçült."))

    def _paste_text(self, view: DocumentView, text: str) -> None:
        """Kopyalanmış yazıyı sayfaya koyar; sığmazsa devamı için boş sayfa eklemeyi sorar."""
        if view.mode != "annotate":
            self.set_mode("annotate")
            if view.mode != "annotate":
                return
        canvas, document = view.reader.canvas, view.document
        parts = canvas.paste_text(text.replace("\r\n", "\n").strip("\n"))
        page = document.pages[min(canvas.current_page(), len(document.pages) - 1)]
        if len(parts) > 1:
            choice = ask(self, T_("Yazı bu sayfaya sığmıyor. Devamı için {0} boş sayfa eklensin mi?").format(len(parts) - 1),
                         [(T_("Vazgeç"), None, "PlainButton"), (T_("Ekle"), True, "PrimaryButton")])
            if choice is None:
                return
            w, h = page.size
            new = document.insert([make_blank((w, h), len(parts) - 1)], document.index_of(page.uid) + 1)
            document.set_many_edits({page.uid: (*page.edits, parts[0]), **{
                uid: (replace(part, angle=0),) for uid, part in zip(new, parts[1:])}})
        else:
            canvas.add(page.uid, *parts)
        self.notify(T_("Yazı yapıştırıldı. Değiştirmek için üstüne çift tıkla, taşımak için tutup sürükle."))

    def _start_page(self, view: DocumentView, what: str) -> None:
        """Boş sayfanın üstündeki satırdan seçilen iş."""
        reader = view.reader
        if what == "write":
            reader.canvas.write_page()
            reader.canvas.setFocus() if reader.canvas.editor is None else reader.canvas.editor.setFocus()
        elif what == "image":
            reader.toolbar.buttons["image"].click()
        elif what == "paste":
            self._paste(view)
        elif what == "sign":
            self._sign()
        elif what == "file":
            paths, _ = QFileDialog.getOpenFileNames(self, T_("Eklenecek Dosyaları Seç"), self._folder(), OPEN_FILTER)
            if paths:
                gap = reader.canvas.current_page() + 1
                self._insert(view, paths, gap)
                reader.canvas.go_to(gap)

    def _remember_page(self, view: DocumentView) -> None:
        if view.document.path and view.reader.canvas._tops:
            settings.set_last_page(view.document.path, view.reader.canvas.current_page())

    def _resume(self, view: DocumentView, page: int) -> None:
        if view in self.views and 0 < page < len(view.document.pages):
            view.reader.canvas.go_to(page)
            self.notify(T_("Kaldığın yerden açıldı: sayfa {0}.").format(page + 1))

    def _warn_encryption(self, document: PdfDocument) -> None:
        if document.loses_encryption:
            self.notify(T_("Dikkat: Şifreli dosyadan gelen sayfalar, kaydedilen yeni PDF'te şifresiz olur."))

    def _new_from_selection(self, document: PdfDocument, uids) -> None:
        if not self._allowed(document, security.COPY):
            return
        chosen = set(uids)
        pages = [p for p in document.pages if p.uid in chosen]
        base = document.base if any(p.source is document.base for p in pages) else pages[0].source
        self._add_document(PdfDocument(base, pages, title=T_("{0} - seçili sayfalar.pdf").format(Path(document.title).stem)), "edit")

    # ------------------------------------------------------------- birden çok sonuç
    MANY = 10  # bundan çok sonuç sekmelere sormadan açılmaz

    def _group(self, document: PdfDocument) -> list[PdfDocument]:
        """Aynı işlemden çıkan, hâlâ açık ve kaydedilmemiş belgeler."""
        group = document.preview.group if document.preview else None
        opened = [v.document for v in self.views]
        return [d for d in group if d in opened and d.preview] if group else [document]

    def _show_many(self, documents: list[PdfDocument]) -> None:
        """Sonuçları kaydetmeden sekmelerde açar. Çok fazlaysa önce ne istendiğini sorar."""
        if len(documents) > self.MANY:
            choice = ask(self, T_("{0} dosya hazır, henüz kaydedilmedi. Ne yapalım?").format(len(documents)),
                         [(T_("Vazgeç"), None, "PlainButton"), (T_("Hepsini Sekmede Aç"), "tabs", "PlainButton"),
                          (T_("Klasöre Kaydet…"), "save", "PrimaryButton")])
            if choice == "save":
                self._save_documents(documents)
            if choice != "tabs":
                return
        first = None
        for document in documents:
            document.preview.group = documents
            view = self._add_document(document, "read")
            first = first or view
        if first:
            self._show(first)

    def _save_group(self) -> None:
        view = self.view
        if view:
            view.reader.flush()
            self._save_documents(self._group(view.document))

    def _save_documents(self, documents: list[PdfDocument]) -> bool:
        folder = QFileDialog.getExistingDirectory(self, T_("Nereye Kaydedilsin?"), self._folder())
        if not folder:
            return False
        jobs = [(d, d.pages, d.finished_bytes) for d in documents]
        written: list[Path] = []

        def work():
            for d, pages, ready in jobs:
                path = unique_path(Path(folder) / Path(d.title).with_suffix(".pdf").name)
                if ready is None:
                    write_pdf(pages, self._base_for(pages, d), path)
                else:
                    with atomic_target(path) as tmp:
                        Path(tmp).write_bytes(ready)
                written.append(path)
        try:
            run_busy(self, T_("Kaydediliyor…"), work)
        except PdfError as exc:
            show_error(self, str(exc))
        for (d, pages, _), path in zip(jobs, written):
            d.mark_saved(path, pages)
        if written:
            show_saved(self, written)
        return len(written) == len(jobs)

    def _split(self) -> None:
        """Nasıl bölüneceğini sorar; parçaları kaydetmeden sekmelerde gösterir."""
        view = self.view
        if not view or not self._allowed(view.document, security.COPY):
            return
        view.reader.flush()
        document = view.document
        if len(document.pages) < 2:
            self.notify(T_("Bu belge tek sayfa, bölünecek bir şey yok."))
            return
        dialog = SplitDialog(self, Path(document.title).stem, len(document.pages))
        if not dialog.exec():
            return
        parts = [[document.pages[i] for i in part] for part in dialog.parts]
        self._show_many([PdfDocument(
            self._base_for(pages, document), pages, title=dialog.file_name(n, len(parts)),
            preview=Preview(T_("Parça {0} / {1}: {2} sayfa.").format(n, len(parts), len(pages)))) for n, pages in enumerate(parts, 1)])

    def _convert(self, fmt: str = "docx") -> None:
        """Neye ve hangi sayfaların çevrileceğini sorar; sonucu kaydetmeden gösterir."""
        view = self.view
        if not view or not self._allowed(view.document, security.COPY):
            return
        view.reader.flush()
        document = view.document
        on_desk = view.currentWidget() is view.desk
        selected = [i for i, p in enumerate(document.pages) if on_desk and p.uid in view.desk.canvas.chosen]
        dialog = ConvertDialog(self, document.title, len(document.pages),
                               min(view.reader.canvas.current_page(), len(document.pages) - 1), fmt, selected)
        if not dialog.exec():
            return
        pages, fmt = [document.pages[i] for i in dialog.pages], dialog.fmt
        name, ext = FORMATS[fmt]
        base = self._base_for(pages, document)
        path = share.new_folder() / f"{Path(document.title).stem}{ext}"
        try:
            note = run_busy(self, T_("{0} hazırlanıyor…").format(name),
                            lambda report: export(pages, base, path, fmt, report, dialog.dpi), progress=True)
        except InterruptedError:
            self.notify(T_("Vazgeçildi."))
            return
        except PdfError as exc:
            show_error(self, str(exc))
            return
        if not note and any(p.source.encrypted for p in pages):
            note = T_("Dikkat: PDF şifreliydi, bu dosya şifresizdir.")
        self._show_files(image_targets(path, len(pages)) if fmt in ("jpg", "png") else [path], note)

    def _show_files(self, files: list[Path], note: str = "") -> None:
        """PDF olmayan sonuçlar sekmede açılamaz; kendi penceresinde gösterilir."""
        dialog = ResultDialog(self, files, self._folder(), note)
        if dialog.exec() and dialog.saved:
            show_saved(self, dialog.saved)

    # ------------------------------------------------------------- kaydetme
    def save(self, announce: bool = True) -> bool:
        view = self.view
        if not view:
            return False
        view.reader.flush()
        if not view.document.dirty:
            return True
        if view.document.path:
            return self._write(view.document, view.document.path, announce)
        return self.save_as(announce=announce)

    def save_as(self, fmt: str = "pdf", announce: bool = True) -> bool:
        view = self.view
        if not view:
            return False
        view.reader.flush()
        document = view.document
        if fmt != "pdf" and not self._allowed(document, security.COPY):
            return False
        origin = document.path or document.preview and document.preview.origin
        folder = origin.parent if origin else Path(self._folder())
        target = self._ask_target(folder / Path(document.title).stem, fmt, len(document.pages))
        if not target:
            return False
        path, fmt = target
        if fmt == "pdf":
            return self._write(document, path, announce)
        if not self._allowed(document, security.COPY):
            return False
        self._export(document.pages, document, path, fmt)
        return False  # PDF'in kendisi kaydedilmedi

    def _ask_target(self, start: Path, fmt: str, count: int, only_pdf: bool = False) -> tuple[Path, str] | None:
        filters = {f"{name} (*{ext})": key for key, (name, ext) in FORMATS.items()
                   if key == "pdf" or not only_pdf}
        selected = next(text for text, key in filters.items() if key == fmt)
        # Üzerine yazma sorusunu, tür seçimi kesinleştikten sonra kendimiz soruyoruz.
        name, chosen = QFileDialog.getSaveFileName(
            self, T_("Farklı Kaydet"), str(start), ";;".join(filters), selected,
            QFileDialog.Option.DontConfirmOverwrite)
        if not name:
            return None
        path, fmt = resolve_target(name, filters.get(chosen, fmt))
        if only_pdf and fmt != "pdf":
            path, fmt = path.with_suffix(".pdf"), "pdf"
        targets = image_targets(path, count) if fmt in ("jpg", "png") else [path]
        existing = [t for t in targets if t.exists()]
        if existing:
            what = f"“{existing[0].name}”" if len(existing) == 1 else T_("Bu klasörde aynı adlı {0} dosya").format(len(existing))
            if ask(self, T_("{0} zaten var. Üzerine yazılsın mı?").format(what),
                   [(T_("Vazgeç"), None, "PlainButton"), (T_("Üzerine Yaz"), True, "PrimaryButton")], "warning") is None:
                return None
        return path, fmt

    def _base_for(self, pages, document: PdfDocument) -> Source:
        return document.base if any(p.source is document.base for p in pages) else pages[0].source

    def _write_copy(self, pages, document: PdfDocument, path: Path, protection=None, clean=()) -> None:
        base = self._base_for(pages, document)
        try:
            run_busy(self, T_("Kaydediliyor…"), lambda: write_pdf(pages, base, path, protection, clean))
        except PdfError as exc:
            show_error(self, str(exc))
            return
        show_saved(self, [path])

    def _export(self, pages, document: PdfDocument, path: Path, fmt: str) -> bool:
        name = FORMATS[fmt][0]
        base = self._base_for(pages, document)
        try:
            note = run_busy(self, T_("{0} hazırlanıyor…").format(name),
                            lambda report: export(pages, base, path, fmt, report), progress=True)
        except InterruptedError:
            self.notify(T_("Vazgeçildi."))
            return False
        except PdfError as exc:
            show_error(self, str(exc))
            return False
        if not note and any(p.source.encrypted for p in pages):
            note = T_("Dikkat: PDF şifreliydi, bu dosya şifresizdir.")
        show_saved(self, image_targets(path, len(pages)) if fmt in ("jpg", "png") else [path], note)
        return True

    def _write(self, document: PdfDocument, path: Path, announce: bool = True) -> bool:
        if document.breaks_signature and ask(
            self, T_("Bu belge dijital imzalı. Değiştirilmiş hali kaydedilince imza geçersiz olur. Devam edilsin mi?"),
            [(T_("Vazgeç"), None, "PlainButton"), (T_("Yine de Kaydet"), True, "PrimaryButton")], "warning") is None:
            return False
        pages, ready = document.pages, document.finished_bytes

        def work():
            if ready is None:
                write_pdf(pages, document.base, path)
                return
            with atomic_target(path) as tmp:
                Path(tmp).write_bytes(ready)
        try:
            run_busy(self, T_("Kaydediliyor…"), work)
        except PdfError as exc:
            show_error(self, str(exc))
            return False
        document.mark_saved(path, pages)
        settings.add_recent(path)
        if announce:
            show_saved(self, [path])
        return True

    def _print(self) -> None:
        view = self.view
        if view and self._allowed(view.document, security.PRINT):
            view.reader.flush()
            chosen = view.desk.canvas.chosen if view.currentWidget() is view.desk else ()
            selected = [i for i, p in enumerate(view.document.pages) if p.uid in chosen]
            current = selected[0] if selected else min(view.reader.canvas.current_page(), len(view.document.pages) - 1)
            PrintDialog(self, view.document, max(0, current), selected).exec()

    # ------------------------------------------------------------- sürükle-bırak
    def dragEnterEvent(self, event):
        if self._arranging:
            return
        if dropped_paths(event.mimeData()):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.home.drop_zone.set_active(True)

    def dragLeaveEvent(self, event):
        self.home.drop_zone.set_active(False)

    def dropEvent(self, event):
        self.home.drop_zone.set_active(False)
        paths = dropped_paths(event.mimeData())
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        QTimer.singleShot(0, self, lambda: self._dropped(paths))

    def _dropped(self, paths) -> None:
        """Düzenlerken sayfaya bırakılan resim, sayfanın içine mi konsun, sorulur."""
        view = self.view
        pictures = [p for p in paths if os.path.splitext(p)[1].lower() in IMAGE_EXTS]
        if view and view.mode == "annotate" and pictures and len(pictures) == len(paths):
            choice = ask(self, T_("Resim nereye gelsin?"), [(T_("Vazgeç"), None, "PlainButton"), (T_("Ayrı Sekmede Aç"), "tab", "PlainButton"),
                                                       (T_("Bu Sayfanın İçine"), "page", "PrimaryButton")])
            if choice == "page":
                try:
                    for path in pictures:
                        view.reader.canvas.place_image(prepare(path), large=True)
                except PdfError as exc:
                    show_error(self, str(exc))
            if choice != "tab":
                return
        self.open_many(paths)
