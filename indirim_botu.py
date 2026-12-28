import re
import os
import sys
import json
import html
import imaplib
import email
import base64
import urllib.request
import urllib.parse
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from email.utils import parsedate_to_datetime
from typing import Dict, List, Optional, Tuple

# ==============================================================================
# GENEL AYARLAR
# ==============================================================================
KULLANICI_AJANI = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)

DOSYA_ADI = "bulunan_kuponlar.json"
AI_ELENENLER_DOSYASI = "ai_elenenler.json"
SON_GUN_LIMITI = 30          # Sadece son 1 ay (30 gün) içindeki fırsatlar tutulur
MAX_ARSIV_BOYUTU = 250       # Dosyanın gereksiz şişmesini önler
MIN_CANLILIK_SKORU = 20      # Bu skorun altındaki ölü/geçersiz fırsatlar elenir

# Gemini AI ayarları (gemini-2.5-flash emekliye ayrıldığı için güncel varsayılan)
GEMINI_MODEL_DEFAULT = "gemini-3.5-flash-lite"
AI_EDITOR_PARTI_BOYUTU = 12
AI_EDITOR_MAX_PARTI = 2      # Kota koruması: her 15 dk'lık turda en fazla 24 yeni kayıt

# Kod yakalayıcının yanlışlıkla kod sanmaması gereken kelimeler
YASAKLI_KELIMELER = {
    "KODU", "KUPON", "KUPONU", "INDIRIM", "İNDİRİM", "KAMPANYA", "FIRSAT",
    "SEPETTE", "SEPET", "OZEL", "ÖZEL", "YENI", "YENİ", "UCRETSIZ", "ÜCRETSİZ",
    "KARGO", "BEDAVA", "HEMEN", "SIMDI", "ŞİMDİ", "TIKLA", "DETAY", "DAKIKA",
    "SAAT", "GUNLUK", "AKTIF", "GECERLI", "SINIRLI", "STOK", "SONRA", "ONCE",
    "DAHA", "YUZDE", "ADET", "URUN", "URUNLER", "MARKA", "MAGAZA", "ONLINE",
    "MOBIL", "UYGULAMA", "HTTPS", "HTTP", "HTML", "JSON", "RSS", "ATOM", "XML",
    "YOUTUBE", "TELEGRAM", "REDDIT", "GOOGLE", "TRENDYOL", "HEPSIBURADA",
    "YEMEKSEPETI", "GETIR", "AMAZON", "TEKNOSA", "PAPARA", "NAYS", "TOSLA",
    "ENPARA", "MIGROS", "TATILSEPETI", "STEAM", "EPIC", "GAMES", "TURKIYE",
    "OCAK", "SUBAT", "MART", "NISAN", "MAYIS", "HAZIRAN", "TEMMUZ", "AGUSTOS",
    "EYLUL", "EKIM", "KASIM", "ARALIK", "PAZARTESI", "SALI", "CARSAMBA",
    "PERSEMBE", "CUMA", "CUMARTESI", "PAZAR", "TL", "TRY", "USD", "EUR",
    "CASHBACK", "IADE", "İADE", "INDIRIMLER", "FIYAT", "FİYAT", "GARANTI",
    "BONUS", "AXESS", "WORLD", "MAXIMUM", "KART", "BANKA", "GIRIS", "CIKIS"
}

# Canlılık skoru metin sinyalleri
POZITIF_SINYALLER = [
    "çalıştı", "calisti", "eyvallah", "kaptım", "kaptim",
    "oldu", "geçerli", "gecerli", "aktif", "teşekkür", "tesekkur"
]
NEGATIF_SINYALLER = [
    "bitti", "limit doldu", "geçersiz", "gecersiz", "olmuyor",
    "tükendi", "tukendi", "kapandı", "kapandi", "süresi doldu", "sona erdi"
]

# ==============================================================================
# KAYNAK LİSTELERİ (İstediğin gibi ekleme/çıkarma yapabilirsin)
# ==============================================================================

# 1) Derin Google Haberler RSS (when:7d + oran/TL filtreleri) & Teknoloji RSS
RSS_KAYNAKLARI: List[Tuple[str, str, str, str]] = [
    (
        "Trendyol (Haberler)",
        "https://news.google.com/rss/search?q=trendyol+(indirim+kodu+OR+kupon+OR+sepette)+when:7d&hl=tr&gl=TR&ceid=TR:tr",
        "genel", ""
    ),
    (
        "Hepsiburada (Haberler)",
        "https://news.google.com/rss/search?q=hepsiburada+(indirim+kodu+OR+kupon+OR+sepette)+when:7d&hl=tr&gl=TR&ceid=TR:tr",
        "genel", ""
    ),
    (
        "Yemeksepeti (Haberler)",
        "https://news.google.com/rss/search?q=yemeksepeti+(indirim+kodu+OR+kupon+OR+TL)+when:7d&hl=tr&gl=TR&ceid=TR:tr",
        "genel", ""
    ),
    (
        "Getir (Haberler)",
        "https://news.google.com/rss/search?q=getir+(indirim+kodu+OR+kampanya+OR+TL)+when:7d&hl=tr&gl=TR&ceid=TR:tr",
        "genel", ""
    ),
    (
        "Amazon TR (Haberler)",
        "https://news.google.com/rss/search?q=%22amazon+türkiye%22+OR+%22amazon.com.tr%22+(indirim+OR+kupon+OR+fırsat)+when:7d&hl=tr&gl=TR&ceid=TR:tr",
        "genel", ""
    ),
    (
        "N11 & Migros (Haberler)",
        "https://news.google.com/rss/search?q=(n11+OR+migros)+(indirim+kodu+OR+kupon+OR+kampanya)+when:7d&hl=tr&gl=TR&ceid=TR:tr",
        "genel", ""
    ),
    (
        "Banka & Cashback (Haberler)",
        "https://news.google.com/rss/search?q=(papara+OR+nays+OR+tosla+OR+enpara)+(cashback+OR+iade+OR+kampanya)+when:7d&hl=tr&gl=TR&ceid=TR:tr",
        "genel", "Cashback"
    ),
    (
        "Yılbaşı 2027 (Haberler)",
        "https://news.google.com/rss/search?q=(yılbaşı+OR+2027+OR+%22yıl+sonu%22)+(indirim+OR+kupon+OR+kampanya)+when:7d&hl=tr&gl=TR&ceid=TR:tr",
        "yilbasi", "Yılbaşı 2027"
    ),
    (
        "Ekşi Sözlük (İndirim)",
        "https://news.google.com/rss/search?q=site:eksisozluk.com+(indirim+kodu+OR+kupon)&hl=tr&gl=TR&ceid=TR:tr",
        "genel", "Topluluk"
    ),
    (
        "Boşa Çıkan Kod Arama",
        "https://news.google.com/rss/search?q=(%22kullanmayacak+olan%22+OR+%22boşa+çıkacak%22)+(kod+OR+kupon)+when:7d&hl=tr&gl=TR&ceid=TR:tr",
        "bosa_cikacak", "Boşa Çıkan Kod"
    ),
    ("ShiftDelete.Net", "https://shiftdelete.net/feed", "genel", ""),
    ("Webtekno", "https://www.webtekno.com/rss.xml", "genel", ""),
]

# 2) Google Alerts RSS/Atom linkleri (istersen oluşturup buraya yapıştır)
GOOGLE_ALERTS_RSS: List[Tuple[str, str]] = [
    # ("Google Alert - Kupon", "https://www.google.com/alerts/feeds/..."),
]

# 3) YouTube RSS kanalları (kanal_id bulup ekleyebilirsin)
YOUTUBE_KANALLARI: List[Tuple[str, str]] = [
    # ("Örnek Kanal", "https://www.youtube.com/feeds/videos.xml?channel_id=UC..."),
]

# 4) Podcast Show Notes RSS akışları
PODCAST_RSS: List[Tuple[str, str]] = [
    # ("Örnek Podcast", "https://..."),
]

# 5) Herkese açık Telegram kanalları ('@' işareti olmadan yazılır)
TELEGRAM_KANALLARI: List[str] = [
    "bayanaktuel",
    "firsatlarco",
]

# 6) Doğrudan taranacak kampanya, kupon ve cashback web siteleri
WEB_SITELERI: List[Tuple[str, str]] = [
    ("Teknosa Kampanyalar", "https://www.teknosa.com/kampanyalar"),
    ("Tatilsepeti Kampanya", "https://www.tatilsepeti.com/kampanya"),
    ("KuponCepte", "https://www.kuponcepte.com.tr"),
    ("Kuponla (Market)", "https://kuponla.com/kategori/market/"),
    ("İndirim.in (Market & Gıda)", "https://indirimkodu.indirim.in/kategori/market-gida"),
    ("İndirimKuponum (Market)", "https://indirimkuponum.net/kupon-kategorisi/market/"),
    ("KuponBurada (Market & Gıda)", "https://www.kuponburada.com/kategori/market-gida/"),
    ("Papara Cashback", "https://www.papara.com/cashback"),
    ("Nays Kampanyalar", "https://www.naysapp.com.tr/firsatlar"),
    ("Tosla Kampanyalar", "https://tosla.com/kampanyalar"),
    ("Enpara Kampanyalar", "https://www.qnbfinansbank.enpara.com/kampanyalar"),
]

# 7) Reddit JSON API kaynakları
REDDIT_KAYNAKLARI: List[Tuple[str, str]] = [
    (
        "Reddit (r/Turkey)",
        "https://www.reddit.com/r/Turkey/search.json?q=indirim+OR+kupon+OR+kampanya+OR+cashback&restrict_sr=1&sort=new&t=month&limit=20"
    ),
]

# 8) Sitemap erken uyarı sistemi
SITEMAP_KAYNAKLARI: List[Tuple[str, str]] = [
    ("Teknosa (Sitemap)", "https://www.teknosa.com/sitemap.xml"),
    ("Tatilsepeti (Sitemap)", "https://www.tatilsepeti.com/sitemap.xml"),
]

# 9) Her zaman çalışan davet / referans kodların (kendi kodlarını ekleyebilirsin)
DAVET_KODLARI: List[Dict] = [
    # {
    #     "kaynak": "Davet - Papara",
    #     "baslik": "Arkadaşını getir kampanyasıyla yeni üyelere özel ödül!",
    #     "olasi_kodlar": ["DAVETKODUN"],
    #     "link": "https://www.papara.com",
    # },
]

# ==============================================================================
# YARDIMCI FONKSİYONLAR
# ==============================================================================

def simdi_utc_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def html_temizle(metin: str) -> str:
    if not metin:
        return ""
    temiz = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", metin, flags=re.IGNORECASE | re.DOTALL)
    temiz = re.sub(r"<[^>]+>", " ", temiz)
    temiz = html.unescape(temiz)
    temiz = re.sub(r"\s+", " ", temiz).strip()
    return temiz


def turkce_tarih_metni() -> str:
    aylar = [
        "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
        "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"
    ]
    simdi = datetime.now()
    return f"{simdi.day} {aylar[simdi.month - 1]} {simdi.year}"


def tarih_parse(tarih_str: str) -> Optional[datetime]:
    """Farklı tarih biçimlerini saat diliminden arındırılmış UTC datetime nesnesine çevirir."""
    if not tarih_str:
        return None
    s = str(tarih_str).strip()
    if not s:
        return None

    # ISO 8601 (2026-12-28T14:30:00Z veya +03:00)
    try:
        iso_aday = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso_aday)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except ValueError:
        pass

    # RFC 2822 (RSS pubDate: Mon, 28 Dec 2026 15:00:00 GMT)
    try:
        dt = parsedate_to_datetime(s)
        if dt is not None:
            if dt.tzinfo is not None:
                dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
            return dt
    except (TypeError, ValueError):
        pass

    # Yaygın sayısal formatlar
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d.%m.%Y %H:%M", "%d.%m.%Y"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue

    return None


def tarih_son_1_ay_mi(tarih_str: str) -> bool:
    dt = tarih_parse(tarih_str)
    if dt is None:
        return True
    sinir = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=SON_GUN_LIMITI)
    return dt >= sinir


def http_get_metin(url: str, timeout: int = 15, extra_headers: Optional[Dict] = None) -> str:
    headers = {
        "User-Agent": KULLANICI_AJANI,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
        "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
        "Accept-Encoding": "identity",
    }
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as yanit:
        raw = yanit.read()
        charset = yanit.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="ignore")


def kod_ayikla(metin: str) -> List[str]:
    """Metin içinden yüksek güvenilirlikli olası indirim/kupon kodlarını ayıklar."""
    if not metin:
        return []
    adaylar: List[str] = []

    # 1. Bağlamsal kalıp: "kod: ABC123", "kupon kodu: YENIYIL", "indirim kodu SEPET100"
    baglam_deseni = re.compile(
        r"(?:indirim\s*kodu|kupon\s*kodu|kampanya\s*kodu|promo\s*kod|özel\s*kod|kod)\s*[:=\-]?\s*[\"']?([A-Za-z0-9]{4,18})[\"']?",
        flags=re.IGNORECASE
    )
    for eslesme in baglam_deseni.findall(metin):
        aday = eslesme.upper().strip()
        if _kod_gecerli_mi(aday) and aday not in adaylar:
            adaylar.append(aday)

    # 2. Büyük harf + rakam karışık promosyon kodu benzeri kelimeler (örn. SEPET100, MODA15)
    karisik_desen = re.compile(r"\b([A-Z]{2,}[0-9]{2,}|[A-Z]{3,}[0-9]{1,}[A-Z0-9]*)\b")
    for eslesme in karisik_desen.findall(metin):
        aday = eslesme.upper().strip()
        if _kod_gecerli_mi(aday) and aday not in adaylar:
            adaylar.append(aday)

    return adaylar[:4]


def _kod_gecerli_mi(kod: str) -> bool:
    if len(kod) < 4 or len(kod) > 18:
        return False
    if kod in YASAKLI_KELIMELER:
        return False
    if kod.isdigit():
        return False
    # Fiyat/oran ifadelerini ele (örn: 500TL, 100TL, 50GB, 2026YILI gibi gürültü)
    if re.fullmatch(r"\d+(TL|TRY|USD|EUR|GB|MB|ML|KG|GR|CM|MM|IN|INC)", kod):
        return False
    # Tek karakter tekrarı (AAAA vb.)
    if len(set(kod)) <= 1:
        return False
    return True


def metin_sinyallerini_say(metin: str) -> Tuple[int, int]:
    alt = (metin or "").lower()
    poz = sum(1 for k in POZITIF_SINYALLER if k in alt)
    neg = sum(1 for k in NEGATIF_SINYALLER if k in alt)
    return poz, neg


def canlilik_skoru_hesapla(
    metin: str,
    tarih_str: str,
    pozitif_oy: int = 0,
    negatif_oy: int = 0,
    tur: str = "genel"
) -> Tuple[int, int, int]:
    """
    Canlılık skoru (0-100):
    - Davet kodları sürekli aktiftir (95).
    - Tahmini kodlar doğrulanmadığı için 50 puanla işaretlenir.
    - Normal fırsatlarda pozitif/negatif yorumlar ve 30 güne yayılmış yumuşak
      zaman aşımı kullanılır (taze kodları üstte tutar, 1 aylık arşivi öldürmez).
    """
    if tur == "davet":
        return 95, max(pozitif_oy, 1), 0
    if tur == "tahmini":
        return 50, pozitif_oy, negatif_oy

    poz_metin, neg_metin = metin_sinyallerini_say(metin)
    toplam_poz = max(pozitif_oy, poz_metin)
    toplam_neg = max(negatif_oy, neg_metin)

    dt = tarih_parse(tarih_str)
    yas_gun = 0.0
    if dt is not None:
        fark = (datetime.now(timezone.utc).replace(tzinfo=None) - dt).total_seconds()
        yas_gun = max(0.0, fark / 86400.0)

    # 30 günlük pencerede günlük ~1.3 puanlık dengeli düşüş (maks -40)
    zaman_cezasi = min(40, int(yas_gun * 1.33))
    skor = 70 + (10 * toplam_poz) - (20 * toplam_neg) - zaman_cezasi
    skor = max(0, min(100, skor))
    return skor, toplam_poz, toplam_neg


def tur_ve_etiket_belirle(
    baslik: str,
    tam_metin: str,
    varsayilan_tur: str = "genel",
    varsayilan_etiket: str = ""
) -> Tuple[str, str]:
    alt = f"{baslik} {tam_metin}".lower()
    tur = varsayilan_tur
    etiket = varsayilan_etiket

    if any(k in alt for k in ("fiyat hatası", "fiyat hatasi", "dip fiyat", "yanlış fiyat", "%70", "%80", "%90")):
        return "flas", "Fiyat Hatası / Flaş"
    if any(k in alt for k in ("boşa çıkacak", "bosa cikacak", "kullanmayacak olan", "tek kullanımlık")):
        return "bosa_cikacak", "Boşa Çıkan Kod"
    if tur == "genel" and any(k in alt for k in ("yılbaşı", "yilbasi", "2027", "yıl sonu", "yil sonu")):
        return "yilbasi", etiket or "Yılbaşı 2027"
    if tur == "genel" and ("youtube" in alt or "podcast" in alt or "sponsor kodu" in alt):
        return "influencer", etiket or "Sponsor Kodu"
    return tur, etiket


def firsat_kaydi_olustur(
    kaynak: str,
    baslik: str,
    tam_metin: str,
    link: str,
    tarih: str = "",
    varsayilan_tur: str = "genel",
    varsayilan_etiket: str = "",
    ek_kodlar: Optional[List[str]] = None
) -> Dict:
    temiz_baslik = html_temizle(baslik)[:180]
    temiz_metin = html_temizle(tam_metin)
    tarih_son = tarih or simdi_utc_str()

    kodlar = kod_ayikla(f"{temiz_baslik} {temiz_metin}")
    if ek_kodlar:
        for k in ek_kodlar:
            ku = str(k).strip().upper()
            if _kod_gecerli_mi(ku) and ku not in kodlar:
                kodlar.append(ku)

    tur, etiket = tur_ve_etiket_belirle(temiz_baslik, temiz_metin, varsayilan_tur, varsayilan_etiket)
    skor, poz, neg = canlilik_skoru_hesapla(temiz_metin, tarih_son, tur=tur)

    kayit: Dict = {
        "kaynak": kaynak,
        "baslik": temiz_baslik,
        "olasi_kodlar": kodlar,
        "link": (link or "").strip(),
        "tarih": tarih_son,
        "taranma_zamani": simdi_utc_str(),
        "tur": tur,
        "canlilik_skoru": skor,
        "pozitif_sinyal": poz,
        "negatif_sinyal": neg,
    }
    if etiket:
        kayit["etiket"] = etiket
    return kayit


def json_blok_ayikla(metin: str):
    """AI yanıtındaki markdown kod bloklarını temizleyip JSON dizi/nesne ayrıştırır."""
    if not metin:
        return None
    temiz = metin.strip()
    temiz = re.sub(r"^```(?:json)?\s*", "", temiz, flags=re.IGNORECASE)
    temiz = re.sub(r"\s*```$", "", temiz).strip()

    try:
        return json.loads(temiz)
    except json.JSONDecodeError:
        pass

    dizi_bas = temiz.find("[")
    dizi_son = temiz.rfind("]")
    if dizi_bas != -1 and dizi_son > dizi_bas:
        try:
            return json.loads(temiz[dizi_bas:dizi_son + 1])
        except json.JSONDecodeError:
            pass

    nesne_bas = temiz.find("{")
    nesne_son = temiz.rfind("}")
    if nesne_bas != -1 and nesne_son > nesne_bas:
        try:
            return json.loads(temiz[nesne_bas:nesne_son + 1])
        except json.JSONDecodeError:
            pass

    return None


# ==============================================================================
# GEMINI AI KATMANLARI (x-goog-api-key başlığı ile güvenli çağrı)
# ==============================================================================

def gemini_api_cagir(
    prompt: str,
    google_search_aktif: bool = False,
    timeout: int = 40
) -> Tuple[str, List[Dict]]:
    """
    Gemini REST API (generateContent) üzerinden ek kütüphane gerektirmeden
    istek atar. API anahtarı URL yerine x-goog-api-key başlığında gönderilir.
    """
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        return "", []

    model = os.environ.get("GEMINI_MODEL", GEMINI_MODEL_DEFAULT).strip() or GEMINI_MODEL_DEFAULT
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    payload: Dict = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 4096},
    }
    if google_search_aktif:
        payload["tools"] = [{"google_search": {}}]

    try:
        istek = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": gemini_key,
                "Accept-Encoding": "identity",
            },
            method="POST",
        )
        with urllib.request.urlopen(istek, timeout=timeout) as yanit:
            veri = json.loads(yanit.read().decode("utf-8", errors="ignore"))

        adaylar = veri.get("candidates", []) or []
        if not adaylar:
            return "", []

        aday = adaylar[0]
        parcalar = aday.get("content", {}).get("parts", []) or []
        yanit_metni = "".join(p.get("text", "") for p in parcalar).strip()

        grounding_kaynaklar: List[Dict] = []
        chunks = aday.get("groundingMetadata", {}).get("groundingChunks", []) or []
        for ch in chunks:
            web = ch.get("web") or {}
            uri = (web.get("uri") or "").strip()
            if uri.startswith(("https://", "http://")):
                grounding_kaynaklar.append({
                    "uri": uri,
                    "title": (web.get("title") or "").strip(),
                })

        return yanit_metni, grounding_kaynaklar
    except urllib.error.HTTPError as e:
        hata_detay = ""
        try:
            hata_detay = e.read().decode("utf-8", errors="ignore")[:240]
        except Exception:
            pass
        print(f"[!] Gemini API HTTP hatası ({e.code}): {e.reason} {hata_detay}")
    except Exception as e:
        print(f"[!] Gemini API çağrı hatası: {e}")

    return "", []


def gorselden_kod_oku(gorsel_url: str) -> str:
    """
    Telegram/kampanya görsellerindeki indirim kodlarını okur.
    GEMINI_API_KEY tanımlıysa Gemini Vision API (başlık tabanlı güvenli kimlik),
    yoksa kuruluysa yerel pytesseract kullanır.
    """
    if not gorsel_url or not gorsel_url.startswith(("https://", "http://")):
        return ""

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    try:
        req = urllib.request.Request(gorsel_url, headers={"User-Agent": KULLANICI_AJANI})
        with urllib.request.urlopen(req, timeout=12) as yanit:
            icerik = yanit.read()
            mime_type = yanit.headers.get_content_type() or "image/jpeg"

        # Çok büyük görselleri atla (kota ve hız koruması)
        if not icerik or len(icerik) > 4 * 1024 * 1024:
            return ""

        if gemini_key:
            model = os.environ.get("GEMINI_MODEL", GEMINI_MODEL_DEFAULT).strip() or GEMINI_MODEL_DEFAULT
            endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            payload = {
                "contents": [{
                    "parts": [
                        {"text": "Bu görselde bir indirim/kupon kodu veya kampanya metni varsa kısa ve düz metin olarak yaz. Yoksa sadece YOK yaz."},
                        {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(icerik).decode("ascii")}},
                    ]
                }],
                "generationConfig": {"maxOutputTokens": 200},
            }
            istek = urllib.request.Request(
                endpoint,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": gemini_key,
                    "Accept-Encoding": "identity",
                },
                method="POST",
            )
            with urllib.request.urlopen(istek, timeout=20) as g_yanit:
                veri = json.loads(g_yanit.read().decode("utf-8", errors="ignore"))
                parcalar = veri.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                metin = "".join(p.get("text", "") for p in parcalar).strip()
                return "" if metin.upper() == "YOK" else metin

        # Opsiyonel yerel OCR fallback
        try:
            import io
            from PIL import Image  # type: ignore
            import pytesseract  # type: ignore
            img = Image.open(io.BytesIO(icerik))
            return pytesseract.image_to_string(img, lang="tur").strip()
        except ImportError:
            return ""
    except Exception as e:
        print(f"[!] Görsel OCR hatası ({gorsel_url}): {e}")
    return ""


def mevcut_arsivi_yukle(dosya_adi: str = DOSYA_ADI) -> List[Dict]:
    try:
        with open(dosya_adi, "r", encoding="utf-8") as f:
            yuklenen = json.load(f)
            return yuklenen if isinstance(yuklenen, list) else []
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def ai_elenenleri_yukle(dosya_adi: str = AI_ELENENLER_DOSYASI) -> List[str]:
    try:
        with open(dosya_adi, "r", encoding="utf-8") as f:
            yuklenen = json.load(f)
            return yuklenen if isinstance(yuklenen, list) else []
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def ai_elenenleri_kaydet(elenenler: List[str], dosya_adi: str = AI_ELENENLER_DOSYASI):
    try:
        with open(dosya_adi, "w", encoding="utf-8") as f:
            json.dump(elenenler[-500:], f, ensure_ascii=False, indent=2)
    except IOError as e:
        print(f"[!] AI elenenler önbelleği kaydedilemedi: {e}")


def ai_editor_ile_iyilestir(adaylar: List[Dict], mevcut_arsiv: List[Dict]) -> List[Dict]:
    """
    Katman 2 — AI Editör / Doğrulayıcı:
    Yalnızca arşivde olmayan yeni kayıtları toplu (parti halinde) Gemini API'ye gönderir.
    API anahtarı yoksa veya kota/hata oluşursa otomatik olarak Regex moduna düşer.
    """
    mevcut_anahtarlar = set()
    for v in mevcut_arsiv:
        mevcut_anahtarlar.add((v.get("kaynak", ""), v.get("baslik", "")))
        if v.get("ham_baslik"):
            mevcut_anahtarlar.add((v.get("kaynak", ""), v.get("ham_baslik", "")))

    elenen_liste = ai_elenenleri_yukle()
    elenen_set = set(elenen_liste)

    yeni_adaylar: List[Dict] = []
    gorulen = set()
    for a in adaylar:
        if a.get("tur", "genel") in ("davet", "tahmini"):
            continue
        kaynak = a.get("kaynak", "")
        baslik = a.get("baslik", "")
        anahtar = (kaynak, baslik)
        elenen_anahtar = f"{kaynak}||{baslik}"
        if anahtar in mevcut_anahtarlar or anahtar in gorulen or elenen_anahtar in elenen_set:
            continue
        gorulen.add(anahtar)
        yeni_adaylar.append(a)

    if not yeni_adaylar:
        print("[i] AI Editör: İncelenecek yeni fırsat bulunmadı (kota harcanmadı).")
        return []

    if not os.environ.get("GEMINI_API_KEY", "").strip():
        print(f"[i] GEMINI_API_KEY tanımlı değil; {len(yeni_adaylar)} yeni fırsat Regex modunda eklenecek.")
        return yeni_adaylar

    maks_adet = AI_EDITOR_PARTI_BOYUTU * AI_EDITOR_MAX_PARTI
    islenen_kisim = yeni_adaylar[:maks_adet]
    kalan_ham = yeni_adaylar[maks_adet:]

    gecerli_turler = {"genel", "flas", "bosa_cikacak", "influencer", "yilbasi"}
    sonuclar: List[Dict] = []
    elenen_sayisi = 0
    duzenlenen_sayisi = 0

    for bas in range(0, len(islenen_kisim), AI_EDITOR_PARTI_BOYUTU):
        parti = islenen_kisim[bas:bas + AI_EDITOR_PARTI_BOYUTU]
        girdi_verisi = [
            {
                "index": i,
                "kaynak": kayit.get("kaynak", ""),
                "baslik": kayit.get("baslik", "")[:240],
                "olasi_kodlar": kayit.get("olasi_kodlar", []),
                "tarih": kayit.get("tarih", ""),
            }
            for i, kayit in enumerate(parti)
        ]

        prompt = (
            "Sen Türkiye e-ticaret indirim ve kupon editörüsün. "
            "Aşağıdaki JSON listesindeki her fırsatı incele ve SADECE geçerli bir JSON dizisi döndür.\n"
            "Kurallar:\n"
            "1) Gerçek ve aktif bir indirim, kupon, cashback, ücretsiz oyun/ürün veya fiyat hatası ise gecerli_mi: true yap.\n"
            "2) Reklam, genel haber, menü linki, kategori başlığı veya süresi dolmuş kampanyalarda gecerli_mi: false yap.\n"
            "3) ASLA metinde olmayan yeni indirim kodu uydurma. Yanlış yakalanmış kelimeleri kodlar listesinden çıkar.\n"
            "4) temiz_baslik alanı en fazla 120 karakter, net ve anlaşılır Türkçe olsun.\n"
            "5) sart alanında metinde geçen min. sepet, son tarih veya ilk sipariş şartı varsa kısa yaz, yoksa boş bırak.\n"
            "6) tur sadece şunlardan biri olabilir: genel, flas, bosa_cikacak, influencer, yilbasi.\n"
            "Çıktı formatı:\n"
            '[{"index":0,"gecerli_mi":true,"temiz_baslik":"...","kodlar":[],"sart":"","tur":"genel","etiket":""}]\n\n'
            f"Veri:\n{json.dumps(girdi_verisi, ensure_ascii=False)}"
        )

        print(f"[*] AI Editör çalışıyor: {len(parti)} yeni kayıt inceleniyor...")
        yanit_metni, _ = gemini_api_cagir(prompt, google_search_aktif=False, timeout=35)
        kararlar = json_blok_ayikla(yanit_metni)

        if not isinstance(kararlar, list):
            print("[!] AI Editör yanıtı ayrıştırılamadı; bu parti ham Regex verisiyle korunuyor.")
            sonuclar.extend(parti)
            continue

        karar_haritasi = {
            k.get("index"): k for k in kararlar if isinstance(k, dict) and isinstance(k.get("index"), int)
        }

        for i, orijinal in enumerate(parti):
            karar = karar_haritasi.get(i)
            if karar is None:
                sonuclar.append(orijinal)
                continue

            kaynak = orijinal.get("kaynak", "")
            ham_baslik = orijinal.get("baslik", "")

            if karar.get("gecerli_mi") is False:
                elenen_anahtar = f"{kaynak}||{ham_baslik}"
                if elenen_anahtar not in elenen_set:
                    elenen_liste.append(elenen_anahtar)
                    elenen_set.add(elenen_anahtar)
                elenen_sayisi += 1
                continue

            guncel = dict(orijinal)
            guncel["ham_baslik"] = ham_baslik
            temiz_baslik = html_temizle(str(karar.get("temiz_baslik") or ham_baslik))[:180]
            guncel["baslik"] = temiz_baslik or ham_baslik

            # Halüsinasyon koruması: sadece kaynak metin/regex adaylarında geçen kodları tut
            kaynak_metin_buyuk = f"{ham_baslik} {' '.join(orijinal.get('olasi_kodlar', []) or [])}".upper()
            temiz_kodlar = []
            for k in (karar.get("kodlar") if isinstance(karar.get("kodlar"), list) else (orijinal.get("olasi_kodlar") or [])):
                ku = str(k).strip().upper()
                if _kod_gecerli_mi(ku) and ku in kaynak_metin_buyuk and ku not in temiz_kodlar:
                    temiz_kodlar.append(ku)
            guncel["olasi_kodlar"] = temiz_kodlar

            sart = html_temizle(str(karar.get("sart") or ""))[:120]
            if sart:
                guncel["sart"] = sart

            ai_tur = str(karar.get("tur") or orijinal.get("tur", "genel")).strip()
            guncel["tur"] = ai_tur if ai_tur in gecerli_turler else orijinal.get("tur", "genel")

            ai_etiket = html_temizle(str(karar.get("etiket") or orijinal.get("etiket", "")))[:30]
            if ai_etiket:
                guncel["etiket"] = ai_etiket

            guncel["ai_dogrulandi"] = True
            skor, poz, neg = canlilik_skoru_hesapla(
                f"{guncel['baslik']} {guncel.get('sart', '')}",
                guncel.get("tarih", ""),
                pozitif_oy=int(guncel.get("pozitif_sinyal", 0) or 0),
                negatif_oy=int(guncel.get("negatif_sinyal", 0) or 0),
                tur=guncel["tur"],
            )
            guncel["canlilik_skoru"] = skor
            guncel["pozitif_sinyal"] = poz
            guncel["negatif_sinyal"] = neg

            duzenlenen_sayisi += 1
            sonuclar.append(guncel)

    if elenen_sayisi > 0:
        ai_elenenleri_kaydet(elenen_liste)

    print(f"[✓] AI Editör tamamlandı: {duzenlenen_sayisi} fırsat temizlendi, {elenen_sayisi} çöp/reklam elendi.")
    sonuclar.extend(kalan_ham)
    return sonuclar


def ai_arama_ajani_calistir() -> List[Dict]:
    """
    Katman 3A — Web Arama Destekli AI Keşif Ajanı (--ai-kesif modu):
    6 saatte bir ayrı çalışır; Gemini Google Arama Grounding kullanarak
    doğrulanmış kaynak linkli aktif indirim ve kampanyaları toplar.
    """
    if not os.environ.get("GEMINI_API_KEY", "").strip():
        print("[!] AI Keşif Ajanı için GEMINI_API_KEY tanımlı değil; işlem atlanıyor.")
        return []

    bugun_str = turkce_tarih_metni()
    gorevler = [
        {
            "ad": "E-Ticaret, Yemek & Yılbaşı",
            "sorgu": (
                f"Bugün {bugun_str}. Google Arama kullanarak Türkiye'de şu an aktif olan "
                "Trendyol, Hepsiburada, Amazon TR, Yemeksepeti, Getir, Migros, N11 ve "
                "yılbaşı / yıl sonu indirim kodlarını, kuponlarını ve kampanyalarını ara."
            ),
        },
        {
            "ad": "Banka Cashback & Teknoloji",
            "sorgu": (
                f"Bugün {bugun_str}. Google Arama kullanarak Türkiye'de şu an aktif olan "
                "Papara, Nays, Tosla, Enpara cashback kampanyalarını ve Teknosa, Vatan, "
                "MediaMarkt, Tatilsepeti güncel indirim kampanyalarını ara."
            ),
        },
    ]

    gecerli_turler = {"genel", "flas", "bosa_cikacak", "influencer", "yilbasi"}
    bulunanlar: List[Dict] = []

    for gorev in gorevler:
        prompt = (
            f"{gorev['sorgu']}\n\n"
            "Kurallar:\n"
            "1) SADECE arama sonuçlarında gerçekten gördüğün aktif ve doğrulanabilir kampanyaları listele.\n"
            "2) Asla indirim kodu veya link uydurma. Kesin bir kod yoksa kodlar alanını boş liste [] bırak.\n"
            "3) En fazla 8 kaliteli fırsat döndür ve SADECE geçerli JSON dizisi yaz:\n"
            '[{"marka":"Hepsiburada","baslik":"Kısa ve net kampanya başlığı","kodlar":["KOD123"],"sart":"Min. sepet / son tarih","link":"https://...","tur":"genel","kaynak_index":0}]'
        )

        print(f"[*] AI Keşif Ajanı arıyor: {gorev['ad']}")
        yanit_metni, grounding_kaynaklar = gemini_api_cagir(prompt, google_search_aktif=True, timeout=45)

        if not grounding_kaynaklar:
            print(f"[!] AI Keşif ({gorev['ad']}): Arama doğrulama kaynağı dönmedi; halüsinasyon riskine karşı atlanıyor.")
            continue

        ogeler = json_blok_ayikla(yanit_metni)
        if not isinstance(ogeler, list):
            print(f"[!] AI Keşif ({gorev['ad']}): JSON çıktısı ayrıştırılamadı.")
            continue

        gorev_sayac = 0
        for oge in ogeler[:8]:
            if not isinstance(oge, dict):
                continue

            marka = html_temizle(str(oge.get("marka") or "Fırsat"))[:40]
            baslik = html_temizle(str(oge.get("baslik") or ""))[:180]
            if len(baslik) < 12:
                continue

            aday_link = str(oge.get("link") or "").strip()
            kaynak_idx = oge.get("kaynak_index")
            if not aday_link.startswith(("https://", "http://")):
                if isinstance(kaynak_idx, int) and 0 <= kaynak_idx < len(grounding_kaynaklar):
                    aday_link = grounding_kaynaklar[kaynak_idx]["uri"]
                else:
                    aday_link = grounding_kaynaklar[0]["uri"]

            temiz_kodlar = []
            for k in (oge.get("kodlar") if isinstance(oge.get("kodlar"), list) else []):
                ku = str(k).strip().upper()
                if _kod_gecerli_mi(ku) and ku not in temiz_kodlar:
                    temiz_kodlar.append(ku)

            sart = html_temizle(str(oge.get("sart") or ""))[:120]
            ai_tur = str(oge.get("tur") or "genel").strip()
            varsayilan_tur = ai_tur if ai_tur in gecerli_turler else "genel"

            kayit = firsat_kaydi_olustur(
                kaynak=f"AI Keşif ({marka})",
                baslik=baslik,
                tam_metin=f"{marka} {baslik} {sart}",
                link=aday_link,
                tarih=simdi_utc_str(),
                varsayilan_tur=varsayilan_tur,
                varsayilan_etiket="AI Keşif",
                ek_kodlar=temiz_kodlar,
            )
            if sart:
                kayit["sart"] = sart
            kayit["ai_dogrulandi"] = True
            kayit["ai_kesif"] = True
            if isinstance(kaynak_idx, int) and 0 <= kaynak_idx < len(grounding_kaynaklar):
                kayit["dogrulanan_kaynak"] = grounding_kaynaklar[kaynak_idx]["uri"]
            else:
                kayit["dogrulanan_kaynak"] = grounding_kaynaklar[0]["uri"]

            bulunanlar.append(kayit)
            gorev_sayac += 1

        print(f"[+] AI Keşif ({gorev['ad']}): {gorev_sayac} doğrulanmış fırsat bulundu.")

    return bulunanlar


# ==============================================================================
# VERİ TOPLAYICILAR (Katman 1 — Hızlı ve Ücretsiz Toplayıcılar)
# ==============================================================================

def _xml_cocuk_metni(eleman: ET.Element, *isimler: str) -> str:
    """RSS/Atom namespace farklarına takılmadan çocuk etiket metnini okur."""
    aranan = {x.lower() for x in isimler}
    for cocuk in eleman:
        yerel_ad = cocuk.tag.split("}")[-1].lower()
        if yerel_ad in aranan and cocuk.text:
            return cocuk.text.strip()
    return ""


def _xml_link_bul(eleman: ET.Element) -> str:
    for cocuk in eleman:
        yerel_ad = cocuk.tag.split("}")[-1].lower()
        if yerel_ad == "link":
            href = cocuk.attrib.get("href", "").strip()
            if href.startswith(("https://", "http://")):
                return href
            if cocuk.text and cocuk.text.strip().startswith(("https://", "http://")):
                return cocuk.text.strip()
    return ""


def rss_tara(
    kaynak_adi: str,
    url: str,
    varsayilan_tur: str = "genel",
    varsayilan_etiket: str = "",
    sadece_indirim_filtresi: bool = False,
    limit: int = 15,
) -> List[Dict]:
    """RSS 2.0, Google Haberler, Atom (Google Alerts / YouTube) ve Podcast akışlarını tarar."""
    sonuclar: List[Dict] = []
    indirim_anahtarlari = (
        "indirim", "kupon", "kampanya", "fırsat", "firsat", "cashback",
        "hediye", "ücretsiz", "bedava", "kod", "sepette", "iade"
    )
    try:
        icerik = http_get_metin(url, timeout=15)
        kok = ET.fromstring(icerik)

        ogeler = [el for el in kok.iter() if el.tag.split("}")[-1].lower() in ("item", "entry")]
        for oge in ogeler[:limit]:
            baslik = html_temizle(_xml_cocuk_metni(oge, "title"))
            aciklama = html_temizle(_xml_cocuk_metni(oge, "description", "summary", "content"))
            link = _xml_link_bul(oge)
            tarih_ham = _xml_cocuk_metni(oge, "pubDate", "published", "updated")
            dt = tarih_parse(tarih_ham)
            tarih_str = dt.strftime("%Y-%m-%d %H:%M:%S") if dt else simdi_utc_str()

            if not baslik or len(baslik) < 10:
                continue
            if not tarih_son_1_ay_mi(tarih_str):
                continue

            birlesik = f"{baslik} {aciklama}".lower()
            if sadece_indirim_filtresi and not any(k in birlesik for k in indirim_anahtarlari):
                continue

            sonuclar.append(
                firsat_kaydi_olustur(
                    kaynak=kaynak_adi,
                    baslik=baslik,
                    tam_metin=f"{baslik} {aciklama[:600]}",
                    link=link,
                    tarih=tarih_str,
                    varsayilan_tur=varsayilan_tur,
                    varsayilan_etiket=varsayilan_etiket,
                )
            )
        print(f"[+] RSS [{kaynak_adi}]: {len(sonuclar)} fırsat")
    except Exception as e:
        print(f"[!] RSS hatası ({kaynak_adi}): {e}")
    return sonuclar


def youtube_kanallarini_tara() -> List[Dict]:
    sonuclar: List[Dict] = []
    for ad, rss_url in YOUTUBE_KANALLARI:
        kayitlar = rss_tara(
            kaynak_adi=f"YouTube ({ad})",
            url=rss_url,
            varsayilan_tur="influencer",
            varsayilan_etiket="YouTube Sponsor",
            sadece_indirim_filtresi=True,
            limit=8,
        )
        # Opsiyonel: youtube-transcript-api kuruluysa altyazıda kod geçen satırları da kontrol et
        try:
            from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore
            for k in kayitlar:
                if k.get("olasi_kodlar"):
                    continue
                eslesme = re.search(r"[?&]v=([A-Za-z0-9_-]{11})", k.get("link", ""))
                if not eslesme:
                    continue
                try:
                    parcalar = YouTubeTranscriptApi.get_transcript(eslesme.group(1), languages=["tr", "en"])
                    altyazi_metni = " ".join(p.get("text", "") for p in parcalar)
                    if "kod" in altyazi_metni.lower():
                        yeni_kodlar = kod_ayikla(altyazi_metni)
                        if yeni_kodlar:
                            k["olasi_kodlar"] = yeni_kodlar
                except Exception:
                    continue
        except ImportError:
            pass
        sonuclar.extend(kayitlar)
    return sonuclar


def podcast_tara() -> List[Dict]:
    sonuclar: List[Dict] = []
    for ad, rss_url in PODCAST_RSS:
        sonuclar.extend(
            rss_tara(
                kaynak_adi=f"Podcast ({ad})",
                url=rss_url,
                varsayilan_tur="influencer",
                varsayilan_etiket="Podcast Sponsor",
                sadece_indirim_filtresi=True,
                limit=8,
            )
        )
    return sonuclar


def telegram_kanalini_tara(kanal_adi: str) -> List[Dict]:
    """Herkese açık Telegram kanalının web önizleme sayfasını (t.me/s/...) tarar."""
    sonuclar: List[Dict] = []
    kanal = kanal_adi.strip().lstrip("@")
    url = f"https://t.me/s/{kanal}"
    try:
        sayfa = http_get_metin(url, timeout=15)
        bloklar = re.split(r'class="tgme_widget_message_wrap[^"]*"', sayfa)[1:]

        for blok in bloklar[-20:]:
            post_eslesme = re.search(r'data-post="([^"]+)"', blok)
            post_link = f"https://t.me/{post_eslesme.group(1)}" if post_eslesme else url

            tarih_eslesme = re.search(r'<time[^>]+datetime="([^"]+)"', blok)
            dt = tarih_parse(tarih_eslesme.group(1)) if tarih_eslesme else None
            tarih_str = dt.strftime("%Y-%m-%d %H:%M:%S") if dt else simdi_utc_str()
            if not tarih_son_1_ay_mi(tarih_str):
                continue

            metin_eslesme = re.search(
                r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>',
                blok, flags=re.DOTALL
            )
            metin = html_temizle(metin_eslesme.group(1)) if metin_eslesme else ""

            # Görsel içi OCR, Gemini API kotasını korumak için tamamen kapatıldı.
            tam_metin = metin.strip()
            if len(tam_metin) < 15:
                continue

            # Dış kampanya linki varsa öncelik ver, yoksa Telegram mesaj linkini kullan
            dis_linkler = re.findall(r'href="(https?://[^"]+)"', metin_eslesme.group(1) if metin_eslesme else "")
            secili_link = post_link
            for dl in dis_linkler:
                if "t.me/" not in dl and "telegram.org" not in dl:
                    secili_link = html.unescape(dl)
                    break

            ilk_satir = tam_metin[:160]
            sonuclar.append(
                firsat_kaydi_olustur(
                    kaynak=f"Telegram (@{kanal})",
                    baslik=ilk_satir,
                    tam_metin=tam_metin,
                    link=secili_link,
                    tarih=tarih_str,
                )
            )
        print(f"[+] Telegram [@{kanal}]: {len(sonuclar)} fırsat")
    except Exception as e:
        print(f"[!] Telegram hatası (@{kanal}): {e}")
    return sonuclar


def web_sitesi_tara(kaynak_adi: str, url: str) -> List[Dict]:
    """Ek kütüphane gerektirmeden web kampanya sayfalarındaki başlık ve linkleri ayıklar."""
    sonuclar: List[Dict] = []
    anahtar_kelimeler = (
        "indirim", "kupon", "kampanya", "fırsat", "firsat", "cashback",
        "tl", "%", "hediye", "taksit", "iade", "ücretsiz", "kargo"
    )
    menu_gurultusu = {
        "giriş yap", "kayıt ol", "sepetim", "hesabım", "iletişim", "hakkımızda",
        "gizlilik politikası", "çerez politikası", "ana sayfa", "tümü", "devamını oku"
    }
    try:
        sayfa = http_get_metin(url, timeout=15)
        gorulen = set()

        for href, ic in re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', sayfa, flags=re.IGNORECASE | re.DOTALL):
            metin = html_temizle(ic)
            if len(metin) < 22 or len(metin) > 190:
                continue
            alt = metin.lower()
            if alt in menu_gurultusu or metin in gorulen:
                continue
            if not any(k in alt for k in anahtar_kelimeler):
                continue

            tam_link = urllib.parse.urljoin(url, html.unescape(href.strip()))
            if not tam_link.startswith(("https://", "http://")):
                continue

            gorulen.add(metin)
            sonuclar.append(
                firsat_kaydi_olustur(
                    kaynak=kaynak_adi,
                    baslik=metin,
                    tam_metin=metin,
                    link=tam_link,
                    tarih=simdi_utc_str(),
                )
            )
            if len(sonuclar) >= 12:
                break
        print(f"[+] Web [{kaynak_adi}]: {len(sonuclar)} fırsat")
    except Exception as e:
        print(f"[!] Web tarama hatası ({kaynak_adi}): {e}")
    return sonuclar


def reddit_tara() -> List[Dict]:
    sonuclar: List[Dict] = []
    for kaynak_adi, url in REDDIT_KAYNAKLARI:
        try:
            ham = http_get_metin(url, timeout=15, extra_headers={"User-Agent": "IndirimAvcisiBot/2.1"})
            veri = json.loads(ham)
            gonderiler = veri.get("data", {}).get("children", []) or []
            for ch in gonderiler:
                d = ch.get("data") or {}
                baslik = html_temizle(d.get("title", ""))
                metin = html_temizle(d.get("selftext", ""))[:500]
                if len(baslik) < 12:
                    continue
                created_utc = d.get("created_utc")
                tarih_str = (
                    datetime.fromtimestamp(float(created_utc), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                    if created_utc else simdi_utc_str()
                )
                if not tarih_son_1_ay_mi(tarih_str):
                    continue
                permalink = d.get("permalink", "")
                link = f"https://www.reddit.com{permalink}" if permalink else d.get("url", "")
                sonuclar.append(
                    firsat_kaydi_olustur(
                        kaynak=kaynak_adi,
                        baslik=baslik,
                        tam_metin=f"{baslik} {metin}",
                        link=link,
                        tarih=tarih_str,
                    )
                )
            print(f"[+] Reddit [{kaynak_adi}]: {len(sonuclar)} fırsat")
        except Exception as e:
            print(f"[!] Reddit hatası ({kaynak_adi}): {e}")
    return sonuclar


def epic_games_ucretsiz_tara() -> List[Dict]:
    sonuclar: List[Dict] = []
    url = "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions?locale=tr&country=TR&allowCountries=TR"
    try:
        veri = json.loads(http_get_metin(url, timeout=15))
        ogeler = (
            veri.get("data", {})
            .get("Catalog", {})
            .get("searchStore", {})
            .get("elements", []) or []
        )
        for oge in ogeler:
            fiyat = (oge.get("price", {}).get("totalPrice", {}) or {}).get("discountPrice")
            promos = oge.get("promotions") or {}
            aktif_promolar = promos.get("promotionalOffers") or []
            if fiyat != 0 or not aktif_promolar:
                continue

            ad = html_temizle(oge.get("title", ""))
            if not ad:
                continue
            slug = (
                oge.get("catalogNs", {}).get("mappings", [{}])[0].get("pageSlug")
                or oge.get("productSlug")
                or oge.get("urlSlug")
                or ""
            )
            link = f"https://store.epicgames.com/tr/p/{slug}" if slug else "https://store.epicgames.com/tr/free-games"

            bitis_str = ""
            try:
                offers = aktif_promolar[0].get("promotionalOffers") or []
                if offers and offers[0].get("endDate"):
                    dt_b = tarih_parse(offers[0]["endDate"])
                    if dt_b:
                        bitis_str = f"Son tarih: {dt_b.strftime('%d.%m.%Y')}"
            except Exception:
                pass

            kayit = firsat_kaydi_olustur(
                kaynak="Epic Games",
                baslik=f"Ücretsiz Oyun: {ad} (Epic Games Store)",
                tam_metin=f"Epic Games ücretsiz oyun {ad} {bitis_str}",
                link=link,
                tarih=simdi_utc_str(),
                varsayilan_etiket="Ücretsiz Oyun",
            )
            if bitis_str:
                kayit["sart"] = bitis_str
            sonuclar.append(kayit)
        print(f"[+] Epic Games: {len(sonuclar)} ücretsiz oyun")
    except Exception as e:
        print(f"[!] Epic Games hatası: {e}")
    return sonuclar


def sitemap_tara() -> List[Dict]:
    sonuclar: List[Dict] = []
    kelimeler = ("kampanya", "indirim", "kupon", "firsat", "fırsat", "ozel", "hediye", "yilbasi", "2027")
    for kaynak_adi, url in SITEMAP_KAYNAKLARI:
        try:
            icerik = http_get_metin(url, timeout=10)
            kok = ET.fromstring(icerik)
            sayac = 0
            for url_el in kok.iter():
                if url_el.tag.split("}")[-1].lower() != "url":
                    continue
                loc = _xml_cocuk_metni(url_el, "loc")
                lastmod = _xml_cocuk_metni(url_el, "lastmod")
                if not loc or not any(k in loc.lower() for k in kelimeler):
                    continue
                if lastmod and not tarih_son_1_ay_mi(lastmod):
                    continue
                slug_baslik = urllib.parse.unquote(loc.rstrip("/").split("/")[-1]).replace("-", " ").replace("_", " ").strip().title()
                if len(slug_baslik) < 8:
                    continue
                dt = tarih_parse(lastmod) if lastmod else None
                tarih_str = dt.strftime("%Y-%m-%d %H:%M:%S") if dt else simdi_utc_str()
                sonuclar.append(
                    firsat_kaydi_olustur(
                        kaynak=kaynak_adi,
                        baslik=f"Yeni Kampanya Sayfası: {slug_baslik}",
                        tam_metin=slug_baslik,
                        link=loc,
                        tarih=tarih_str,
                        varsayilan_etiket="Erken Uyarı",
                    )
                )
                sayac += 1
                if sayac >= 5:
                    break
            print(f"[+] Sitemap [{kaynak_adi}]: {sayac} erken uyarı")
        except Exception as e:
            print(f"[!] Sitemap hatası ({kaynak_adi}): {e}")
    return sonuclar


def _mime_baslik_coz(deger: str) -> str:
    if not deger:
        return ""
    parcalar = decode_header(deger)
    sonuc = []
    for metin, encoding in parcalar:
        if isinstance(metin, bytes):
            sonuc.append(metin.decode(encoding or "utf-8", errors="ignore"))
        else:
            sonuc.append(str(metin))
    return "".join(sonuc).strip()


def ebulten_imap_tara() -> List[Dict]:
    """IMAP_HOST, IMAP_USER, IMAP_PASS ortam değişkenleri varsa özel e-bülten kutusunu okur."""
    host = os.environ.get("IMAP_HOST", "").strip()
    user = os.environ.get("IMAP_USER", "").strip()
    password = os.environ.get("IMAP_PASS", "").strip()
    if not (host and user and password):
        return []

    sonuclar: List[Dict] = []
    try:
        mail = imaplib.IMAP4_SSL(host, timeout=15)
        mail.login(user, password)
        mail.select("INBOX")
        _, veri = mail.search(None, "ALL")
        id_listesi = (veri[0] or b"").split()[-15:]

        for mid in reversed(id_listesi):
            _, msg_veri = mail.fetch(mid, "(RFC822)")
            ham_eposta = msg_veri[0][1] if msg_veri and isinstance(msg_veri[0], tuple) else None
            if not ham_eposta:
                continue
            mesaj = email.message_from_bytes(ham_eposta)
            konu = _mime_baslik_coz(mesaj.get("Subject", ""))
            gonderen = _mime_baslik_coz(mesaj.get("From", "E-Bülten")).split("<")[0].strip().strip('"')
            dt = tarih_parse(mesaj.get("Date", ""))
            tarih_str = dt.strftime("%Y-%m-%d %H:%M:%S") if dt else simdi_utc_str()
            if not tarih_son_1_ay_mi(tarih_str):
                continue

            govde = ""
            if mesaj.is_multipart():
                for part in mesaj.walk():
                    if part.get_content_type() in ("text/plain", "text/html"):
                        payload = part.get_payload(decode=True)
                        if payload:
                            govde += " " + payload.decode(part.get_content_charset() or "utf-8", errors="ignore")
            else:
                payload = mesaj.get_payload(decode=True)
                if payload:
                    govde = payload.decode(mesaj.get_content_charset() or "utf-8", errors="ignore")

            temiz_govde = html_temizle(govde)[:1500]
            if not any(k in f"{konu} {temiz_govde}".lower() for k in ("indirim", "kupon", "kod", "kampanya", "%")):
                continue

            link_eslesme = re.search(r"https?://[^\s\"'<>]+", govde)
            sonuclar.append(
                firsat_kaydi_olustur(
                    kaynak=f"E-Bülten ({gonderen[:25]})",
                    baslik=konu or temiz_govde[:120],
                    tam_metin=f"{konu} {temiz_govde}",
                    link=link_eslesme.group(0) if link_eslesme else "",
                    tarih=tarih_str,
                    varsayilan_etiket="Özel Bülten",
                )
            )
        mail.logout()
        print(f"[+] E-Bülten (IMAP): {len(sonuclar)} fırsat")
    except Exception as e:
        print(f"[!] E-Bülten IMAP hatası: {e}")
    return sonuclar


def meta_reklam_tara() -> List[Dict]:
    """META_AD_LIBRARY_TOKEN tanımlıysa Meta Reklam Kütüphanesi'nden aktif kampanyaları çeker."""
    token = os.environ.get("META_AD_LIBRARY_TOKEN", "").strip()
    if not token:
        return []
    sonuclar: List[Dict] = []
    try:
        q = urllib.parse.quote("indirim kodu")
        url = (
            "https://graph.facebook.com/v20.0/ads_archive"
            f"?ad_reached_countries=['TR']&ad_active_status=ACTIVE&search_terms={q}"
            f"&fields=page_name,ad_creative_bodies,ad_snapshot_url&limit=10&access_token={urllib.parse.quote(token)}"
        )
        veri = json.loads(http_get_metin(url, timeout=15))
        for ad in veri.get("data", []) or []:
            marka = html_temizle(ad.get("page_name", "Meta Reklam"))[:40]
            metinler = ad.get("ad_creative_bodies") or []
            metin = html_temizle(metinler[0]) if metinler else ""
            if len(metin) < 15:
                continue
            sonuclar.append(
                firsat_kaydi_olustur(
                    kaynak=f"Meta Reklam ({marka})",
                    baslik=metin[:160],
                    tam_metin=metin,
                    link=ad.get("ad_snapshot_url", ""),
                    tarih=simdi_utc_str(),
                    varsayilan_etiket="Aktif Reklam",
                )
            )
        print(f"[+] Meta Reklam Kütüphanesi: {len(sonuclar)} fırsat")
    except Exception as e:
        print(f"[!] Meta Reklam hatası: {e}")
    return sonuclar


def sezonsal_tahmin_uret() -> List[Dict]:
    """Mevcut aya göre doğrulanmamış sezonsal kod kalıpları üretir (ayrı 'Tahmini' sekmesinde)."""
    ay = datetime.now().month
    yil = datetime.now().year
    sonraki_yil = yil + 1 if ay == 12 else yil

    if ay in (11, 12, 1):
        kodlar = [f"YILBASI{sonraki_yil}", f"HOSGELDIN{sonraki_yil}", f"KIS{sonraki_yil}"]
        baslik = f"Yılbaşı / Kış {sonraki_yil} sezonu için markaların sık kullandığı tahmini kod desenleri (denenerek doğrulanmalı)"
    else:
        kodlar = [f"SEPETTE100", f"ILKSIPARIS", f"HOSGELDIN{yil}"]
        baslik = f"{yil} sezonu için e-ticaret ve yemek platformlarında sık açılan tahmini kod desenleri"

    return [{
        "kaynak": "Desen Motoru (Tahmin)",
        "baslik": baslik,
        "olasi_kodlar": kodlar,
        "link": "",
        "tarih": simdi_utc_str(),
        "taranma_zamani": simdi_utc_str(),
        "tur": "tahmini",
        "etiket": "Tahmini Kod",
        "canlilik_skoru": 50,
        "pozitif_sinyal": 0,
        "negatif_sinyal": 0,
    }]


def davet_vitrini_olustur() -> List[Dict]:
    sonuclar: List[Dict] = []
    for d in DAVET_KODLARI:
        sonuclar.append({
            "kaynak": d.get("kaynak", "Davet Kodu"),
            "baslik": d.get("baslik", ""),
            "olasi_kodlar": [str(k).upper() for k in (d.get("olasi_kodlar") or [])],
            "link": d.get("link", ""),
            "tarih": simdi_utc_str(),
            "taranma_zamani": simdi_utc_str(),
            "tur": "davet",
            "etiket": "Her Zaman Çalışan",
            "canlilik_skoru": 95,
            "pozitif_sinyal": 1,
            "negatif_sinyal": 0,
        })
    return sonuclar


# ==============================================================================
# ARŞİVLEME VE BİRİKTİRME
# ==============================================================================

def sonuclari_kaydet(veriler: List[Dict], dosya_adi: str = DOSYA_ADI):
    """
    Eski bulunan_kuponlar.json verilerini korur, son 30 gün dışındaki kayıtları temizler,
    Canlılık Skorunu yeniden hesaplar ve yeni fırsatları listenin en üstüne ekler.
    """
    eski_veriler = mevcut_arsivi_yukle(dosya_adi)

    # Davet/tahmin kayıtlarını her çalıştırmada güncel haliyle yenile
    eski_normal = [v for v in eski_veriler if v.get("tur", "genel") not in ("davet", "tahmini")]

    mevcut_anahtarlar = set()
    for v in eski_normal:
        mevcut_anahtarlar.add((v.get("kaynak", ""), v.get("baslik", "")))
        if v.get("ham_baslik"):
            mevcut_anahtarlar.add((v.get("kaynak", ""), v.get("ham_baslik", "")))

    yeni_eklenenler: List[Dict] = []
    ozel_vitrin: List[Dict] = []

    for firsat in veriler:
        tur = firsat.get("tur", "genel")
        if tur in ("davet", "tahmini"):
            ozel_vitrin.append(firsat)
            continue
        if not tarih_son_1_ay_mi(firsat.get("tarih", "")):
            continue
        anahtar = (firsat.get("kaynak", ""), firsat.get("baslik", ""))
        ham_anahtar = (firsat.get("kaynak", ""), firsat.get("ham_baslik", "")) if firsat.get("ham_baslik") else None
        if anahtar not in mevcut_anahtarlar and (ham_anahtar is None or ham_anahtar not in mevcut_anahtarlar):
            yeni_eklenenler.append(firsat)
            mevcut_anahtarlar.add(anahtar)
            if ham_anahtar:
                mevcut_anahtarlar.add(ham_anahtar)

    korunan_eskiler: List[Dict] = []
    for v in eski_normal:
        if not tarih_son_1_ay_mi(v.get("tarih", "")):
            continue
        skor, poz, neg = canlilik_skoru_hesapla(
            f"{v.get('baslik', '')} {v.get('sart', '')}",
            v.get("tarih", ""),
            pozitif_oy=int(v.get("pozitif_sinyal", 0) or 0),
            negatif_oy=int(v.get("negatif_sinyal", 0) or 0),
            tur=v.get("tur", "genel"),
        )
        v["canlilik_skoru"] = skor
        v["pozitif_sinyal"] = poz
        v["negatif_sinyal"] = neg
        if skor >= MIN_CANLILIK_SKORU:
            korunan_eskiler.append(v)

    birlesik = yeni_eklenenler + korunan_eskiler
    if not ozel_vitrin:
        ozel_vitrin = [v for v in eski_veriler if v.get("tur", "genel") in ("davet", "tahmini")]

    nihai = (birlesik[:MAX_ARSIV_BOYUTU - len(ozel_vitrin)]) + ozel_vitrin

    try:
        with open(dosya_adi, "w", encoding="utf-8") as f:
            json.dump(nihai, f, ensure_ascii=False, indent=2)
        print(
            f"\n[✓] Kaydedildi -> {dosya_adi} "
            f"(Yeni: {len(yeni_eklenenler)}, Korunan: {len(korunan_eskiler)}, "
            f"Vitrin/Tahmin: {len(ozel_vitrin)}, Toplam: {len(nihai)})"
        )
    except IOError as e:
        print(f"[!] Dosya kaydetme hatası: {e}")


def demo_test_calistir():
    ornek_metin = "Trendyol sepette 500 TL'ye 150 TL indirim! Kod: SEPET150 (Yalnızca bugün çalıştı)"
    kodlar = kod_ayikla(ornek_metin)
    skor, _, _ = canlilik_skoru_hesapla(ornek_metin, simdi_utc_str())
    print(f"[TEST] Kod algılama: {kodlar} | Canlılık skoru: {skor}/100")


# ==============================================================================
# ANA ÇALIŞTIRMA AKIŞI
# ==============================================================================

if __name__ == "__main__":
    print("==================================================")
    print("  TÜRKİYE E-TİCARET İNDİRİM KODU BOTU v2.2 (AI)")
    print("==================================================\n")

    # Katman 3A ayrı zamanlama modu: 'python indirim_botu.py --ai-kesif'
    if "--ai-kesif" in sys.argv:
        print("[*] Mod: Web Arama Destekli AI Keşif Ajanı (Katman 3A)")
        kesif_sonuclari = ai_arama_ajani_calistir()
        for firsat in kesif_sonuclari[:5]:
            print(f"  - [{firsat.get('canlilik_skoru', 70)}p] {firsat['baslik']} -> {firsat['link']}")
        sonuclari_kaydet(kesif_sonuclari)
        sys.exit(0)

    tum_sonuclar: List[Dict] = []

    # 1. RSS & Derin Google Haberler kaynakları
    for ad, url, vars_tur, vars_etiket in RSS_KAYNAKLARI:
        tum_sonuclar.extend(rss_tara(ad, url, varsayilan_tur=vars_tur, varsayilan_etiket=vars_etiket))

    # 2. Google Alerts RSS/Atom
    for ad, url in GOOGLE_ALERTS_RSS:
        tum_sonuclar.extend(rss_tara(ad, url))

    # 3. YouTube & Podcast sponsor kodları
    tum_sonuclar.extend(youtube_kanallarini_tara())
    tum_sonuclar.extend(podcast_tara())

    # 4. Telegram herkese açık kanallar (@bayanaktuel, @firsatlarco)
    for kanal in TELEGRAM_KANALLARI:
        tum_sonuclar.extend(telegram_kanalini_tara(kanal))

    # 5. Kampanya, kupon ve banka cashback web siteleri
    for ad, url in WEB_SITELERI:
        tum_sonuclar.extend(web_sitesi_tara(ad, url))

    # 6. Reddit, Epic Games, Sitemap erken uyarı
    tum_sonuclar.extend(reddit_tara())
    tum_sonuclar.extend(epic_games_ucretsiz_tara())
    tum_sonuclar.extend(sitemap_tara())

    # 7. Opsiyonel gizli anahtarlı modüller (tanımlıysa çalışır)
    tum_sonuclar.extend(ebulten_imap_tara())
    tum_sonuclar.extend(meta_reklam_tara())

    # 8. AI Editör (Katman 2) + Arşiv birleştirme
    mevcut_arsiv = mevcut_arsivi_yukle()
    temiz_yeni_sonuclar = ai_editor_ile_iyilestir(tum_sonuclar, mevcut_arsiv) if tum_sonuclar else []
    for firsat in temiz_yeni_sonuclar[:5]:
        print(f"  - [{firsat.get('canlilik_skoru', 70)}p] {firsat['baslik']}")
        if firsat.get("olasi_kodlar"):
            print(f"    Bulunan Kodlar: {', '.join(firsat['olasi_kodlar'])}")

    # Davet kodları ve sezonsal tahminler AI kotası harcamadan eklenir
    vitrin = davet_vitrini_olustur() + sezonsal_tahmin_uret()
    sonuclari_kaydet(temiz_yeni_sonuclar + vitrin)

    demo_test_calistir()
