"""Microsoft Store icin ekran goruntuleri uretir (uygulamanin kendisinden, ekranda pencere acmadan).

    python tools/ekran_goruntusu.py

Ciktilar: kurulum/magaza/ekran_goruntuleri/*.png  (1920x1080, Store'a yuklenmeye uygun)
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

# Not: offscreen platform kullanilmaz; orada Qt font veritabani bos kalip yazilar kutucuk cikiyor.
# Bunun yerine pencere ekranin cok disina tasinir, boylece kullaniciya gorunmeden yakalanir.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OUT = ROOT / "kurulum" / "magaza" / "ekran_goruntuleri"
W, H = 1920, 1080


def ornek_pdf() -> Path:
    """Okuyucu ekran goruntusu icin gercekci, cok sayfali Turkce ornek belge."""
    import pymupdf

    path = OUT / "_ornek.pdf"
    doc = pymupdf.open()
    # Turkce karakterlerin dogru gorunmesi icin Arial gomulur (Windows'ta her zaman vardir).
    arial = r"C:\Windows\Fonts\arial.ttf"
    baslik = "Yıllık Faaliyet Raporu 2026"
    govde = (
        "Bu belge PDFPratik ile görüntülenmektedir. PDFPratik; birleştirme, bölme, sıkıştırma, "
        "dönüştürme, düzenleme, imzalama ve güvenlik işlemlerini tek bir sade programda toplar.\n\n"
        "Tüm işlemler doğrudan bilgisayarınızda yapılır; belgeleriniz hiçbir yere gönderilmez. "
        "İnternet bağlantısı gerekmez, uygulama çevrimdışı tam olarak çalışır.\n\n"
        "Aşağıdaki bölümlerde örnek içerik yer almaktadır. Sayfalar arasında gezinebilir, "
        "yazıları arayabilir, notlar ekleyebilir ve belgeyi dilediğiniz biçime dönüştürebilirsiniz."
    )
    for n in range(1, 4):
        page = doc.new_page()
        page.insert_font(fontname="F0", fontfile=arial)
        page.insert_text((72, 90), baslik, fontsize=22, fontname="F0", fontfile=arial, color=(0.03, 0.09, 0.16))
        page.insert_text((72, 120), f"Bölüm {n}", fontsize=14, fontname="F0", fontfile=arial, color=(0.03, 0.57, 0.70))
        page.insert_textbox(pymupdf.Rect(72, 150, 523, 760), govde, fontsize=12, fontname="F0", fontfile=arial,
                            color=(0.12, 0.16, 0.22), align=0)
        page.insert_text((72, 800), f"Sayfa {n} / 3", fontsize=10, fontname="F0", fontfile=arial, color=(0.5, 0.5, 0.5))
    doc.save(path)
    doc.close()
    return path


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    from PySide6.QtCore import QLocale, Qt
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    QLocale.setDefault(QLocale("tr_TR"))

    from core import settings
    from ui.main_window import MainWindow
    from ui.theme import theme

    # --- Kullanicinin GERCEK ayarlarina hic yazma: tum yazicilari etkisiz yap ---
    _noop = lambda *a, **k: None
    for _w in ("add_recent", "set_last_page", "set_scan_choices", "close_tip", "set_theme",
               "set_check_updates", "set_shell_menu", "set_recovery", "set_resume", "set_tips",
               "remind_update_later", "set_update_seen", "clear_recent", "remove_recent"):
        setattr(settings, _w, _noop)
    # Panelde kisisel dosya GORUNMESIN: sahte ornek liste (gercek son dosyalar okunmaz)
    _ornek = [r"C:\Belgeler\Sözleşme.pdf", r"C:\Belgeler\Muhasebe\Fatura.pdf",
              r"C:\Belgeler\Toplantı Sunumu.pdf"]
    settings.recent_files = lambda: list(_ornek)
    settings.check_updates = lambda: False   # acilista guncelleme sorusu/penceresi cikmasin
    settings.update_asked = lambda: True

    def pump(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.02)

    def snap(win, name: str, wait: float = 0.4) -> None:
        pump(wait)  # arka plan render islerinin (sayfa goruntusu) bitmesini bekle
        win.grab().save(str(OUT / name))
        print(f"  {name}")

    def build(suffix: str):
        from PySide6.QtCore import Qt
        win = MainWindow()
        win.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        win.resize(W, H)
        win.move(-30000, -30000)   # ekranin cok disi: kullaniciya gorunmez
        win.show()
        for _ in range(8):
            app.processEvents()
        return win

    shots = []
    # 1) Aydinlik tema: ana sayfa
    theme.apply("light")
    win = build("light")
    win.show_home()
    snap(win, "01_ana_sayfa.png"); shots.append("01_ana_sayfa.png")

    # 2) Aydinlik tema: okuyucu (ornek belge acik)
    pdf = ornek_pdf()
    try:
        win.run_job("ac", [str(pdf)])
    except Exception as exc:
        print("  (okuyucu acilamadi:", exc, ")")
    snap(win, "02_okuyucu.png", wait=3.5); shots.append("02_okuyucu.png")
    win.close()

    # 3) Karanlik tema: ana sayfa
    theme.apply("dark")
    win2 = build("dark")
    win2.show_home()
    snap(win2, "03_ana_sayfa_karanlik.png"); shots.append("03_ana_sayfa_karanlik.png")
    win2.close()

    pdf.unlink(missing_ok=True)
    print(f"\n{len(shots)} ekran goruntusu uretildi -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
