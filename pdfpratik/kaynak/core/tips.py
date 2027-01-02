"""İşlem sırasında gösterilen kısa ipuçları: anahtar -> (yazı, kılavuzdaki konu)."""
from core.lang import T_

TIPS = {
    # ekranlar
    "read": (T_("Fare tekerleği sayfa sayfa ilerler. Kesintisiz kaydırmak için soldaki Genişliğe Sığdır'a bas."),
             "oku"),
    "merge": (T_("Eklemek istediğin PDF'i bilgisayarındaki klasörden sürükle ve iki sayfanın arasına bırak."), "birlestir"),
    "split": (T_("Nasıl bölüneceğini seç, altta hangi dosyaların oluşacağını gör. Beğenmezsen kaydetmeden vazgeçebilirsin."), "bol"),
    "edit": (T_("Sayfayı tutup sürükleyerek sırasını değiştir. Üzerine gelince döndürme ve silme düğmeleri çıkar."), "sayfa"),
    "annotate": (T_("Önce soldan bir araç seç, sonra sayfada kullan. Beğenmezsen Ctrl+Z ile geri al."), "isaret"),
    # araçlar
    "select": (T_("Eklediğin yazıya veya şekle tıkla: sürükleyip taşı, Delete ile sil, yanındaki çubuktan rengini değiştir."), "isaret"),
    "text": (T_("Yazmak istediğin yere tıkla ve yaz. Bitince boş bir yere tıkla; yazıyı sonra da taşıyabilirsin."), "yazi"),
    "replace": (T_("Değiştireceğin satıra tıkla, yenisini yaz, sonra boş bir yere tıkla."), "yazi"),
    "deltext": (T_("Sileceğin yazının üzerinde sürükle. Arkadaki zemin olduğu gibi kalır."), "yazi"),
    "erase": (T_("Silinecek yeri çerçeve içine al. Zemin rengiyle doldurulur."), "yazi"),
    "swap": (T_("Listede değişmesini istemediğin yerin işaretini kaldır. Yeni kelime aynı yazı tipi, boy ve renkle yazılır."), "degistir"),
    "seal": (T_("Damgayı tutup istediğin yere sürükle, köşesinden büyüt veya küçült."), "damga"),
    "whiteout": (T_("Kapattığın yere yeni yazı yazmak için sonra Yazı Ekle'yi, resim koymak için Resim Ekle'yi kullan."), "yazi"),
    "image": (T_("Resmi tutup istediğin yere sürükle, köşesinden büyüt veya küçült. Delete tuşu siler."), "yazi"),
    "blackout": (T_("Çerçeve içine aldığın yerin altındaki bilgi de gerçekten silinir, yalnızca üstü boyanmaz."), "karart"),
    "highlight": (T_("Yazının üzerinde sürükle. Altında açılan renklerden seç, + ile istediğin rengi seçebilirsin."), "isaret"),
    "shape": (T_("Basılı tutup sürükleyerek çiz. Bırakınca hemen taşıyabilir, köşelerinden büyütebilirsin."), "isaret"),
    "note": (T_("Notu koyacağın yere tıkla. Üzerine gelince okunur, tıklayınca değişir."), "isaret"),
    "area": (T_("Alanı çerçeve içine al; altında Kırp, Farklı Kaydet, Kopyala, Karart, Beyazla Kapat, Alan Sil ve Her Yerde Kapat çıkar."), "alan"),
    "sign": (T_("İmzanı bir kez ekle, sonra sağdaki listeden sayfaya sürükle. Köşesinden tutup büyütebilirsin."), "imza"),
    # pencereler
    "compress": (T_("Resmi az olan belgeler pek küçülmez. “Kalan yer” satırı, dosyada yeri neyin tuttuğunu söyler."), "sikistir"),
    "encrypt": (T_("Parolanı bir yere not et. Unutulan açma parolası geri getirilemez."), "sifre"),
    "redact": (T_("Önce Tara'ya bas, listeden kapatılmasını istemediklerinin işaretini kaldır."), "karart"),
    "clean": (T_("Belgeyi birine göndermeden önce kullan. Sayfaların görünümü değişmez."), "temizlik"),
    "everywhere": (T_("“Benzer görüntü nerede varsa” seçeneği, simgenin başka sayfa ve yerlerdeki kopyalarını da bulur."), "kapat"),
    "compare": (T_("Sağdaki listede bir farka tıkla, iki belge de o yere gider."), "karsilastir"),
    "batch": (T_("Dosyaları bu pencereye sürükleyip bırakabilirsin. Sıralarını sürükleyerek ya da oklarla değiştir."), "toplu"),
    "stamp": (T_("Sağdaki önizleme ayarları değiştirdikçe yenilenir. Kapak sayfasını atlamak için sayfalara 2-10 gibi yaz."), "filigran"),
    "scan": (T_("Tarayıcın yoksa kâğıdın fotoğrafını bu pencereye sürükle. Sayfaların sırasını sürükleyerek değiştirebilirsin."), "tara"),
    "print": (T_("PDF almak istiyorsan yazdırma; Dosya > Farklı Kaydet yazıları seçilebilir bırakır ve kalite düşmez."), "yazdir"),
}
SHAPES = {"rect", "ellipse", "line", "arrow", "ink"}
MARKS = {"underline", "strikeout", "squiggly"}


def key_for_tool(tool: str) -> str:
    return "shape" if tool in SHAPES else "highlight" if tool in MARKS else tool
