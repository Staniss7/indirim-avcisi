import re
import os
import sys
import json
import html
import time
import gzip
import zlib
import hashlib
import traceback
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Dict, List, Optional, Set, Tuple

# ==============================================================================
# GENEL AYARLAR
# ==============================================================================
# Türkiye kalıcı olarak UTC+3 kullanır (GitHub Actions UTC saatinde çalışır)
TURKIYE_TZ = timezone(timedelta(hours=3))

KULLANICI_AJANI = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

DOSYA_ADI = "bulunan_kuponlar.json"
AI_ELENENLER_DOSYASI = "ai_elenenler.json"
SON_GUN_LIMITI = 30          # Sadece son 30 gün içindeki fırsatlar tutulur
MAX_ARSIV_BOYUTU = 300       # Dosyanın gereksiz şişmesini önler
SITE_BASINA_MAX_FIRSAT = 15  # Her siteden tek taramada alınacak maksimum fırsat
USE_PLAYWRIGHT = os.environ.get("USE_PLAYWRIGHT", "auto").strip().lower()  # auto | always | off
AI_SAYFA_MAX_KARAKTER = 24000
BENZERLIK_ESIGI = 0.85       # Aynı sitedeki küçük yazım farkı olan tekrarları önler

# Esnek AI Editör ayarları (OpenAI uyumlu tüm API'ler veya Gemini desteklenir)
OPENAI_BASE_URL_DEFAULT = "https://api.openai.com/v1"
OPENAI_MODEL_DEFAULT = "gpt-4o-mini"
GEMINI_MODEL_DEFAULT = "gemini-3.5-flash-lite"
GEMINI_MAX_OUTPUT_TOKENS = 8192
AI_EDITOR_PARTI_BOYUTU = 12
AI_EDITOR_MAX_PARTI = 3      # Günlük tek çalışmada en fazla 36 yeni kayıt AI'dan geçer

# ==============================================================================
# TARANACAK SİTELER (Sadece senin gönderdiğin 12 site)
# Format: ("Görünen Ad", "https://...", "kategori", "sayfa_tipi")
# kategori  : teknoloji | pazaryeri | giyim | spor
# sayfa_tipi: kampanya | outlet | detay
# ==============================================================================
WEB_SITELERI: List[Tuple[str, str, str, str]] = [
    ("Teknosa Kampanyalar", "https://www.teknosa.com/kampanyalar", "teknoloji", "kampanya"),
    ("Teknosa Outlet", "https://www.teknosa.com/outlet?sort=bestSellerPoint-desc", "teknoloji", "outlet"),
    ("Vatan Bilgisayar Outlet", "https://www.vatanbilgisayar.com/outlet", "teknoloji", "outlet"),
    ("Vatan Web'e Özel", "https://www.vatanbilgisayar.com/webeozel-urunler?page=2", "teknoloji", "outlet"),
    ("Amazon Depo Fırsatları", "https://www.amazon.com.tr/s?i=warehouse-deals&srs=44219324031&bbn=44219324031&rh=n%3A44219324031%2Cp_98%3A21345978031%2Cp_n_free_shipping_eligible%3A21345962031&s=popularity-rank&rnid=21345949031", "pazaryeri", "outlet"),
    ("Hepsiburada Kampanyalar", "https://www.hepsiburada.com/kampanyalar", "pazaryeri", "kampanya"),
    ("N11 Süper Fırsatlar", "https://www.n11.com/super-firsatlar", "pazaryeri", "kampanya"),
    ("Pazarama İlk Alışveriş", "https://www.pazarama.com/kampanya/ilk-alisverise-kupon", "pazaryeri", "detay"),
    ("Pazarama Fırsatlar", "https://www.pazarama.com/firsatlar", "pazaryeri", "kampanya"),
    ("Decathlon İndirimleri", "https://www.decathlon.com.tr/deals/spor-indirimleri", "spor", "outlet"),
    ("Boyner Outlet", "https://www.boyner.com.tr/outlet-x-c3357225", "giyim", "outlet"),
    ("Columbia İndirim", "https://www.columbia.com.tr/indirim", "giyim", "outlet"),
]

# Kod yakalayıcının yanlışlıkla kod sanmaması gereken genel kelimeler
YASAKLI_KELIMELER: Set[str] = {
    "KODU", "KODUN", "KODUNU", "KUPON", "KUPONU", "KUPONLAR", "KUPONLARI",
    "INDIRIM", "İNDİRİM", "INDIRIMI", "INDIRIMLER", "INDIRIMLI", "KAMPANYA",
    "KAMPANYASI", "KAMPANYALAR", "FIRSAT", "FIRSATI", "FIRSATLARI", "SEPETTE",
    "SEPET", "SEPETI", "SEPETINIZDE", "OZEL", "ÖZEL", "YENI", "YENİ", "UCRETSIZ",
    "ÜCRETSİZ", "KARGO", "BEDAVA", "HEMEN", "SIMDI", "ŞİMDİ", "TIKLA", "DETAY",
    "DETAYI", "DAKIKA", "SAAT", "GUNLUK", "GUNCEL", "AKTIF", "GECERLI", "SINIRLI",
    "STOK", "SONRA", "ONCE", "DAHA", "YUZDE", "ADET", "URUN", "URUNLER", "URUNDE",
    "MARKA", "MAGAZA", "ONLINE", "MOBIL", "UYGULAMA", "HTTPS", "HTTP", "HTML",
    "JSON", "TRENDYOL", "HEPSIBURADA", "YEMEKSEPETI", "GETIR", "AMAZON", "TEKNOSA",
    "MIGROS", "CARREFOUR", "CARREFOURSA", "TATILSEPETI", "TURKIYE", "OCAK", "SUBAT",
    "MART", "NISAN", "MAYIS", "HAZIRAN", "TEMMUZ", "AGUSTOS", "EYLUL", "EKIM",
    "KASIM", "ARALIK", "PAZARTESI", "SALI", "CARSAMBA", "PERSEMBE", "CUMA",
    "CUMARTESI", "PAZAR", "TRY", "USD", "EUR", "CASHBACK", "IADE", "İADE",
    "FIYAT", "FİYAT", "GARANTI", "BONUS", "AXESS", "WORLD", "MAXIMUM", "KART",
    "BANKA", "GIRIS", "CIKIS", "YAZIN", "YAZARAK", "KULLANIN", "ALIN", "HEPSI",
    "GOSTER", "TUMU", "EKLE", "PAYLAS", "DEVAM", "DEVAMI", "KAZAN", "KAZANIN",
    "KADAR", "UZERI", "VE", "ILE", "ICIN", "BU", "HER", "TEK", "ILK", "NET",
    "PROMO", "PROMOSYON", "ODEME", "SAYFASINDA", "ALANINA", "GIRIN", "KOPYALA",
    "KOPYALAYIN", "GORE", "TARIHINE", "DAHIL", "HARIC", "GECEN", "OLARAK", "YADA",
    "VEYA", "OUTLET", "WEBE", "SUPER", "PAZARAMA", "BOYNER", "COLUMBIA", "DECATHLON",
    "VATAN", "BILGISAYAR", "STOKTA", "SEPETE", "INCELE", "FILTRE", "FILTER",
    "PLUS", "PRIME", "ERKEK", "KADIN", "COCUK", "UNISEX", "BEDEN", "RENK",
    "GEREKMIYOR", "OLMADAN", "KULLANARAK", "SADECE", "BILGI", "KOŞUL", "KOSUL",
    "TEKNOCLUB", "GECERLIDIR", "KOSULLARI", "SECILI", "ALISVERIS", "HEDIYE",
    "URUNU", "URUNLERI", "SINIRLIDIR", "KAZANMAK", "TARIHI", "LIRA", "KURUS",
    "SITEMIZDE", "UYGULAMADA", "MAGAZADA", "ORIJINAL", "PAMUK", "ORGANIK",
    "GARANTILI", "FREEDOS", "WINDOWS", "INTEL", "RYZEN", "NVIDIA", "SERIES",
    "DUYURU", "UYELIK", "SOZLESME", "DEGERLENDIRME", "SATIS", "DESTEK",
}

# Kod olarak yanlışlıkla yakalanmaması gereken ürün/model/stok kodu bağlamları
SKU_BAGLAM_RE = re.compile(
    r"\b(?:ürün|urun|stok|model|barkod|satıcı|satici|sipariş|siparis|hata|posta|doğrulama|dogrulama|aktivasyon|sms|referans)\s*kod",
    flags=re.IGNORECASE,
)

MENU_GURULTUSU = {
    "giriş yap", "kayıt ol", "üye ol", "sepetim", "hesabım", "iletişim",
    "hakkımızda", "gizlilik politikası", "çerez politikası", "kullanım şartları",
    "kullanım koşulları", "ana sayfa", "anasayfa", "tümü", "tümünü gör",
    "devamını oku", "devamı", "kodu aç", "kodu al", "kodu göster",
    "kampanyayı göster", "kampanyaya git", "mağazaya git", "ürünleri gör",
    "kampanya koşulları", "abone ol", "daha fazla kupon", "daha fazla marka",
    "doğrulama politikası", "sorumluluk reddi", "kod öner", "kupon gönder",
    "tüm kategoriler", "tüm markalar", "tüm kuponlar", "tüm aktüeller",
    "sizi arayalım", "biz sizi arayalım", "bizi takip edin", "kategoriler",
    "markalar", "mağazalar", "keşfet", "popüler markalar", "detayı gör",
    "paylaş", "çalıştı mı?", "tekrar dene",
    "hemen incele", "tümünü incele", "alışverişe başla", "hemen keşfet",
    "hemen göz at", "fırsatları yakala", "kampanyalı ürünleri keşfet",
    "çerezleri yönet", "kabul et", "reddet", "daha fazlasını oku", "devamını gör",
}

DURUM_DURAK_KELIMELERI: Set[str] = {
    "ve", "ile", "de", "da", "bu", "bir", "icin", "olan", "en", "tl", "veya",
}

SURESI_DOLAN_BOLUM_ISARETLERI = (
    "kaçırdığınız fırsatlar",
    "süresi dolan fırsatlar",
    "süresi dolmuş fırsatlar",
    "son günü geçen fırsatlar",
    "geçmiş kampanyalar",
)

# Türkçe tarih ayrıştırmada kullanılan ay adları ve kısaltmaları
TURKCE_AYLAR: Dict[str, int] = {
    "ocak": 1, "oca": 1,
    "şubat": 2, "subat": 2, "şub": 2, "sub": 2,
    "mart": 3, "mar": 3,
    "nisan": 4, "nis": 4,
    "mayıs": 5, "mayis": 5, "may": 5,
    "haziran": 6, "haz": 6,
    "temmuz": 7, "tem": 7,
    "ağustos": 8, "agustos": 8, "ağu": 8, "agu": 8,
    "eylül": 9, "eylul": 9, "eyl": 9,
    "ekim": 10, "eki": 10,
    "kasım": 11, "kasim": 11, "kas": 11,
    "aralık": 12, "aralik": 12, "ara": 12,
}

# Kampanya / kupon / indirim kartlarını ayırt eden anahtar kelimeler
KAMPANYA_ANAHTARLARI: Tuple[str, ...] = (
    "indirim", "kupon", "kampanya", "fırsat", "firsat", "sepette",
    "indirim kodu", "kupon kodu", "promosyon", "hediye", "hediye çeki",
    "bedava", "ücretsiz kargo", "ucretsiz kargo", "outlet", "web'e özel",
    "webe özel", "webe ozel", "ilk alışveriş", "ilk sipariş", "süper fırsat",
    "super firsat", "cashback", "nakit iade", "ekstra %", "sepette ek",
    "tl değerinde", "tl indirim", "net indirim", "en düşük fiyat", "%",
)

# ==============================================================================
# TARİH, METİN VE TEKİLLEŞTİRME YARDIMCILARI
# ==============================================================================

def simdi_tr() -> datetime:
    """Türkiye yerel saatini (UTC+3) saat dilimi bilgisi olmadan döndürür."""
    return datetime.now(TURKIYE_TZ).replace(tzinfo=None)


def simdi_utc_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def html_temizle(metin: str) -> str:
    if not metin:
        return ""
    temiz = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", str(metin), flags=re.IGNORECASE | re.DOTALL)
    temiz = re.sub(r"<[^>]+>", " ", temiz)
    temiz = html.unescape(temiz)
    temiz = re.sub(r"\s+", " ", temiz).strip()
    return temiz


def yapisik_metin_duzelt(metin: str) -> str:
    """
    Boyner/Columbia/Hepsiburada gibi sitelerde etiketlerin boşluksuz birleşmesinden doğan
    '7.999 TL%60 İndirimSepette3.199 TL' veya '15.999,96 TL39.999,90 TL' gibi dizileri ayırır.
    """
    if not metin:
        return ""
    s = str(metin)
    # Para birimi sonrası yapışan %, rakam veya "Sepette/İndirim" kelimelerini ayır
    s = re.sub(r"(?i)(TL|₺)(?=%|\d|sepette|indirim|hediye)", r"\1 ", s)
    # İndirimSepette / Sepette3.199 / İndirim500 gibi geçişleri ayır
    s = re.sub(r"([İiIı]ndirim|Sepette|sepette)(?=[İiIı]ndirim|Sepette|sepette|\d)", r"\1 ", s)
    # Yüzde oranı ile hemen ardından yapışan kelimeyi ayır (%10net, %60İndirim, %8 35.999)
    s = re.sub(r"(%\d{1,3})(?=[A-Za-zÇĞİÖŞÜçğıöşü]{2,}|\d)", r"\1 ", s)
    # "Değerlendirme5(2)" veya "fiyatı30" gibi küçük harf+rakam yapışmalarını ayır
    s = re.sub(r"(değerlendirme|fiyatı|kampanya)(?=\d)", r"\1 ", s, flags=re.IGNORECASE)
    # Hepsiburada'da arka arkaya yapışan 'indirimSepette' / 'fiyatı30' gibi camelCase birleşimleri
    s = re.sub(r"([a-zçğıöşü])(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?\s*(?:TL|₺))", r"\1 \2", s)
    return re.sub(r"\s+", " ", s).strip()


def tekrarli_metin_temizle(metin: str) -> str:
    """
    Columbia'da aynı ürün adının 4 kez, Teknosa'da kampanya başlığının 2 kez
    ardışık tekrar etmesini O(n) kelime penceresiyle sadeleştirir.
    """
    if not metin:
        return ""
    s = yapisik_metin_duzelt(metin)
    # Önce küçük/büyük harf duyarlı ardışık tekrar bloklarını temizle (örn. 'Sepette %10 net indirim' x2)
    kelimeler = s.split()
    n = len(kelimeler)
    if n < 6:
        return s

    alt = [k.replace("İ", "i").replace("I", "ı").lower().strip(".,;:!?") for k in kelimeler]
    sonuc: List[str] = []
    i = 0
    while i < n:
        eslesti = False
        maks_k = min(28, (n - i) // 2)
        for k in range(maks_k, 2, -1):
            if alt[i:i + k] == alt[i + k:i + 2 * k]:
                sonuc.extend(kelimeler[i:i + k])
                atla = i + k
                while atla + k <= n and alt[atla:atla + k] == alt[i:i + k]:
                    atla += k
                i = atla
                eslesti = True
                break
        if not eslesti:
            sonuc.append(kelimeler[i])
            i += 1
    return " ".join(sonuc).strip()


def metin_benzerligi(a: str, b: str) -> float:
    """Aynı siteden küçük başlık farklarıyla gelen tekrar kayıtları tespit etmek için Jaccard skoru."""
    ta = {t for t in metin_norm(a).split() if len(t) > 1 and t not in DURUM_DURAK_KELIMELERI}
    tb = {t for t in metin_norm(b).split() if len(t) > 1 and t not in DURUM_DURAK_KELIMELERI}
    if len(ta) < 4 or len(tb) < 4:
        return 0.0
    birlesim = len(ta | tb)
    return (len(ta & tb) / birlesim) if birlesim else 0.0


def metin_norm(metin: str) -> str:
    """Tekilleştirme karşılaştırması için başlık/metni normalize eder."""
    if not metin:
        return ""
    s = html_temizle(metin).replace("İ", "i").replace("I", "ı").lower()
    tr_tablo = str.maketrans("çğıöşü", "cgiosu")
    s = s.translate(tr_tablo)
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def link_norm(url: str) -> str:
    """Tracking parametrelerini ve son eğik çizgiyi temizler."""
    if not url:
        return ""
    try:
        parcalar = urllib.parse.urlsplit(str(url).strip())
        if parcalar.scheme not in ("http", "https"):
            return ""
        silinecek_tam = {"fbclid", "gclid", "ref", "ref_", "sr", "qid"}
        silinecek_onekler = ("utm_", "mc_", "aff_")
        sorgu = [
            (k, v) for k, v in urllib.parse.parse_qsl(parcalar.query, keep_blank_values=False)
            if k.lower() not in silinecek_tam and not k.lower().startswith(silinecek_onekler)
        ]
        yol = parcalar.path.rstrip("/") or "/"
        temiz_sorgu = urllib.parse.urlencode(sorted(sorgu))
        return urllib.parse.urlunsplit((parcalar.scheme.lower(), parcalar.netloc.lower(), yol, temiz_sorgu, ""))
    except Exception:
        return str(url).strip().rstrip("/")


def guvenli_urljoin(base_url: str, href: str) -> str:
    try:
        return urllib.parse.urljoin(base_url, html.unescape(href))
    except ValueError:
        return ""


def kayit_id_uret(kaynak: str, baslik: str) -> str:
    ham = f"{metin_norm(kaynak)}|{metin_norm(baslik)}"
    return "w_" + hashlib.sha1(ham.encode("utf-8")).hexdigest()[:12]


def tarih_parse(tarih_str: str) -> Optional[datetime]:
    if not tarih_str:
        return None
    s = str(tarih_str).strip()
    if not s:
        return None

    try:
        iso_aday = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso_aday)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except ValueError:
        pass

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _gecerli_tarih_olustur(gun: int, ay: int, yil: int) -> Optional[datetime]:
    if yil < 2020 or yil > 2035:
        return None
    try:
        return datetime(yil, ay, gun)
    except ValueError:
        return None


def _yil_tahmin_et(ay: int, referans_gun: datetime) -> int:
    """Yılsız Türkçe tarihler için en mantıklı yılı tahmin eder (örn. Aralık'ta '11 Ocak' -> gelecek yıl)."""
    if ay < referans_gun.month - 6:
        return referans_gun.year + 1
    if ay > referans_gun.month + 6:
        return referans_gun.year - 1
    return referans_gun.year


def turkce_tarih_ve_durum_analizi(
    metin: str,
    referans_tarih: Optional[datetime] = None
) -> Tuple[bool, Optional[datetime], Optional[datetime]]:
    """
    Metin içindeki tarih ve süre sinyallerini inceler.
    Dönüş: (suresi_doldu_mu, yayin_tarihi, bitis_tarihi)
    """
    alt = yapisik_metin_duzelt(str(metin or "")).replace("İ", "i").replace("I", "ı").lower()
    bugun = simdi_tr().replace(hour=0, minute=0, second=0, microsecond=0)
    ref_gun = referans_tarih.replace(hour=0, minute=0, second=0, microsecond=0) if referans_tarih else bugun

    bitmis_kaliplar = (
        "süresi doldu", "suresi doldu", "sona erdi", "kampanya bitti",
        "geçerliliği doldu", "artık geçerli değil", "son günü geçti",
    )
    if any(k in alt for k in bitmis_kaliplar) or re.search(r"son\s+günü\s+.{3,25}\s+idi", alt):
        return True, None, None

    aktif_isaret = bool(re.search(
        r"\b(bugün bitiyor|bugün son gün|son gün bugün|bu gece bitiyor|yarın bitiyor|yarın son gün|son \d+ gün|\d+ gün kaldı|süresiz)\b",
        alt
    ))

    bitis_tarihi: Optional[datetime] = None

    def _bitis_guncelle(dt: Optional[datetime]):
        nonlocal bitis_tarihi
        if dt:
            bitis_tarihi = max(bitis_tarihi, dt) if bitis_tarihi else dt

    for m in re.finditer(r"(?:son\s*gün|son\s*tarih|bitiş|bitis|geçerlilik\s*sonu)\s*[:\-]?\s*(20\d{2})-(\d{1,2})-(\d{1,2})", alt):
        _bitis_guncelle(_gecerli_tarih_olustur(int(m.group(3)), int(m.group(2)), int(m.group(1))))

    for m in re.finditer(r"\d{1,2}[./]\d{1,2}[./]20\d{2}\s*[-–]\s*(\d{1,2})[./](\d{1,2})[./](20\d{2})", alt):
        _bitis_guncelle(_gecerli_tarih_olustur(int(m.group(1)), int(m.group(2)), int(m.group(3))))

    for m in re.finditer(r"(?:son\s*gün|son\s*tarih|bitiş|bitis|geçerlilik\s*sonu)\s*[:\-]?\s*(\d{1,2})[./](\d{1,2})[./](20\d{2})", alt):
        _bitis_guncelle(_gecerli_tarih_olustur(int(m.group(1)), int(m.group(2)), int(m.group(3))))

    hafta_gunu = r"(?:\s+(?:pazartesi|sal[ıi]|çarşamba|carsamba|perşembe|persembe|cuma|cumartesi|pazar)(?:\s+günü)?)?"
    for m in re.finditer(rf"(\d{{1,2}})[./](\d{{1,2}})[./](20\d{{2}}){hafta_gunu}(?:\s+(?:saat\s+)?\d{{1,2}}[.:]\d{{2}})?\s*(?:tarihine\s*kadar|['’]?(?:y?[ae]|n?[ae])\s*kadar|bitiş|bitis)", alt):
        _bitis_guncelle(_gecerli_tarih_olustur(int(m.group(1)), int(m.group(2)), int(m.group(3))))

    ay_deseni = "|".join(sorted(TURKCE_AYLAR.keys(), key=len, reverse=True))
    # "01 Aralık - 31 Aralık 2026" ve "15 Kasım 2026 - 31 Aralık 2026" aralıklarını yakala
    for m in re.finditer(rf"\b\d{{1,2}}\s+(?:{ay_deseni})\s*(?:20\d{{2}})?\s*[-–]\s*(\d{{1,2}})\s+({ay_deseni})\s*(20\d{{2}})?\b", alt):
        ay = TURKCE_AYLAR.get(m.group(2), 0)
        yil = int(m.group(3)) if m.group(3) else _yil_tahmin_et(ay, ref_gun)
        _bitis_guncelle(_gecerli_tarih_olustur(int(m.group(1)), ay, yil))

    for m in re.finditer(rf"\b\d{{1,2}}\s*[-–]\s*(\d{{1,2}})\s+({ay_deseni})\s*(20\d{{2}})?\b", alt):
        ay = TURKCE_AYLAR.get(m.group(2), 0)
        yil = int(m.group(3)) if m.group(3) else _yil_tahmin_et(ay, ref_gun)
        _bitis_guncelle(_gecerli_tarih_olustur(int(m.group(1)), ay, yil))

    for m in re.finditer(rf"(?:son\s*gün|son\s*tarih|bitiş|bitis|geçerlilik\s*sonu)\s*[:\-]?\s*(\d{{1,2}})\s+({ay_deseni})\s*(20\d{{2}})?", alt):
        ay = TURKCE_AYLAR.get(m.group(2), 0)
        yil = int(m.group(3)) if m.group(3) else _yil_tahmin_et(ay, ref_gun)
        _bitis_guncelle(_gecerli_tarih_olustur(int(m.group(1)), ay, yil))

    for m in re.finditer(
        rf"(\d{{1,2}})\s+({ay_deseni})\s*(20\d{{2}})?{hafta_gunu}(?:\s+(?:saat\s+)?\d{{1,2}}[.:]\d{{2}})?\s*(?:tarihine\s*kadar|['’]?(?:y?[ae]|n?[ae])\s*kadar|['’]?d[ae]\s*sona\s*er)",
        alt
    ):
        ay = TURKCE_AYLAR.get(m.group(2), 0)
        yil = int(m.group(3)) if m.group(3) else _yil_tahmin_et(ay, ref_gun)
        _bitis_guncelle(_gecerli_tarih_olustur(int(m.group(1)), ay, yil))

    if bitis_tarihi is None:
        if any(p in alt for p in ("bugün bitiyor", "bugün son gün", "son gün bugün", "bu gece bitiyor", "bu gece sona er")):
            bitis_tarihi = ref_gun
        elif any(p in alt for p in ("yarın bitiyor", "yarın son gün")):
            bitis_tarihi = ref_gun + timedelta(days=1)
        else:
            gorece_m = re.search(r"\bson\s+(\d{1,3})\s+gün\b|\b(\d{1,3})\s+gün\s+kaldı\b", alt)
            if gorece_m:
                gun_sayisi = int(gorece_m.group(1) or gorece_m.group(2))
                if 0 <= gun_sayisi <= 365:
                    bitis_tarihi = ref_gun + timedelta(days=gun_sayisi)

    if bitis_tarihi and bitis_tarihi < bugun:
        return True, None, bitis_tarihi

    diger_tarihler: List[datetime] = []
    for m in re.finditer(r"\b(\d{1,2})[./](\d{1,2})[./](20\d{2})\b", alt):
        dt = _gecerli_tarih_olustur(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if dt:
            diger_tarihler.append(dt)
    for m in re.finditer(rf"\b(\d{{1,2}})\s+({ay_deseni})\s+(20\d{{2}})\b", alt):
        ay = TURKCE_AYLAR.get(m.group(2), 0)
        dt = _gecerli_tarih_olustur(int(m.group(1)), ay, int(m.group(3)))
        if dt:
            diger_tarihler.append(dt)

    yayin_tarihi: Optional[datetime] = None
    gecmis_tarihler = [d for d in diger_tarihler if d <= bugun + timedelta(days=1)]
    if gecmis_tarihler:
        yayin_tarihi = max(gecmis_tarihler)
    elif diger_tarihler and not bitis_tarihi:
        bitis_tarihi = max(diger_tarihler)

    otuz_gun_once = bugun - timedelta(days=SON_GUN_LIMITI)
    if not bitis_tarihi and not aktif_isaret and yayin_tarihi and yayin_tarihi < otuz_gun_once:
        return True, yayin_tarihi, None

    return False, yayin_tarihi, bitis_tarihi


def tarih_son_1_ay_mi(tarih_str: str) -> bool:
    dt = tarih_parse(tarih_str)
    if dt is None:
        return True
    sinir = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=SON_GUN_LIMITI)
    return dt >= sinir


def kayit_suresi_doldu_mu(kayit: Dict, bugun: Optional[datetime] = None) -> Tuple[bool, str]:
    """
    Kaydın süresi dolmuş mu kontrol eder; eksik son_tarih varsa başlık/şart metninden çıkarır.
    Bitiş tarihi olan kayıtlar o günün sonuna kadar tutulur (ertesi gün 00:00 TSİ'de silinir).
    Bitiş tarihi olmayan kayıtlar için 30 günlük güvenlik sınırı uygulanır.
    """
    if not isinstance(kayit, dict):
        return True, ""

    if bugun is None:
        bugun = simdi_tr().replace(hour=0, minute=0, second=0, microsecond=0)

    son_tarih_str = str(kayit.get("son_tarih") or "").strip()
    son_dt = tarih_parse(son_tarih_str) if son_tarih_str else None
    if son_dt is not None:
        son_gun = son_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        return (son_gun < bugun), son_gun.strftime("%Y-%m-%d")

    ref_dt = tarih_parse(kayit.get("tarih", "") or kayit.get("taranma_zamani", ""))
    metin = f"{kayit.get('baslik', '')} {kayit.get('ham_baslik', '')} {kayit.get('sart', '')}"
    suresi_doldu, _, bitis_dt = turkce_tarih_ve_durum_analizi(metin, referans_tarih=ref_dt)
    if suresi_doldu:
        return True, bitis_dt.strftime("%Y-%m-%d") if bitis_dt else ""

    if bitis_dt is not None:
        son_gun = bitis_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        return (son_gun < bugun), son_gun.strftime("%Y-%m-%d")

    if not tarih_son_1_ay_mi(kayit.get("tarih", "") or kayit.get("taranma_zamani", "")):
        return True, ""

    return False, ""


# ==============================================================================
# KUPON / İNDİRİM KODU AYIKLAYICI
# ==============================================================================

def _kod_gecerli_mi(kod: str) -> bool:
    """Yapısal olarak geçerli bir kupon kodu olup olmadığını kontrol eder."""
    k = str(kod or "").replace("İ", "I").replace("ı", "I").strip().upper()
    if not (4 <= len(k) <= 24):
        return False
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9\-]{2,22}[A-Z0-9]", k):
        return False
    if not re.search(r"[A-Z]", k):
        return False
    if k in YASAKLI_KELIMELER or k.replace("-", "") in YASAKLI_KELIMELER:
        return False
    # Ölçü / para birimi / teknik özellik kısaltmalarını ele (örn. 500TL, 256GB, 2800W, 144HZ, 1000RPM)
    if re.fullmatch(
        r"\d+(?:TL|TRY|USD|EUR|GB|MB|TB|KG|GR|ML|LT|CM|MM|NM|HZ|PX|MHZ|GHZ|W|WH|MAH|AH|V|FPS|NIT|NITS|RPM|DB|INCH|XXS|XXL|XL)",
        k
    ):
        return False
    return True


def kod_ayikla(metin: str, ek_kodlar: Optional[List[str]] = None) -> List[str]:
    """Metin ve HTML data-* özelliklerinden olası indirim/kupon kodlarını ayıklar."""
    adaylar: List[str] = []
    gorulen: Set[str] = set()

    def ekle(ham: str, zorunlu_format_kontrolu: bool = False):
        temiz_ham = str(ham or "").strip().strip(".,;:!?\"'()[]{}“”’‘")
        if not temiz_ham:
            return
        if zorunlu_format_kontrolu and not any(ch.isdigit() or ch == "-" for ch in temiz_ham) and not temiz_ham.isupper():
            return
        k = temiz_ham.replace("İ", "I").replace("ı", "I").upper()
        if _kod_gecerli_mi(k) and k not in gorulen:
            gorulen.add(k)
            adaylar.append(k)

    for ek in (ek_kodlar or []):
        ekle(ek, zorunlu_format_kontrolu=False)

    if not metin:
        return adaylar[:4]

    # Bitişik yazılmış ifadeleri ayır (örn: KAYAK7500Kupon -> KAYAK7500 Kupon)
    hazir = re.sub(
        r"([A-Z0-9]{4,})(Kupon|Kodu|Kod|İndirim|Indirim)\b",
        r"\1 \2",
        str(metin),
    )

    # 1. Önünde açıkça kupon/indirim kodu ibaresi geçen adaylar (ürün/stok/model kodu hariç)
    on_desen = re.compile(
        r"(?<!ürün\s)(?<!urun\s)(?<!stok\s)(?<!model\s)(?<!barkod\s)(?<!satıcı\s)(?<!satici\s)"
        r"(?<!sipariş\s)(?<!siparis\s)(?<!hata\s)(?<!posta\s)(?<!doğrulama\s)(?<!dogrulama\s)"
        r"\b(?:kupon\s*kodu|indirim\s*kodu|kampanya\s*kodu|promosyon\s*kodu|kod\s*alan[ıi]na|kodu|kod)\b"
        r"\s*[:\-]?\s*[\"'“”’‘]?\s*([A-Za-z0-9][A-Za-z0-9\-]{3,23})\s*[\"'“”’‘]?",
        flags=re.IGNORECASE,
    )
    for m in on_desen.finditer(hazir):
        ekle(m.group(1), zorunlu_format_kontrolu=True)

    # 2. Arkasında "kupon kodunun / indirim koduyla / kodu" gelen adaylar (tırnaklı “SELAM200” dahil)
    arka_desen = re.compile(
        r"[\"'“”’‘]?\b([A-Za-z0-9][A-Za-z0-9\-]{3,23})\b[\"'“”’‘]?\s+"
        r"(?:kupon\s*kod\w*|indirim\s*kod\w*|kampanya\s*kod\w*|promosyon\s*kod\w*|koduyla|kodunun|kodunu|kodu|koda)\b",
        flags=re.IGNORECASE,
    )
    for m in arka_desen.finditer(hazir):
        ekle(m.group(1), zorunlu_format_kontrolu=True)

    # 3. Açıkça kupon/indirim/promosyon bağlamında büyük harf + rakam karışık kod kalıpları
    # (Salt ürün/model kodları örn. '83TN0097TR' veya 'LR317064901' kupon sanılmaz)
    if re.search(r"\b(?:kupon\w*|promo\w*|(?:indirim|kampanya)\s*kod\w*)\b", hazir, flags=re.IGNORECASE) and not SKU_BAGLAM_RE.search(hazir):
        karisik = re.compile(
            r"\b([A-Z]{2,}-?[0-9]{2,}|[0-9]{2,}[A-Z]{3,}[0-9]*|[A-Z]{3,}[0-9]+[A-Z0-9]*)\b"
        )
        for eslesme in karisik.findall(hazir):
            ekle(eslesme, zorunlu_format_kontrolu=False)

    return adaylar[:4]


# ==============================================================================
# HTTP İNDİRME VE AKILLI HTML KART AYRIŞTIRICI
# ==============================================================================

def http_get_metin(url: str, timeout: int = 20) -> str:
    headers = {
        "User-Agent": KULLANICI_AJANI,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        "Cache-Control": "no-cache",
    }
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as yanit:
        raw = yanit.read()
        encoding = (yanit.headers.get("Content-Encoding") or "").lower()
        if "gzip" in encoding:
            try:
                raw = gzip.decompress(raw)
            except OSError:
                pass
        elif "deflate" in encoding:
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                raw = zlib.decompress(raw, -zlib.MAX_WBITS)
        charset = yanit.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="ignore")


def _tr_fiyat_float(deger) -> Optional[float]:
    """Türkçe (15.999,96 / 7.999) veya standart (15999.96) fiyat değerini float'a çevirir."""
    if isinstance(deger, bool) or deger is None:
        return None
    if isinstance(deger, (int, float)):
        val = float(deger)
        return round(val, 2) if 0 < val <= 500000 else None

    temiz = str(deger).replace("TL", "").replace("₺", "").strip()
    if not temiz:
        return None
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d{1,2}", temiz):
        temiz = temiz.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", temiz):
        temiz = temiz.replace(".", "")
    elif re.fullmatch(r"\d+,\d{1,2}", temiz):
        temiz = temiz.replace(",", ".")
    elif not re.fullmatch(r"\d+(?:\.\d{1,2})?", temiz):
        return None
    try:
        val = float(temiz)
        return round(val, 2) if 0 < val <= 500000 else None
    except ValueError:
        return None


def fiyat_detaylari_cikar(metin: str) -> Dict[str, Optional[float]]:
    """
    Metinden yapısal fiyat bilgilerini ayıklar:
    eski_fiyat (üst fiyat), yeni_fiyat (indirimli/tek fiyat), indirim_orani (% tam sayı).
    '500 TL ve üzeri' veya '200 TL indirim' gibi sepet eşiği ifadelerini ürün fiyatı sanmaz.
    """
    sonuc: Dict[str, Optional[float]] = {
        "eski_fiyat": None,
        "yeni_fiyat": None,
        "indirim_orani": None,
    }
    if not metin:
        return sonuc

    temiz = yapisik_metin_duzelt(metin)
    # Kumaş/malzeme yüzdelerini temizle ("%100 organik pamuk" indirim sanılmasın)
    oran_metni = re.sub(
        r"%\s*100\s*(?:organik|pamuk\w*|deri|yün|yun|keten|polyester|viskon|ipek|orijinal|yerli|doğal|dogal|müşteri|musteri|su\s*geçirmez)",
        " ",
        temiz,
        flags=re.IGNORECASE,
    )

    en_buyuk_oran = 0
    for m in re.finditer(
        r"%\s*(\d{1,2})\s*(?:'?(?:y[ae]|e|a)\s*varan)?\s*(?:net\s+|ek\s+|ekstra\s+)?indirim",
        oran_metni,
        flags=re.IGNORECASE,
    ):
        oran = int(m.group(1))
        if 1 <= oran <= 95:
            en_buyuk_oran = max(en_buyuk_oran, oran)

    if en_buyuk_oran == 0:
        for m in re.finditer(
            r"(?:TL|₺)\s*%\s*(\d{1,2})\b|%\s*(\d{1,2})\s*(?:net\b|indirim|sepet|fırsat|firsat|'?(?:y[ae]|e|a)\s*varan)",
            oran_metni,
            flags=re.IGNORECASE,
        ):
            oran = int(m.group(1) or m.group(2))
            if 1 <= oran <= 95:
                en_buyuk_oran = max(en_buyuk_oran, oran)

    # Sepet eşiği veya indirim tutarı olmayan gerçek ürün fiyatlarını topla
    urun_fiyatlari: List[float] = []
    sonra_yasak = re.compile(
        r"^\s*(?:ve\s*üzeri|ve\s*uzeri|üzeri|uzeri|üzerine|uzerine|altı|alti|indirim|kupon|hediye|değerinde|degerinde|puan|iade|nakit|cashback|taksit|kargo|bonus|puanlı|chip|kat)",
        flags=re.IGNORECASE,
    )
    once_yasak = re.compile(
        r"(?:\bmin\.?|\ben\s*az|\btoplam\s*indirim|\bekstra|\bher|\b\+)\s*$",
        flags=re.IGNORECASE,
    )
    for m in re.finditer(
        r"(?<![\d.,])(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?)\s*(?:TL|₺)(?![A-Za-zÇĞİÖŞÜçğıöşü])",
        temiz,
    ):
        once = temiz[max(0, m.start() - 18):m.start()]
        sonra = temiz[m.end():m.end() + 24]
        if sonra_yasak.search(sonra) or once_yasak.search(once):
            continue
        val = _tr_fiyat_float(m.group(1))
        if val is not None and val >= 5 and val not in urun_fiyatlari:
            urun_fiyatlari.append(val)

    if len(urun_fiyatlari) >= 2:
        kucuk = min(urun_fiyatlari)
        buyuk = max(urun_fiyatlari)
        if buyuk > kucuk and kucuk >= buyuk * 0.05:
            sonuc["eski_fiyat"] = buyuk
            sonuc["yeni_fiyat"] = kucuk
            if en_buyuk_oran == 0:
                hesaplanan = int(round((1 - (kucuk / buyuk)) * 100))
                if 1 <= hesaplanan <= 95:
                    en_buyuk_oran = hesaplanan
        else:
            sonuc["yeni_fiyat"] = urun_fiyatlari[0]
    elif len(urun_fiyatlari) == 1:
        sonuc["yeni_fiyat"] = urun_fiyatlari[0]

    if 1 <= en_buyuk_oran <= 95:
        sonuc["indirim_orani"] = en_buyuk_oran

    return sonuc


def fiyat_alanlarini_uygula(kayit: Dict, kaynak_metin: str = "") -> Dict:
    """Kayıt sözlüğüne yapısal eski_fiyat, yeni_fiyat ve indirim_orani alanlarını güvenli biçimde ekler."""
    detay = fiyat_detaylari_cikar(
        f"{kayit.get('baslik', '')} {kayit.get('sart', '')} {kaynak_metin}"
    )
    eski = _tr_fiyat_float(kayit.get("eski_fiyat"))
    yeni = _tr_fiyat_float(kayit.get("yeni_fiyat"))
    oran_ham = kayit.get("indirim_orani")
    oran: Optional[int] = None
    if isinstance(oran_ham, (int, float)) and not isinstance(oran_ham, bool):
        o = int(round(float(oran_ham)))
        if 1 <= o <= 95:
            oran = o

    if eski is None:
        eski = detay["eski_fiyat"]
    if yeni is None:
        yeni = detay["yeni_fiyat"]
    if eski is not None and yeni is not None and eski <= yeni:
        eski = None

    if oran is None and eski is not None and yeni is not None and eski > yeni:
        hesap = int(round((1 - (yeni / eski)) * 100))
        if 1 <= hesap <= 95:
            oran = hesap
    if oran is None:
        oran = int(detay["indirim_orani"]) if detay["indirim_orani"] is not None else None

    guncel = dict(kayit)
    guncel["eski_fiyat"] = eski
    guncel["yeni_fiyat"] = yeni
    guncel["indirim_orani"] = oran
    return guncel


def fiyat_bilgisi_cikar(metin: str) -> str:
    """
    Outlet ve indirim ürün kartlarından oran ve fiyat özetini çıkarır.
    Yapışık fiyatları (15.999,96 TL39.999,90 TL / Sepette3.199 TL) ve
    '%100 organik pamuk' gibi malzeme yüzdelerini doğru ayırt eder.
    """
    temiz = yapisik_metin_duzelt(metin)
    parcalar: List[str] = []

    # Kumaş/malzeme yüzdelerini temizle ("%100 organik pamuk" indirim sanılmasın)
    oran_metni = re.sub(
        r"%\s*100\s*(?:organik|pamuk\w*|deri|yün|yun|keten|polyester|viskon|ipek|orijinal|yerli|doğal|dogal|müşteri|musteri|su\s*geçirmez)",
        " ",
        temiz,
        flags=re.IGNORECASE,
    )

    en_buyuk_oran = 0
    for m in re.finditer(r"%\s*(\d{1,2})\s*(?:'?(?:y[ae]|e|a)\s*varan)?\s*(?:net\s+|ek\s+)?indirim", oran_metni, flags=re.IGNORECASE):
        oran = int(m.group(1))
        if 1 <= oran <= 90:
            en_buyuk_oran = max(en_buyuk_oran, oran)

    if en_buyuk_oran == 0:
        # Hepsiburada'da '82.999 TL %16 69.999 TL' gibi sadece '%' yazan etiketleri yakala
        for m in re.finditer(r"(?:TL|₺)\s*%\s*(\d{1,2})\b|%\s*(\d{1,2})\s*(?:net\b|indirim|sepet)", oran_metni, flags=re.IGNORECASE):
            oran = int(m.group(1) or m.group(2))
            if 1 <= oran <= 90:
                en_buyuk_oran = max(en_buyuk_oran, oran)

    if en_buyuk_oran > 0:
        parcalar.append(f"%{en_buyuk_oran} İndirim")

    fiyatlar = re.findall(r"(?<![\d.,])\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?\s*(?:TL|₺)", temiz)
    temiz_fiyatlar: List[str] = []
    for f in fiyatlar:
        nf = re.sub(r"\s+", " ", f.replace("₺", "TL")).strip()
        if nf not in temiz_fiyatlar:
            temiz_fiyatlar.append(nf)
    if temiz_fiyatlar:
        parcalar.append(" / ".join(temiz_fiyatlar[:2]))

    return " • ".join(parcalar)[:110]


def sart_ozeti_cikar(metin: str, sayfa_tipi: str = "kampanya", bitis_dt: Optional[datetime] = None) -> str:
    """Fiyat/oran, minimum sepet, ilk sipariş, TL indirim tutarı ve son günü özetler."""
    temiz = yapisik_metin_duzelt(metin)
    alt = temiz.replace("İ", "i").replace("I", "ı").lower()
    parcalar: List[str] = []

    if sayfa_tipi == "outlet":
        fiyat_ozet = fiyat_bilgisi_cikar(temiz)
        if fiyat_ozet:
            parcalar.append(fiyat_ozet)
    else:
        if "ilk alışveriş" in alt or "ilk sipariş" in alt:
            parcalar.append("İlk alışverişe özel")
        min_m = re.search(r"(\d{1,3}(?:\.\d{3})*)\s*(?:TL|₺)\s*ve\s*üzeri", temiz, flags=re.IGNORECASE)
        if min_m:
            parcalar.append(f"Min. {min_m.group(1)} TL")
        tutar_m = re.search(r"(\d{1,3}(?:\.\d{3})*)\s*(?:TL|₺)\s*(?:net\s+|ek\s+)?indirim", temiz, flags=re.IGNORECASE)
        if tutar_m:
            parcalar.append(f"{tutar_m.group(1)} TL İndirim")
        oran_m = re.search(r"%\s*(\d{1,2})\s*(?:net\s+|ek\s+)?indirim", temiz, flags=re.IGNORECASE)
        if oran_m and 1 <= int(oran_m.group(1)) <= 90:
            parcalar.append(f"%{oran_m.group(1)} İndirim")
        dip_m = re.search(r"(\d{1,2})\s*günün\s*en\s*düşük\s*fiyatı", alt)
        if dip_m:
            parcalar.append(f"{dip_m.group(1)} günün en düşüğü")

    ek_ind = re.search(r"sepette\s*ek\s*%\s*(\d{1,2})", alt)
    if ek_ind:
        etiket = f"Sepette ek %{ek_ind.group(1)}"
        if etiket.lower() not in " ".join(parcalar).lower():
            parcalar.append(etiket)

    if bitis_dt:
        parcalar.append(f"Son gün: {bitis_dt.strftime('%d.%m.%Y')}")

    return " • ".join(parcalar)[:130]


def gorunur_metin_uzunlugu(sayfa_html: str) -> int:
    if not sayfa_html:
        return 0
    return len(html_temizle(sayfa_html))


class PlaywrightTarayici:
    """
    JS ile yüklenen e-ticaret sayfaları (Hepsiburada, Boyner, Decathlon, Pazarama vb.)
    için yalnızca gerektiğinde tek bir Chromium oturumu açan hafif yardımcı.
    """
    def __init__(self):
        self._pw = None
        self._browser = None
        self._context = None
        self._kullanilamaz = USE_PLAYWRIGHT == "off"

    def _baslat(self) -> bool:
        if self._kullanilamaz:
            return False
        if self._context is not None:
            return True
        try:
            from playwright.sync_api import sync_playwright
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-blink-features=AutomationControlled"],
            )
            self._context = self._browser.new_context(
                user_agent=KULLANICI_AJANI,
                locale="tr-TR",
                timezone_id="Europe/Istanbul",
                viewport={"width": 1366, "height": 900},
                extra_http_headers={
                    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
                },
            )
            self._context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            self._context.route(
                "**/*",
                lambda route: route.abort()
                if route.request.resource_type in ("image", "media", "font")
                else route.continue_()
            )
            print("[i] Başsız tarayıcı (Playwright) hazır.")
            return True
        except Exception as e:
            print(f"[i] Playwright kullanılamıyor ({e}); standart HTTP modu kullanılacak.")
            self._kullanilamaz = True
            self.kapat()
            return False

    def html_getir(self, url: str, timeout_ms: int = 35000) -> str:
        if not self._baslat():
            return ""
        page = None
        try:
            page = self._context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass

            # Cloudflare / doğrulama ekranı görülürse kısa süre bekle
            baslik_alt = (page.title() or "").lower()
            if any(k in baslik_alt for k in ("just a moment", "bir dakika", "checking your browser", "güvenlik doğrulama")):
                page.wait_for_timeout(5500)

            page.wait_for_timeout(1800)
            page.evaluate("window.scrollBy(0, 950)")
            page.wait_for_timeout(900)
            page.evaluate("window.scrollBy(0, 1100)")
            page.wait_for_timeout(700)
            return page.content()
        except Exception as e:
            print(f"[!] Playwright sayfa hatası ({url}): {e}")
            return ""
        finally:
            if page is not None:
                try:
                    page.close()
                except Exception:
                    pass

    def kapat(self):
        for nesne, metod in ((self._context, "close"), (self._browser, "close"), (self._pw, "stop")):
            if nesne is not None:
                try:
                    getattr(nesne, metod)()
                except Exception:
                    pass
        self._context = None
        self._browser = None
        self._pw = None


def sayfa_icerigi_getir(
    url: str,
    kaynak_adi: str,
    tarayici: Optional[PlaywrightTarayici] = None
) -> str:
    """Önce hızlı HTTP dener; engel veya boş JS iskeleti görürse Playwright'a geçer."""
    sayfa = ""
    http_hatasi = False

    if USE_PLAYWRIGHT != "always":
        try:
            sayfa = http_get_metin(url, timeout=20)
        except urllib.error.HTTPError as e:
            http_hatasi = True
            print(f"[!] [{kaynak_adi}] HTTP {e.code} ({e.reason}) alındı.")
        except Exception as e:
            http_hatasi = True
            print(f"[!] [{kaynak_adi}] HTTP bağlantı hatası: {e}")

    bos_js_sayfasi = (
        not sayfa
        or gorunur_metin_uzunlugu(sayfa) < 350
        or ("enable javascript" in sayfa.lower() and gorunur_metin_uzunlugu(sayfa) < 1000)
    )

    if tarayici is not None and (USE_PLAYWRIGHT == "always" or http_hatasi or bos_js_sayfasi):
        pw_html = tarayici.html_getir(url)
        if pw_html and gorunur_metin_uzunlugu(pw_html) > gorunur_metin_uzunlugu(sayfa):
            print(f"[i] [{kaynak_adi}] Playwright ile yüklendi.")
            return pw_html

    return sayfa


def json_ld_firsatlari_cikar(
    sayfa_html: str,
    kaynak_adi: str,
    sayfa_url: str,
    kategori: str,
    sayfa_tipi: str = "kampanya"
) -> List[Dict]:
    """Sayfada yapısal JSON-LD (Offer / Product / SaleEvent / Article) varsa temiz veriyi çeker."""
    bulunanlar: List[Dict] = []
    bloklar = re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        sayfa_html, flags=re.IGNORECASE | re.DOTALL
    )
    gecerli_tipler = {"offer", "saleevent", "event", "article", "newsarticle", "blogposting"}
    if sayfa_tipi == "outlet":
        gecerli_tipler.add("product")

    def gez(nesne, derinlik: int = 0):
        if derinlik > 12:
            return
        if isinstance(nesne, list):
            for x in nesne:
                gez(x, derinlik + 1)
            return
        if not isinstance(nesne, dict):
            return
        tip = nesne.get("@type", "")
        tip_str = " ".join(str(x) for x in tip).lower() if isinstance(tip, list) else str(tip).lower()
        if any(t in tip_str for t in gecerli_tipler):
            ad = html_temizle(str(nesne.get("name") or nesne.get("headline") or ""))
            aciklama = html_temizle(str(nesne.get("description") or ""))
            birlesik = f"{ad} {aciklama}"
            fiyat_etiketi = ""
            offers = nesne.get("offers")
            if isinstance(offers, list):
                offer_obj = next((o for o in offers if isinstance(o, dict)), {})
            elif isinstance(offers, dict):
                offer_obj = offers
            else:
                offer_obj = {}
            ham_fiyat = offer_obj.get("price") or offer_obj.get("lowPrice") or nesne.get("price")
            ham_eski = offer_obj.get("highPrice") or offer_obj.get("listPrice") or offer_obj.get("marketPrice")
            if ham_fiyat:
                fiyat_etiketi = f"Fiyat: {ham_fiyat} TL"

            birlesik_alt = birlesik.replace("İ", "i").replace("I", "ı").lower()
            kosul_ok = (sayfa_tipi == "outlet" and bool(fiyat_etiketi)) or any(
                k in birlesik_alt for k in KAMPANYA_ANAHTARLARI
            )
            if 12 <= len(ad) <= 180 and kosul_ok:
                bitis_ham_str = str(
                    nesne.get("validThrough") or offer_obj.get("priceValidUntil") or nesne.get("endDate") or ""
                )
                suresi_doldu, yayin_dt, bitis_dt = turkce_tarih_ve_durum_analizi(f"{birlesik} {bitis_ham_str}")
                bitis_ham = tarih_parse(bitis_ham_str)
                if bitis_ham and bitis_ham < simdi_tr().replace(hour=0, minute=0, second=0, microsecond=0):
                    return
                if not suresi_doldu:
                    raw_link = str(nesne.get("url") or offer_obj.get("url") or sayfa_url).strip()
                    tam_link = guvenli_urljoin(sayfa_url, raw_link) or sayfa_url
                    if not tam_link.startswith(("http://", "https://")):
                        tam_link = sayfa_url
                    kodlar = kod_ayikla(birlesik)
                    sart_parcalari = []
                    if fiyat_etiketi:
                        sart_parcalari.append(fiyat_etiketi)
                    son_dt = bitis_ham or bitis_dt
                    if son_dt:
                        sart_parcalari.append(f"Son gün: {son_dt.strftime('%d.%m.%Y')}")
                    bulunanlar.append(fiyat_alanlarini_uygula({
                        "id": kayit_id_uret(kaynak_adi, ad),
                        "kaynak": kaynak_adi,
                        "kategori": kategori,
                        "tur": "kupon" if kodlar else sayfa_tipi,
                        "baslik": ad,
                        "ham_baslik": ad,
                        "olasi_kodlar": kodlar,
                        "sart": " • ".join(sart_parcalari),
                        "son_tarih": son_dt.strftime("%Y-%m-%d") if son_dt else "",
                        "eski_fiyat": _tr_fiyat_float(ham_eski),
                        "yeni_fiyat": _tr_fiyat_float(ham_fiyat),
                        "indirim_orani": None,
                        "link": tam_link,
                        "tarih": yayin_dt.strftime("%Y-%m-%d %H:%M:%S") if yayin_dt else simdi_utc_str(),
                        "taranma_zamani": simdi_utc_str(),
                    }, birlesik))
        for v in nesne.values():
            if isinstance(v, (dict, list)):
                gez(v, derinlik + 1)

    for b in bloklar:
        try:
            veri = json.loads(b.strip())
            gez(veri, 0)
        except Exception:
            continue

    return bulunanlar


def gomulu_json_firsatlari_cikar(
    sayfa_html: str,
    kaynak_adi: str,
    sayfa_url: str,
    kategori: str,
    sayfa_tipi: str = "kampanya"
) -> List[Dict]:
    """
    Next.js (__NEXT_DATA__) veya React (window.__INITIAL_STATE__ / __PRELOADED_STATE__)
    gömülü JSON durumlarından indirimli ürün ve kampanya kayıtlarını güvenli biçimde ayıklar.
    """
    bulunanlar: List[Dict] = []
    gorulen: Set[str] = set()
    if not sayfa_html:
        return bulunanlar

    aday_jsonlar: List[str] = []
    for m in re.finditer(r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', sayfa_html, flags=re.IGNORECASE | re.DOTALL):
        aday_jsonlar.append(m.group(1).strip())
    for m in re.finditer(r'window\.__(?:INITIAL|PRELOADED)_STATE__\s*=\s*(\{.*?\})\s*;?\s*</script>', sayfa_html, flags=re.IGNORECASE | re.DOTALL):
        aday_jsonlar.append(m.group(1).strip())

    def sayi_to_float(val) -> Optional[float]:
        if isinstance(val, (int, float)):
            return float(val)
        if isinstance(val, str):
            temiz = val.replace("TL", "").replace("₺", "").strip()
            if re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d{1,2}", temiz):
                temiz = temiz.replace(".", "").replace(",", ".")
            elif re.fullmatch(r"\d+\.\d{1,2}", temiz):
                pass
            elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", temiz):
                temiz = temiz.replace(".", "")
            try:
                return float(temiz)
            except ValueError:
                return None
        return None

    def gez(nesne, derinlik: int = 0):
        if derinlik > 14 or len(bulunanlar) >= SITE_BASINA_MAX_FIRSAT:
            return
        if isinstance(nesne, list):
            for x in nesne[:60]:
                gez(x, derinlik + 1)
            return
        if not isinstance(nesne, dict):
            return

        ad = html_temizle(str(nesne.get("title") or nesne.get("name") or nesne.get("campaignName") or nesne.get("headline") or ""))
        if 14 <= len(ad) <= 170:
            raw_url = str(nesne.get("url") or nesne.get("link") or nesne.get("slug") or nesne.get("seoUrl") or "").strip()
            aciklama = html_temizle(str(nesne.get("description") or nesne.get("shortDescription") or ""))
            ind_fiyat = sayi_to_float(nesne.get("salePrice") or nesne.get("discountedPrice") or nesne.get("price") or nesne.get("cartPrice"))
            eski_fiyat = sayi_to_float(nesne.get("originalPrice") or nesne.get("listPrice") or nesne.get("marketPrice") or nesne.get("oldPrice"))
            ind_oran = sayi_to_float(nesne.get("discountRate") or nesne.get("discountPercent") or nesne.get("discount"))
            birlesik = f"{ad} {aciklama}"

            indirimli_urun_mu = (
                sayfa_tipi == "outlet"
                and ind_fiyat is not None and ind_fiyat > 0
                and ((eski_fiyat is not None and eski_fiyat > ind_fiyat) or (ind_oran is not None and 5 <= ind_oran <= 90))
            )
            kampanya_mu = (
                any(k in birlesik.lower() for k in ("kampanya", "kupon", "indirim kodu", "sepette", "hediye"))
                and bool(raw_url)
            )
            if (indirimli_urun_mu or kampanya_mu):
                nb = metin_norm(ad)
                if nb and nb not in gorulen:
                    suresi_doldu, yayin_dt, bitis_dt = turkce_tarih_ve_durum_analizi(
                        f"{birlesik} {nesne.get('endDate') or nesne.get('validThrough') or ''}"
                    )
                    if not suresi_doldu:
                        tam_link = guvenli_urljoin(sayfa_url, raw_url) if raw_url else sayfa_url
                        if not tam_link.startswith(("http://", "https://")):
                            tam_link = sayfa_url
                        sart_parca: List[str] = []
                        if ind_oran and 5 <= ind_oran <= 90:
                            sart_parca.append(f"%{int(round(ind_oran))} İndirim")
                        elif ind_fiyat and eski_fiyat and eski_fiyat > ind_fiyat:
                            oran = int(round((1 - ind_fiyat / eski_fiyat) * 100))
                            if 5 <= oran <= 90:
                                sart_parca.append(f"%{oran} İndirim")
                        if ind_fiyat and ind_fiyat > 0:
                            sart_parca.append(f"{ind_fiyat:,.2f} TL".replace(",", "X").replace(".", ",").replace("X", "."))
                        if bitis_dt:
                            sart_parca.append(f"Son gün: {bitis_dt.strftime('%d.%m.%Y')}")
                        kodlar = kod_ayikla(birlesik)
                        gorulen.add(nb)
                        bulunanlar.append(fiyat_alanlarini_uygula({
                            "id": kayit_id_uret(kaynak_adi, ad),
                            "kaynak": kaynak_adi,
                            "kategori": kategori,
                            "tur": "kupon" if kodlar else sayfa_tipi,
                            "baslik": ad,
                            "ham_baslik": ad,
                            "olasi_kodlar": kodlar,
                            "sart": " • ".join(sart_parca)[:130],
                            "son_tarih": bitis_dt.strftime("%Y-%m-%d") if bitis_dt else "",
                            "eski_fiyat": _tr_fiyat_float(eski_fiyat) if (eski_fiyat and ind_fiyat and eski_fiyat > ind_fiyat) else None,
                            "yeni_fiyat": _tr_fiyat_float(ind_fiyat) if (ind_fiyat and ind_fiyat > 0) else None,
                            "indirim_orani": int(round(ind_oran)) if (ind_oran and 1 <= ind_oran <= 95) else None,
                            "link": tam_link,
                            "tarih": yayin_dt.strftime("%Y-%m-%d %H:%M:%S") if yayin_dt else simdi_utc_str(),
                            "taranma_zamani": simdi_utc_str(),
                        }, birlesik))

        for v in nesne.values():
            if isinstance(v, (dict, list)):
                gez(v, derinlik + 1)

    for raw_json in aday_jsonlar[:3]:
        try:
            veri = json.loads(raw_json)
            gez(veri, 0)
        except Exception:
            continue

    return bulunanlar


VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
IGNORED_TAGS = {
    "script", "style", "noscript", "svg", "select", "option",
    "nav", "footer", "form", "iframe", "canvas",
}
# Çerez, mega-menü, filtre kenar çubuğu gibi fırsat dışı kapsayıcıları atla
NOISE_CONTAINER_RE = re.compile(
    r"(cookie|cerez|consent|onetrust|mega-?menu|navbar|site-header|header-menu|"
    r"header-top|topbar|breadcrumb|newsletter|bulten|pagination|facet-list|"
    r"filter-sidebar|footer-wrapper)",
    flags=re.IGNORECASE,
)
# İçerideki ufak indirim rozetlerinin asıl ürün/kampanya kartını gölgelemesini engelle
BADGE_ONLY_RE = re.compile(
    r"(badge|ribbon|pill|price-discount|discount-rate|discount-info|discount-tag|"
    r"discount-label|discount-badge|campaign-badge|campaign-label|offer-badge)",
    flags=re.IGNORECASE,
)
CARD_CLASS_RE = re.compile(
    r"(coupon|kupon|kampanya|campaign|offer|deal|firsat|fırsat|promo|voucher|discount|"
    r"indirim-kart|card-body|post-item|product-list__item|product-card|product-item|"
    r"prd-item|prd-card|s-result-item|showcase|outlet-item|urun-kart|campaign-item|"
    r"moria-productcard|product-box|cmp-card|campaign-card)",
    flags=re.IGNORECASE,
)
HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5"}
CODE_ATTRS = ("data-code", "data-coupon", "data-coupon-code", "data-clipboard-text", "data-copy", "data-kod")


class KampanyaKartParser(HTMLParser):
    """
    İç içe <div> etiketlerini bozmadan kampanya/kupon kartlarını, başlıklarını,
    gizli data-* kodlarını ve linklerini çıkarır.
    Çerez/menü bloklarını iç içe etiket sayacıyla güvenle atlar.
    """
    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.ignore_depth = 0
        self.skip_tag: Optional[str] = None
        self.skip_tag_depth = 0
        self.stopped = False
        self.stack: List[str] = []
        self.card_stack: List[Dict] = []
        self.emitted_cards: List[Dict] = []
        self.fallback_links: List[Tuple[str, str]] = []
        self.current_a_href: Optional[str] = None
        self.current_a_text: List[str] = []
        self.in_heading = 0
        self.current_heading: List[str] = []

    def _is_card_start(self, tag: str, attr_map: Dict[str, str]) -> bool:
        if tag == "article":
            return True
        if attr_map.get("data-asin"):
            return True
        if tag in ("div", "li", "section"):
            kimlik = f"{attr_map.get('class', '')} {attr_map.get('id', '')} {attr_map.get('data-testid', '')} {attr_map.get('data-cy', '')}"
            if BADGE_ONLY_RE.search(kimlik) and "product" not in kimlik.lower() and "item" not in kimlik.lower():
                return False
            if CARD_CLASS_RE.search(kimlik):
                return True
        return False

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]):
        if self.stopped:
            return
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if self.skip_tag is not None:
            if t == self.skip_tag:
                self.skip_tag_depth += 1
            return

        if t in IGNORED_TAGS:
            self.ignore_depth += 1
            return
        if self.ignore_depth > 0 or t in VOID_TAGS:
            return

        if t in ("div", "section", "aside", "header"):
            kimlik = f"{attr_map.get('class', '')} {attr_map.get('id', '')}"
            if NOISE_CONTAINER_RE.search(kimlik):
                self.skip_tag = t
                self.skip_tag_depth = 1
                return

        self.stack.append(t)

        if self._is_card_start(t, attr_map):
            self.card_stack.append({
                "tag": t,
                "depth": len(self.stack),
                "texts": [],
                "headings": [],
                "titles": [],
                "links": [],
                "data_codes": [],
                "child_cards": 0,
            })

        for code_attr in CODE_ATTRS:
            val = attr_map.get(code_attr, "").strip()
            if val and self.card_stack:
                for c in self.card_stack:
                    c["data_codes"].append(val)

        if t in HEADING_TAGS:
            self.in_heading += 1
            self.current_heading = []

        if t == "a":
            href = attr_map.get("href", "").strip()
            if href and not href.startswith(("#", "javascript:", "mailto:", "tel:")):
                tam_url = guvenli_urljoin(self.base_url, href)
                if tam_url.startswith(("http://", "https://")):
                    self.current_a_href = tam_url
                    self.current_a_text = []
                    for c in self.card_stack:
                        c["links"].append(tam_url)
            for label_attr in ("title", "aria-label"):
                label_val = attr_map.get(label_attr, "").strip()
                if 14 <= len(label_val) <= 180 and self.card_stack:
                    for c in self.card_stack:
                        c["titles"].append(label_val)

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]):
        if self.stopped or self.ignore_depth > 0 or self.skip_tag is not None:
            return
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        for code_attr in CODE_ATTRS:
            val = attr_map.get(code_attr, "").strip()
            if val and self.card_stack:
                for c in self.card_stack:
                    c["data_codes"].append(val)

    def handle_data(self, data: str):
        if self.stopped or self.ignore_depth > 0 or self.skip_tag is not None:
            return
        parca = re.sub(r"\s+", " ", data).strip()
        if not parca:
            return

        parca_alt = parca.replace("İ", "i").replace("I", "ı").lower()
        if len(parca) < 60 and any(m in parca_alt for m in SURESI_DOLAN_BOLUM_ISARETLERI):
            self.stopped = True
            return

        for c in self.card_stack:
            c["texts"].append(parca)

        if self.in_heading > 0:
            self.current_heading.append(parca)

        if self.current_a_href is not None:
            self.current_a_text.append(parca)

    def handle_endtag(self, tag: str):
        t = tag.lower()
        if self.skip_tag is not None:
            if t == self.skip_tag:
                self.skip_tag_depth -= 1
                if self.skip_tag_depth <= 0:
                    self.skip_tag = None
            return
        if t in IGNORED_TAGS:
            if self.ignore_depth > 0:
                self.ignore_depth -= 1
            return
        if self.stopped or self.ignore_depth > 0 or t in VOID_TAGS:
            return

        if t in HEADING_TAGS and self.in_heading > 0:
            baslik = re.sub(r"\s+", " ", " ".join(self.current_heading)).strip()
            self.in_heading -= 1
            self.current_heading = []
            if 10 <= len(baslik) <= 200:
                for c in self.card_stack:
                    c["headings"].append(baslik)

        if t == "a" and self.current_a_href is not None:
            link_metni = tekrarli_metin_temizle(" ".join(self.current_a_text))
            if 18 <= len(link_metni) <= 200:
                self.fallback_links.append((self.current_a_href, link_metni))
            self.current_a_href = None
            self.current_a_text = []

        if self.stack:
            depth = len(self.stack)
            self.stack.pop()
            if self.card_stack and self.card_stack[-1]["depth"] == depth:
                kart = self.card_stack.pop()
                tam_metin = tekrarli_metin_temizle(" ".join(kart["texts"]))
                if kart["child_cards"] == 0 and 22 <= len(tam_metin) <= 950:
                    kart["full_text"] = tam_metin
                    self.emitted_cards.append(kart)
                    if self.card_stack:
                        self.card_stack[-1]["child_cards"] += 1
                elif kart["child_cards"] > 0 and self.card_stack:
                    self.card_stack[-1]["child_cards"] += kart["child_cards"]


def _en_iyi_link_sec(linkler: List[str], varsayilan_url: str) -> str:
    yasak_yol = (
        "/giris", "/login", "/kayit", "/register", "/iletisim", "/gizlilik",
        "/bulten", "/cerez", "/hakkimizda", "/kvkk", "/kosullar", "/yardim",
        "facebook.com", "instagram.com", "twitter.com", "x.com", "t.me/",
        "youtube.com", "play.google.com", "apps.apple.com", "linkedin.com",
    )
    varsayilan_norm = link_norm(varsayilan_url)
    for l in linkler:
        alt = l.lower()
        if any(y in alt for y in yasak_yol):
            continue
        if link_norm(l) != varsayilan_norm:
            return l
    return varsayilan_url


def _karttan_baslik_sec(kart: Dict) -> str:
    def _temizle_baslik(s: str) -> str:
        t = tekrarli_metin_temizle(s)
        t = re.sub(r"(?i)indirimin bitmesine son \d+ gün|ürünleri gör|kampanya koşulları|en çok beğenilen #\d+|en çok satan #\d+|en çok ziyaret edilen #\d+|ürün puanı\s*[\d.,]+.*$", " ", t)
        return re.sub(r"\s+", " ", t).strip(" -–|,;:")

    for liste_adi in ("headings", "titles"):
        for h in kart.get(liste_adi, []):
            temiz_h = _temizle_baslik(h)
            if temiz_h.lower().strip() in MENU_GURULTUSU:
                continue
            if len(temiz_h) >= 14:
                return temiz_h[:180]

    metin = _temizle_baslik(kart.get("full_text", ""))
    if len(metin) <= 165:
        return metin

    kes = metin[:160]
    if " " in kes:
        kes = kes.rsplit(" ", 1)[0]
    return kes.strip(" -–|,;:")


class _SayfaMetinBuilder(HTMLParser):
    """
    AI sayfa tarayıcısı için HTML'i kompakt satırlara ve [link_id] işaretlerine
    dönüştürür; çerez/menü/tekrar gürültüsünü temizler ve AI'ın yalnızca
    sayfada gerçekten var olan link ID'lerini ve data-* kodlarını kullanmasını sağlar.
    """
    BLOCK_END = {"div", "li", "article", "section", "p", "h1", "h2", "h3", "h4", "tr", "br"}

    def __init__(self, base_url: str, max_link: int = 95):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.max_link = max_link
        self.ignore_depth = 0
        self.skip_tag: Optional[str] = None
        self.skip_tag_depth = 0
        self.stopped = False
        self.parcalar: List[str] = []
        self.a_stack: List[Optional[str]] = []
        self.link_indeks: Dict[str, str] = {}
        self.url_to_id: Dict[str, str] = {}
        self.data_codes: List[str] = []
        try:
            self.base_domain = urllib.parse.urlsplit(base_url).netloc.lower().replace("www.", "")
        except ValueError:
            self.base_domain = ""

    def _uygun_link_mi(self, tam_url: str) -> bool:
        alt = tam_url.lower()
        if not alt.startswith(("http://", "https://")):
            return False
        yasak = (
            "/giris", "/login", "/kayit", "/register", "/iletisim", "/gizlilik",
            "/kvkk", "/cerez", "/hakkimizda", "/yardim", "/sepet", "/hesabim",
            "facebook.com", "instagram.com", "twitter.com", "x.com", "t.me/",
            "youtube.com", "play.google.com", "apps.apple.com", "linkedin.com",
        )
        if any(y in alt for y in yasak):
            return False
        try:
            hedef_domain = urllib.parse.urlsplit(tam_url).netloc.lower().replace("www.", "")
        except ValueError:
            return False
        return bool(hedef_domain and self.base_domain and (self.base_domain in hedef_domain or hedef_domain in self.base_domain))

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]):
        if self.stopped:
            return
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if self.skip_tag is not None:
            if t == self.skip_tag:
                self.skip_tag_depth += 1
            return

        if t in IGNORED_TAGS:
            self.ignore_depth += 1
            return
        if self.ignore_depth > 0:
            return

        if t in ("div", "section", "aside", "header"):
            kimlik = f"{attr_map.get('class', '')} {attr_map.get('id', '')}"
            if NOISE_CONTAINER_RE.search(kimlik):
                self.skip_tag = t
                self.skip_tag_depth = 1
                return

        for code_attr in CODE_ATTRS:
            val = attr_map.get(code_attr, "").strip()
            if val:
                self.data_codes.append(val)
                self.parcalar.append(f"[KOD:{val}] ")

        if t == "a":
            href = attr_map.get("href", "").strip()
            link_id: Optional[str] = None
            if href and not href.startswith(("#", "javascript:", "mailto:", "tel:")):
                tam_url = guvenli_urljoin(self.base_url, href)
                norm = link_norm(tam_url) if tam_url else ""
                if norm and self._uygun_link_mi(tam_url) and norm != link_norm(self.base_url):
                    if norm in self.url_to_id:
                        link_id = self.url_to_id[norm]
                    elif len(self.link_indeks) < self.max_link:
                        link_id = str(len(self.link_indeks) + 1)
                        self.link_indeks[link_id] = tam_url
                        self.url_to_id[norm] = link_id
            self.a_stack.append(link_id)

    def handle_data(self, data: str):
        if self.stopped or self.ignore_depth > 0 or self.skip_tag is not None:
            return
        parca = re.sub(r"\s+", " ", data).strip()
        if not parca:
            return
        parca_alt = parca.replace("İ", "i").replace("I", "ı").lower()
        if len(parca) < 60 and any(m in parca_alt for m in SURESI_DOLAN_BOLUM_ISARETLERI):
            self.stopped = True
            return
        self.parcalar.append(parca + " ")

    def handle_endtag(self, tag: str):
        t = tag.lower()
        if self.skip_tag is not None:
            if t == self.skip_tag:
                self.skip_tag_depth -= 1
                if self.skip_tag_depth <= 0:
                    self.skip_tag = None
            return
        if t in IGNORED_TAGS:
            if self.ignore_depth > 0:
                self.ignore_depth -= 1
            return
        if self.stopped or self.ignore_depth > 0:
            return
        if t == "a" and self.a_stack:
            lid = self.a_stack.pop()
            if lid:
                self.parcalar.append(f"[#{lid}] ")
        if t in self.BLOCK_END:
            self.parcalar.append("\n")

    def ozet_olustur(self, limit: int = AI_SAYFA_MAX_KARAKTER) -> str:
        ham = "".join(self.parcalar)
        satirlar: List[str] = []
        gorulen: Set[str] = set()
        for s in ham.splitlines():
            temiz = tekrarli_metin_temizle(s)
            if len(temiz) < 8:
                continue
            alt = temiz.lower()
            if alt in MENU_GURULTUSU or alt in gorulen:
                continue
            if alt.startswith("ürün puanı ") or re.fullmatch(r"\d+(?:[.,]\d+)?\s*\(\d+\)", alt):
                continue
            gorulen.add(alt)
            satirlar.append(temiz)
        return "\n".join(satirlar)[:limit]


def ai_sayfadan_firsatlari_cikar(
    sayfa_html: str,
    kaynak_adi: str,
    sayfa_url: str,
    kategori: str,
    sayfa_tipi: str
) -> Optional[List[Dict]]:
    """
    AI API anahtarı tanımlıysa sayfa içeriğini doğrudan yapay zekaya okutup
    yapılandırılmış kampanya/kupon/outlet kayıtları üretir.
    API tanımlı değilse veya yanıt geçersizse None döndürerek klasik HTML
    ayrıştırıcının devreye girmesini sağlar.
    """
    saglayici, _, _, model = aktif_ai_saglayicisi()
    if not saglayici or not sayfa_html:
        return None

    builder = _SayfaMetinBuilder(sayfa_url)
    try:
        builder.feed(sayfa_html)
        builder.close()
    except Exception:
        pass

    sayfa_metni = builder.ozet_olustur(AI_SAYFA_MAX_KARAKTER)
    if len(sayfa_metni) < 120:
        return None

    if sayfa_tipi == "detay":
        gorev = "Bu tek kampanya detay sayfasındaki ana kampanyayı/kuponu (kod, min. sepet ve son tarih dahil) 1-3 kayıt olarak çıkar."
    elif sayfa_tipi == "outlet":
        gorev = (
            "Bu outlet/indirimli ürün listesinden en dikkat çekici (indirim oranı veya fiyatı net görünen) "
            f"en fazla {SITE_BASINA_MAX_FIRSAT} ürünü çıkar. Başlığa ürün adını yaz; şart alanına fiyat ve varsa indirim oranını ekle."
        )
    else:
        gorev = (
            f"Bu kampanya sayfasından gerçek ve aktif en fazla {SITE_BASINA_MAX_FIRSAT} kampanya/kuponu çıkar."
        )

    prompt = (
        f"Kaynak: {kaynak_adi} ({sayfa_url})\n"
        f"Görev: {gorev}\n"
        "Kurallar:\n"
        "1) SADECE geçerli bir JSON dizisi döndür.\n"
        "2) ASLA sayfada olmayan kupon kodu, fiyat veya kampanya uydurma.\n"
        "3) Menü, çerez uyarısı, footer veya süresi dolmuş kayıtları ekleme.\n"
        "4) link_id alanına satırın yanındaki [#N] etiketinden sadece sayıyı yaz (yoksa null).\n"
        'Çıktı formatı: [{"baslik":"...","kodlar":[],"sart":"...","son_tarih":"","eski_fiyat":null,"yeni_fiyat":null,"indirim_orani":null,"link_id":1}]\n\n'
        f"Sayfa İçeriği:\n{sayfa_metni}"
    )

    print(f"[*] AI Tarayıcı ({saglayici} / {model}) -> [{kaynak_adi}] okunuyor...")
    yanit = ai_api_cagir(
        prompt,
        sistem_mesaji="Sadece geçerli JSON dizisi döndüren, uydurma veri üretmeyen bir Türkiye indirim ve outlet tarama asistanısın."
    )
    liste = json_blok_ayikla(yanit)
    if not isinstance(liste, list):
        print(f"[!] [{kaynak_adi}] AI yanıtı okunamadı; klasik HTML ayrıştırıcıya geçiliyor.")
        return None

    ust_havuz = f"{sayfa_metni} {' '.join(builder.data_codes)}".upper()
    bugun = simdi_tr().replace(hour=0, minute=0, second=0, microsecond=0)
    sonuclar: List[Dict] = []
    gorulen: Set[str] = set()

    for ham in liste[:SITE_BASINA_MAX_FIRSAT]:
        if not isinstance(ham, dict):
            continue
        baslik = html_temizle(str(ham.get("baslik") or ""))[:180]
        if len(baslik) < 12:
            continue
        nb = metin_norm(baslik)
        if not nb or nb in gorulen:
            continue

        temiz_kodlar: List[str] = []
        for k in (ham.get("kodlar") if isinstance(ham.get("kodlar"), list) else []):
            ku = str(k).strip().upper()
            if _kod_gecerli_mi(ku) and ku in ust_havuz and ku not in temiz_kodlar:
                temiz_kodlar.append(ku)

        sart = html_temizle(str(ham.get("sart") or ""))[:140]
        suresi_doldu, yayin_dt, bitis_dt = turkce_tarih_ve_durum_analizi(f"{baslik} {sart} {ham.get('son_tarih', '')}")
        son_ham = tarih_parse(str(ham.get("son_tarih") or ""))
        son_dt = son_ham or bitis_dt
        if suresi_doldu or (son_dt and son_dt < bugun):
            continue

        lid = ham.get("link_id")
        secili_link = sayfa_url
        if lid is not None:
            secili_link = builder.link_indeks.get(str(lid).strip().lstrip("#"), sayfa_url)

        gorulen.add(nb)
        ai_oran = ham.get("indirim_orani")
        gecerli_oran = int(round(float(ai_oran))) if isinstance(ai_oran, (int, float)) and not isinstance(ai_oran, bool) and 1 <= ai_oran <= 95 else None
        sonuclar.append(fiyat_alanlarini_uygula({
            "id": kayit_id_uret(kaynak_adi, baslik),
            "kaynak": kaynak_adi,
            "kategori": kategori,
            "tur": "kupon" if temiz_kodlar else ("kampanya" if sayfa_tipi == "detay" else sayfa_tipi),
            "baslik": baslik,
            "ham_baslik": baslik,
            "olasi_kodlar": temiz_kodlar,
            "sart": sart,
            "son_tarih": son_dt.strftime("%Y-%m-%d") if son_dt else "",
            "eski_fiyat": _tr_fiyat_float(ham.get("eski_fiyat")),
            "yeni_fiyat": _tr_fiyat_float(ham.get("yeni_fiyat")),
            "indirim_orani": gecerli_oran,
            "link": secili_link,
            "tarih": yayin_dt.strftime("%Y-%m-%d %H:%M:%S") if yayin_dt else simdi_utc_str(),
            "taranma_zamani": simdi_utc_str(),
            "ai_dogrulandi": True,
            "ai_cikarildi": True,
        }, f"{baslik} {sart}"))

    print(f"[✓] [{kaynak_adi}] AI Tarayıcı: {len(sonuclar)} aktif fırsat çıkardı.")
    return sonuclar


def detay_sayfasi_tara(sayfa_html: str, kaynak_adi: str, url: str, kategori: str) -> List[Dict]:
    """
    Tek kampanya detay sayfalarını (örn. Pazarama İlk Alışveriş) okur.
    Mega-menü ve çerez metinlerinin gövdeyi kesmesini önlemek için <main>/<article>
    ya da <h1> konumundan itibaren içerik çıkarır.
    """
    h1_m = re.search(r"<h1[^>]*>(.*?)</h1>", sayfa_html, flags=re.IGNORECASE | re.DOTALL)
    title_m = re.search(r"<title[^>]*>(.*?)</title>", sayfa_html, flags=re.IGNORECASE | re.DOTALL)
    baslik = html_temizle(h1_m.group(1) if h1_m else (title_m.group(1) if title_m else kaynak_adi))
    baslik = re.split(r"\s+[|\-–]\s+", baslik)[0].strip()[:180]

    # Önce ana içerik bölgesini (<main> veya <article>), yoksa <h1> başlangıcını hedefle
    hedef_html = sayfa_html
    main_m = re.search(r"<(main|article)[^>]*>(.*?)</\1>", sayfa_html, flags=re.IGNORECASE | re.DOTALL)
    if main_m and len(html_temizle(main_m.group(2))) >= 120:
        hedef_html = main_m.group(2)
    elif h1_m:
        hedef_html = sayfa_html[max(0, h1_m.start() - 200):]

    temiz_html = re.sub(
        r"<(script|style|noscript|svg|nav|header|footer|select|form)[^>]*>.*?</\1>",
        " ", hedef_html, flags=re.IGNORECASE | re.DOTALL
    )
    govde = tekrarli_metin_temizle(html_temizle(temiz_html))[:6500]
    birlesik_alt = f"{baslik} {govde}".replace("İ", "i").replace("I", "ı").lower()
    if len(baslik) < 12 or not any(k in birlesik_alt for k in KAMPANYA_ANAHTARLARI):
        return []

    suresi_doldu, yayin_dt, bitis_dt = turkce_tarih_ve_durum_analizi(f"{baslik} {govde}")
    if suresi_doldu:
        print(f"[i] [{kaynak_adi}] Kampanya süresi dolmuş görünüyor, atlandı.")
        return []

    kodlar = kod_ayikla(f"{baslik} {govde}")
    sart_ozet = sart_ozeti_cikar(f"{baslik} {govde}", sayfa_tipi="kampanya", bitis_dt=bitis_dt)

    return [fiyat_alanlarini_uygula({
        "id": kayit_id_uret(kaynak_adi, baslik),
        "kaynak": kaynak_adi,
        "kategori": kategori,
        "tur": "kupon" if kodlar else "kampanya",
        "baslik": baslik,
        "ham_baslik": baslik,
        "olasi_kodlar": kodlar,
        "sart": sart_ozet,
        "son_tarih": bitis_dt.strftime("%Y-%m-%d") if bitis_dt else "",
        "link": url,
        "tarih": yayin_dt.strftime("%Y-%m-%d %H:%M:%S") if yayin_dt else simdi_utc_str(),
        "taranma_zamani": simdi_utc_str(),
    }, f"{baslik} {govde}")]


def web_sitesi_tara(
    kaynak_adi: str,
    url: str,
    kategori: str,
    sayfa_tipi: str = "kampanya",
    tarayici: Optional[PlaywrightTarayici] = None
) -> List[Dict]:
    """Tek bir kampanya/kupon/outlet web sayfasını tarar ve aktif fırsatları döndürür."""
    sonuclar: List[Dict] = []
    elenen_eski = 0

    sayfa = sayfa_icerigi_getir(url, kaynak_adi, tarayici=tarayici)
    if not sayfa:
        print(f"[!] [{kaynak_adi}] Sayfa içeriği alınamadı; diğer sitelerle devam ediliyor.")
        return []

    def _klasik_ayristir(ham_html: str) -> List[Dict]:
        nonlocal elenen_eski
        if sayfa_tipi == "detay":
            return detay_sayfasi_tara(ham_html, kaynak_adi, url, kategori)

        cikan: List[Dict] = []
        yerel_gorulen: Set[str] = set()

        def aday_ekle(baslik: str, tam_metin: str, link: str, ek_kodlar: Optional[List[str]] = None):
            nonlocal elenen_eski
            temiz_baslik = tekrarli_metin_temizle(html_temizle(baslik))[:180]
            if len(temiz_baslik) < 14:
                return
            if temiz_baslik.lower().strip() in MENU_GURULTUSU:
                return

            temiz_govde = tekrarli_metin_temizle(tam_metin)
            birlesik = f"{temiz_baslik} {temiz_govde}"
            birlesik_alt = birlesik.replace("İ", "i").replace("I", "ı").lower()
            fiyat_ozet = fiyat_bilgisi_cikar(birlesik)
            uygun = any(k in birlesik_alt for k in KAMPANYA_ANAHTARLARI) or (sayfa_tipi == "outlet" and bool(fiyat_ozet))
            if not uygun:
                return

            norm_b = metin_norm(temiz_baslik)
            if not norm_b or norm_b in yerel_gorulen:
                return

            suresi_doldu, yayin_dt, bitis_dt = turkce_tarih_ve_durum_analizi(birlesik)
            if suresi_doldu:
                elenen_eski += 1
                return

            kodlar = kod_ayikla(birlesik, ek_kodlar=ek_kodlar)
            sart_metni = sart_ozeti_cikar(birlesik, sayfa_tipi=sayfa_tipi, bitis_dt=bitis_dt)

            yerel_gorulen.add(norm_b)
            cikan.append(fiyat_alanlarini_uygula({
                "id": kayit_id_uret(kaynak_adi, temiz_baslik),
                "kaynak": kaynak_adi,
                "kategori": kategori,
                "tur": "kupon" if kodlar else sayfa_tipi,
                "baslik": temiz_baslik,
                "ham_baslik": temiz_baslik,
                "olasi_kodlar": kodlar,
                "sart": sart_metni,
                "son_tarih": bitis_dt.strftime("%Y-%m-%d") if bitis_dt else "",
                "link": link or url,
                "tarih": yayin_dt.strftime("%Y-%m-%d %H:%M:%S") if yayin_dt else simdi_utc_str(),
                "taranma_zamani": simdi_utc_str(),
            }, birlesik))

        for kaynak_listesi in (
            json_ld_firsatlari_cikar(ham_html, kaynak_adi, url, kategori, sayfa_tipi=sayfa_tipi),
            gomulu_json_firsatlari_cikar(ham_html, kaynak_adi, url, kategori, sayfa_tipi=sayfa_tipi),
        ):
            for kayit in kaynak_listesi:
                nb = metin_norm(kayit["baslik"])
                if nb and nb not in yerel_gorulen:
                    yerel_gorulen.add(nb)
                    cikan.append(kayit)
                    if len(cikan) >= SITE_BASINA_MAX_FIRSAT:
                        return cikan

        parser = KampanyaKartParser(url)
        try:
            parser.feed(ham_html)
            parser.close()
        except Exception:
            pass

        for kart in parser.emitted_cards:
            baslik = _karttan_baslik_sec(kart)
            link = _en_iyi_link_sec(kart.get("links", []), url)
            aday_ekle(baslik, kart.get("full_text", ""), link, ek_kodlar=kart.get("data_codes"))
            if len(cikan) >= SITE_BASINA_MAX_FIRSAT:
                break

        if len(cikan) < 4:
            for href, link_metni in parser.fallback_links:
                link = _en_iyi_link_sec([href], url)
                aday_ekle(link_metni, link_metni, link)
                if len(cikan) >= SITE_BASINA_MAX_FIRSAT:
                    break

        return cikan

    min_beklenen = 1 if sayfa_tipi == "detay" else 2

    ai_sonuc = ai_sayfadan_firsatlari_cikar(sayfa, kaynak_adi, url, kategori, sayfa_tipi)
    if ai_sonuc is not None and len(ai_sonuc) >= min_beklenen:
        return ai_sonuc

    sonuclar = _klasik_ayristir(sayfa)
    if ai_sonuc and len(ai_sonuc) > len(sonuclar):
        sonuclar = ai_sonuc

    if len(sonuclar) < min_beklenen and tarayici is not None and USE_PLAYWRIGHT == "auto":
        pw_html = tarayici.html_getir(url)
        if pw_html and pw_html != sayfa:
            ai_pw = ai_sayfadan_firsatlari_cikar(pw_html, kaynak_adi, url, kategori, sayfa_tipi)
            if ai_pw is not None and len(ai_pw) >= min_beklenen:
                return ai_pw
            pw_sonuclar = _klasik_ayristir(pw_html)
            if ai_pw and len(ai_pw) > len(pw_sonuclar):
                pw_sonuclar = ai_pw
            if len(pw_sonuclar) > len(sonuclar):
                sonuclar = pw_sonuclar

    print(f"[+] [{kaynak_adi}]: {len(sonuclar)} aktif fırsat (Eski/bitmiş elenen: {elenen_eski})")
    return sonuclar


# ==============================================================================
# ESNEK YAPAY ZEKA EDİTÖR KATMANI (OpenAI Uyumlu Herhangi Bir API veya Gemini)
# ==============================================================================

def aktif_ai_saglayicisi() -> Tuple[str, str, str, str]:
    """
    Hangi yapay zeka API'sinin tanımlı olduğunu belirler:
    1) AI_API_KEY -> OpenAI uyumlu herhangi bir API (OpenAI, Groq, OpenRouter, DeepSeek vb.)
    2) GEMINI_API_KEY -> Google Gemini API
    Dönüş: (saglayici, api_key, base_url, model)
    """
    ai_key = os.environ.get("AI_API_KEY", "").strip()
    if ai_key:
        base_url = os.environ.get("AI_BASE_URL", "").strip() or OPENAI_BASE_URL_DEFAULT
        model = os.environ.get("AI_MODEL", "").strip() or OPENAI_MODEL_DEFAULT
        return "openai_compatible", ai_key, base_url, model

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if gemini_key:
        model = os.environ.get("GEMINI_MODEL", "").strip() or GEMINI_MODEL_DEFAULT
        return "gemini", gemini_key, "", model

    return "", "", "", ""


def json_blok_ayikla(metin: str):
    if not metin:
        return None
    temiz = metin.strip()
    temiz = re.sub(r"^```(?:json)?\s*", "", temiz, flags=re.IGNORECASE)
    temiz = re.sub(r"\s*```$", "", temiz).strip()

    def _dizi_cikar(veri):
        if isinstance(veri, list):
            return veri
        if isinstance(veri, dict):
            for anahtar in ("items", "firsatlar", "kampanyalar", "kuponlar", "results", "data"):
                if isinstance(veri.get(anahtar), list):
                    return veri[anahtar]
            for v in veri.values():
                if isinstance(v, list):
                    return v
        return veri

    try:
        return _dizi_cikar(json.loads(temiz))
    except json.JSONDecodeError:
        pass
    dizi_bas = temiz.find("[")
    dizi_son = temiz.rfind("]")
    if dizi_bas != -1 and dizi_son > dizi_bas:
        try:
            return json.loads(temiz[dizi_bas:dizi_son + 1])
        except json.JSONDecodeError:
            pass
    return None


def ai_api_cagir(
    prompt: str,
    timeout: int = 45,
    sistem_mesaji: str = "Sadece geçerli JSON dizisi döndüren bir Türkiye indirim ve kupon editörüsün."
) -> str:
    saglayici, api_key, base_url, model = aktif_ai_saglayicisi()
    if not saglayici:
        return ""

    gecici_kodlar = {429, 500, 502, 503, 504}
    for deneme in range(2):
        try:
            if saglayici == "openai_compatible":
                endpoint = f"{base_url.rstrip('/')}/chat/completions"
                payload = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": sistem_mesaji},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.1,
                }
                istek = urllib.request.Request(
                    endpoint,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {api_key}",
                        "User-Agent": KULLANICI_AJANI,
                    },
                    method="POST",
                )
                with urllib.request.urlopen(istek, timeout=timeout) as yanit:
                    veri = json.loads(yanit.read().decode("utf-8", errors="ignore"))
                choices = veri.get("choices") or []
                if choices and isinstance(choices[0], dict):
                    return str((choices[0].get("message") or {}).get("content", "")).strip()
                return ""

            if saglayici == "gemini":
                endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                payload = {
                    "systemInstruction": {"parts": [{"text": sistem_mesaji}]},
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "maxOutputTokens": GEMINI_MAX_OUTPUT_TOKENS,
                        "temperature": 0.1,
                        "responseMimeType": "application/json",
                    },
                }
                istek = urllib.request.Request(
                    endpoint,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "x-goog-api-key": api_key,
                    },
                    method="POST",
                )
                with urllib.request.urlopen(istek, timeout=timeout) as yanit:
                    veri = json.loads(yanit.read().decode("utf-8", errors="ignore"))
                candidates = veri.get("candidates") or []
                if candidates and isinstance(candidates[0], dict):
                    parcalar = (candidates[0].get("content") or {}).get("parts", []) or []
                    return "".join(str(p.get("text", "")) for p in parcalar if isinstance(p, dict)).strip()
                return ""
        except urllib.error.HTTPError as e:
            detay = ""
            try:
                detay = e.read().decode("utf-8", errors="ignore")[:200]
            except Exception:
                pass
            if e.code in gecici_kodlar and deneme == 0:
                print(f"[i] AI API geçici HTTP {e.code} verdi; kısa beklemeyle yeniden deneniyor...")
                time.sleep(2.0)
                continue
            print(f"[!] AI API HTTP hatası ({e.code}, {saglayici}): {detay}")
            return ""
        except Exception as e:
            if deneme == 0:
                time.sleep(1.5)
                continue
            print(f"[!] AI API hatası ({saglayici}): {e}")
            return ""

    return ""


def mevcut_arsivi_yukle(dosya_adi: str = DOSYA_ADI) -> List[Dict]:
    try:
        with open(dosya_adi, "r", encoding="utf-8") as f:
            veri = json.load(f)
            return [x for x in veri if isinstance(x, dict)] if isinstance(veri, list) else []
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return []


def ai_elenenleri_yukle() -> List[str]:
    try:
        with open(AI_ELENENLER_DOSYASI, "r", encoding="utf-8") as f:
            veri = json.load(f)
            return [str(x) for x in veri] if isinstance(veri, list) else []
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return []


def ai_elenenleri_kaydet(elenenler: List[str]):
    try:
        with open(AI_ELENENLER_DOSYASI, "w", encoding="utf-8") as f:
            json.dump(elenenler[-500:], f, ensure_ascii=False, indent=2)
    except IOError as e:
        print(f"[!] AI elenenler kaydedilemedi: {e}")


def arsiv_anahtarlarini_uret(kayitlar: List[Dict]) -> Set[Tuple[str, str]]:
    anahtarlar: Set[Tuple[str, str]] = set()
    for v in kayitlar:
        if not isinstance(v, dict):
            continue
        nk = metin_norm(v.get("kaynak", ""))
        nb = metin_norm(v.get("baslik", ""))
        if nk and nb:
            anahtarlar.add((nk, nb))
        nh = metin_norm(v.get("ham_baslik", ""))
        if nk and nh:
            anahtarlar.add((nk, nh))
    return anahtarlar


def ai_editor_ile_iyilestir(yeni_adaylar: List[Dict]) -> List[Dict]:
    """
    Yalnızca arşivde olmayan yeni fırsatları aktif AI API'sine gönderir.
    API anahtarı yoksa veya hata olursa hiçbir kayıt kaybetmeden doğrudan ham
    temizlenmiş verileri döndürür.
    """
    if not yeni_adaylar:
        return []

    saglayici, _, _, model = aktif_ai_saglayicisi()
    if not saglayici:
        print(f"[i] AI API anahtarı tanımlı değil; {len(yeni_adaylar)} yeni fırsat doğrudan HTML/Regex modunda eklenecek.")
        return yeni_adaylar

    elenen_liste = ai_elenenleri_yukle()
    elenen_set = set(elenen_liste)
    filtreli_adaylar = [
        a for a in yeni_adaylar
        if f"{metin_norm(a.get('kaynak', ''))}||{metin_norm(a.get('baslik', ''))}" not in elenen_set
    ]

    if not filtreli_adaylar:
        print("[i] AI Editör: Tüm yeni adaylar daha önce elendi (kota harcanmadı).")
        return []

    maks_adet = AI_EDITOR_PARTI_BOYUTU * AI_EDITOR_MAX_PARTI
    islenen = filtreli_adaylar[:maks_adet]
    kalan = filtreli_adaylar[maks_adet:]

    sonuclar: List[Dict] = []
    elenen_sayac = 0
    temizlenen_sayac = 0

    for bas in range(0, len(islenen), AI_EDITOR_PARTI_BOYUTU):
        parti = islenen[bas:bas + AI_EDITOR_PARTI_BOYUTU]
        girdi = [
            {
                "index": i,
                "kaynak": k.get("kaynak", ""),
                "baslik": str(k.get("baslik", ""))[:220],
                "olasi_kodlar": k.get("olasi_kodlar", []) if isinstance(k.get("olasi_kodlar"), list) else [],
                "sart": k.get("sart", ""),
            }
            for i, k in enumerate(parti)
        ]

        prompt = (
            "Aşağıdaki listedeki Türkiye e-ticaret kampanya/kupon kayıtlarını incele ve "
            "SADECE geçerli bir JSON dizisi döndür.\n"
            "Kurallar:\n"
            "1) Gerçek bir indirim/kupon/kampanya ise gecerli_mi: true yap.\n"
            "2) Menü linki, reklam, boş başlık veya süresi dolmuş kampanyada gecerli_mi: false yap.\n"
            "3) ASLA metinde olmayan kod uydurma; sadece doğru kodları bırak.\n"
            "4) temiz_baslik en fazla 120 karakter, sade Türkçe olsun.\n"
            "5) sart alanında min. sepet / son tarih / ilk sipariş şartı varsa kısa yaz.\n"
            'Çıktı formatı: [{"index":0,"gecerli_mi":true,"temiz_baslik":"...","kodlar":[],"sart":""}]\n\n'
            f"Veri:\n{json.dumps(girdi, ensure_ascii=False)}"
        )

        print(f"[*] AI Editör ({saglayici} / {model}): {len(parti)} yeni kayıt inceleniyor...")
        yanit = ai_api_cagir(prompt)
        kararlar = json_blok_ayikla(yanit)
        if not isinstance(kararlar, list):
            print("[!] AI yanıtı okunamadı; bu parti ham haliyle korunuyor.")
            sonuclar.extend(parti)
            continue

        harita = {k.get("index"): k for k in kararlar if isinstance(k, dict) and isinstance(k.get("index"), int)}
        for i, orj in enumerate(parti):
            karar = harita.get(i)
            if karar is None:
                sonuclar.append(orj)
                continue

            elenen_anahtar = f"{metin_norm(orj.get('kaynak', ''))}||{metin_norm(orj.get('baslik', ''))}"
            if karar.get("gecerli_mi") is False:
                if elenen_anahtar not in elenen_set:
                    elenen_liste.append(elenen_anahtar)
                    elenen_set.add(elenen_anahtar)
                elenen_sayac += 1
                continue

            guncel = dict(orj)
            guncel["ham_baslik"] = orj.get("ham_baslik") or orj.get("baslik", "")
            tb = html_temizle(str(karar.get("temiz_baslik") or guncel["baslik"]))[:180]
            guncel["baslik"] = tb or guncel["baslik"]

            orj_kodlar = orj.get("olasi_kodlar") if isinstance(orj.get("olasi_kodlar"), list) else []
            izinli_havuz = f"{orj.get('baslik', '')} {orj.get('sart', '')} {' '.join(str(x) for x in orj_kodlar)}".upper()
            temiz_kodlar: List[str] = []
            aday_kodlar = karar.get("kodlar") if isinstance(karar.get("kodlar"), list) else []
            for k in aday_kodlar:
                ku = str(k).replace("İ", "I").replace("ı", "I").strip().upper()
                if _kod_gecerli_mi(ku) and ku in izinli_havuz and ku not in temiz_kodlar:
                    temiz_kodlar.append(ku)
            guncel["olasi_kodlar"] = temiz_kodlar[:4]
            if temiz_kodlar:
                guncel["tur"] = "kupon"

            ai_sart = html_temizle(str(karar.get("sart") or ""))[:140]
            if ai_sart:
                guncel["sart"] = ai_sart

            guncel["ai_dogrulandi"] = True
            temizlenen_sayac += 1
            sonuclar.append(guncel)

    if elenen_sayac > 0:
        ai_elenenleri_kaydet(elenen_liste)
    if kalan:
        sonuclar.extend(kalan)

    print(
        f"[✓] AI Editör özeti -> Onaylanan/Temizlenen: {temizlenen_sayac} | "
        f"Elenen çöp/eski: {elenen_sayac} | Sonraki tura kalan (AI'sız eklenen): {len(kalan)}"
    )
    return sonuclar

def sonuclari_kaydet(taranan_veriler: List[Dict], dosya_adi: str = DOSYA_ADI, dry_run: bool = False) -> List[Dict]:
    izinli_kaynaklar = {metin_norm(ad) for ad, *_ in WEB_SITELERI}
    ana_sayfa_linkleri = {link_norm(url) for _, url, *_ in WEB_SITELERI}
    bugun = simdi_tr().replace(hour=0, minute=0, second=0, microsecond=0)

    eski_ham = mevcut_arsivi_yukle(dosya_adi)

    korunan_eskiler: List[Dict] = []
    for v in eski_ham:
        if not isinstance(v, dict):
            continue
        if metin_norm(v.get("kaynak", "")) not in izinli_kaynaklar:
            continue
        doldu, bulunan_son = kayit_suresi_doldu_mu(v, bugun)
        if doldu:
            continue
        v = dict(v)
        if bulunan_son and not v.get("son_tarih"):
            v["son_tarih"] = bulunan_son
        # Eski kayıtlara da eksik yapısal fiyat/oran alanlarını ekle
        korunan_eskiler.append(fiyat_alanlarini_uygula(v))

    mevcut_anahtarlar = arsiv_anahtarlarini_uret(korunan_eskiler)
    kaynak_basliklar: Dict[str, List[str]] = {}
    kaynak_linkler: Set[Tuple[str, str]] = set()
    for v in korunan_eskiler:
        nk = metin_norm(v.get("kaynak", ""))
        kaynak_basliklar.setdefault(nk, []).append(str(v.get("baslik", "")))
        nl = link_norm(str(v.get("link", "")))
        if nl and nl not in ana_sayfa_linkleri:
            kaynak_linkler.add((nk, nl))

    sadece_yeniler: List[Dict] = []
    for f in taranan_veriler:
        if not isinstance(f, dict):
            continue
        doldu, bulunan_son = kayit_suresi_doldu_mu(f, bugun)
        if doldu:
            continue
        if bulunan_son and not f.get("son_tarih"):
            f = dict(f)
            f["son_tarih"] = bulunan_son
        nk = metin_norm(f.get("kaynak", ""))
        baslik = str(f.get("baslik", ""))
        anahtar = (nk, metin_norm(baslik))
        if not anahtar[0] or not anahtar[1]:
            continue
        if anahtar in mevcut_anahtarlar:
            continue

        nl = link_norm(str(f.get("link", "")))
        if nl and nl not in ana_sayfa_linkleri and (nk, nl) in kaynak_linkler:
            continue
        if any(metin_benzerligi(baslik, mevcut_b) >= BENZERLIK_ESIGI for mevcut_b in kaynak_basliklar.get(nk, [])):
            continue

        mevcut_anahtarlar.add(anahtar)
        kaynak_basliklar.setdefault(nk, []).append(baslik)
        if nl and nl not in ana_sayfa_linkleri:
            kaynak_linkler.add((nk, nl))
        sadece_yeniler.append(f)

    print(f"\n[i] Tarama özeti -> Toplam çekilen: {len(taranan_veriler)} | Zaten mevcut/eski/benzer: {len(taranan_veriler) - len(sadece_yeniler)} | Yeni bulunan: {len(sadece_yeniler)}")

    if dry_run:
        ornekler = taranan_veriler[:10]
        print("\n[TEST MODU] Dosyaya yazılmadı. Örnek çıkarılan kayıtlar:")
        print(json.dumps(ornekler, ensure_ascii=False, indent=2))
        return []

    dogrudan_ai_yeniler = [x for x in sadece_yeniler if x.get("ai_cikarildi")]
    klasik_yeniler = [x for x in sadece_yeniler if not x.get("ai_cikarildi")]
    onayli_klasik = ai_editor_ile_iyilestir(klasik_yeniler) if klasik_yeniler else []
    onayli_yeniler = [fiyat_alanlarini_uygula(x) for x in (dogrudan_ai_yeniler + onayli_klasik)]

    nihai = (onayli_yeniler + korunan_eskiler)[:MAX_ARSIV_BOYUTU]

    try:
        with open(dosya_adi, "w", encoding="utf-8") as f:
            json.dump(nihai, f, ensure_ascii=False, indent=2)
        print(
            f"[✓] Kaydedildi -> {dosya_adi} "
            f"(Eklenen yeni: {len(onayli_yeniler)}, Korunan eski: {len(korunan_eskiler)}, Toplam: {len(nihai)})"
        )
    except IOError as e:
        print(f"[!] Dosya kaydetme hatası: {e}")

    return onayli_yeniler


def dosyadan_suresi_dolanlari_sil(dosya_adi: str):
    """Belirtilen JSON dosyasından bitiş tarihi geçmiş veya 30 günü doldurmuş kayıtları siler."""
    if not os.path.exists(dosya_adi):
        return
    bugun = simdi_tr().replace(hour=0, minute=0, second=0, microsecond=0)
    eski = mevcut_arsivi_yukle(dosya_adi)
    kalan: List[Dict] = []
    silinen = 0
    for v in eski:
        if not isinstance(v, dict):
            silinen += 1
            continue
        doldu, bulunan_son = kayit_suresi_doldu_mu(v, bugun)
        if doldu:
            silinen += 1
            continue
        if bulunan_son and not v.get("son_tarih"):
            v = dict(v)
            v["son_tarih"] = bulunan_son
        kalan.append(v)

    if kalan != eski:
        try:
            with open(dosya_adi, "w", encoding="utf-8") as f:
                json.dump(kalan, f, ensure_ascii=False, indent=2)
            print(f"[✓] Süre temizliği -> {dosya_adi} (Silinen: {silinen}, Kalan: {len(kalan)})")
        except IOError as e:
            print(f"[!] Temizleme kaydetme hatası ({dosya_adi}): {e}")
    else:
        print(f"[i] {dosya_adi}: Süresi dolmuş kayıt yok ({len(kalan)} aktif).")


def _tl_bicimle(deger: Optional[float]) -> str:
    if deger is None:
        return ""
    if abs(deger - round(deger)) < 0.005:
        return f"{int(round(deger)):,}".replace(",", ".") + " TL"
    return f"{deger:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " TL"


def telegram_ozet_gonder(yeni_kayitlar: List[Dict], ozet_satirlar: List[Tuple[str, int, int]]):
    """
    TELEGRAM_BOT_TOKEN ve TELEGRAM_CHAT_ID tanımlıysa yeni bulunan kupon kodlarını
    ve en yüksek indirimleri tek bir günlük Telegram mesajı olarak gönderir.
    """
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not bot_token or not chat_id:
        print("[i] Telegram ayarları tanımlı değil; günlük özet mesajı atlandı.")
        return

    bos_ozet_gonder = os.environ.get("TELEGRAM_BOS_OZET", "").strip().lower() in ("1", "true", "evet")
    if not yeni_kayitlar and not bos_ozet_gonder:
        print("[i] Telegram: Bugün yeni fırsat bulunmadığı için mesaj gönderilmedi.")
        return

    yeni_kodlular = [x for x in yeni_kayitlar if x.get("olasi_kodlar")]
    en_yuksek_indirimler = sorted(
        [x for x in yeni_kayitlar if not x.get("olasi_kodlar") and (x.get("indirim_orani") or 0) > 0],
        key=lambda r: r.get("indirim_orani") or 0,
        reverse=True,
    )[:5]

    toplam_taranan = sum(adet for _, adet, _ in ozet_satirlar)
    satirlar: List[str] = [
        f"<b>🛍️ FırsatRadar Günlük Özet</b> ({simdi_tr().strftime('%d.%m.%Y %H:%M')})",
        f"Toplam taranan: <b>{toplam_taranan}</b> | Yeni fırsat: <b>{len(yeni_kayitlar)}</b> | Yeni kodlu: <b>{len(yeni_kodlular)}</b>",
    ]

    if yeni_kodlular:
        satirlar.append("\n<b>🎟️ Yeni Kupon Kodları</b>")
        for k in yeni_kodlular[:8]:
            kod_str = ", ".join(f"<code>{html.escape(str(c))}</code>" for c in (k.get("olasi_kodlar") or [])[:2])
            oran_ek = f" (%{k['indirim_orani']})" if k.get("indirim_orani") else ""
            kaynak = html.escape(str(k.get("kaynak", "")))
            baslik = html.escape(str(k.get("baslik", ""))[:90])
            link = html.escape(str(k.get("link", "")), quote=True)
            satir = f"• <b>{kaynak}</b>{oran_ek}: {baslik} → {kod_str}"
            if link.startswith(("http://", "https://")):
                satir += f' <a href="{link}">Git</a>'
            satirlar.append(satir)

    if en_yuksek_indirimler:
        satirlar.append("\n<b>🔥 En Yüksek İndirimler</b>")
        for k in en_yuksek_indirimler:
            kaynak = html.escape(str(k.get("kaynak", "")))
            baslik = html.escape(str(k.get("baslik", ""))[:85])
            oran = f"<b>%{k['indirim_orani']}</b>"
            fiyat_parca = ""
            if k.get("eski_fiyat") and k.get("yeni_fiyat"):
                fiyat_parca = f" ({_tl_bicimle(k['eski_fiyat'])} → {_tl_bicimle(k['yeni_fiyat'])})"
            elif k.get("yeni_fiyat"):
                fiyat_parca = f" ({_tl_bicimle(k['yeni_fiyat'])})"
            link = html.escape(str(k.get("link", "")), quote=True)
            satir = f"• {oran} <b>{kaynak}</b>: {baslik}{fiyat_parca}"
            if link.startswith(("http://", "https://")):
                satir += f' <a href="{link}">Git</a>'
            satirlar.append(satir)

    if not yeni_kodlular and not en_yuksek_indirimler and yeni_kayitlar:
        satirlar.append("\n<b>✨ Öne Çıkan Yeni Fırsatlar</b>")
        for k in yeni_kayitlar[:5]:
            kaynak = html.escape(str(k.get("kaynak", "")))
            baslik = html.escape(str(k.get("baslik", ""))[:90])
            satirlar.append(f"• <b>{kaynak}</b>: {baslik}")

    mesaj = "\n".join(satirlar)[:3900]
    endpoint = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": mesaj,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        istek = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(istek, timeout=15) as yanit:
            if 200 <= yanit.status < 300:
                print(f"[✓] Telegram günlük özet mesajı gönderildi ({len(yeni_kayitlar)} yeni fırsat).")
    except urllib.error.HTTPError as e:
        print(f"[!] Telegram HTTP hatası ({e.code}); özet gönderilemedi.")
    except Exception as e:
        print(f"[!] Telegram bağlantı hatası ({type(e).__name__}); özet gönderilemedi.")


# ==============================================================================
# ANA ÇALIŞTIRMA AKIŞI
# ==============================================================================

if __name__ == "__main__":
    print("==================================================")
    print("  İNDİRİM AVCISI BOT v4.0 (12 SİTE + AI TARAYICI)")
    print(f"  Saat (TSİ): {simdi_tr().strftime('%d.%m.%Y %H:%M')}")
    print("==================================================\n")

    if "--temizle" in sys.argv:
        dosyadan_suresi_dolanlari_sil(DOSYA_ADI)
        dosyadan_suresi_dolanlari_sil("topluluk_kuponlar.json")
        sys.exit(0)

    if "--ai-kesif" in sys.argv:
        print("[i] Otomatik web geneli AI keşif modu kapatıldı; bot sadece WEB_SITELERI listesini tarar.")
        sys.exit(0)

    dry_run = "--test" in sys.argv
    site_filtresi = ""
    if "--site" in sys.argv:
        idx = sys.argv.index("--site")
        if idx + 1 < len(sys.argv):
            site_filtresi = metin_norm(sys.argv[idx + 1])

    secili_siteler = [
        s for s in WEB_SITELERI
        if not site_filtresi or site_filtresi in metin_norm(s[0]) or site_filtresi in s[1].lower()
    ]
    if not secili_siteler:
        print(f"[!] '--site' filtresiyle eşleşen site bulunamadı: {site_filtresi}")
        sys.exit(1)

    tum_sonuclar: List[Dict] = []
    ozet_satirlar: List[Tuple[str, int, int]] = []
    tarayici = PlaywrightTarayici()
    try:
        for ad, url, kategori, sayfa_tipi in secili_siteler:
            try:
                site_verisi = web_sitesi_tara(ad, url, kategori, sayfa_tipi=sayfa_tipi, tarayici=tarayici)
                kodlu_adet = sum(1 for x in site_verisi if x.get("olasi_kodlar"))
                ozet_satirlar.append((ad, len(site_verisi), kodlu_adet))
                tum_sonuclar.extend(site_verisi)
            except Exception as e:
                print(f"[!] [{ad}] Beklenmeyen tarama hatası (diğer sitelere devam ediliyor): {e}")
                ozet_satirlar.append((ad, 0, 0))
                traceback.print_exc()
            time.sleep(1.0)
    finally:
        tarayici.kapat()

    print("\n--- SİTE ÖZETİ ---")
    for ad, toplam, kodlu in ozet_satirlar:
        print(f"  • {ad}: {toplam} fırsat ({kodlu} kodlu)")

    eklenen_yeniler = sonuclari_kaydet(tum_sonuclar, dry_run=dry_run)
    if not dry_run:
        dosyadan_suresi_dolanlari_sil("topluluk_kuponlar.json")
        telegram_ozet_gonder(eklenen_yeniler, ozet_satirlar)
