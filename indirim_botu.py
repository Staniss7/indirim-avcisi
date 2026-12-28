import re
import os
import json
import html
import gzip
import base64
import imaplib
import email
import urllib.request
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET
from email.header import decode_header
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import List, Dict, Tuple, Optional

import urllib.request
import urllib.error
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import List, Dict

# ==============================================================================
# AYARLAR VE KURALLAR
# ==============================================================================

# İndirim kodlarını metin içinden yakalamak için kullanılan Regex (Düzenli İfade) kalıpları.
# Türkiye'deki e-ticaret sitelerinde genelde "kod: XXX", "kupon: XXX" şeklinde paylaşılır.
KOD_KALIPLARI = [
    r"(?:kod|kupon|indirim kodu|promosyon kodu)[\s:=-]+([A-Z0-9]{4,20})\b",
    r"\b([A-Z]{2,10}[0-9]{2,6})\b"  # Örn: SEPETTE50, YEMEK100, KIS2026
]

# Yanlışlıkla indirim kodu sanılabilecek yaygın kelimeler (Kara Liste / Filtre)
YASAKLI_KELIMELER = {
    "HTTP", "HTTPS", "HTML", "CODE", "TL10", "GB128", "GB256", 
    "MBPS", "KAMPANYA", "INDIRIM", "FIRSAT", "UCRETSIZ", "BEDAVA"
}

# Takip edilecek örnek RSS / Fırsat kaynakları (İstediğin kaynakları buraya ekleyebilirsin)
KAYNAKLAR = [
    {
        "isim": "ShiftDelete.Net",
        "url": "https://shiftdelete.net/feed"
    },
    {
        "isim": "Webtekno",
        "url": "https://www.webtekno.com/rss.xml"
    },
    {
        "isim": "Trendyol İndirim (Google Haberler)",
        "url": "https://news.google.com/rss/search?q=trendyol+indirim+kodu+OR+kupon&hl=tr&gl=TR&ceid=TR:tr"
    },
    {
        "isim": "Hepsiburada İndirim (Google Haberler)",
        "url": "https://news.google.com/rss/search?q=hepsiburada+indirim+kodu+OR+kupon&hl=tr&gl=TR&ceid=TR:tr"
    },
    {
        "isim": "Yemeksepeti Kupon (Google Haberler)",
        "url": "https://news.google.com/rss/search?q=yemeksepeti+indirim+kodu+OR+kupon&hl=tr&gl=TR&ceid=TR:tr"
    },
    {
        "isim": "Getir İndirim (Google Haberler)",
        "url": "https://news.google.com/rss/search?q=getir+indirim+kodu+OR+kampanya&hl=tr&gl=TR&ceid=TR:tr"
    },
    {
        "isim": "Amazon TR Fırsat (Google Haberler)",
        "url": "https://news.google.com/rss/search?q=amazon+türkiye+indirim+OR+kupon&hl=tr&gl=TR&ceid=TR:tr"
    },
    # Derin Google Haberler Sorguları (Son 7 gün + TL/% filtreli)
    {
        "isim": "Derin Arama: Market & Yemek (Son 7 Gün)",
        "url": "https://news.google.com/rss/search?q=(yemeksepeti+OR+getir+OR+migros)+(%22indirim+kodu%22+OR+%22kupon%22+OR+%22kampanya%22)+TL+when:7d&hl=tr&gl=TR&ceid=TR:tr"
    },
    {
        "isim": "Derin Arama: E-Ticaret (Son 7 Gün)",
        "url": "https://news.google.com/rss/search?q=(trendyol+OR+hepsiburada+OR+n11+OR+amazon)+(%22indirim+kodu%22+OR+%22sepette%22+OR+%22kupon%22)+when:7d&hl=tr&gl=TR&ceid=TR:tr"
    },
    {
        "isim": "Derin Arama: Banka Cashback (Son 7 Gün)",
        "url": "https://news.google.com/rss/search?q=(papara+OR+nays+OR+tosla+OR+enpara)+(cashback+OR+%22nakit+iade%22+OR+kampanya)+when:7d&hl=tr&gl=TR&ceid=TR:tr"
    },
    # Strateji 7 & Hızlı Adım 2: Yılbaşı 2027, Fiyat Hatası, Ekşi Sözlük & Boşa Çıkan Kod Aramaları
    {
        "isim": "Yılbaşı 2027 & Yıl Sonu Fırsatları",
        "url": "https://news.google.com/rss/search?q=(y%C4%B1lba%C5%9F%C4%B1+OR+2027+OR+%22y%C4%B1l+sonu%22)+(%22indirim+kodu%22+OR+kupon+OR+kampanya+OR+indirim)+when:7d&hl=tr&gl=TR&ceid=TR:tr"
    },
    {
        "isim": "Boşa Çıkacak & Hediye Kodları",
        "url": "https://news.google.com/rss/search?q=(%22kullanmayacak+olan%22+OR+%22bo%C5%9Fa+%C3%A7%C4%B1kacak%22+OR+%22tek+kullan%C4%B1ml%C4%B1k%22+OR+%22hediye+kodu%22)+when:7d&hl=tr&gl=TR&ceid=TR:tr"
    },
    {
        "isim": "Ekşi Sözlük Kupon & İndirim",
        "url": "https://news.google.com/rss/search?q=site:eksisozluk.com+(%22indirim+kodu%22+OR+kupon+OR+kampanya)+when:7d&hl=tr&gl=TR&ceid=TR:tr"
    },
    {
        "isim": "Fiyat Hatası & Dip Fiyat Radarı",
        "url": "https://news.google.com/rss/search?q=(%22fiyat+hatas%C4%B1%22+OR+%22dip+fiyat%22+OR+%22tarihi+dip%22+OR+%22fla%C5%9F+indirim%22)+when:7d&hl=tr&gl=TR&ceid=TR:tr"
    }
]

# Takip edilecek herkese açık Telegram fırsat kanalları (sadece @ olmadan kullanıcı adını yaz)
# İstediğin yeni Türk indirim/kupon kanallarının kullanıcı adını bu listeye ekleyebilir veya çıkarabilirsin.
TELEGRAM_KANALLARI = [
    "sicakfirsatlar",
    "indirimkodlari",
    "indirimavcisi",
    "firsaturunleri",
    "firsatkapani",
    "kuponkodu",
    "indirimlerim",
    "trendyolindirim",
    "hepsiburadafirsat",
    "amazonfirsat",
    "yemeksepetikupon",
    "ucuzlukfirsatlari",
    "bedavafirsat",
    "gununfirsatlari",
    # Yeni eklenen herkese açık fırsat kanalları
    "bayanaktuel",
    "firsatlarco"
]

# Doğrudan HTML olarak taranacak kampanya ve kupon web siteleri
WEB_SITELERI = [
    {"isim": "Teknosa Kampanyalar", "url": "https://www.teknosa.com/kampanyalar"},
    {"isim": "Tatilsepeti Kampanyalar", "url": "https://www.tatilsepeti.com/kampanya"},
    {"isim": "KuponCepte", "url": "https://www.kuponcepte.com.tr"},
    {"isim": "Kuponla (Market)", "url": "https://kuponla.com/kategori/market/"},
    {"isim": "İndirim.in (Market & Gıda)", "url": "https://indirimkodu.indirim.in/kategori/market-gida"},
    {"isim": "İndirimKuponum (Market)", "url": "https://indirimkuponum.net/kupon-kategorisi/market/"},
    {"isim": "KuponBurada (Market & Gıda)", "url": "https://www.kuponburada.com/kategori/market-gida/"},
    # Banka ve Ödeme Kuruluşu (Cashback) Kampanya Sayfaları
    {"isim": "Papara Cashback", "url": "https://www.papara.com/cashback"},
    {"isim": "Nays Kampanyalar", "url": "https://www.naysapp.com.tr/firsatlar"},
    {"isim": "Tosla Kampanyalar", "url": "https://tosla.com/kampanyalar"},
    {"isim": "Enpara Kampanyalar", "url": "https://www.qnbfinansbank.enpara.com/kampanyalar"}
]

# Strateji 1: YouTube Yayıncı RSS Açıklama Avı (Sponsor / İndirim Kodu)
# İstediğin Türk içerik üreticilerinin kanal ID'lerini bu listeye ekleyebilirsin.
YOUTUBE_KANALLARI = [
    {"isim": "ShiftDelete.Net YouTube", "channel_id": "UCzNu79N8Lq1wUY52MkhWKSA"},
    {"isim": "TeknoSeyir YouTube", "channel_id": "UCFIHrIGT0MBMRHzQtmzOWlQ"},
    {"isim": "Mesut Çevik YouTube", "channel_id": "UCOFafpmI_dt8SxisbKniN4A"},
    {"isim": "Yusuf İpek YouTube", "channel_id": "UCVBX2n_5egE9XuJL8NUS0Xg"},
    {"isim": "Evrim Ağacı YouTube", "channel_id": "UCatnasFAiXUvWwH8NlSdd3A"}
]

# Strateji 2: Podcast Bölüm Notları ("Show Notes") RSS Taraması
PODCAST_KAYNAKLARI = [
    {"isim": "Üretim Bandı Podcast", "url": "https://www.spreaker.com/show/2760879/episodes/feed"},
    {"isim": "talkcast Podcast", "url": "https://anchor.fm/s/4d1ec0ec/podcast/rss"}
]

# Strateji 7: Kişisel Google Alerts -> RSS Köprüsü
# Google Alerts'te "Teslim etme yeri: RSS akışı" seçip aldığın URL'leri buraya ekle.
GOOGLE_ALERTS_RSS = [
    # {"isim": "Google Alert: Çalışan Kod", "url": "https://www.google.com.tr/alerts/feeds/..."}
]

# Strateji 4: Sitemap.xml Erken Uyarı Sistemi (Yayına yeni giren kampanya sayfaları)
SITEMAP_KAYNAKLARI = [
    {"isim": "Teknosa Sitemap", "url": "https://www.teknosa.com/sitemap.xml"},
    {"isim": "Tatilsepeti Sitemap", "url": "https://www.tatilsepeti.com/sitemap.xml"},
    {"isim": "KuponCepte Sitemap", "url": "https://www.kuponcepte.com.tr/sitemap.xml"},
    {"isim": "KuponBurada Sitemap", "url": "https://www.kuponburada.com/sitemap.xml"}
]

# Strateji 8: Sezonsal Kod Desen Motoru (Yılbaşı / Ocak 2027)
SEZONSAL_2027_SABLONLARI = [
    {"marka": "Genel E-Ticaret", "kodlar": ["YILBASI2027", "OCAK2027", "KIS2027", "HOSGELDIN2027"], "link": "https://www.trendyol.com", "aciklama": "Yılbaşı ve Ocak 2027 dönemi sık kullanılan tahmini kampanya kodları (sepette test et)."},
    {"marka": "Yemek & Market", "kodlar": ["YEMEK50", "YEMEK100", "ILKSIPARIS", "SEPETTE50"], "link": "https://www.yemeksepeti.com", "aciklama": "Yemek ve market platformlarında sık tekrarlanan ilk sipariş/sepet kodu kalıpları."}
]

# Strateji 11: "Ölümsüz Taban" - Arkadaşını Getir / Davet Kodları Vitrini
# Kendi gerçek davet kodlarını veya resmi ilk sipariş kampanyalarını aşağıya ekleyebilirsin.
DAVET_KODLARI = [
    {
        "kaynak": "Davet Kodu: Resmi Vitrini",
        "baslik": "Kendi yemek, market veya cüzdan davet kodlarını buradan veya '+' butonuyla sabitleyebilirsin.",
        "olasi_kodlar": [],
        "link": "https://www.papara.com/cashback",
        "tur": "davet",
        "etiket": "Her Zaman Çalışan"
    }
]

# Strateji 12: Canlılık Skoru için pozitif ve negatif yorum/metin sinyalleri
POZITIF_SINYALLER = ["çalıştı", "calisti", "eyvallah", "kaptım", "kaptim", "oldu", "geçerli", "gecerli", "aktif", "teşekkür"]
NEGATIF_SINYALLER = ["bitti", "limit doldu", "geçersiz", "gecersiz", "olmuyor", "tükendi", "tukendi", "kapandı", "süresi doldu", "sona erdi"]

# ==============================================================================
# YARDIMCI FONKSİYONLAR
# ==============================================================================

def metinden_kod_cikar(metin: str) -> List[str]:
    """
    Verilen başlık veya açıklama metninin içinde indirim kodu arar.
    Bulduğu aday kodları temizleyip liste olarak döndürür.
    """
    if not metin:
        return []
    
    bulunan_kodlar = set()
    temiz_metin = metin.upper()  # Regex eşleşmesi için büyük harfe çeviriyoruz

    for kalip in KOD_KALIPLARI:
        eslesmeler = re.findall(kalip, temiz_metin, re.IGNORECASE)
        for kod in eslesmeler:
            kod_buyuk = kod.strip().upper()
            # En az 4 karakterli, yasaklı kelimelerde olmayan ve sadece sayıdan oluşmayan kodları al
            if len(kod_buyuk) >= 4 and kod_buyuk not in YASAKLI_KELIMELER and not kod_buyuk.isdigit():
                bulunan_kodlar.add(kod_buyuk)

    return list(bulunan_kodlar)


def xml_tag_adi(tag: str) -> str:
    """XML namespace önekini temizleyerek sade etiket adını döndürür."""
    return tag.split("}", 1)[-1].lower() if "}" in tag else tag.lower()


def html_temizle(metin: str) -> str:
    """HTML etiketlerini ve HTML entity karakterlerini temizler."""
    if not metin:
        return ""
    temiz = re.sub(r"<br\s*/?>", " ", metin, flags=re.IGNORECASE)
    temiz = re.sub(r"<[^>]+>", " ", temiz)
    temiz = html.unescape(temiz)
    return re.sub(r"\s+", " ", temiz).strip()


def url_metin_getir(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 15) -> str:
    """
    Belirtilen URL'den içeriği gzip desteğiyle indirir ve Türkçe karakterlere
    uygun şekilde string olarak döndürür.
    """
    varsayilan_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept-Encoding": "gzip, identity"
    }
    if headers:
        varsayilan_headers.update(headers)

    istek = urllib.request.Request(url, headers=varsayilan_headers)
    with urllib.request.urlopen(istek, timeout=timeout) as yanit:
        ham_veri = yanit.read()
        encoding = (yanit.headers.get("Content-Encoding") or "").lower()
        if "gzip" in encoding or ham_veri[:2] == b"\x1f\x8b":
            ham_veri = gzip.decompress(ham_veri)

    try:
        return ham_veri.decode("utf-8")
    except UnicodeDecodeError:
        return ham_veri.decode("iso-8859-9", errors="ignore")


def url_bayt_getir(url: str, timeout: int = 15) -> bytes:
    """Görsel OCR için ham dosya baytlarını indirir."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    istek = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(istek, timeout=timeout) as yanit:
        return yanit.read()


def tarih_parse_et(tarih_str: str) -> Optional[datetime]:
    """Farklı tarih formatlarını (RFC 2822, ISO 8601 vb.) datetime nesnesine çevirir."""
    if not tarih_str:
        return None
    temiz = tarih_str.strip()
    try:
        dt = parsedate_to_datetime(temiz)
        return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt
    except Exception:
        pass

    iso_aday = temiz.replace("Z", "").split("+")[0]
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(iso_aday[:19], fmt)
        except ValueError:
            continue
    return None


def firsat_turu_ve_etiket_belirle(metin: str, varsayilan_tur: str = "genel", varsayilan_etiket: str = "") -> Tuple[str, str]:
    """
    Metin içeriğine bakarak fırsatın kategorisini (boşa çıkacak kod, fiyat hatası,
    yılbaşı 2027 vb.) ve arayüzde görünecek kısa etiketini belirler.
    """
    kucuk = (metin or "").lower()

    # Strateji 10: Boşa çıkacak / tek kullanımlık hediye kodları
    bosa_kelimeler = ["kullanmayacak", "boşa çıkacak", "bosa cikacak", "tek kullanımlık", "salla kazan", "gnç", "hediye kodu", "kodu veriyorum"]
    if any(k in kucuk for k in bosa_kelimeler):
        return "bosa_cikacak", "Boşa Çıkan Kod"

    # Strateji 9: Kuponsuz indirim / Fiyat hatası radarı
    flas_kelimeler = ["fiyat hatası", "fiyat hatasi", "yanlış fiyat", "dip fiyat", "tarihi dip", "flaş indirim", "flas indirim"]
    yuksek_yuzde = re.search(r"%\s*([5-9][0-9])\b", kucuk)
    if any(k in kucuk for k in flas_kelimeler) or yuksek_yuzde:
        return "flas", "Fiyat Hatası / Flaş"

    # Hızlı Adım 2: Yılbaşı 2027 özel etiketi
    if any(k in kucuk for k in ["yılbaşı", "yilbasi", "2027", "yıl sonu", "yil sonu"]):
        return "yilbasi", "Yılbaşı 2027"

    return varsayilan_tur, varsayilan_etiket


def canlilik_skoru_hesapla(
    metin: str,
    tarih_str: str = "",
    pozitif_oy: int = 0,
    negatif_oy: int = 0,
    tur: str = "genel"
) -> Tuple[int, int, int]:
    """
    Strateji 12 Canlılık Skoru Formülü:
    S = max(0, min(100, 70 + 10 * N_pozitif - 20 * N_negatif - 2 * t_saat))
    Dönüş: (skor, pozitif_sayisi, negatif_sayisi)
    """
    if tur == "davet":
        return 95, max(pozitif_oy, 1), 0

    kucuk = (metin or "").lower()
    metin_poz = sum(1 for k in POZITIF_SINYALLER if k in kucuk)
    metin_neg = sum(1 for k in NEGATIF_SINYALLER if k in kucuk)

    toplam_poz = pozitif_oy + metin_poz
    toplam_neg = negatif_oy + metin_neg

    saat_farki = 0.0
    dt = tarih_parse_et(tarih_str)
    if dt:
        fark = (datetime.now() - dt).total_seconds() / 3600.0
        saat_farki = max(0.0, fark)

    skor = int(round(70 + (10 * toplam_poz) - (20 * toplam_neg) - (2 * saat_farki)))
    skor = max(0, min(100, skor))
    return skor, toplam_poz, toplam_neg


def gorselden_kod_oku(gorsel_url: str) -> str:
    """
    Strateji 6: Banner ve ekran görüntülerindeki metin/kupon kodlarını okur.
    GEMINI_API_KEY tanımlıysa Gemini Vision REST API kullanır; değilse sistemde
    kuruluysa yerel Tesseract OCR dener. Hiçbiri yoksa güvenle boş string döner.
    """
    if not gorsel_url or not gorsel_url.startswith("http"):
        return ""

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    tesseract_uygun = False
    try:
        import io
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
        tesseract_uygun = True
    except ImportError:
        tesseract_uygun = False

    if not gemini_key and not tesseract_uygun:
        return ""

    try:
        img_bytes = url_bayt_getir(gorsel_url, timeout=12)

        # 1. Öncelik: Gemini Vision API (ekstra Python paketi gerektirmez)
        if gemini_key:
            model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
            endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
            mime = "image/png" if gorsel_url.lower().endswith(".png") else "image/jpeg"
            payload = {
                "contents": [{
                    "parts": [
                        {"text": "Bu görseldeki indirim kodu, kupon kodu, kampanya oranı ve şartları varsa sadece kısa Türkçe metin olarak yaz. Yoksa 'YOK' yaz."},
                        {"inline_data": {"mime_type": mime, "data": base64.b64encode(img_bytes).decode("ascii")}}
                    ]
                }]
            }
            istek = urllib.request.Request(
                endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST"
            )
            with urllib.request.urlopen(istek, timeout=20) as yanit:
                veri = json.loads(yanit.read().decode("utf-8", errors="ignore"))
                parcalar = veri.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                metin = " ".join(p.get("text", "") for p in parcalar).strip()
                if metin and metin.upper() != "YOK":
                    return metin

        # 2. Yedek: Yerel Tesseract OCR (Türkçe dil paketi)
        if tesseract_uygun:
            import io
            import pytesseract  # type: ignore
            from PIL import Image  # type: ignore
            gorsel = Image.open(io.BytesIO(img_bytes))
            return pytesseract.image_to_string(gorsel, lang="tur").strip()
    except Exception as e:
        print(f"[!] Görsel OCR hatası ({gorsel_url}): {e}")

    return ""


def firsat_kaydi_olustur(
    kaynak: str,
    baslik: str,
    tam_metin: str,
    link: str,
    tarih: str,
    varsayilan_tur: str = "genel",
    varsayilan_etiket: str = "",
    ek_kodlar: Optional[List[str]] = None
) -> Dict:
    """Tüm tarama modüllerinin ortak ve temiz JSON çıktısı üretmesini sağlar."""
    kodlar = list(dict.fromkeys((ek_kodlar or []) + metinden_kod_cikar(tam_metin)))
    tur, etiket = firsat_turu_ve_etiket_belirle(tam_metin, varsayilan_tur, varsayilan_etiket)
    tarih_degeri = (tarih or datetime.now().strftime("%Y-%m-%d %H:%M:%S")).strip()
    skor, poz, neg = canlilik_skoru_hesapla(tam_metin, tarih_degeri, tur=tur)

    return {
        "kaynak": kaynak,
        "baslik": html_temizle(baslik)[:240],
        "olasi_kodlar": kodlar,
        "link": (link or "").strip(),
        "tarih": tarih_degeri,
        "taranma_zamani": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "tur": tur,
        "etiket": etiket,
        "canlilik_skoru": skor,
        "pozitif_sinyal": poz,
        "negatif_sinyal": neg
    }


def rss_kaynagini_tara(kaynak_adi: str, rss_url: str) -> List[Dict]:
    """
    Belirtilen RSS veya Atom (Google Alerts dahil) adresine istek atar,
    XML verisini ayrıştırır ve içinde indirim/kupon geçen fırsatları ayıklar.
    """
    bulunan_firsatlar = []
    headers = {
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8"
    }

    try:
        print(f"[*] '{kaynak_adi}' taranıyor: {rss_url}")
        xml_metni = url_metin_getir(rss_url, headers=headers, timeout=15)
        kok = ET.fromstring(xml_metni.encode("utf-8", errors="ignore"))

        # Hem RSS (<item>) hem de Atom / Google Alerts (<entry>) akışlarını destekle
        ogeler = [el for el in kok.iter() if xml_tag_adi(el.tag) in ("item", "entry")]
        print(f"[+] {len(ogeler)} adet güncel içerik bulundu. Analiz ediliyor...")

        anahtar_kelimeler = [
            "indirim", "kupon", "promosyon", "indirim kodu", "ücretsiz", "bedava",
            "kampanya", "fırsat", "bedavaya", "fiyat hatası", "dip fiyat", "cashback",
            "nakit iade", "hediye kodu", "boşa çıkacak", "kullanmayacak", "yılbaşı", "2027"
        ]

        for oge in ogeler:
            baslik = ""
            link = ""
            aciklama = ""
            tarih = ""

            for cocuk in list(oge):
                ad = xml_tag_adi(cocuk.tag)
                if ad == "title" and not baslik:
                    baslik = cocuk.text or ""
                elif ad == "link":
                    href = cocuk.attrib.get("href", "")
                    if href:
                        link = href
                    elif cocuk.text and not link:
                        link = cocuk.text
                elif ad in ("description", "summary", "content") and not aciklama:
                    aciklama = cocuk.text or ""
                elif ad in ("pubdate", "published", "updated") and not tarih:
                    tarih = cocuk.text or ""

            temiz_baslik = html_temizle(baslik)
            temiz_aciklama = html_temizle(aciklama)
            tam_metin = f"{temiz_baslik} {temiz_aciklama}"

            if any(re.search(rf"\b{re.escape(kelime)}\b", tam_metin.lower()) for kelime in anahtar_kelimeler):
                bulunan_firsatlar.append(
                    firsat_kaydi_olustur(
                        kaynak=kaynak_adi,
                        baslik=temiz_baslik,
                        tam_metin=tam_metin,
                        link=link,
                        tarih=tarih
                    )
                )

    except urllib.error.HTTPError as e:
        print(f"[!] HTTP Engeli/Hatası ({kaynak_adi}): {e.code} - {e.reason}")
    except urllib.error.URLError as e:
        print(f"[!] Bağlantı hatası ({kaynak_adi}): {e.reason}")
    except ET.ParseError as e:
        print(f"[!] XML/RSS ayrıştırma hatası ({kaynak_adi}): {e}")
    except Exception as e:
        print(f"[!] Beklenmeyen bir hata oluştu ({kaynak_adi}): {e}")

    return bulunan_firsatlar


def telegram_kanalini_tara(kanal_adi: str) -> List[Dict]:
    """
    Herkese açık Telegram kanalının web önizlemesini (t.me/s/KANAL) tarar.
    Mesaj metinleri, boşa çıkacak tek kullanımlık kodlar, canlılık sinyalleri ve
    opsiyonel görsel OCR desteğini içerir.
    """
    bulunan_firsatlar = []
    url = f"https://t.me/s/{kanal_adi}"
    try:
        print(f"[*] Telegram kanalı taranıyor: @{kanal_adi}")
        sayfa = url_metin_getir(url, timeout=15)
        bloklar = sayfa.split('class="tgme_widget_message_wrap')

        for blok in bloklar[1:][-25:]:
            post_eslesme = re.search(r'data-post="([^"]+)"', blok)
            post_link = f"https://t.me/{post_eslesme.group(1)}" if post_eslesme else url

            metin_eslesme = re.search(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', blok, flags=re.DOTALL)
            ham_mesaj = html_temizle(metin_eslesme.group(1)) if metin_eslesme else ""

            tarih_eslesme = re.search(r'<time[^>]*datetime="([^"]+)"', blok)
            tarih = tarih_eslesme.group(1) if tarih_eslesme else datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            # Strateji 6: Telegram görsel bağlantısını yakala ve OCR aktifse oku
            ocr_metni = ""
            gorsel_eslesme = re.search(r"background-image:url\('([^']+)'\)", blok)
            if gorsel_eslesme:
                ocr_metni = gorselden_kod_oku(gorsel_eslesme.group(1))

            tam_metin = f"{ham_mesaj} {ocr_metni}".strip()
            if not tam_metin:
                continue

            ilgili_mi = any(
                k in tam_metin.lower()
                for k in ["indirim", "kupon", "kod", "fırsat", "kampanya", "%", "tl", "ücretsiz", "bedava", "hediye", "fiyat hatası", "kullanmayacak"]
            )
            if not ilgili_mi:
                continue

            baslik_ozet = tam_metin[:180] + ("..." if len(tam_metin) > 180 else "")
            bulunan_firsatlar.append(
                firsat_kaydi_olustur(
                    kaynak=f"Telegram (@{kanal_adi})",
                    baslik=baslik_ozet,
                    tam_metin=tam_metin,
                    link=post_link,
                    tarih=tarih,
                    varsayilan_tur="genel",
                    varsayilan_etiket="Görsel OCR" if ocr_metni else ""
                )
            )
        print(f"[+] Telegram @{kanal_adi} üzerinden {len(bulunan_firsatlar)} fırsat bulundu.")
    except Exception as e:
        print(f"[!] Telegram tarama hatası (@{kanal_adi}): {e}")

    return bulunan_firsatlar


def web_sitesi_tara(site_adi: str, site_url: str) -> List[Dict]:
    """
    Belirtilen kampanya/kupon veya banka cashback sayfasının HTML içeriğini
    tarayarak bağlantılı başlıkları ve içindeki indirim kodlarını ayıklar.
    """
    bulunan_firsatlar = []
    try:
        print(f"[*] Web sitesi taranıyor: '{site_adi}' ({site_url})")
        sayfa = url_metin_getir(site_url, timeout=15)
        parsed_base = urllib.parse.urlparse(site_url)
        anahtar_kelimeler = ["indirim", "kupon", "kampanya", "fırsat", "cashback", "iade", "hediye", "kod", "%", "tl", "2027", "yılbaşı"]

        # Bağlantı (<a>) etiketlerinden başlık + link çiftlerini topla
        gorulen_basliklar = set()
        for href, icerik in re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', sayfa, flags=re.IGNORECASE | re.DOTALL):
            temiz_metin = html_temizle(icerik)
            if len(temiz_metin) < 18 or len(temiz_metin) > 220:
                continue
            if not any(k in temiz_metin.lower() for k in anahtar_kelimeler):
                continue
            if temiz_metin in gorulen_basliklar:
                continue

            tam_link = urllib.parse.urljoin(f"{parsed_base.scheme}://{parsed_base.netloc}", href)
            if not tam_link.startswith("http"):
                continue

            gorulen_basliklar.add(temiz_metin)
            bulunan_firsatlar.append(
                firsat_kaydi_olustur(
                    kaynak=site_adi,
                    baslik=temiz_metin,
                    tam_metin=temiz_metin,
                    link=tam_link,
                    tarih=datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                )
            )
            if len(bulunan_firsatlar) >= 15:
                break

        print(f"[+] '{site_adi}' üzerinden {len(bulunan_firsatlar)} fırsat bulundu.")
    except urllib.error.HTTPError as e:
        print(f"[!] Web sitesi HTTP engeli/hatası ({site_adi}): {e.code} - {e.reason}")
    except Exception as e:
        print(f"[!] Web sitesi tarama hatası ({site_adi}): {e}")

    return bulunan_firsatlar


def youtube_altyazi_kodu_bul(video_id: str) -> str:
    """
    Opsiyonel: youtube-transcript-api yüklüyse videonun otomatik Türkçe/İngilizce
    altyazısında sponsor veya indirim kodu geçen bölümü döndürür.
    """
    if not video_id:
        return ""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore
        satirlar = YouTubeTranscriptApi.get_transcript(video_id, languages=["tr", "en"])
        eslesen = [
            s.get("text", "") for s in satirlar
            if any(k in s.get("text", "").lower() for k in ["indirim", "kupon", "sponsor", "kod", "sepette", "yüzde"])
        ]
        return " ".join(eslesen[:8])
    except Exception:
        return ""


def youtube_rss_tara(kanal_adi: str, channel_id: str) -> List[Dict]:
    """
    Strateji 1: YouTube yayıncılarının ücretsiz Atom RSS akışını tarayarak video
    açıklamalarındaki (ve opsiyonel altyazılardaki) influencer kodlarını yakalar.
    """
    bulunan_firsatlar = []
    rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    try:
        print(f"[*] YouTube RSS taranıyor: {kanal_adi}")
        xml_metni = url_metin_getir(rss_url, timeout=15)
        kok = ET.fromstring(xml_metni.encode("utf-8", errors="ignore"))
        girdiler = [el for el in kok.iter() if xml_tag_adi(el.tag) == "entry"]

        for girdi in girdiler[:10]:
            baslik = ""
            link = ""
            aciklama = ""
            yayin_tarihi = ""
            video_id = ""

            for el in girdi.iter():
                ad = xml_tag_adi(el.tag)
                if ad == "title" and not baslik and el.text:
                    baslik = el.text
                elif ad == "link" and el.attrib.get("href") and not link:
                    link = el.attrib.get("href", "")
                elif ad == "description" and el.text and len(el.text) > len(aciklama):
                    aciklama = el.text
                elif ad == "published" and el.text and not yayin_tarihi:
                    yayin_tarihi = el.text
                elif ad == "videoid" and el.text and not video_id:
                    video_id = el.text

            birlesik = f"{baslik} {aciklama}"
            if not any(k in birlesik.lower() for k in ["indirim", "kupon", "özel kod", "ozel kod", "sponsor", "kampanya", "sepette", "fırsat"]):
                continue

            altyazi_metni = youtube_altyazi_kodu_bul(video_id)
            tam_metin = f"{birlesik} {altyazi_metni}".strip()
            bulunan_firsatlar.append(
                firsat_kaydi_olustur(
                    kaynak=f"YouTube ({kanal_adi.replace(' YouTube', '')})",
                    baslik=f"{baslik} — Video açıklamasında indirim/sponsor fırsatı!",
                    tam_metin=tam_metin,
                    link=link or f"https://www.youtube.com/watch?v={video_id}",
                    tarih=yayin_tarihi,
                    varsayilan_tur="influencer",
                    varsayilan_etiket="YouTube Sponsoru"
                )
            )
        print(f"[+] {kanal_adi} üzerinde {len(bulunan_firsatlar)} sponsorlu/indirimli video bulundu.")
    except Exception as e:
        print(f"[!] YouTube RSS tarama hatası ({kanal_adi}): {e}")

    return bulunan_firsatlar


def podcast_rss_tara(podcast_adi: str, rss_url: str) -> List[Dict]:
    """
    Strateji 2: Podcast bölüm notlarındaki (Show Notes) sponsor linkleri ve
    indirim kodlarını tarar.
    """
    bulunan_firsatlar = []
    try:
        print(f"[*] Podcast RSS taranıyor: {podcast_adi}")
        xml_metni = url_metin_getir(rss_url, timeout=15)
        kok = ET.fromstring(xml_metni.encode("utf-8", errors="ignore"))
        ogeler = [el for el in kok.iter() if xml_tag_adi(el.tag) == "item"]

        for oge in ogeler[:12]:
            baslik = ""
            aciklama = ""
            link = ""
            tarih = ""
            for cocuk in list(oge):
                ad = xml_tag_adi(cocuk.tag)
                if ad == "title" and cocuk.text:
                    baslik = cocuk.text
                elif ad in ("description", "summary", "encoded") and cocuk.text and len(cocuk.text) > len(aciklama):
                    aciklama = cocuk.text
                elif ad == "link" and cocuk.text and not link:
                    link = cocuk.text
                elif ad == "pubdate" and cocuk.text and not tarih:
                    tarih = cocuk.text

            temiz_not = html_temizle(aciklama)
            tam_metin = f"{baslik} {temiz_not}"
            if any(k in tam_metin.lower() for k in ["indirim", "kupon", "kod", "sponsor", "bedava", "ücretsiz", "kampanya"]):
                bulunan_firsatlar.append(
                    firsat_kaydi_olustur(
                        kaynak=f"Podcast ({podcast_adi.replace(' Podcast', '')})",
                        baslik=f"{baslik} — Bölüm notlarında indirim/sponsor kodu olabilir",
                        tam_metin=tam_metin,
                        link=link or rss_url,
                        tarih=tarih,
                        varsayilan_tur="influencer",
                        varsayilan_etiket="Podcast Sponsoru"
                    )
                )
        print(f"[+] {podcast_adi} üzerinde {len(bulunan_firsatlar)} fırsat bölümü bulundu.")
    except Exception as e:
        print(f"[!] Podcast RSS tarama hatası ({podcast_adi}): {e}")

    return bulunan_firsatlar


def sitemap_tara(marka_adi: str, sitemap_url: str) -> List[Dict]:
    """
    Strateji 4: Markaların sitemap.xml dosyalarını tarayarak yayına yeni giren
    kampanya/indirim/yılbaşı 2027 sayfalarını erken yakalar.
    """
    bulunan_firsatlar = []
    anahtarlar = ["kampanya", "indirim", "kupon", "firsat", "ozel", "hediye", "yilbasi", "2027"]
    sinir_tarih = datetime.now() - timedelta(days=7)

    try:
        print(f"[*] Sitemap erken uyarı taranıyor: {marka_adi}")
        xml_metni = url_metin_getir(sitemap_url, timeout=15)
        kok = ET.fromstring(xml_metni.encode("utf-8", errors="ignore"))

        url_adaylari = []
        if xml_tag_adi(kok.tag) == "sitemapindex":
            alt_haritalar = []
            for sm in kok.iter():
                if xml_tag_adi(sm.tag) == "sitemap":
                    loc = next((c.text.strip() for c in sm if xml_tag_adi(c.tag) == "loc" and c.text), "")
                    if loc and any(k in loc.lower() for k in ["kampanya", "campaign", "page", "promo", "kupon", "post"]):
                        alt_haritalar.append(loc)
            for alt_url in alt_haritalar[:2]:
                try:
                    alt_xml = url_metin_getir(alt_url, timeout=12)
                    alt_kok = ET.fromstring(alt_xml.encode("utf-8", errors="ignore"))
                    url_adaylari.extend([el for el in alt_kok.iter() if xml_tag_adi(el.tag) == "url"])
                except Exception:
                    continue
        else:
            url_adaylari = [el for el in kok.iter() if xml_tag_adi(el.tag) == "url"]

        for u in url_adaylari:
            loc = ""
            lastmod = ""
            for c in list(u):
                ad = xml_tag_adi(c.tag)
                if ad == "loc" and c.text:
                    loc = c.text.strip()
                elif ad == "lastmod" and c.text:
                    lastmod = c.text.strip()

            if not loc or not any(k in loc.lower() for k in anahtarlar):
                continue

            dt = tarih_parse_et(lastmod)
            if dt and dt < sinir_tarih:
                continue
            if not dt and not any(k in loc.lower() for k in ["2027", "yilbasi", "ocak"]):
                continue

            slug = urllib.parse.urlparse(loc).path.strip("/").split("/")[-1]
            slug_temiz = re.sub(r"[-_]+", " ", urllib.parse.unquote(slug)).title()
            if len(slug_temiz) < 5:
                continue

            bulunan_firsatlar.append(
                firsat_kaydi_olustur(
                    kaynak=f"Sitemap ({marka_adi.replace(' Sitemap', '')})",
                    baslik=f"YENİ SAYFA: {slug_temiz}",
                    tam_metin=f"{slug_temiz} {loc}",
                    link=loc,
                    tarih=lastmod or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    varsayilan_etiket="Erken Uyarı"
                )
            )
            if len(bulunan_firsatlar) >= 8:
                break

        print(f"[+] {marka_adi} üzerinden {len(bulunan_firsatlar)} yeni kampanya sayfası yakalandı.")
    except Exception as e:
        print(f"[!] Sitemap tarama hatası ({marka_adi}): {e}")

    return bulunan_firsatlar


def _imap_baslik_coz(baslik: str) -> str:
    """MIME kodlanmış e-posta konu başlıklarını okunabilir Türkçe metne çevirir."""
    parcalar = decode_header(baslik or "")
    sonuc = []
    for veri, charset in parcalar:
        if isinstance(veri, bytes):
            sonuc.append(veri.decode(charset or "utf-8", errors="ignore"))
        else:
            sonuc.append(str(veri))
    return "".join(sonuc).strip()


def ebulten_imap_tara() -> List[Dict]:
    """
    Strateji 3: 'Gelen Kutusu Bal Küpü' - Özel e-bülten e-posta adresine gelen
    kampanya maillerini IMAP üzerinden okur ve indirim kodlarını ayıklar.
    GitHub Secrets: IMAP_HOST, IMAP_USER, IMAP_PASS (opsiyonel: IMAP_PORT).
    """
    host = os.environ.get("IMAP_HOST", "").strip()
    user = os.environ.get("IMAP_USER", "").strip()
    password = os.environ.get("IMAP_PASS", "").strip()
    port = int(os.environ.get("IMAP_PORT", "993"))

    if not (host and user and password):
        print("[i] E-Bülten IMAP bilgileri ayarlanmamış (opsiyonel), atlanıyor.")
        return []

    bulunan_firsatlar = []
    try:
        print(f"[*] E-Bülten bal küpü taranıyor: {host}")
        baglanti = imaplib.IMAP4_SSL(host, port)
        baglanti.login(user, password)
        baglanti.select("INBOX")

        durum, mesaj_idleri = baglanti.search(None, "ALL")
        if durum != "OK" or not mesaj_idleri or not mesaj_idleri[0]:
            baglanti.logout()
            return []

        idler = mesaj_idleri[0].split()[-25:]
        for mid in reversed(idler):
            _, veri = baglanti.fetch(mid, "(RFC822)")
            if not veri or not isinstance(veri[0], tuple):
                continue

            msg = email.message_from_bytes(veri[0][1])
            konu = _imap_baslik_coz(msg.get("Subject", ""))
            gonderen = _imap_baslik_coz(msg.get("From", "E-Bülten"))
            tarih = msg.get("Date", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

            govde = ""
            if msg.is_multipart():
                for parca in msg.walk():
                    tip = parca.get_content_type()
                    if tip in ("text/plain", "text/html"):
                        payload = parca.get_payload(decode=True)
                        if payload:
                            govde += " " + payload.decode(parca.get_content_charset() or "utf-8", errors="ignore")
            else:
                payload = msg.get_payload(decode=True)
                if payload:
                    govde = payload.decode(msg.get_content_charset() or "utf-8", errors="ignore")

            link_eslesme = re.search(r'https?://[^\s"\'<>]+', govde)
            link = link_eslesme.group(0) if link_eslesme else ""
            temiz_govde = html_temizle(govde)
            tam_metin = f"{konu} {temiz_govde}"

            if any(k in tam_metin.lower() for k in ["indirim", "kupon", "kod", "sana özel", "sana ozel", "sepette", "%", "tl"]):
                gonderen_kisa = re.sub(r"<[^>]+>", "", gonderen).strip() or "E-Bülten"
                bulunan_firsatlar.append(
                    firsat_kaydi_olustur(
                        kaynak=f"E-Bülten ({gonderen_kisa[:24]})",
                        baslik=konu or "Özel e-bülten kampanyası",
                        tam_metin=tam_metin[:3000],
                        link=link,
                        tarih=tarih,
                        varsayilan_etiket="E-Bülten Özel"
                    )
                )
        baglanti.logout()
        print(f"[+] E-Bülten üzerinden {len(bulunan_firsatlar)} fırsat bulundu.")
    except Exception as e:
        print(f"[!] E-Bülten IMAP tarama hatası: {e}")

    return bulunan_firsatlar


def meta_ad_library_tara() -> List[Dict]:
    """
    Strateji 5: Meta Reklam Kütüphanesi (Ad Library) resmi Graph API üzerinden
    Türkiye'de aktif 'indirim kodu' / 'kupon' reklamlarını çeker.
    GitHub Secrets: META_AD_LIBRARY_TOKEN tanımlıysa çalışır.
    """
    token = os.environ.get("META_AD_LIBRARY_TOKEN", "").strip()
    if not token:
        print("[i] META_AD_LIBRARY_TOKEN ayarlanmamış (opsiyonel), atlanıyor.")
        return []

    bulunan_firsatlar = []
    parametreler = urllib.parse.urlencode({
        "access_token": token,
        "ad_reached_countries": '["TR"]',
        "ad_active_status": "ACTIVE",
        "search_terms": "indirim kodu",
        "fields": "page_name,ad_creative_bodies,ad_snapshot_url,ad_delivery_start_time",
        "limit": 20
    })
    url = f"https://graph.facebook.com/v19.0/ads_archive?{parametreler}"
    try:
        print("[*] Meta Reklam Kütüphanesi taranıyor (TR aktif reklamlar)...")
        yanit_metni = url_metin_getir(url, timeout=15)
        veri = json.loads(yanit_metni)
        for reklam in veri.get("data", []):
            sayfa_adi = reklam.get("page_name", "Meta Reklam")
            govdeler = reklam.get("ad_creative_bodies", []) or []
            metin = " ".join(govdeler).strip()
            link = reklam.get("ad_snapshot_url", "https://www.facebook.com/ads/library/")
            tarih = reklam.get("ad_delivery_start_time", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            if metin:
                bulunan_firsatlar.append(
                    firsat_kaydi_olustur(
                        kaynak=f"Meta Reklam ({sayfa_adi})",
                        baslik=metin[:180],
                        tam_metin=metin,
                        link=link,
                        tarih=tarih,
                        varsayilan_etiket="Aktif Reklam"
                    )
                )
        print(f"[+] Meta Reklam Kütüphanesi üzerinden {len(bulunan_firsatlar)} aktif reklam bulundu.")
    except Exception as e:
        print(f"[!] Meta Reklam Kütüphanesi hatası: {e}")

    return bulunan_firsatlar


def sezonsal_kod_tahminleri_uret(mevcut_veriler: List[Dict]) -> List[Dict]:
    """
    Strateji 8: Yılbaşı/Ocak 2027 kalıplarını ve arşivde tekrar eden kod
    yapılarını analiz ederek test edilebilir 'Tahmini' kod kartları üretir.
    """
    sonuclar = []
    kod_frekans: Dict[str, int] = {}
    for kayit in mevcut_veriler:
        if kayit.get("tur") == "tahmini":
            continue
        for kod in kayit.get("olasi_kodlar", []) or []:
            k = kod.strip().upper()
            kod_frekans[k] = kod_frekans.get(k, 0) + 1

    tekrar_edenler = [k for k, v in sorted(kod_frekans.items(), key=lambda x: x[1], reverse=True) if v >= 2][:4]
    if tekrar_edenler:
        sonuclar.append({
            "kaynak": "Desen Motoru (Arşiv Analizi)",
            "baslik": "Geçmiş taramalarda en sık tekrar eden aday kodlar — sepette tekrar test edilebilir.",
            "olasi_kodlar": tekrar_edenler,
            "link": "https://www.trendyol.com",
            "tarih": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "taranma_zamani": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "tur": "tahmini",
            "etiket": "Tahmini Kod",
            "canlilik_skoru": 65,
            "pozitif_sinyal": 0,
            "negatif_sinyal": 0
        })

    for sablon in SEZONSAL_2027_SABLONLARI:
        sonuclar.append({
            "kaynak": f"Tahmin ({sablon['marka']})",
            "baslik": sablon["aciklama"],
            "olasi_kodlar": sablon["kodlar"],
            "link": sablon["link"],
            "tarih": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "taranma_zamani": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "tur": "tahmini",
            "etiket": "Tahmini Kod",
            "canlilik_skoru": 60,
            "pozitif_sinyal": 0,
            "negatif_sinyal": 0
        })

    return sonuclar


def davet_vitrini_olustur() -> List[Dict]:
    """Strateji 11: Süresi dolmayan davet / ilk sipariş vitrini kayıtlarını hazırlar."""
    liste = []
    for d in DAVET_KODLARI:
        liste.append({
            "kaynak": d.get("kaynak", "Davet Kodu"),
            "baslik": d.get("baslik", ""),
            "olasi_kodlar": d.get("olasi_kodlar", []),
            "link": d.get("link", "#"),
            "tarih": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "taranma_zamani": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "tur": "davet",
            "etiket": d.get("etiket", "Her Zaman Çalışan"),
            "canlilik_skoru": 95,
            "pozitif_sinyal": 1,
            "negatif_sinyal": 0
        })
    return liste


def reddit_tara(alt_dizin: str = "Turkey") -> List[Dict]:
    """
    Reddit üzerinden API anahtarı gerektirmeden (.json) son indirim/kampanya
    başlıklarını tarar.
    """
    bulunan_firsatlar = []
    url = f"https://www.reddit.com/r/{alt_dizin}/search.json?q=indirim+OR+kupon+OR+kampanya&restrict_sr=1&sort=new&t=month&limit=15"
    headers = {
        "User-Agent": "IndirimAvcisiBot/1.0 (https://github.com/Staniss7/indirim-avcisi)"
    }
    try:
        print(f"[*] Reddit taranıyor: r/{alt_dizin}")
        istek = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(istek, timeout=15) as yanit:
            veri = json.loads(yanit.read().decode("utf-8", errors="ignore"))

        gonderiler = veri.get("data", {}).get("children", [])
        for g in gonderiler:
            d = g.get("data", {})
            baslik = d.get("title", "").strip()
            metin = d.get("selftext", "")
            permalink = "https://www.reddit.com" + d.get("permalink", "")
            created_utc = d.get("created_utc")
            tarih_str = datetime.fromtimestamp(created_utc).strftime("%Y-%m-%d %H:%M:%S") if created_utc else datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            kodlar = metinden_kod_cikar(f"{baslik} {metin}")
            if baslik:
                bulunan_firsatlar.append(
                    firsat_kaydi_olustur(
                        kaynak=f"Reddit (r/{alt_dizin})",
                        baslik=baslik,
                        tam_metin=f"{baslik} {metin}",
                        link=permalink,
                        tarih=tarih_str,
                        ek_kodlar=kodlar
                    )
                )
        print(f"[+] Reddit r/{alt_dizin} üzerinden {len(bulunan_firsatlar)} içerik bulundu.")
    except Exception as e:
        print(f"[!] Reddit tarama hatası (r/{alt_dizin}): {e}")
    return bulunan_firsatlar


def epic_games_ucretsiz_tara() -> List[Dict]:
    """
    Epic Games Store'un herkese açık JSON API'sinden şu an ücretsiz olan
    oyunları çeker.
    """
    bulunan_firsatlar = []
    url = "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions?locale=tr-TR&country=TR&allowCountries=TR"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    try:
        print("[*] Epic Games ücretsiz oyunlar taranıyor...")
        istek = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(istek, timeout=15) as yanit:
            veri = json.loads(yanit.read().decode("utf-8", errors="ignore"))

        elemanlar = veri.get("data", {}).get("Catalog", {}).get("searchStore", {}).get("elements", [])
        for oyun in elemanlar:
            fiyat = oyun.get("price", {}).get("totalPrice", {}).get("discountPrice")
            if fiyat == 0:
                baslik = oyun.get("title", "").strip()
                slug = oyun.get("productSlug") or oyun.get("catalogNs", {}).get("mappings", [{}])[0].get("pageSlug", "")
                link = f"https://store.epicgames.com/tr/p/{slug}" if slug else "https://store.epicgames.com/tr/free-games"
                if baslik:
                    bulunan_firsatlar.append(
                        firsat_kaydi_olustur(
                            kaynak="Epic Games (Ücretsiz)",
                            baslik=f"ÜCRETSİZ OYUN: {baslik} şu an Epic Games'te bedava!",
                            tam_metin=f"Ücretsiz oyun {baslik} %100 indirim bedava",
                            link=link,
                            tarih=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            varsayilan_tur="flas",
                            varsayilan_etiket="Ücretsiz %100"
                        )
                    )
        print(f"[+] Epic Games üzerinde {len(bulunan_firsatlar)} ücretsiz oyun bulundu.")
    except Exception as e:
        print(f"[!] Epic Games tarama hatası: {e}")
    return bulunan_firsatlar


def tarih_son_1_ay_mi(tarih_str: str, gun_siniri: int = 30) -> bool:
    """
    Verilen tarih bilgisinin son 1 ay (30 gün) içinde olup olmadığını kontrol eder.
    Tarih parse edilemezse (ör: 'Bugün', 'Yeni') güncel kabul eder.
    """
    if not tarih_str:
        return True
    sinir = datetime.now() - timedelta(days=gun_siniri)
    temiz = tarih_str.strip()
    try:
        dt = parsedate_to_datetime(temiz)
        if dt.tzinfo is not None:
            dt = dt.replace(tzinfo=None)
        return dt >= sinir
    except Exception:
        pass

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(temiz[:19], fmt)
            return dt >= sinir
        except ValueError:
            continue
    return True


def sonuclari_kaydet(veriler: List[Dict], dosya_adi: str = "bulunan_kuponlar.json"):
    """
    Eski bulunan_kuponlar.json verilerini korur, son 1 ay (30 gün) dışındaki eski
    kayıtları temizler, Canlılık Skoru formülünü günceller (ölü kodları eler) ve
    yeni gelen fırsatları listenin en üstüne ekleyerek biriktirir.
    """
    eski_veriler = []
    try:
        with open(dosya_adi, "r", encoding="utf-8") as f:
            yuklenen = json.load(f)
            if isinstance(yuklenen, list):
                eski_veriler = yuklenen
    except (FileNotFoundError, json.JSONDecodeError):
        eski_veriler = []

    # Aynı başlık + kaynak ikilisini tekrar eklememek için küme oluştur
    mevcut_anahtarlar = {
        (v.get("kaynak", ""), v.get("baslik", "")) for v in eski_veriler
    }

    yeni_eklenenler = []
    for firsat in veriler:
        tur = firsat.get("tur", "genel")
        if tur not in ("davet", "tahmini") and not tarih_son_1_ay_mi(firsat.get("tarih", "")):
            continue
        anahtar = (firsat.get("kaynak", ""), firsat.get("baslik", ""))
        if anahtar not in mevcut_anahtarlar:
            yeni_eklenenler.append(firsat)
            mevcut_anahtarlar.add(anahtar)

    # Eski verileri yenile: son 1 ay kontrolü + Canlılık Skoru yeniden hesabı
    guncel_eski_veriler = []
    for v in eski_veriler:
        tur = v.get("tur", "genel")
        if tur in ("davet", "tahmini"):
            continue  # Her çalıştırmada güncel şablonlarla eklenecek
        if not tarih_son_1_ay_mi(v.get("tarih", "") or v.get("taranma_zamani", "")):
            continue
        skor, poz, neg = canlilik_skoru_hesapla(
            v.get("baslik", ""),
            v.get("tarih", "") or v.get("taranma_zamani", ""),
            pozitif_oy=int(v.get("pozitif_sinyal", 0) or 0),
            negatif_oy=int(v.get("negatif_sinyal", 0) or 0),
            tur=tur
        )
        v["canlilik_skoru"] = skor
        v["pozitif_sinyal"] = poz
        v["negatif_sinyal"] = neg
        # Negatif sinyali olan veya tek kullanımlık olup skoru 30'un altına düşenleri gizle
        if skor < 30 and (neg > 0 or tur == "bosa_cikacak"):
            continue
        guncel_eski_veriler.append(v)

    ana_liste = [x for x in (yeni_eklenenler + guncel_eski_veriler) if x.get("tur") not in ("davet", "tahmini")][:220]
    davet_listesi = davet_vitrini_olustur()
    tahmini_listesi = sezonsal_kod_tahminleri_uret(ana_liste)
    birlesik_liste = (ana_liste + davet_listesi + tahmini_listesi)[:250]

    try:
        with open(dosya_adi, "w", encoding="utf-8") as f:
            json.dump(birlesik_liste, f, ensure_ascii=False, indent=4)
        print(f"[✓] {len(yeni_eklenenler)} yeni fırsat eklendi. Toplam aktif kayıt: {len(birlesik_liste)} ('{dosya_adi}').")
    except IOError as e:
        print(f"[!] Dosya kaydetme hatası: {e}")


def demo_test_calistir():
    """Kod yakalama Regex, fiyat hatası tespiti ve Canlılık Skoru formülünü doğrular."""
    ornek_metin = "Arkadaşlar koşun sepette kod: YILBASI2027 çalıştı, kaptım! %60 fiyat hatası!"
    bulunan = metinden_kod_cikar(ornek_metin)
    tur, etiket = firsat_turu_ve_etiket_belirle(ornek_metin)
    skor, _, _ = canlilik_skoru_hesapla(ornek_metin, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    print(f"\n[TEST] Regex: {bulunan} | Tür: {tur} ({etiket}) | Canlılık Skoru: {skor}/100")


# ==============================================================================
# ANA ÇALIŞTIRMA BLOĞU
# ==============================================================================

if __name__ == "__main__":
    print("==================================================")
    print("  TÜRKİYE E-TİCARET İNDİRİM KODU BOTU v2.0")
    print("==================================================\n")

    tum_sonuclar = []

    # 1. Gerçek RSS, Derin Google Haberler ve Google Alerts kaynaklarını tara
    for kaynak in (KAYNAKLAR + GOOGLE_ALERTS_RSS):
        sonuc = rss_kaynagini_tara(kaynak["isim"], kaynak["url"])
        tum_sonuclar.extend(sonuc)

    # 1.5. Herkese açık Telegram kanallarını tara (+ opsiyonel Görsel OCR)
    for kanal in TELEGRAM_KANALLARI:
        tg_sonuc = telegram_kanalini_tara(kanal)
        tum_sonuclar.extend(tg_sonuc)

    # 1.6. Özel kampanya, kupon ve banka cashback web sitelerini tara
    for site in WEB_SITELERI:
        web_sonuc = web_sitesi_tara(site["isim"], site["url"])
        tum_sonuclar.extend(web_sonuc)

    # 1.7. Reddit ve Epic Games ücretsiz oyunları tara
    tum_sonuclar.extend(reddit_tara("Turkey"))
    tum_sonuclar.extend(epic_games_ucretsiz_tara())

    # 1.8. YouTube yayıncı RSS ve Podcast Show Notes akışlarını tara
    for yt in YOUTUBE_KANALLARI:
        tum_sonuclar.extend(youtube_rss_tara(yt["isim"], yt["channel_id"]))
    for pod in PODCAST_KAYNAKLARI:
        tum_sonuclar.extend(podcast_rss_tara(pod["isim"], pod["url"]))

    # 1.9. Sitemap.xml erken uyarı taraması
    for sm in SITEMAP_KAYNAKLARI:
        tum_sonuclar.extend(sitemap_tara(sm["isim"], sm["url"]))

    # 1.10. Opsiyonel Gelişmiş Kaynaklar (GitHub Secrets tanımlıysa otomatik devreye girer)
    tum_sonuclar.extend(ebulten_imap_tara())
    tum_sonuclar.extend(meta_ad_library_tara())

    # 2. Sonuçları ekrana yazdır ve canlılık skoru + arşivleme ile kaydet
    if tum_sonuclar:
        print(f"\n[*] Canlı taramadan {len(tum_sonuclar)} potansiyel fırsat yakalandı:")
        for firsat in tum_sonuclar[:5]:
            print(f"  - [{firsat.get('canlilik_skoru', 70)}p] {firsat['baslik']}")
            if firsat['olasi_kodlar']:
                print(f"    Bulunan Kodlar: {', '.join(firsat['olasi_kodlar'])}")
        sonuclari_kaydet(tum_sonuclar)
    else:
        print("\n[i] Canlı taramadan yeni veri çekilemedi; davet/tahmin vitrini ve mevcut arşiv korunuyor.")
        sonuclari_kaydet([])

    # 3. Kod yakalama algoritmasını ve canlılık skorunu doğrula
    demo_test_calistir()
