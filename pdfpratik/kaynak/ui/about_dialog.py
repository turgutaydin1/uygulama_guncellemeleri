"""Program Hakkında ve güncelleme pencereleri."""
from __future__ import annotations

from html import escape
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QProgressBar, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from core import placer, settings
from core.config import (CONTACT_EMAIL, EXE_DIR, FROZEN, LICENSES_DIR, PORTABLE, SUPPORT_ON, UPDATE_REPO, UPDATES_ON)
from core.updater import Release, UpdateCheck, UpdateDownload, intact
from core.version import (APP_NAME, APP_SLOGAN, APP_VERSION, BUILD_DATE, DEVELOPER_NAME,
                          DEVELOPER_ROLE)
from ui.home_page import logo_pixmap
from ui.support_dialog import SupportDialog
from ui.theme import theme
from ui.widgets import Button, Dialog, ask, run_busy, show_error, show_in_folder
from core.lang import T_

_running: set = set()
LICENSES = ((T_("Kullanılan Araçlar"), "THIRD_PARTY_LICENSES.txt"), ("AGPL 3.0", "LICENSE_AGPL_3.0.txt"),
            ("LGPL 3.0", "LICENSE_LGPL_3.0.txt"), ("GPL 3.0", "LICENSE_GPL_3.0.txt"))


def _page(name: str) -> QTextBrowser:
    view = QTextBrowser()
    view.setOpenLinks(False)
    view.setPlainText((LICENSES_DIR / name).read_text(encoding="utf-8"))
    return view


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(T_("Program Hakkında"))
        self.resize(680, 560)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs)
        self.tabs.addTab(self._about(), T_("Hakkında"))
        terms = QWidget()
        box = QVBoxLayout(terms)
        self.notice = _page("NOTICE_TR.txt")
        box.addWidget(self.notice)
        self.tabs.addTab(terms, T_("Kullanım Koşulları ve Telif"))
        self.tabs.addTab(self._licenses(), T_("Açık Kaynak Lisansları"))

    def _about(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setSpacing(8)
        box.addStretch(1)
        center = Qt.AlignmentFlag.AlignHCenter
        logo = QLabel(alignment=center)
        logo.setPixmap(logo_pixmap(250, self.devicePixelRatioF()))
        logo.setAccessibleName(APP_NAME)
        box.addWidget(logo)
        box.addWidget(QLabel(APP_SLOGAN, objectName="Sub", alignment=center))
        box.addSpacing(10)
        date = ".".join(reversed(BUILD_DATE.split("-")))
        kind = T_("  •  Taşınabilir") if PORTABLE else ""
        box.addWidget(QLabel(T_("Sürüm {0}  •  {1}{2}").format(APP_VERSION, date, kind), objectName="Section", alignment=center))
        row = QHBoxLayout()
        row.addStretch(1)
        self.button = Button(T_("Güncellemeleri Kontrol Et"), "update", "BrandButton")
        self.button.clicked.connect(self._check)
        self.button.setVisible(UPDATES_ON)
        row.addWidget(self.button)
        self.support = Button(T_("Geliştirmeyi Destekle"))
        self.support.clicked.connect(lambda: SupportDialog(self).exec())
        self.support.setVisible(SUPPORT_ON)
        row.addWidget(self.support)
        row.addStretch(1)
        box.addLayout(row)
        self.status = QLabel("", objectName="Sub", alignment=center)
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        box.addWidget(QLabel(f"© {BUILD_DATE[:4]} {DEVELOPER_NAME}", objectName="Sub", alignment=center))
        box.addWidget(QLabel(f"{DEVELOPER_ROLE}:", objectName="Sub", alignment=center))
        box.addWidget(QLabel(DEVELOPER_NAME, objectName="Section", alignment=center))
        box.addSpacing(6)
        color = theme.hex("brand")
        links = QLabel(
            f'<a style="color:{color}" href="mailto:{escape(CONTACT_EMAIL)}">{escape(CONTACT_EMAIL)}</a>',
            alignment=center)
        links.setOpenExternalLinks(True)
        box.addWidget(links)
        box.addStretch(1)
        return page

    def _licenses(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        row = QHBoxLayout()
        self.license_view = _page(LICENSES[0][1])
        self.license_buttons = []
        for n, (text, name) in enumerate(LICENSES):
            button = Button(text, kind="RibbonButton")
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setAutoDefault(False)
            button.setChecked(n == 0)
            button.setMinimumWidth(button.sizeHint().width() + 14)  # seçilince kalınlaşan yazı sığsın
            button.clicked.connect(lambda _=False, f=name: self.license_view.setPlainText((LICENSES_DIR / f).read_text(encoding="utf-8")))
            self.license_buttons.append(button)
            row.addWidget(button)
        row.addStretch(1)
        box.addLayout(row)
        box.addWidget(self.license_view, 1)
        if UPDATES_ON:
            address = f"https://github.com/{UPDATE_REPO}/releases"
            source = QLabel(T_("Programın kaynak kodu: <a style=\"color:{0}\" href=\"{1}\">{2}</a>").format(theme.hex("brand"), address, address),
                            objectName="Sub")
            source.setOpenExternalLinks(True)
            box.addWidget(source)
        return page

    def _check(self) -> None:
        self.button.setEnabled(False)
        self.status.setText(T_("Kontrol ediliyor…"))
        start(UpdateCheck(), result=self._show)

    def _show(self, message: str, release: Release | None) -> None:
        self.button.setEnabled(True)
        self.status.setText(message)
        if release and self.isVisible():
            UpdateDialog(self, release, self.parent()).exec()


def start(thread, **slots) -> None:
    """Pencere kapansa da iş parçacığı güvenle bitsin diye bitene kadar elde tutulur."""
    _running.add(thread)
    for name, slot in slots.items():
        getattr(thread, name).connect(slot)
    thread.finished.connect(lambda: _running.discard(thread))
    thread.start()


class UpdateDialog(Dialog):
    """Yeni sürümde ne değişti, indirme ve doğrulama."""

    def __init__(self, parent, release: Release, window=None):
        super().__init__(parent, T_("Yeni Sürüm"), "update")
        self.release, self.window_, self.thread_ = release, window, None
        self.setMinimumWidth(540)
        self.body.addWidget(QLabel(f"{APP_NAME} {release.version}", objectName="DropTitle"))
        shown = T_("Yayın tarihi: {0}  •  ").format(release.date) if release.date else ""
        self.body.addWidget(QLabel(T_("{0}Sende yüklü olan: {1}").format(shown, APP_VERSION), objectName="Sub"))
        if release.important:
            note = QLabel(T_("Bu güncelleme önemli, bir an önce kurman önerilir. Programı kullanmaya devam edebilirsin."),
                          objectName="Section")
            note.setWordWrap(True)
            self.body.addWidget(note)
        self.notes = QTextBrowser()
        self.notes.setOpenLinks(False)
        self.notes.setPlainText("\n".join(f"•  {line}" for line in release.changelog) or T_("Sürüm notu yazılmamış."))
        self.notes.setFixedHeight(180)
        self.body.addWidget(self.notes)
        self.status = QLabel(T_("Ayarların ve imzaların korunur. Kaydedilmemiş iş varsa önce sorulur."), objectName="Sub")
        self.status.setWordWrap(True)
        self.body.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        self.body.addWidget(self.bar)
        self.later = Button(T_("Sonra Hatırlat"))
        self.later.setAutoDefault(False)
        self.later.clicked.connect(self.reject)
        self.go = Button(T_("İndir ve Güncelle"), "update", "PrimaryButton")
        self.go.setDefault(True)
        self.go.clicked.connect(self._download)
        self.buttons.addWidget(self.later)
        self.buttons.addWidget(self.go)

    def reject(self) -> None:
        if self.thread_:  # indirme sürerken bu düğme iptal eder
            self.thread_.requestInterruption()
            self.later.setEnabled(False)
            self.status.setText(T_("İptal ediliyor…"))
            return
        settings.remind_update_later()
        super().reject()

    def _download(self) -> None:
        self.go.setEnabled(False)
        self.later.setText(T_("İptal"))
        self.bar.setRange(0, 0)
        self.bar.show()
        self.status.setText(T_("İndiriliyor…"))
        self.thread_ = UpdateDownload(self.release)
        start(self.thread_, done=self._downloaded, failed=self._failed, progress=self._progress)

    def _progress(self, percent: int) -> None:
        self.bar.setRange(0, 100)
        self.bar.setValue(percent)
        self.status.setText(T_("İndiriliyor… %{0}").format(percent))

    def _finish(self, message: str) -> None:
        self.thread_ = None
        self.later.setText(T_("Sonra Hatırlat"))
        self.later.setEnabled(True)
        self.go.setEnabled(True)
        self.bar.hide()
        self.status.setText(message)

    def _failed(self, message: str, alarming: bool = False) -> None:
        self._finish(message)
        if alarming:
            show_error(self, message)

    def _downloaded(self, path: str) -> None:
        self._finish(T_("İndirildi, imzası ve özeti doğrulandı."))
        file = Path(path)
        if not FROZEN:
            self.status.setText(T_("İmza ve SHA-256 doğrulaması başarılı. Program kaynak koddan çalıştığı için dosya kurulmadı."))
            return
        if PORTABLE and not placer.writable(EXE_DIR):
            self.accept()
            show_error(self.window_ or self, T_("PDFPratik'in durduğu klasöre yazılamıyor. İndirilen dosyayı gösteriyorum: açıp içindeki PDFPratik klasörünü istediğin yere kopyala."))
            show_in_folder(path)
            return
        if not ask(self, T_("Güncelleme hazır. PDFPratik şimdi kapanıp yeni sürümle yeniden açılsın mı?"),
                   [(T_("Sonra"), None, "PlainButton"), (T_("Güncelle"), True, "PrimaryButton")], "update"):
            return
        try:
            if not intact(file, self.release):
                raise placer.PlaceError(T_("İndirilen dosya değişmiş. Güvenliğin için güncelleme yapılmadı."))
            new = run_busy(self, T_("Güncelleme hazırlanıyor…"), lambda: placer.unpack(file)) if PORTABLE else None
        except Exception as exc:
            show_error(self, T_("Güncelleme yapılamadı: {0}").format(exc))
            return
        self.accept()
        if self.window_ is not None and not self.window_.close():
            return
        placer.start_swap(new) if PORTABLE else placer.run_setup(file)
