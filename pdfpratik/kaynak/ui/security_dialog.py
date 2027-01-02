"""Güvenlik Merkezi: şifreleme ve kilit açma, toplu karartma, derin temizlik."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QRadioButton, QScrollArea, QStackedWidget,
                               QVBoxLayout, QWidget)

from core import redactor, security
from core.pdf_document import MUPDF_LOCK, PdfDocument
from core.security import Protection
from ui.theme import theme
from ui.tips import TipLine
from ui.widgets import Button, run_busy, show_error
from core.lang import T_, rtl


def _password(label: str) -> QLineEdit:
    edit = QLineEdit()
    edit.setEchoMode(QLineEdit.EchoMode.Password)
    edit.setAccessibleName(label)
    return edit


def _text(text: str, name: str = "Sub") -> QLabel:
    label = QLabel(text, objectName=name)
    label.setWordWrap(True)
    return label


class StrengthBar(QWidget):
    """Üç bölmeli parola güç göstergesi."""
    COLORS = {1: "#DC2626", 2: "#D97706", 3: "#16A34A"}

    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.parts = [QFrame() for _ in range(3)]
        for part in self.parts:
            part.setFixedHeight(4)
            row.addWidget(part, 1)
        self.label = QLabel("", objectName="Sub")
        self.label.setMinimumWidth(44)
        row.addWidget(self.label)
        self.show_strength("")

    def show_strength(self, password: str) -> None:
        level, name = security.strength(password)
        self.label.setText(name)
        self.setAccessibleName(T_("Parola gücü: {0}").format(name) if name else T_("Parola gücü"))
        for n, part in enumerate(self.parts, 1):
            color = self.COLORS[level] if n <= level else theme.hex("line")
            part.setStyleSheet(f"background-color: {color}; border-radius: 2px;")


class SecurityDialog(QDialog):
    """Kapanınca seçilen iş şu alanlarda durur: `protection`, `clean` veya `redaction`; `suffix` önerilen dosya adı."""

    def __init__(self, parent, document: PdfDocument, first: str = "encrypt"):
        super().__init__(parent)
        self.setWindowTitle(T_("Güvenlik Merkezi"))
        self.setMinimumSize(600, 600)
        self.resize(620, 640)
        self.protection: Protection | None = None
        self.clean: set[str] = set()
        self.redaction: tuple[redactor.Scan, list[redactor.Match], bool] | None = None  # son değer: siyah mı
        self.suffix = ""
        self.document, self.base = document, document.base
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 18, 24, 20)
        box.setSpacing(14)
        tabs = QHBoxLayout()
        group = QButtonGroup(self)
        self.stack = QStackedWidget()
        self.tabs = {}
        for key, text, icon, build in (("encrypt", T_("Şifrele / Kilit Aç"), "lock", self._encrypt_page),
                                       ("redact", T_("Toplu Karartma"), "redact", self._redact_page),
                                       ("clean", T_("Derin Temizlik"), "sanitize", self._clean_page)):
            button = Button(text, icon, "RibbonButton")
            button.setCheckable(True)
            button.setAutoDefault(False)
            if rtl():  # seçilince kalınlaşan Arapça yazı düğmeye sığsın
                button.setMinimumWidth(button.sizeHint().width() + 16)
            index = self.stack.addWidget(build())
            button.clicked.connect(lambda _=False, i=index: self.stack.setCurrentIndex(i))
            group.addButton(button)
            tabs.addWidget(button)
            self.tabs[key] = button
        tabs.addStretch(1)
        box.addLayout(tabs)
        box.addWidget(self.stack, 1)
        self.tabs[first].click()

    @staticmethod
    def _page() -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(9)
        return page, box

    @staticmethod
    def _finish(box: QVBoxLayout, *buttons: Button) -> None:
        box.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        for button in buttons:
            row.addWidget(button)
        box.addLayout(row)

    # ---- A: şifrele, kilit aç
    def _encrypt_page(self) -> QWidget:
        page, box = self._page()
        box.addWidget(TipLine("encrypt"))
        if self.base.protected:
            self._unlock_part(box)
            box.addSpacing(10)
        box.addWidget(QLabel(T_("Şifrele"), objectName="Section"))
        box.addWidget(_text(T_("Belge AES-256 ile şifrelenir. Asıl dosyan şifresiz olarak yerinde kalır.")))
        form = QFormLayout()
        form.setVerticalSpacing(7)
        self.first, self.second = _password(T_("Açma parolası")), _password(T_("Açma parolası (tekrar)"))
        self.meter = StrengthBar()
        form.addRow(T_("Açma parolası"), self.first)
        form.addRow("", self.meter)
        form.addRow(T_("Açma parolası (tekrar)"), self.second)
        self.owner = _password(T_("İzin parolası"))
        self.owner.setPlaceholderText(T_("isteğe bağlı"))
        form.addRow(T_("İzin parolası"), self.owner)
        box.addLayout(form)
        self.allow = {}
        for key, text in (("allow_print", T_("Yazdırmaya izin ver")), ("allow_copy", T_("Metin ve görsel kopyalamaya izin ver")),
                          ("allow_modify", T_("Düzenlemeye izin ver"))):
            check = QCheckBox(text, checked=True)
            check.toggled.connect(self._check_encrypt)
            self.allow[key] = check
            box.addWidget(check)
        self.warning = _text("")
        box.addWidget(self.warning)
        self.encrypt_button = Button(T_("Şifrele ve Göster"), "lock", "PrimaryButton")
        self.encrypt_button.clicked.connect(self._encrypt)
        self._finish(box, self.encrypt_button)
        for edit in (self.first, self.second, self.owner):
            edit.textChanged.connect(self._check_encrypt)
        self._check_encrypt()
        return page

    def _wanted(self) -> Protection:
        return Protection(self.first.text(), self.owner.text(), **{k: c.isChecked() for k, c in self.allow.items()})

    def _check_encrypt(self) -> None:
        p = self._wanted()
        self.meter.show_strength(p.password)
        problem = ""
        if p.password != self.second.text() and (self.second.text() or not p.password):
            problem = T_("İki açma parolası aynı değil.")
        elif p.owner and p.owner == p.password:
            problem = T_("İzin parolası açma parolasından farklı olmalı.")
        note = T_("Açma parolasını unutursan belge bir daha açılamaz.")
        if p.restricted and not p.owner:
            note = T_("İzin parolası yazmazsan bu kısıtlar sonradan kimse tarafından kaldırılamaz.")
        elif not p.password and p.owner:
            note = T_("Belge parolasız açılır; işaretini kaldırdığın izinler için izin parolası sorulur.")
        self.warning.setText(problem or note)
        opened = bool(p.password) and p.password == self.second.text()
        limited = not p.password and not self.second.text() and bool(p.owner) and p.restricted
        self.encrypt_button.setEnabled((opened or limited) and not problem)

    def _encrypt(self) -> None:
        self.protection, self.suffix = self._wanted(), T_(" - şifreli")
        self.accept()

    def _unlock_part(self, box: QVBoxLayout) -> None:
        box.addWidget(QLabel(T_("Kilit Aç"), objectName="Section"))
        row = QHBoxLayout()
        if self.base.owner:
            box.addWidget(_text(T_("Belgenin parolası ve kısıtları kaldırılmış bir kopyası yeni sekmede açılır.")))
            row.addStretch(1)
        else:
            box.addWidget(_text(T_("Bu belgeyi koruyan kişi bazı kısıtlar koymuş. Kaldırmak için izin parolasını yaz.")))
            self.unlock_edit = _password(T_("Belgenin izin parolası"))
            row.addWidget(self.unlock_edit, 1)
        self.unlock_button = Button(T_("Kilidi Aç ve Göster"), "unlock", "BrandButton")
        self.unlock_button.setAutoDefault(False)
        self.unlock_button.clicked.connect(self._unlock)
        row.addWidget(self.unlock_button)
        box.addLayout(row)
        self.unlock_note = _text("")
        self.unlock_note.hide()
        box.addWidget(self.unlock_note)

    def _unlock(self) -> None:
        if not self.base.owner and not self.base.unlock(self.unlock_edit.text()):
            self.unlock_note.setText(T_("İzin parolası yanlış."))
            self.unlock_note.show()
            return
        self.protection, self.suffix = Protection(), T_(" - kilitsiz")
        self.accept()

    # ---- B: toplu karartma
    def _redact_page(self) -> QWidget:
        page, box = self._page()
        box.addWidget(TipLine("redact"))
        self.scan: redactor.Scan | None = None
        box.addWidget(_text(T_("Seçtiğin bilgiler bütün belgede aranır. Uygulayınca altındaki yazı ve görüntü yeni dosyadan kalıcı olarak silinir. Sonucu önce yeni sekmede görürsün.")))
        grid = QGridLayout()
        self.kinds = {}
        for n, (key, text) in enumerate(redactor.KINDS.items()):
            check = QCheckBox(text, checked=True)
            check.toggled.connect(self._forget_scan)
            self.kinds[key] = check
            grid.addWidget(check, n // 2, n % 2)
        box.addLayout(grid)
        self.words = QPlainTextEdit(placeholderText=T_("Özel kelimeler: isim, firma adı, tutar… Virgülle veya alt alta yaz."))
        self.words.setAccessibleName(T_("Özel kelimeler"))
        self.words.setFixedHeight(58)
        self.words.setTabChangesFocus(True)
        self.words.textChanged.connect(self._forget_scan)
        box.addWidget(self.words)
        row = QHBoxLayout()
        self.scan_button = Button(T_("Tara"), "search", "BrandButton")
        self.scan_button.setAutoDefault(False)
        self.scan_button.clicked.connect(self._scan)
        row.addWidget(self.scan_button)
        self.found = QLabel("", objectName="Section")
        row.addWidget(self.found, 1)
        self.toggle = Button(T_("Hiçbirini Seçme"))
        self.toggle.setAutoDefault(False)
        self.toggle.clicked.connect(self._toggle_all)
        self.toggle.hide()
        row.addWidget(self.toggle)
        box.addLayout(row)
        self.list = QListWidget()
        self.list.setAccessibleName(T_("Bulunan eşleşmeler"))
        self.list.itemChanged.connect(self._count)
        box.addWidget(self.list, 1)
        self.redact_note = _text("")
        box.addWidget(self.redact_note)
        self.redact_button = Button(T_("Karart ve Göster"), "redact", "PrimaryButton")
        self.redact_button.clicked.connect(self._redact)
        self.redact_button.setEnabled(False)
        row = QHBoxLayout()
        row.addWidget(QLabel(T_("Kapatma rengi:")))
        self.black, self.blend = QRadioButton(T_("Siyah"), checked=True), QRadioButton(T_("Sayfa rengi"))
        self.blend.setToolTip(T_("Silinen yer çevresindeki renkle doldurulur, karartma belli olmaz"))
        row.addWidget(self.black)
        row.addWidget(self.blend)
        row.addStretch(1)
        row.addWidget(self.redact_button)
        box.addLayout(row)
        return page

    def _forget_scan(self) -> None:
        self.scan = None
        self.list.clear()
        self.found.setText("")
        self.redact_note.setText("")
        self.toggle.hide()
        self.redact_button.setEnabled(False)

    def _scan(self) -> None:
        self._forget_scan()
        kinds = [k for k, c in self.kinds.items() if c.isChecked()]
        words = redactor.split_words(self.words.toPlainText())
        if not kinds and not words:
            self.found.setText(T_("Aranacak bir şey seç."))
            return
        pages, base = self.document.pages, self.base
        try:
            result = run_busy(self, T_("Belge taranıyor…"), lambda report: redactor.scan(pages, base, kinds, words, report),
                              progress=True)
        except InterruptedError:
            return
        except Exception as exc:
            show_error(self, T_("Belge taranamadı: {0}").format(exc))
            return
        self.scan = result
        self.list.blockSignals(True)
        for m in result.matches:
            place = m.where if m.page < 0 else T_("Sayfa {0}").format(m.page + 1)
            item = QListWidgetItem(f"{place}   •   {redactor.SINGLE[m.kind]}:  {m.text}")
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setData(Qt.ItemDataRole.UserRole, m)
            self.list.addItem(item)
        self.list.blockSignals(False)
        notes = []
        if result.unreadable:
            some = ", ".join(str(n + 1) for n in result.unreadable[:8]) + ("…" if len(result.unreadable) > 8 else "")
            notes.append(T_("DİKKAT: {0} sayfada okunabilen yazı yok, oralar taranamadı ({1}). Önce üst menüden Taranmışı Metne Çevir'i kullan.").format(len(result.unreadable), some))
        if result.flattened:
            notes.append(T_("Form alanı veya yorumlarda da eşleşme var; yeni dosyada bunlar düz sayfa içeriği olacak."))
        if result.attachments:
            notes.append(T_("Belgeye ekli {0} dosyanın içi taranmadı.").format(result.attachments))
        self.redact_note.setText(" ".join(notes))
        self.toggle.setVisible(bool(result.matches))
        self._count()

    def _chosen(self) -> list[redactor.Match]:
        items = (self.list.item(i) for i in range(self.list.count()))
        return [i.data(Qt.ItemDataRole.UserRole) for i in items if i.checkState() == Qt.CheckState.Checked]

    def _count(self) -> None:
        total, chosen = self.list.count(), len(self._chosen())
        self.found.setText((T_("{0} eşleşme bulundu").format(total) + (T_(", {0} seçili").format(chosen) if chosen != total else ""))
                           if total else T_("Eşleşme bulunamadı"))
        self.toggle.setText(T_("Hiçbirini Seçme") if chosen else T_("Hepsini Seç"))
        self.redact_button.setEnabled(chosen > 0)

    def _toggle_all(self) -> None:
        state = Qt.CheckState.Unchecked if self._chosen() else Qt.CheckState.Checked
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(state)
        self.list.blockSignals(False)
        self._count()

    def _redact(self) -> None:
        self.redaction = self.scan, self._chosen(), self.black.isChecked()
        self.accept()

    # ---- C: derin temizlik
    def _clean_page(self) -> QWidget:
        page, box = self._page()
        box.addWidget(TipLine("clean"))
        with MUPDF_LOCK:
            traces = security.inspect(self.base.doc, self.base.data)
        found = [t for t in traces if t.count]
        box.addWidget(_text(T_("Belgeyi göndermeden önce içindeki gizli verileri siler. Görünen sayfalar değişmez.")))
        box.addWidget(QLabel(T_("{0} tür gizli veri bulundu").format(len(found)) if found else T_("Gizli veri bulunamadı"),
                             objectName="Section"))
        self.traces, self._found = {}, found
        inner = QWidget()
        rows = QVBoxLayout(inner)
        rows.setContentsMargins(0, 0, 8, 0)
        rows.setSpacing(6)
        for t in found:
            check = QCheckBox(f"{t.title}: {t.count}", checked=t.key != "hidden_text")  # taramada arama bu yazıyla yapılır
            check.toggled.connect(self._check_clean)
            self.traces[t.key] = check
            rows.addWidget(check)
            for text in filter(None, (t.meaning, T_("Bulunan: {0}").format(t.detail) if t.detail else "", t.warning)):
                label = _text(text)
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setContentsMargins(26, 0, 0, 0)
                rows.addWidget(label)
        for t in traces:
            if not t.count:
                rows.addWidget(QLabel(T_("{0}: yok").format(t.title), objectName="Sub"))
        rows.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(inner)
        box.addWidget(area, 1)
        self.clean_button = Button(T_("Temizle ve Göster"), "sanitize", "PrimaryButton")
        self.clean_button.clicked.connect(self._clean)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.clean_button)
        box.addLayout(row)
        self._check_clean()
        return page

    def _check_clean(self) -> None:
        self.clean_button.setEnabled(any(c.isChecked() for c in self.traces.values()))

    def _clean(self) -> None:
        self.clean = {k for k, c in self.traces.items() if c.isChecked()}
        self.removed = [t.summary for t in self._found if t.key in self.clean]
        self.suffix = T_(" - temiz")
        self.accept()
