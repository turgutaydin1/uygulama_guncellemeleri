import os
import sys

if len(sys.argv) == 3 and sys.argv[1] == "--yardimci":  # ağır iş yapan yardımcı işlem (core/helper.py)
    from core.helper import worker
    raise SystemExit(worker(sys.argv[2]))

if len(sys.argv) == 3 and sys.argv[1] == "--yerlestir":  # taşınabilir sürümün güncellenmesi (core/placer.py)
    from core.placer import main as place
    raise SystemExit(place(sys.argv[2]))

# Dil her şeyden önce seçilir: metinlerin çoğu okunurken bir kez çevrilir
from core import lang, settings  # noqa: E402

_chosen = settings.language()
if not _chosen:
    from PySide6.QtCore import QLocale
    _chosen = lang.guessed(QLocale().uiLanguages())
lang.use(_chosen)

sag = None  # Windows sağ tık menüsünden gelen iş: (işlem, dosyalar)
if len(sys.argv) >= 2 and sys.argv[1] in ("--sag", "--menu-kur", "--menu-kaldir"):
    from core import shell
    if sys.argv[1] == "--sag":
        files = shell.collect(sys.argv[2], sys.argv[3:]) if len(sys.argv) > 3 else None
        if not files:
            raise SystemExit(0)  # dosyaları aynı anda başlayan öbür kopya aldı
        sag = sys.argv[2], files
    else:
        shell.install() if sys.argv[1] == "--menu-kur" else shell.remove()
        raise SystemExit(0)

import traceback

from PySide6.QtCore import QLibraryInfo, QLocale, Qt, QTimer, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from core.config import ICONS_DIR, SHELL_MENU_OK
from core.version import APP_NAME, APP_VERSION


def _set_windows_app_id() -> None:
    """Görev çubuğunda Python yerine PDFPratik ikonu görünsün."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)


def _install_error_handler(window) -> None:
    from core.lang import T_
    from ui.widgets import show_error

    def handler(kind, value, tb):
        if sys.stderr:
            traceback.print_exception(kind, value, tb)
        show_error(window, T_("Beklenmeyen bir hata oluştu:\n{0}: {1}").format(kind.__name__, value))

    sys.excepthook = handler


def _start(window, listener, job) -> None:
    _set_shell_menu()
    window.offer_recovery()
    if job[1]:
        listener.add(*job)


def _set_shell_menu() -> None:
    """Menü yoksa veya klasör taşındıysa yeniden kurar; Ayarlar'dan kapatıldıysa dokunmaz."""
    from core import shell
    try:
        if SHELL_MENU_OK and settings.shell_menu() and not shell.installed():
            shell.install()
    except OSError:
        pass  # kısıtlı bilgisayarda menü olmadan da çalışır


def main() -> int:
    if sys.stdout is None or sys.stderr is None:  # penceresiz Windows programında konsol yoktur
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    _set_windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setStyle("Fusion")
    code = lang.current().code
    QLocale.setDefault(QLocale("ar_AE" if code == "ar" else code))  # sayılar belgedeki gibi 1, 2, 3 yazılsın
    if lang.rtl():  # Arapça: bütün arayüz sağdan sola dizilir
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    translator = QTranslator(app)
    # Qt'nin kendi pencereleri (dosya seçme, yazdırma) de aynı dilde olsun
    if translator.load(f"qtbase_{code}", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    icon = QIcon(str(ICONS_DIR / "pdfpratik_icon.ico"))
    icon.addFile(str(ICONS_DIR / "pdfpratik_icon_256.png"))
    icon.addFile(str(ICONS_DIR / "pdfpratik_icon.png"))
    app.setWindowIcon(icon)

    if len(sys.argv) == 3 and sys.argv[1] == "--sina":
        from core.selftest import run
        return run(sys.argv[2])

    from ui.instance import Listener, hand_over
    job = sag or ("ac", [os.path.abspath(p) for p in app.arguments()[1:]])
    if hand_over(*job):
        return 0
    from ui.main_window import MainWindow
    from ui.theme import theme

    theme.apply(settings.theme())
    window = MainWindow()
    app.aboutToQuit.connect(window.renderer.shutdown)
    _install_error_handler(window)
    window.showMaximized()  # üst menüdeki bütün yazılar sığsın
    listener = Listener(window.run_job, parent=window)
    QTimer.singleShot(200, window, lambda: _start(window, listener, job))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
