"""Ayarlar penceresi."""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from core import lang, settings, shell
from core.config import PORTABLE, SHELL_MENU_OK, UPDATES_ON
from ui.theme import theme
from ui.widgets import Button, Dialog, show_error
from core.lang import T_


class SettingsDialog(Dialog):
    def __init__(self, parent=None):
        super().__init__(parent, T_("Ayarlar"), "settings")
        self.setMinimumWidth(580)
        # Küçük ekranda bütün ayarlar sığmayabilir: yalnızca o zaman kayar.
        area, inner = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame), QWidget(objectName="Plain")
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setStyleSheet("QScrollArea, QWidget#Plain { background: transparent; }")
        self.body.addWidget(area)
        self.body = QVBoxLayout(inner)
        self.body.setContentsMargins(0, 0, 8, 0)
        self.body.setSpacing(10)
        area.setWidget(inner)
        self.area, self.inner = area, inner
        self.wanted = ""  # kapanınca açılacak yardım penceresi
        self.restart = False  # kapanınca program yeniden başlasın mı
        self.body.addWidget(QLabel(T_("Dil"), objectName="Section"))
        row = QHBoxLayout()
        self.languages = QComboBox()
        self.languages.setAccessibleName(T_("Dil"))
        for language in lang.available():
            self.languages.addItem(language.name, language.code)
        self.languages.setCurrentIndex(max(0, self.languages.findData(lang.current().code)))
        self.languages.activated.connect(self._language)
        row.addWidget(self.languages)
        self.restart_button = Button(T_("Şimdi Yeniden Başlat"), "revert", "PrimaryButton")
        self.restart_button.setAutoDefault(False)
        self.restart_button.clicked.connect(self._restart)
        self.restart_button.hide()
        row.addWidget(self.restart_button)
        row.addStretch(1)
        self.body.addLayout(row)
        self.language_note = QLabel("", objectName="Sub")
        self.language_note.setWordWrap(True)
        self.language_note.hide()
        self.body.addWidget(self.language_note)
        self.body.addSpacing(6)
        self.body.addWidget(QLabel(T_("Tema"), objectName="Section"))
        row = QHBoxLayout()
        group = QButtonGroup(self)
        for text, icon, name in ((T_("Aydınlık"), "sun", "light"), (T_("Karanlık"), "moon", "dark")):
            button = Button(text, icon, "RibbonButton")
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setChecked(theme.name == name)
            button.clicked.connect(lambda _=False, n=name: theme.set(n))
            group.addButton(button)
            row.addWidget(button)
        row.addStretch(1)
        self.body.addLayout(row)
        self.body.addSpacing(6)
        self.body.addWidget(QLabel(T_("Menüler"), objectName="Section"))
        self.menus_button = Button(T_("Menüleri Düzenle"), "move")
        self.menus_button.setToolTip(T_("Üst ve sol menüdeki düğmeleri istediğin sıraya koy"))
        self.menus_button.setAutoDefault(False)
        self.menus_button.clicked.connect(lambda: self._help("menus"))
        line = QHBoxLayout()
        line.addWidget(self.menus_button)
        line.addStretch(1)
        self.body.addLayout(line)
        self.body.addSpacing(6)
        self.body.addWidget(QLabel(T_("Sayfa Çubuğunun Yeri (sayfa numarası ve boyut)"), objectName="Section"))
        line, group = QHBoxLayout(), QButtonGroup(self)
        self.place_buttons = []
        for text, place in ((T_("Altta"), "bottom"), (T_("Solda"), "left"), (T_("Sağda"), "right")):
            button = Button(text, None, "RibbonButton")
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setChecked(settings.view_place() == place)
            button.clicked.connect(lambda _=False, p=place: settings.set_view_place(p))
            group.addButton(button)
            line.addWidget(button)
            self.place_buttons.append(button)
        line.addStretch(1)
        self.body.addLayout(line)
        self.hide_box = QCheckBox(T_("Kullanmayınca gizlensin"), checked=settings.view_hides())
        self.hide_box.toggled.connect(settings.set_view_hides)
        self.body.addWidget(self.hide_box)
        self.body.addSpacing(6)
        self.body.addWidget(QLabel(T_("Son Açılan Dosyalar"), objectName="Section"))
        self.clear_button = Button(T_("Listeyi Temizle"), "clean")
        self.clear_button.setAutoDefault(False)
        self.clear_button.setEnabled(bool(settings.recent_files()))
        self.clear_button.clicked.connect(lambda: (settings.clear_recent(), self.clear_button.setEnabled(False)))
        line = QHBoxLayout()
        line.addWidget(self.clear_button)
        line.addStretch(1)
        self.body.addLayout(line)
        self.body.addSpacing(6)
        self.body.addWidget(QLabel(T_("İpuçları"), objectName="Section"))
        tips = QCheckBox(T_("İşlem yaparken ipucu göster"), checked=settings.tips_on())
        self.body.addWidget(tips)
        again = Button(T_("Kapattığım İpuçlarını Yeniden Göster"), "tip")
        again.setAutoDefault(False)
        again.setEnabled(bool(settings.closed_tips()))
        again.clicked.connect(lambda: (settings.reset_tips(), tips.setChecked(True), again.setEnabled(False)))
        tips.toggled.connect(settings.set_tips)
        self.tips_box, self.tips_again = tips, again
        line = QHBoxLayout()
        line.addWidget(again)
        line.addStretch(1)
        self.body.addLayout(line)
        self.body.addSpacing(6)
        self.body.addWidget(QLabel(T_("Güvenli Çalışma"), objectName="Section"))
        self.recovery_box = QCheckBox(T_("Program beklenmedik kapanırsa kaydedilmemiş işi geri getir"),
                                      checked=settings.recovery_on())
        self.recovery_box.toggled.connect(settings.set_recovery)
        self.body.addWidget(self.recovery_box)
        self.resume_box = QCheckBox(T_("Belgeyi kaldığım sayfadan aç"), checked=settings.resume_on())
        self.resume_box.toggled.connect(settings.set_resume)
        self.body.addWidget(self.resume_box)
        shell_title = QLabel(T_("Windows Sağ Tık Menüsü"), objectName="Section")
        self.body.addSpacing(6)
        self.body.addWidget(shell_title)
        self.shell_box = QCheckBox(T_("Dosyaya sağ tıklayınca PDFPratik menüsü çıksın"), checked=settings.shell_menu())
        self.shell_box.setEnabled(sys.platform == "win32")
        self.shell_box.toggled.connect(self._shell)
        self.body.addWidget(self.shell_box)
        if PORTABLE:  # taşınabilir sürüm bilgisayarın kayıt defterine dokunmaz
            shell_title.hide()
            self.shell_box.hide()
        if UPDATES_ON:
            self.body.addSpacing(6)
            self.body.addWidget(QLabel(T_("Güncelleme"), objectName="Section"))
            updates = QCheckBox(T_("Açılışta yeni sürüm var mı bak"), checked=settings.check_updates())
            updates.toggled.connect(settings.set_check_updates)
            self.body.addWidget(updates)
            self.body.addWidget(QLabel(T_("Belgelerin hiçbir yere gönderilmez, yalnızca sürüm numarasına bakılır."), objectName="Sub"))
        self.body.addSpacing(6)
        self.body.addWidget(QLabel(T_("Yardım"), objectName="Section"))
        line = QHBoxLayout()
        self.guide_button = Button(T_("Kullanım Kılavuzu"), "guide")
        self.about_button = Button(T_("Hakkında ve İletişim"), "info")
        for button, key in ((self.guide_button, "guide"), (self.about_button, "about")):
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, k=key: self._help(k))
            line.addWidget(button)
        line.addStretch(1)
        self.body.addLayout(line)
        self.add_button(T_("Kapat"), True, "BrandButton", True)
        area.setFixedHeight(min(inner.sizeHint().height(), self.screen().availableGeometry().height() - 170))

    def _language(self, index: int) -> None:
        """Dil ayarı hemen kaydedilir; ekrandaki yazılar program yeniden açılınca değişir."""
        code = self.languages.itemData(index)
        settings.set_language(code)
        changed = code != lang.current().code
        self.language_note.setText(T_("Yeni dil, program yeniden açılınca geçerli olur.") if changed else "")
        self.language_note.setVisible(changed)
        self.restart_button.setVisible(changed)

    def _restart(self) -> None:
        self.restart = True
        self.accept()

    def _help(self, key: str) -> None:
        self.wanted = key
        self.accept()

    def _shell(self, on: bool) -> None:
        settings.set_shell_menu(on)
        if not SHELL_MENU_OK:  # Mağaza sürümünde menü pakettedir, bu ayarı kendisi okur
            return
        try:
            shell.install() if on else shell.remove()
        except OSError as exc:
            show_error(self, T_("Sağ tık menüsü değiştirilemedi: {0}").format(exc))
