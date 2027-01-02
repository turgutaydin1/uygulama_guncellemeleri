# PDFPratik

**Basit, kullanıcı dostu, tam teşekküllü.** Windows için ücretsiz PDF programı.

Birleştirme, bölme, sayfa düzenleme, Word / Excel / resme çevirme, küçültme, yazı ve resim ekleme, form doldurma,
imza, filigran, şifreleme, karartma, tarama ve OCR tek programda. Belgeler bilgisayardan çıkmaz.
Arayüz: Türkçe, İngilizce, Arapça, İspanyolca, Portekizce, Rusça.

## İndir
Kurulum dosyası: https://github.com/turgutaydin1/uygulama_guncellemeleri/releases (adı `pdfpratik-win-` ile başlayan sürümler)

## Kaynaktan çalıştırma (Windows)
Python 3.11 veya yenisi kuruluyken:

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python main.py
```

Testler: `.venv\Scripts\python -m pip install pytest`, sonra `.venv\Scripts\python -m pytest tests`

Kurulum dosyası hazırlama: `kurulum_yap.bat`. Microsoft Store paketi: `magaza_yap.bat`.

## Lisans
GNU AGPL-3.0, bkz. `LICENSE`. Kullanılan araçların lisansları `assets/licenses` klasöründedir.
PDFPratik adı ve logosu Turgut Aydın'a aittir.

---

**PDFPratik** is a free PDF app for Windows: merge, split, convert, edit, fill in forms, sign, encrypt, redact and OCR.
Documents never leave the computer. Licensed under the GNU AGPL-3.0.

Proje tasarım ve yazılım geliştirme: Turgut Aydın · turgutaydin1@gmail.com
