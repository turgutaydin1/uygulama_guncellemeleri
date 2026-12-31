# Uygulama guncellemeleri

Her uygulama kendi klasorundeki `latest.json` dosyasini okur:

- `namazvakti/latest.json` - NamazVakti
- `hesabim/latest.json` - Hesabim
- `pdfpratik/latest.json` - PDFPratik (eski adi VavPDF)

APK dosyalari Release ekindedir. Etiketler uygulama adiyla baslar: `namazvakti-v5054`, `hesabim-v1`, `pdfpratik-v1`.

- `kamu-misafirhanesi/surum.json` - Kamu Misafirhanesi Sistemi (web, Windows yerel sunucu)

Bu uygulama APK degil; `kamu-misafirhanesi/Guncelleme.zip` dogrudan klasorde durur
(Release/etiket kullanilmaz). `surum.json` alanlari: `version`, `notes`, `zipUrl`, `sha256`.
