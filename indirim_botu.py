#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
İndirim Avcısı Botu (v4.3)
- Seçili 12 kampanya/outlet sayfasını tarar.
- Harici Python paketi zorunlu değildir (Playwright ve AI API opsiyoneldir).
- Katmanlar: WAF/CAPTCHA tespiti -> JSON-LD -> Gömülü JSON -> HTML Kart/Detay
  ayrıştırıcı -> (varsa) Playwright -> (varsa) Gemini / OpenAI uyumlu AI katmanı.
- Yapısal fiyat (eski_fiyat, yeni_fiyat, indirim_orani), kupon kodu ve bitiş
  tarihi çıkarır; süresi dolmuş kayıtları hem bulunan_kuponlar.json hem de
  topluluk_kuponlar.json dosyalarından temizler.
- Telegram Bot Token ve Chat ID tanımlıysa günlük tek özet mesajı gönderir.

Kullanım:
  python indirim_botu.py                     # Tüm siteleri tara ve kaydet
  python indirim_botu.py --temizle           # Yalnızca süresi dolanları sil
  python indirim_botu.py --test              # Kaydetmeden test et
  python indirim_botu.py --site pazarama     # Sadece eşleşen siteleri tara
"""

import argparse
import gzip
import html
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Set, Tuple

# =============================================================================
# 1. TEMEL AYARLAR VE SEÇİLİ 12 SİTE
# =============================================================================
TURKIYE_TZ = timezone(timedelta(hours=3))
CIKTI_DOSYASI = "bulunan_kuponlar.json"
TOPLULUK_DOSYASI = "topluluk_kuponlar.json"
ELENENLER_DOSYASI = "ai_elenenler.json"
MAX_KAYIT = 250
MAX_ELENEN = 300
MAKS_ARSIV_GUN = 30

# Ortam değişkenleri
USE_PLAYWRIGHT = os.environ.get("USE_PLAYWRIGHT", "auto").strip().lower()
AI_API_KEY = os.environ.get("AI_API_KEY", "").strip()
AI_BASE_URL = os.environ.get("AI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/")
AI_MODEL = os.environ.get("AI_MODEL", "gpt-4o-mini").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash").strip()
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
TELEGRAM_BOS_OZET = os.environ.get("TELEGRAM_BOS_OZET", "").strip().lower() in ("1", "true", "evet", "yes")

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Ch-Ua": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}

# Takip edilecek 12 seçili kampanya/outlet sayfası.
# Kendi listende farklı bir URL varsa yalnızca buradaki "url" alanını güncellemen yeterlidir.
WEB_SITELERI: List[Dict[str, str]] = [
    {
        "kaynak": "Teknosa Kampanyalar",
        "url": "https://www.teknosa.com/kampanyalar",
        "kategori": "teknoloji",
        "sayfa_tipi": "liste",
        "tur": "kampanya",
    },
    {
        "kaynak": "Teknosa Outlet",
        "url": "https://www.teknosa.com/outlet?sort=bestSellerPoint-desc",
        "kategori": "teknoloji",
        "sayfa_tipi": "liste",
        "tur": "outlet",
    },
    {
        "kaynak": "Vatan Bilgisayar Web'e Özel",
        "url": "https://www.vatanbilgisayar.com/webeozel-urunler/",
        "kategori": "teknoloji",
        "sayfa_tipi": "liste",
        "tur": "outlet",
    },
    {
        "kaynak": "Vatan Bilgisayar Fırsatlar",
        "url": "https://www.vatanbilgisayar.com/firsat-urunler/",
        "kategori": "teknoloji",
        "sayfa_tipi": "liste",
        "tur": "outlet",
    },
    {
        "kaynak": "Hepsiburada Kampanyalar",
        "url": "https://www.hepsiburada.com/kampanyalar",
        "kategori": "pazaryeri",
        "sayfa_tipi": "liste",
        "tur": "kampanya",
    },
    {
        "kaynak": "N11 Kampanyalar",
        "url": "https://www.n11.com/kampanyalar/n11-kampanyalari",
        "kategori": "pazaryeri",
        "sayfa_tipi": "liste",
        "tur": "kampanya",
    },
    {
        "kaynak": "Pazarama İlk Alışveriş",
        "url": "https://www.pazarama.com/kampanya/ilk-alisverise-kupon",
        "kategori": "pazaryeri",
        "sayfa_tipi": "detay",
        "tur": "kupon",
    },
    {
        "kaynak": "Amazon TR Fırsatlar",
        "url": "https://www.amazon.com.tr/gp/goldbox",
        "kategori": "pazaryeri",
        "sayfa_tipi": "liste",
        "tur": "kampanya",
    },
    {
        "kaynak": "Boyner Outlet",
        "url": "https://www.boyner.com.tr/outlet-x-c3357225",
        "kategori": "giyim",
        "sayfa_tipi": "liste",
        "tur": "outlet",
    },
    {
        "kaynak": "Boyner Kampanyalar",
        "url": "https://www.boyner.com.tr/content/kampanyalar",
        "kategori": "giyim",
        "sayfa_tipi": "liste",
        "tur": "kampanya",
    },
    {
        "kaynak": "Columbia İndirim",
        "url": "https://www.columbia.com.tr/indirim",
        "kategori": "giyim",
        "sayfa_tipi": "liste",
        "tur": "outlet",
    },
    {
        "kaynak": "Decathlon Fırsatlar",
        "url": "https://www.decathlon.com.tr/deals",
        "kategori": "spor",
        "sayfa_tipi": "liste",
        "tur": "outlet",
    },
]

# Türkçe ay adları (ASCII ve Türkçe karakterli haller)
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

# Kampanya / indirim tespitinde kullanılan anahtar kelimeler (ASCII-normalize)
KAMPANYA_ANAHTARLARI: Tuple[str, ...] = (
    "indirim", "kupon", "kampanya", "firsat", "sepette", "hediye",
    "outlet", "ekstra", "nakit iade", "cashback", "bonus", "puan",
    "kargo bedava", "ucretsiz kargo", "tl yerine", "taksit", "yuzde",
    "al 1 ode", "al 2 ode", "al 3 ode", "ozel fiyat", "en dusuk fiyat",
    "stoklarla sinirli", "gecerli", "kod", "cek", "avantaj", "seri sonu",
)

# Kupon kodu sanılmaması gereken genel kelimeler ve donanım/ürün terimleri
YASAK_KODLAR: Set[str] = {
    "HTTP", "HTTPS", "HTML", "JSON", "WIFI", "HDMI", "TYPE", "PLUS",
    "FREE", "OPEN", "SIZE", "CODE", "KODU", "KODUN", "KUPON", "KUPONU",
    "SEPET", "SEPETTE", "INDIRIM", "KAMPANYA", "FIRSAT", "OUTLET", "TL",
    "TRY", "USD", "EUR", "YENI", "ESKI", "STOK", "ADET", "URUN", "SON",
    "GUN", "KADAR", "GECERLI", "ILE", "VE", "VEYA", "ICIN", "OZEL",
    "HEDIYE", "KARGO", "BEDAVA", "UCRETSIZ", "BONUS", "PUAN", "IADE",
    "NAKIT", "MAX", "PRO", "MINI", "LITE", "ULTRA", "SLIM", "OLED",
    "QLED", "DDR4", "DDR5", "NVME", "SATA", "USB", "GB", "TB", "MHZ",
    "GHZ", "IPS", "FHD", "QHD", "UHD", "LED", "LCD", "RGB", "FPS",
    "AMD", "INTEL", "RYZEN", "CORE", "RTX", "GTX", "IPHONE", "APPLE",
    "SAMSUNG", "GALAXY", "LENOVO", "ASUS", "ACER", "MSI", "HP",
    "DELL", "HUAWEI", "XIAOMI", "PHILIPS", "BRAUN", "ORALB", "DYSON",
    "TEFAL", "BOSCH", "ARZUM", "DREAME", "COLUMBIA", "BOYNER", "TEKNOSA",
    "VATAN", "N11", "AMAZON", "PAZARAMA", "HEPSIBURADA", "DECATHLON",
    "COOKIE", "CONSENT", "LOGIN", "SIGNUP", "LOGOUT", "MENU", "HOME",
    "ALL", "INFO", "NEXT", "PREV", "TRUE", "FALSE", "NULL", "NONE",
    "DEFAULT", "ACTIVE", "CHECK", "FILTER", "SORT", "SHARE", "COPY",
    "SAVE", "BEST", "MORE", "SHOW", "HIDE", "BACK", "STOP", "PLAY",
    "OPENING", "BLACK", "WHITE", "BLUE", "GREEN", "GREY", "GRAY",
    "PINK", "RED", "XL", "XXL", "XXS", "XS", "STD", "SMALL", "LARGE",
    "MEDIUM", "UNISEX", "KADIN", "ERKEK", "COCUK", "BEBEK", "AYAKKABI",
    "GIYIM", "MONIT", "TABLET", "LAPTOP", "NOTEBOOK", "TELEFON",
    "SADECE", "TUM", "HEPSI", "ORIJINAL", "GARANTI", "TESLIMAT",
    "ETBIS", "KVKK", "VISA", "MASTER", "MASTERCARD", "TROY", "PAY",
    "WORLD", "AXESS", "PARAF", "MAXIMUM", "BANKKART", "GARANTIPAY",
    "OMNI", "TECHLITE", "OUTDRY", "PFG", "UPF50", "UPF40", "UPF30",
    "UPF100", "FREESYNC", "GSYNC", "FREEDOS", "WINDOWS", "WIN11",
    "ANDROID", "IOS", "SAFARI", "CHROME", "GOZLUK", "CANTA", "SAAT",
    "MONT", "POLAR", "BOT", "TAYT", "SORT", "ELBISE", "YILBASI",
    "OCAK", "SUBAT", "MART", "NISAN", "MAYIS", "HAZIRAN", "TEMMUZ",
    "AGUSTOS", "EYLUL", "EKIM", "KASIM", "ARALIK", "PAZARTESI", "SALI",
    "CARSAMBA", "PERSEMBE", "CUMA", "CUMARTESI", "PAZAR",
    "HTML5", "CSS3", "PDF", "SVG", "PNG", "JPG", "WEBP", "APP",
    "WEB", "MOBIL", "MOBILE", "ONLINE", "STORE", "SHOP", "TR",
    "COM", "NET", "ORG", "WWW", "SKU", "ID", "NO", "REF", "CODE1",
}

# Kart/bölüm HTML taramasında tamamen atlanacak etiketler ("form" ASP.NET siteleri için BİLİNÇLİ olarak hariçtir)
IGNORED_TAGS: Set[str] = {
    "script", "style", "noscript", "svg", "select", "option",
    "nav", "footer", "iframe", "canvas",
}

VOID_TAGS: Set[str] = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}

CARD_TAGS: Set[str] = {"article", "li", "div", "section", "a"}

NOISE_CONTAINER_RE = re.compile(
    r"(cookie|cerez|consent|onetrust|mega-?menu|navbar|site-header|header-menu|"
    r"header-top|topbar|breadcrumb|newsletter|bulten|pagination|facet-list|"
    r"filter-sidebar|footer-wrapper|mobile-menu|offcanvas|search-suggest)",
    flags=re.IGNORECASE,
)

CARD_HINT_RE = re.compile(
    r"(campaign|kampanya|deal|firsat|offer|promo|coupon|kupon|product-item|"
    r"product-card|productCard|prd-card|listing-item|box-item|card-item|"
    r"grid-item|outlet-item|showcase-item|swiper-slide|splide__slide)",
    flags=re.IGNORECASE,
)

CODE_ATTRS: Tuple[str, ...] = (
    "data-coupon", "data-coupon-code", "data-promo-code", "data-code",
)

BAD_LINK_RE = re.compile(
    r"(javascript:|mailto:|tel:|#$|/giris|/login|/uye-ol|/register|/sepet|/cart|"
    r"/cerez|/cookie|/kvkk|/gizlilik|/mesafeli-satis|/iletisim|/hakkimizda|"
    r"/magazalar|/yardim|/sss|/siparis-takip|/iade|facebook\.com|instagram\.com|"
    r"twitter\.com|x\.com|youtube\.com|tiktok\.com|linkedin\.com)",
    flags=re.IGNORECASE,
)


# =============================================================================
# 2. METİN, TARİH, FİYAT VE KUPON KODU YARDIMCILARI
# =============================================================================
def simdi_tr() -> datetime:
    return datetime.now(TURKIYE_TZ)


def bugun_tr_key() -> str:
    return simdi_tr().strftime("%Y-%m-%d")


def simdi_utc_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def tr_lower(val: Any) -> str:
    s = unicodedata.normalize("NFC", str(val or "")).strip()
    return s.replace("İ", "i").replace("I", "ı").lower().replace("\u0307", "")


def tr_norm(val: Any) -> str:
    s = tr_lower(val)
    cevirme = str.maketrans({
        "ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u",
        "â": "a", "î": "i", "û": "u",
    })
    s = s.translate(cevirme)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return s.strip()


def html_temizle(val: Any) -> str:
    if not val:
        return ""
    s = str(val)
    s = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", s, flags=re.IGNORECASE | re.DOTALL)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def yapisik_metin_duzelt(metin: str) -> str:
    """'7.999 TL%60 İndirimSepette3.199 TL' gibi bitişik fiyatları ayırır."""
    if not metin:
        return ""
    s = str(metin)
    s = re.sub(r"(TL|₺)(?=%|\d|[A-Za-zÇĞİÖŞÜçğıöşü])", r"\1 ", s, flags=re.IGNORECASE)
    s = re.sub(r"([İiIı]ndirim(?:li)?|Sepette|Hediye|Kupon|Fırsat|Firsat)(?=[A-ZÇĞİÖŞÜ]|\d|%)", r"\1 ", s)
    s = re.sub(r"(%\s*\d{1,2})(?=[A-Za-zÇĞİÖŞÜçğıöşü])", r"\1 ", s)
    s = re.sub(r"(\d)(Sepette|İndirim|Indirim|TL|₺)", r"\1 \2", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def tekrarli_metin_temizle(metin: str) -> str:
    """Teknosa / Columbia gibi kartlarda 2-4 kez tekrarlanan başlıkları sadeleştirir."""
    if not metin:
        return ""
    s = re.sub(r"\s+", " ", str(metin)).strip()
    kelimeler = s.split()
    if len(kelimeler) >= 6:
        # Tam iki veya üç kez tekrar eden öbekleri tespit et
        for bolen in (4, 3, 2):
            if len(kelimeler) % bolen == 0:
                parca_boy = len(kelimeler) // bolen
                ilk = kelimeler[:parca_boy]
                if all(kelimeler[i * parca_boy:(i + 1) * parca_boy] == ilk for i in range(1, bolen)):
                    return " ".join(ilk)
        # Yan yana tekrarlanan uzun cümle öbekleri (en az 4 kelime)
        sonuc: List[str] = []
        i = 0
        while i < len(kelimeler):
            tekrar_bulundu = False
            for pencere in range(min(18, len(kelimeler) - i), 3, -1):
                if i + 2 * pencere <= len(kelimeler):
                    a = [tr_norm(k) for k in kelimeler[i:i + pencere]]
                    b = [tr_norm(k) for k in kelimeler[i + pencere:i + 2 * pencere]]
                    if a == b and any(a):
                        sonuc.extend(kelimeler[i:i + pencere])
                        i += 2 * pencere
                        tekrar_bulundu = True
                        break
            if not tekrar_bulundu:
                sonuc.append(kelimeler[i])
                i += 1
        s = " ".join(sonuc)
    return s.strip()


def metin_kirp(val: Any, max_len: int = 200) -> str:
    s = tekrarli_metin_temizle(yapisik_metin_duzelt(html_temizle(val)))
    s = re.sub(r"[\r\n\t]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > max_len:
        s = s[: max_len - 1].rsplit(" ", 1)[0].strip() + "…"
    return s


def guvenli_link(url: Any, base_url: str = "") -> str:
    s = str(url or "").strip()
    if not s or s.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
        return ""
    if base_url:
        try:
            s = urllib.parse.urljoin(base_url, s)
        except Exception:
            return ""
    try:
        p = urllib.parse.urlparse(s)
        if p.scheme not in ("http", "https") or not p.netloc:
            return ""
        temiz_url = urllib.parse.urlunparse((p.scheme, p.netloc, p.path, p.params, p.query, ""))
        return temiz_url[:500]
    except Exception:
        return ""


def turkce_fiyat_cevir(raw: Any) -> Optional[float]:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return round(val, 2) if 1.0 <= val <= 500000.0 else None
    s = str(raw).replace("TL", "").replace("tl", "").replace("₺", "").strip()
    if not s:
        return None
    if re.match(r"^\d{1,3}(?:\.\d{3})*,\d{1,2}$", s):
        s = s.replace(".", "").replace(",", ".")
    elif re.match(r"^\d{1,3}(?:\.\d{3})+$", s):
        s = s.replace(".", "")
    elif re.match(r"^\d+,\d{1,2}$", s):
        s = s.replace(",", ".")
    elif not re.match(r"^\d+(?:\.\d{1,2})?$", s):
        return None
    try:
        val = float(s)
        return round(val, 2) if 1.0 <= val <= 500000.0 else None
    except ValueError:
        return None


def fiyat_ve_indirim_ayikla(metin: str) -> Tuple[Optional[float], Optional[float], Optional[int]]:
    """Metinden (eski_fiyat, yeni_fiyat, indirim_orani) döndürür."""
    if not metin:
        return None, None, None
    temiz = yapisik_metin_duzelt(metin)

    # '%100 organik pamuk' gibi malzeme ifadelerini indirim yüzdesi sanmamak için temizle
    yuzde_metin = re.sub(
        r"%\s*100\s*(?:organik|pamuk\w*|deri|yün|yun|keten|polyester|viskon|ipek|"
        r"orijinal|yerli|doğal|dogal|su\s*geçirmez|geri\s*dönüştürülmüş)",
        " ",
        temiz,
        flags=re.IGNORECASE,
    )

    indirim_orani: Optional[int] = None
    pct_desen = re.compile(
        r"%\s*(\d{1,2})\s*(?:'?(?:y[ae]|e|a)\s*varan)?\s*(?:net\s+|ek\s+|ekstra\s+)?(?:indirim|fırsat|firsat)"
        r"|(?:indirim|sepette|ek|ekstra)\s*%\s*(\d{1,2})\b"
        r"|(?:TL|₺)\s*%\s*(\d{1,2})\b"
        r"|%\s*(\d{1,2})\s*(?:net\b|sepette\b)",
        flags=re.IGNORECASE,
    )
    en_yuksek = 0
    for m in pct_desen.finditer(yuzde_metin):
        ham = next((g for g in m.groups() if g), "")
        if ham:
            sayi = int(ham)
            if 1 <= sayi <= 95 and sayi > en_yuksek:
                en_yuksek = sayi
    if en_yuksek > 0:
        indirim_orani = en_yuksek

    # TL / ₺ fiyatlarını bul (min. sepet eşiklerini ele)
    fiyatlar: List[float] = []
    fiyat_desen = re.compile(
        r"(?<![\d.,])(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?)\s*(?:TL|₺)(?![A-Za-zÇĞİÖŞÜçğıöşü])"
    )
    sonra_yasak = re.compile(
        r"^\s*(?:ve\s*üzeri|ve\s*uzeri|üzeri|uzeri|üzerine|uzerine|indirim|kupon|"
        r"hediye|değerinde|degerinde|puan|iade|cashback|taksit|kargo|bonus|indirimli\s+kupon)",
        flags=re.IGNORECASE,
    )
    once_yasak = re.compile(r"(?:\bmin\.?|\ben\s*az|\bekstra|\btoplamda|\+)\s*$", flags=re.IGNORECASE)

    for m in fiyat_desen.finditer(temiz):
        once = temiz[max(0, m.start() - 18): m.start()]
        sonra = temiz[m.end(): m.end() + 26]
        if sonra_yasak.search(sonra) or once_yasak.search(once):
            continue
        val = turkce_fiyat_cevir(m.group(1))
        if val is not None and val >= 5.0 and val not in fiyatlar:
            fiyatlar.append(val)

    eski_fiyat: Optional[float] = None
    yeni_fiyat: Optional[float] = None
    if len(fiyatlar) >= 2:
        dusuk = min(fiyatlar)
        yuksek = max(fiyatlar)
        if yuksek > dusuk and dusuk >= yuksek * 0.05:
            eski_fiyat = yuksek
            yeni_fiyat = dusuk
        else:
            yeni_fiyat = fiyatlar[0]
    elif len(fiyatlar) == 1:
        yeni_fiyat = fiyatlar[0]

    if indirim_orani is None and eski_fiyat and yeni_fiyat and eski_fiyat > yeni_fiyat:
        hesap = round((1.0 - (yeni_fiyat / eski_fiyat)) * 100)
        if 1 <= hesap <= 95:
            indirim_orani = hesap

    return eski_fiyat, yeni_fiyat, indirim_orani


def _kod_gecerli_mi(aday: str) -> bool:
    if not aday:
        return False
    k = aday.strip().upper()
    if len(k) < 4 or len(k) > 22:
        return False
    if not re.match(r"^[A-Z0-9][A-Z0-9_-]*[A-Z0-9]$", k):
        return False
    if k.isdigit():
        return False
    if k in YASAK_KODLAR:
        return False
    # Salt donanım / model kodu kalıplarını ele (ör. EP5447, RVIR1159E2, G870, S25, 240H, 16GB)
    if re.match(r"^\d+(?:GB|TB|MB|HZ|MS|W|MM|CM|ML|KG|GR|LT|X|K|P|V|A)$", k):
        return False
    if re.match(r"^[A-Z]{1,3}\d{3,}[A-Z0-9]*$", k) and not re.match(r"^(?:KOD|KIS|YAZ|BAHAR|GUZ|VIP|WIN|NEW|SELAM|EK|INDIRIM)\d+$", k):
        return False
    # En az 2 harf içermeli
    if sum(1 for ch in k if "A" <= ch <= "Z") < 2:
        return False
    # Sadece tek karakter tekrarı olmasın
    if len(set(k)) <= 2:
        return False
    return True


def kod_ayikla(metin: str) -> List[str]:
    """'“SELAM200” kupon kodu', 'Kod: BAHAR20' gibi kalıplardan kodları çıkarır."""
    if not metin:
        return []
    temiz = html.unescape(str(metin))
    bulunan: List[str] = []

    def _ekle(raw_kod: str) -> None:
        aday = re.sub(r"[^A-Za-z0-9_-]", "", raw_kod).upper()
        if _kod_gecerli_mi(aday) and aday not in bulunan:
            bulunan.append(aday)

    desenler = [
        # Tırnak içinde kod + kupon/indirim kodu ifadesi: “SELAM200” kupon kodunun
        r'["“”\'‘’`]\s*([A-Za-z0-9_-]{4,22})\s*["“”\'‘’`]\s*(?:kupon|indirim|promosyon|kampanya|hediye)?\s*kod(?:u|unu|unun|la|uyla)?',
        # İfade + tırnak içinde kod: kupon kodu: "SELAM200"
        r'(?:kupon|indirim|promosyon|kampanya|özel|ozel|hediye)?\s*kod(?:u|unu|unuz)?\s*[:\-]?\s*["“”\'‘’`]\s*([A-Za-z0-9_-]{4,22})\s*["“”\'‘’`]',
        # İfade + boşluk/iki nokta + büyük harfli kod: Kod: BAHAR20
        r'(?:kupon|indirim|promosyon|kampanya)\s*kodu?\s*[:\-]\s*([A-Z0-9][A-Z0-9_-]{3,21})',
        r'\bkod\s*[:\-]\s*([A-Z0-9][A-Z0-9_-]{3,21})',
        # Büyük harfli kod + "kodu ile" / "kupon kodu ile"
        r'\b([A-Z][A-Z0-9]{3,20})\s+(?:kupon|indirim)?\s*kodu\s*(?:ile|kullan)',
    ]
    for desen in desenler:
        for m in re.finditer(desen, temiz, flags=re.IGNORECASE):
            ham = m.group(1)
            # "kod: bahar20" gibi durumlarda tamamen küçük harfli sıradan Türkçe kelimeleri ele
            if re.match(r"^[a-zçğıöşü]+$", ham) and not any(ch.isdigit() for ch in ham):
                continue
            # Sadece ASCII harf/rakam içeren kodları kabul et
            if not re.match(r"^[A-Za-z0-9_-]+$", ham):
                continue
            _ekle(ham)
    return bulunan[:3]


def _yil_tahmin_et(ay: int, ref_key: str) -> int:
    try:
        ref = datetime.strptime(ref_key, "%Y-%m-%d")
    except ValueError:
        ref = simdi_tr()
    if ay < ref.month - 6:
        return ref.year + 1
    if ay > ref.month + 6:
        return ref.year - 1
    return ref.year


def _gecerli_tarih_str(yil: int, ay: int, gun: int) -> str:
    if not (2020 <= yil <= 2035 and 1 <= ay <= 12 and 1 <= gun <= 31):
        return ""
    try:
        return datetime(yil, ay, gun).strftime("%Y-%m-%d")
    except ValueError:
        return ""


def son_tarih_ayikla(metin: str, ref_key: str = "") -> str:
    """
    Metinden bitiş tarihini YYYY-MM-DD olarak çıkarır.
    Süresi dolmuş ifadelerde 'EXPIRED', tarih bulunamazsa '' döndürür.
    """
    if not metin:
        return ""
    ref = ref_key if re.match(r"^20\d{2}-\d{2}-\d{2}$", str(ref_key or "")) else bugun_tr_key()
    norm = tr_norm(metin)
    if re.search(r"\b(suresi doldu|sona erdi|kampanya bitti|gecerliligi doldu|artik gecerli degil|son gunu gecti)\b", norm):
        return "EXPIRED"

    alt = tr_lower(metin)
    ay_desen = "|".join(sorted(TURKCE_AYLAR.keys(), key=len, reverse=True))

    # 1) Türkçe tarih aralığı: "1-31 Aralık 2026" veya "01 Aralık - 31 Aralık 2026"
    m = re.search(
        rf"\b\d{{1,2}}\s*[-–]\s*(\d{{1,2}})\s+({ay_desen})\s*(20\d{{2}})?\b",
        alt,
    )
    if m:
        gun = int(m.group(1))
        ay = TURKCE_AYLAR.get(m.group(2), 0)
        yil = int(m.group(3)) if m.group(3) else _yil_tahmin_et(ay, ref)
        sonuc = _gecerli_tarih_str(yil, ay, gun)
        if sonuc:
            return sonuc

    m = re.search(
        rf"\b\d{{1,2}}\s+(?:{ay_desen})\s*(?:20\d{{2}})?\s*[-–]\s*(\d{{1,2}})\s+({ay_desen})\s*(20\d{{2}})?\b",
        alt,
    )
    if m:
        gun = int(m.group(1))
        ay = TURKCE_AYLAR.get(m.group(2), 0)
        yil = int(m.group(3)) if m.group(3) else _yil_tahmin_et(ay, ref)
        sonuc = _gecerli_tarih_str(yil, ay, gun)
        if sonuc:
            return sonuc

    # 2) ISO formatı (bağlamlı ya da yalın)
    iso_eslesmeler = re.findall(r"(?:son\s*gün|son\s*tarih|bitiş|bitis|kadar|geçerli)\D{0,18}(20\d{2})-(\d{1,2})-(\d{1,2})", alt)
    for yil_s, ay_s, gun_s in reversed(iso_eslesmeler):
        sonuc = _gecerli_tarih_str(int(yil_s), int(ay_s), int(gun_s))
        if sonuc:
            return sonuc

    # 3) GG.AA.YYYY veya GG/AA/YYYY
    tr_eslesmeler = re.findall(
        r"\b(\d{1,2})[./](\d{1,2})[./](20\d{2})\b(?:\s*tarihine\s*kadar|\s*23[:.]59|\s*'?(?:a|e)\s*kadar)?",
        alt,
    )
    for gun_s, ay_s, yil_s in reversed(tr_eslesmeler):
        sonuc = _gecerli_tarih_str(int(yil_s), int(ay_s), int(gun_s))
        if sonuc:
            return sonuc

    # 4) "31 Aralık 2026'ya kadar" veya "Son gün 31 Aralık 2026"
    metin_eslesmeler = re.findall(
        rf"\b(\d{{1,2}})\s+({ay_desen})\s*(20\d{{2}})?\b",
        alt,
    )
    for gun_s, ay_s, yil_s in reversed(metin_eslesmeler):
        ay = TURKCE_AYLAR.get(ay_s, 0)
        yil = int(yil_s) if yil_s else _yil_tahmin_et(ay, ref)
        sonuc = _gecerli_tarih_str(yil, ay, int(gun_s))
        if sonuc:
            return sonuc

    # 5) Göreli ifadeler
    if re.search(r"\b(bugun bitiyor|bugun son gun|son gun bugun|bu gece bitiyor)\b", norm):
        return ref
    try:
        ref_dt = datetime.strptime(ref, "%Y-%m-%d")
    except ValueError:
        ref_dt = simdi_tr()
    if re.search(r"\b(yarin bitiyor|yarin son gun)\b", norm):
        return (ref_dt + timedelta(days=1)).strftime("%Y-%m-%d")
    rel = re.search(r"\bson\s+(\d{1,3})\s+gun\b|\b(\d{1,3})\s+gun\s+kaldi\b", norm)
    if rel:
        n = int(rel.group(1) or rel.group(2))
        if 0 <= n <= 365:
            return (ref_dt + timedelta(days=n)).strftime("%Y-%m-%d")

    return ""


def _tarih_obj_coz(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def kayit_suresi_doldu_mu(kayit: Dict[str, Any], bugun_key: str) -> bool:
    if not isinstance(kayit, dict):
        return True
    raw_son = str(kayit.get("son_tarih") or "").strip()
    if raw_son:
        if re.match(r"^20\d{2}-\d{2}-\d{2}$", raw_son):
            return raw_son < bugun_key
        coz = son_tarih_ayikla(raw_son, bugun_key)
        if coz == "EXPIRED":
            return True
        if coz and coz < bugun_key:
            return True

    metin = f"{kayit.get('baslik', '')} {kayit.get('sart', '')}"
    ref_dt = _tarih_obj_coz(kayit.get("tarih") or kayit.get("taranma_zamani"))
    ref_key = ref_dt.strftime("%Y-%m-%d") if ref_dt else bugun_key
    bulunan = son_tarih_ayikla(metin, ref_key)
    if bulunan == "EXPIRED":
        return True
    if bulunan and bulunan < bugun_key:
        return True

    if not raw_son and not bulunan and ref_dt is not None:
        sinir = datetime.now(timezone.utc) - timedelta(days=MAKS_ARSIV_GUN)
        if ref_dt < sinir:
            return True

    return False


def sart_ayikla(metin: str) -> str:
    """Metinden kısa kampanya koşulu (min sepet, adet limiti, ilk alışveriş vb.) çıkarır."""
    if not metin:
        return ""
    temiz = yapisik_metin_duzelt(metin)
    parcalar: List[str] = []

    if re.search(r"ilk\s*(?:alışveriş|alisveris|sipariş|siparis)", temiz, flags=re.IGNORECASE):
        parcalar.append("İlk alışverişe özel")
    m_min = re.search(r"(\d{1,3}(?:\.\d{3})*)\s*(?:TL|₺)\s*ve\s*[üu]zeri", temiz, flags=re.IGNORECASE)
    if m_min:
        parcalar.append(f"Min. {m_min.group(1)} TL")
    m_adet = re.search(r"(\d{1,4})\s*adet\s*ile\s*s[ıi]n[ıi]rl[ıi]", temiz, flags=re.IGNORECASE)
    if m_adet:
        parcalar.append(f"{m_adet.group(1)} adet ile sınırlı")
    if re.search(r"stoklarla\s*s[ıi]n[ıi]rl[ıi]", temiz, flags=re.IGNORECASE) and not m_adet:
        parcalar.append("Stoklarla sınırlı")
    if re.search(r"üyelerine\s*özel|uyelerine\s*ozel|üyelerine\s*sepette", temiz, flags=re.IGNORECASE):
        parcalar.append("Üyelere özel")
    if re.search(r"sepette\s*(?:ek|ekstra|hediye|otomatik)", temiz, flags=re.IGNORECASE):
        parcalar.append("Sepette uygulanır")

    return " • ".join(parcalar[:2])[:140]


def kayit_olustur(
    kaynak: str,
    baslik: str,
    link: str,
    kategori: str,
    tur: str = "kampanya",
    kodlar: Optional[List[str]] = None,
    sart: str = "",
    son_tarih: str = "",
    eski_fiyat: Optional[float] = None,
    yeni_fiyat: Optional[float] = None,
    indirim_orani: Optional[int] = None,
    kayit_zamani: str = "",
) -> Dict[str, Any]:
    temiz_baslik = metin_kirp(baslik, 180)
    zaman = kayit_zamani or simdi_utc_str()
    ef, yf, ir = fiyat_ve_indirim_ayikla(f"{temiz_baslik} {sart}")
    if eski_fiyat is not None and 1.0 <= float(eski_fiyat) <= 500000.0:
        ef = round(float(eski_fiyat), 2)
    if yeni_fiyat is not None and 1.0 <= float(yeni_fiyat) <= 500000.0:
        yf = round(float(yeni_fiyat), 2)
    if ef is not None and yf is not None and ef <= yf:
        ef = None
    if indirim_orani is not None and 1 <= int(indirim_orani) <= 95:
        ir = int(indirim_orani)
    elif ir is None and ef and yf and ef > yf:
        hesap = round((1.0 - (yf / ef)) * 100)
        if 1 <= hesap <= 95:
            ir = hesap

    temiz_kodlar: List[str] = []
    for k in (kodlar or []):
        aday = re.sub(r"[^A-Za-z0-9_-]", "", str(k or "")).upper()
        if _kod_gecerli_mi(aday) and aday not in temiz_kodlar:
            temiz_kodlar.append(aday)

    tur_son = tur
    if temiz_kodlar:
        tur_son = "kupon"

    son_temiz = ""
    if son_tarih and re.match(r"^20\d{2}-\d{2}-\d{2}$", str(son_tarih)):
        son_temiz = str(son_tarih)
    else:
        aday_son = son_tarih_ayikla(f"{temiz_baslik} {sart} {son_tarih}", bugun_tr_key())
        if aday_son and aday_son != "EXPIRED":
            son_temiz = aday_son

    return {
        "kaynak": str(kaynak).strip(),
        "kategori": str(kategori or "pazaryeri").strip(),
        "tur": tur_son,
        "baslik": temiz_baslik,
        "olasi_kodlar": temiz_kodlar[:3],
        "sart": metin_kirp(sart, 140),
        "eski_fiyat": ef,
        "yeni_fiyat": yf,
        "indirim_orani": ir,
        "son_tarih": son_temiz,
        "link": guvenli_link(link),
        "tarih": zaman,
        "taranma_zamani": zaman,
    }


def kayit_zenginlestir(kayit: Dict[str, Any]) -> bool:
    """Eski arşiv kayıtlarına eksik fiyat/indirim/son_tarih alanlarını ekler."""
    degisti = False
    metin = f"{kayit.get('baslik', '')} {kayit.get('sart', '')}"
    ef, yf, ir = fiyat_ve_indirim_ayikla(metin)
    if kayit.get("eski_fiyat") is None and ef is not None:
        kayit["eski_fiyat"] = ef
        degisti = True
    if kayit.get("yeni_fiyat") is None and yf is not None:
        kayit["yeni_fiyat"] = yf
        degisti = True
    if kayit.get("indirim_orani") is None and ir is not None:
        kayit["indirim_orani"] = ir
        degisti = True
    if not kayit.get("son_tarih"):
        ref_dt = _tarih_obj_coz(kayit.get("tarih") or kayit.get("taranma_zamani"))
        ref_key = ref_dt.strftime("%Y-%m-%d") if ref_dt else bugun_tr_key()
        bul = son_tarih_ayikla(metin, ref_key)
        if bul and bul != "EXPIRED":
            kayit["son_tarih"] = bul
            degisti = True
    return degisti


# =============================================================================
# 3. BOT / WAF ENGEL TESPİTİ, HTTP İNDİRİCİ VE PLAYWRIGHT
# =============================================================================
def gorunur_metin_uzunlugu(sayfa_html: str) -> int:
    if not sayfa_html:
        return 0
    return len(html_temizle(sayfa_html))


def _bot_engeli_mi(sayfa_html: str) -> bool:
    """Cloudflare / Akamai / Amazon CAPTCHA / WAF engel sayfası sinyallerini ayırt eder."""
    if not sayfa_html:
        return False
    title_m = re.search(r"<title[^>]*>(.*?)</title>", sayfa_html, flags=re.IGNORECASE | re.DOTALL)
    baslik_alt = tr_lower(html_temizle(title_m.group(1) if title_m else ""))
    if any(k in baslik_alt for k in (
        "just a moment", "bir dakika", "attention required", "access denied",
        "robot check", "security check", "güvenlik doğrulama", "blocked",
        "pardon our interruption", "403 forbidden", "error 403", "bot detection",
    )):
        return True
    gorunur = tr_lower(html_temizle(sayfa_html))
    if len(gorunur) < 1800 and any(k in gorunur for k in (
        "enable javascript and cookies to continue",
        "checking your browser",
        "verify you are human",
        "insan olduğunuzu doğrulayın",
        "enter the characters you see below",
        "sorry, we just need to make sure you're not a robot",
        "access to this page has been denied",
        "olağandışı trafik",
        "cf-chl-bypass",
    )):
        return True
    return False


def _icerik_coz(raw: bytes, headers: Any) -> str:
    encoding = ""
    if headers is not None:
        encoding = str(headers.get("Content-Encoding", "")).lower()
    data = raw
    try:
        if "gzip" in encoding or raw[:2] == b"\x1f\x8b":
            data = gzip.decompress(raw)
        elif "deflate" in encoding:
            try:
                data = zlib.decompress(raw)
            except zlib.error:
                data = zlib.decompress(raw, -zlib.MAX_WBITS)
    except Exception:
        data = raw

    charset = "utf-8"
    if headers is not None:
        ctype = str(headers.get("Content-Type", ""))
        m = re.search(r"charset=([\w\-]+)", ctype, flags=re.IGNORECASE)
        if m:
            charset = m.group(1).strip().lower()
    if charset in ("utf8", "utf-8"):
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            pass
    for enc in (charset, "utf-8", "windows-1254", "iso-8859-9", "latin-1"):
        if not enc:
            continue
        try:
            return data.decode(enc)
        except Exception:
            continue
    return data.decode("utf-8", errors="ignore")


def html_indir(url: str, timeout: int = 22) -> Tuple[str, int, str]:
    """(html, http_status, hata_mesaji) döndürür."""
    son_hata = ""
    son_status = 0
    for deneme in range(2):
        try:
            req = urllib.request.Request(url, headers=HTTP_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                son_status = int(getattr(resp, "status", 200))
                raw = resp.read(5 * 1024 * 1024)
                return _icerik_coz(raw, resp.headers), son_status, ""
        except urllib.error.HTTPError as exc:
            son_status = int(exc.code)
            son_hata = f"HTTP {exc.code}"
            try:
                raw = exc.read(512 * 1024)
                govde = _icerik_coz(raw, exc.headers)
            except Exception:
                govde = ""
            if exc.code in (403, 404, 410):
                return govde, son_status, son_hata
            if deneme == 0 and exc.code in (429, 500, 502, 503, 504):
                time.sleep(2.0)
                continue
            return govde, son_status, son_hata
        except Exception as exc:
            son_hata = str(exc)[:120]
            if deneme == 0:
                time.sleep(1.5)
                continue
    return "", son_status, son_hata


class TarayiciYoneticisi:
    """JS ağırlıklı ve yumuşak korumalı sayfalar için tembel (lazy) Playwright yöneticisi."""

    def __init__(self):
        self._pw = None
        self._browser = None
        self._context = None
        self._kullanilamaz = USE_PLAYWRIGHT == "off"
        self.denenen_urller: Set[str] = set()

    def _baslat(self) -> bool:
        if self._context is not None:
            return True
        if self._kullanilamaz:
            return False
        try:
            from playwright.sync_api import sync_playwright  # type: ignore
        except Exception:
            self._kullanilamaz = True
            print("[i] Playwright yüklü değil; sadece HTTP modunda devam ediliyor.")
            return False

        try:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-blink-features=AutomationControlled",
                ],
            )
            self._context = self._browser.new_context(
                user_agent=HTTP_HEADERS["User-Agent"],
                locale="tr-TR",
                timezone_id="Europe/Istanbul",
                viewport={"width": 1366, "height": 900},
                extra_http_headers={"Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8"},
            )
            self._context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            self._context.route(
                "**/*",
                lambda route: route.abort()
                if route.request.resource_type in ("media", "font")
                else route.continue_(),
            )
            print("[i] Başsız tarayıcı (Playwright) hazır.")
            return True
        except Exception as exc:
            self._kullanilamaz = True
            print(f"[!] Playwright başlatılamadı: {str(exc)[:140]}")
            self.kapat()
            return False

    def html_getir(self, url: str, timeout_ms: int = 35000) -> str:
        if not self._baslat() or self._context is None:
            return ""
        self.denenen_urller.add(url)
        page = None
        try:
            page = self._context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_load_state("networkidle", timeout=9000)
            except Exception:
                pass
            page.wait_for_timeout(1800)
            try:
                page.evaluate("window.scrollTo(0, Math.min(document.body.scrollHeight * 0.45, 2000))")
                page.wait_for_timeout(900)
            except Exception:
                pass
            return page.content() or ""
        except Exception as exc:
            print(f"[!] Playwright sayfa hatası ({url[:60]}): {str(exc)[:120]}")
            return ""
        finally:
            if page is not None:
                try:
                    page.close()
                except Exception:
                    pass

    def kapat(self) -> None:
        for obj, metod in ((self._context, "close"), (self._browser, "close"), (self._pw, "stop")):
            if obj is not None:
                try:
                    getattr(obj, metod)()
                except Exception:
                    pass
        self._context = None
        self._browser = None
        self._pw = None


def sayfa_getir(url: str, kaynak_adi: str, tarayici: Optional[TarayiciYoneticisi] = None) -> Tuple[str, str]:
    """(html, durum_etiketi) döndürür. durum_etiketi: ok | engel | hata."""
    sayfa, status, hata = html_indir(url)
    http_hatasi = bool(hata) or status >= 400
    http_engelli = _bot_engeli_mi(sayfa) or status in (403, 429, 503)
    bos_js_sayfasi = (
        not sayfa
        or http_engelli
        or gorunur_metin_uzunlugu(sayfa) < 350
        or ("enable javascript" in sayfa.lower() and gorunur_metin_uzunlugu(sayfa) < 1000)
    )

    if tarayici is not None and (USE_PLAYWRIGHT == "always" or http_hatasi or bos_js_sayfasi):
        if http_engelli:
            print(f"[!] [{kaynak_adi}] HTTP yanıtında bot/WAF engeli ({status or 'challenge'}); Playwright deneniyor...")
        elif hata:
            print(f"[i] [{kaynak_adi}] HTTP uyarısı ({hata}); Playwright deneniyor...")
        pw_html = tarayici.html_getir(url)
        if pw_html and not _bot_engeli_mi(pw_html) and (
            http_engelli or gorunur_metin_uzunlugu(pw_html) > gorunur_metin_uzunlugu(sayfa)
        ):
            print(f"[i] [{kaynak_adi}] Playwright ile yüklendi.")
            return pw_html, "ok"
        if pw_html and _bot_engeli_mi(pw_html):
            print(f"[!] [{kaynak_adi}] Playwright da bot/WAF/CAPTCHA engeline takıldı (GitHub Actions IP).")
            return "", "engel"

    if http_engelli:
        return sayfa, "engel"
    if not sayfa:
        return "", "hata"
    return sayfa, "ok"


# =============================================================================
# 4. JSON-LD, GÖMÜLÜ JSON VE HTML KART AYRIŞTIRICILARI
# =============================================================================
def _gurultu_kapsayici_mi(tag: str, attr_map: Dict[str, str]) -> bool:
    """Ana içerik kapsayıcısını yanlışlıkla atlamadan çerez/menü/filtre bloklarını ayırt eder."""
    if tag not in ("div", "section", "aside", "header"):
        return False
    id_val = (attr_map.get("id") or "").strip().lower()
    if id_val in ("app", "root", "__next", "main", "main-content", "content", "page"):
        return False
    kimlik = f"{attr_map.get('class', '')} {attr_map.get('id', '')}".lower()
    if not NOISE_CONTAINER_RE.search(kimlik):
        return False
    if re.search(r"\b(?:has|with|no|is|show|hide)-?(?:cookie|cerez|consent|navbar|breadcrumb|topbar|header|pagination)\b", kimlik):
        return False
    return True


class KampanyaKartParser(HTMLParser):
    """Gerçek e-ticaret kampanya/ürün kartlarını ve bağlantıları yakalayan güvenli HTML ayrıştırıcı."""

    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.kartlar: List[Dict[str, Any]] = []
        self._stack: List[Tuple[str, bool]] = []
        self._aktif_kartlar: List[Dict[str, Any]] = []
        self._ignore_stack: List[str] = []
        self._skip_tag: str = ""
        self._skip_depth: int = 0
        self.sayfa_kodlari: List[str] = []
        self._h1_parcalar: List[str] = []
        self._h1_icinde = False
        self._main_parcalar: List[str] = []
        self._main_depth = 0
        self._govde_parcalar: List[str] = []

    def _kart_baslat(self, attr_map: Dict[str, str]) -> Dict[str, Any]:
        href = guvenli_link(attr_map.get("href", ""), self.base_url)
        if href and BAD_LINK_RE.search(href):
            href = ""
        kodlar: List[str] = []
        for ca in CODE_ATTRS:
            val = attr_map.get(ca, "")
            if val and _kod_gecerli_mi(val.upper()):
                kodlar.append(val.upper())
                if val.upper() not in self.sayfa_kodlari:
                    self.sayfa_kodlari.append(val.upper())
        baslik_ipucu = attr_map.get("title") or attr_map.get("aria-label") or ""
        return {
            "metinler": [],
            "ipucu": baslik_ipucu,
            "link": href,
            "linkler": [href] if href else [],
            "kodlar": kodlar,
        }

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if self._skip_tag:
            if t == self._skip_tag and t not in VOID_TAGS:
                self._skip_depth += 1
            return

        if t in IGNORED_TAGS:
            if t not in VOID_TAGS:
                self._ignore_stack.append(t)
            return

        if self._ignore_stack:
            return

        if _gurultu_kapsayici_mi(t, attr_map):
            self._skip_tag = t
            self._skip_depth = 1
            return

        if t in ("main", "article"):
            self._main_depth += 1
        if t == "h1":
            self._h1_icinde = True

        for ca in CODE_ATTRS:
            val = attr_map.get(ca, "").strip().upper()
            if val and _kod_gecerli_mi(val):
                if val not in self.sayfa_kodlari:
                    self.sayfa_kodlari.append(val)
                for krt in self._aktif_kartlar:
                    if val not in krt["kodlar"]:
                        krt["kodlar"].append(val)

        if t == "a":
            href = guvenli_link(attr_map.get("href", ""), self.base_url)
            if href and not BAD_LINK_RE.search(href):
                for krt in self._aktif_kartlar:
                    if href not in krt["linkler"]:
                        krt["linkler"].append(href)
                    if not krt["link"]:
                        krt["link"] = href
            ipucu = attr_map.get("title") or attr_map.get("aria-label") or ""
            if ipucu and self._aktif_kartlar:
                for krt in self._aktif_kartlar:
                    if not krt["ipucu"] or len(ipucu) > len(krt["ipucu"]):
                        krt["ipucu"] = ipucu

        if t == "img":
            alt = attr_map.get("alt", "").strip()
            if alt and len(alt) >= 12 and self._aktif_kartlar:
                krt = self._aktif_kartlar[-1]
                if not krt["ipucu"]:
                    krt["ipucu"] = alt
            return

        if t in VOID_TAGS:
            return

        cls_id = f"{attr_map.get('class', '')} {attr_map.get('id', '')} {attr_map.get('data-testid', '')}"
        kart_adayi = False
        if t == "article":
            kart_adayi = True
        elif t == "li" and len(self._aktif_kartlar) == 0:
            kart_adayi = True
        elif t in ("div", "section"):
            if attr_map.get("data-asin") or attr_map.get("data-product-id") or attr_map.get("data-campaign-id"):
                kart_adayi = True
            elif CARD_HINT_RE.search(cls_id) and not re.search(r"(badge|label|icon|title|price|btn|button|wrap-list|container|wrapper|row|grid)$", attr_map.get("class", "").strip(), flags=re.IGNORECASE):
                if len(self._aktif_kartlar) < 2:
                    kart_adayi = True
        elif t == "a" and len(self._aktif_kartlar) == 0:
            href = attr_map.get("href", "")
            if href and not BAD_LINK_RE.search(href) and re.search(r"(kampanya|firsat|indirim|kupon|outlet|deal)", href, flags=re.IGNORECASE):
                kart_adayi = True

        self._stack.append((t, kart_adayi))
        if kart_adayi:
            self._aktif_kartlar.append(self._kart_baslat(attr_map))

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t == "img" and not self._skip_tag and not self._ignore_stack and self._aktif_kartlar:
            attr_map = {k.lower(): (v or "") for k, v in attrs}
            alt = attr_map.get("alt", "").strip()
            if alt and len(alt) >= 12 and not self._aktif_kartlar[-1]["ipucu"]:
                self._aktif_kartlar[-1]["ipucu"] = alt

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()

        if self._skip_tag:
            if t == self._skip_tag:
                self._skip_depth -= 1
                if self._skip_depth <= 0:
                    self._skip_tag = ""
                    self._skip_depth = 0
            return

        if self._ignore_stack:
            if t in self._ignore_stack:
                while self._ignore_stack:
                    ust = self._ignore_stack.pop()
                    if ust == t:
                        break
            return

        if t == "h1":
            self._h1_icinde = False
        if t in ("main", "article") and self._main_depth > 0:
            self._main_depth -= 1

        if t in VOID_TAGS:
            return

        # Kapanan etiketi yığında bul (bozuk HTML'e dayanıklı)
        eslesme_idx = -1
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == t:
                eslesme_idx = i
                break
        if eslesme_idx == -1:
            return

        while len(self._stack) > eslesme_idx:
            _, kart_mi = self._stack.pop()
            if kart_mi and self._aktif_kartlar:
                krt = self._aktif_kartlar.pop()
                metin = re.sub(r"\s+", " ", " ".join(krt["metinler"])).strip()
                if not metin and krt["ipucu"]:
                    metin = krt["ipucu"]
                if 16 <= len(metin) <= 900:
                    self.kartlar.append({
                        "metin": metin,
                        "ipucu": krt["ipucu"],
                        "link": krt["link"],
                        "kodlar": krt["kodlar"],
                    })

    def handle_data(self, data: str) -> None:
        if self._skip_tag or self._ignore_stack:
            return
        s = re.sub(r"\s+", " ", data).strip()
        if not s:
            return
        if self._h1_icinde and len(self._h1_parcalar) < 20:
            self._h1_parcalar.append(s)
        if self._main_depth > 0 and len(self._main_parcalar) < 1200:
            self._main_parcalar.append(s)
        if len(self._govde_parcalar) < 1800:
            self._govde_parcalar.append(s)
        for krt in self._aktif_kartlar:
            if len(krt["metinler"]) < 80:
                krt["metinler"].append(s)

    def h1_metni(self) -> str:
        return re.sub(r"\s+", " ", " ".join(self._h1_parcalar)).strip()

    def ana_metin(self) -> str:
        kaynak = self._main_parcalar if len(self._main_parcalar) >= 15 else self._govde_parcalar
        return re.sub(r"\s+", " ", " ".join(kaynak)).strip()


def _firsat_metni_mi(metin: str, kodlar: List[str]) -> bool:
    norm = tr_norm(metin)
    if len(norm) < 14:
        return False
    if kodlar:
        return True
    if any(k in norm for k in KAMPANYA_ANAHTARLARI):
        return True
    if re.search(r"%\s*\d{1,2}|\d+(?:[.,]\d+)?\s*(?:tl|₺)", tr_lower(metin)):
        return True
    return False


def json_ld_firsatlari_cikar(
    sayfa_html: str,
    kaynak_adi: str,
    sayfa_url: str,
    kategori: str,
    tur: str,
    bugun_key: str,
) -> List[Dict[str, Any]]:
    sonuclar: List[Dict[str, Any]] = []
    if not sayfa_html:
        return sonuclar

    bloklar = re.findall(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        sayfa_html,
        flags=re.IGNORECASE | re.DOTALL,
    )

    def _yuru(obj: Any, derinlik: int = 0) -> None:
        if derinlik > 6 or len(sonuclar) >= 40:
            return
        if isinstance(obj, list):
            for x in obj:
                _yuru(x, derinlik + 1)
            return
        if not isinstance(obj, dict):
            return

        if "@graph" in obj:
            _yuru(obj["@graph"], derinlik + 1)
        if "itemListElement" in obj:
            _yuru(obj["itemListElement"], derinlik + 1)
        if "item" in obj and isinstance(obj["item"], dict):
            _yuru(obj["item"], derinlik + 1)

        t_raw = obj.get("@type", "")
        tipler = [str(x).lower() for x in t_raw] if isinstance(t_raw, list) else [str(t_raw).lower()]
        if any(t in ("product", "offer", "aggregateoffer", "saleevent", "specialannouncement") for t in tipler):
            ad = metin_kirp(obj.get("name") or obj.get("headline") or "", 160)
            aciklama = metin_kirp(obj.get("description") or "", 200)
            link = guvenli_link(obj.get("url") or sayfa_url, sayfa_url) or sayfa_url
            offers = obj.get("offers")
            offer_obj: Dict[str, Any] = {}
            if isinstance(offers, dict):
                offer_obj = offers
            elif isinstance(offers, list) and offers and isinstance(offers[0], dict):
                offer_obj = offers[0]

            yf = turkce_fiyat_cevir(offer_obj.get("price") or offer_obj.get("lowPrice") or obj.get("price"))
            ef = turkce_fiyat_cevir(offer_obj.get("highPrice"))
            son_t = str(offer_obj.get("priceValidUntil") or obj.get("endDate") or "")[:10]
            if not re.match(r"^20\d{2}-\d{2}-\d{2}$", son_t):
                son_t = son_tarih_ayikla(f"{ad} {aciklama}", bugun_key)

            birlesik = f"{ad} {aciklama}"
            kodlar = kod_ayikla(birlesik)
            if son_t == "EXPIRED" or (son_t and son_t < bugun_key):
                return
            if ad and (_firsat_metni_mi(birlesik, kodlar) or (ef and yf and ef > yf)):
                kayit = kayit_olustur(
                    kaynak=kaynak_adi,
                    baslik=ad,
                    link=link,
                    kategori=kategori,
                    tur=tur,
                    kodlar=kodlar,
                    sart=sart_ayikla(aciklama),
                    son_tarih=son_t if son_t != "EXPIRED" else "",
                    eski_fiyat=ef if (ef and yf and ef > yf) else None,
                    yeni_fiyat=yf,
                )
                if kayit["baslik"] and not kayit_suresi_doldu_mu(kayit, bugun_key):
                    sonuclar.append(kayit)

    for blok in bloklar[:20]:
        ham = blok.strip()
        if not ham:
            continue
        try:
            veri = json.loads(ham)
            _yuru(veri)
        except Exception:
            continue

    return sonuclar


def gomulu_json_firsatlari_cikar(
    sayfa_html: str,
    kaynak_adi: str,
    sayfa_url: str,
    kategori: str,
    tur: str,
    bugun_key: str,
) -> List[Dict[str, Any]]:
    """Next.js __NEXT_DATA__ ve React __INITIAL_STATE__ içindeki kampanya/ürün nesnelerini tarar."""
    sonuclar: List[Dict[str, Any]] = []
    if not sayfa_html:
        return sonuclar

    kaynak_bloklar: List[str] = []
    next_m = re.search(
        r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
        sayfa_html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if next_m:
        kaynak_bloklar.append(next_m.group(1).strip())

    for deg in (r"__INITIAL_STATE__", r"__PRELOADED_STATE__"):
        st_m = re.search(
            rf"window\.{deg}\s*=\s*(\{{.*?\}})\s*;\s*</script>",
            sayfa_html,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if st_m:
            kaynak_bloklar.append(st_m.group(1).strip())

    def _tara(obj: Any, derinlik: int = 0) -> None:
        if derinlik > 8 or len(sonuclar) >= 35:
            return
        if isinstance(obj, list):
            for el in obj[:80]:
                _tara(el, derinlik + 1)
            return
        if not isinstance(obj, dict):
            return

        baslik_ham = obj.get("title") or obj.get("name") or obj.get("campaignName") or obj.get("headline") or ""
        if isinstance(baslik_ham, str) and 12 <= len(baslik_ham.strip()) <= 180:
            desc_ham = str(obj.get("description") or obj.get("shortDescription") or obj.get("subtitle") or "")
            kod_ham = str(obj.get("couponCode") or obj.get("promoCode") or obj.get("code") or "")
            kodlar = [_kod for _kod in [kod_ham.strip().upper()] if _kod_gecerli_mi(_kod)]
            if not kodlar:
                kodlar = kod_ayikla(f"{baslik_ham} {desc_ham}")

            ef = turkce_fiyat_cevir(obj.get("oldPrice") or obj.get("originalPrice") or obj.get("listPrice") or obj.get("strikePrice"))
            yf = turkce_fiyat_cevir(obj.get("discountedPrice") or obj.get("salePrice") or obj.get("price") or obj.get("finalPrice"))
            ir_ham = obj.get("discountRate") or obj.get("discountPercentage")
            ir: Optional[int] = None
            if isinstance(ir_ham, (int, float)) and 1 <= int(ir_ham) <= 95:
                ir = int(ir_ham)

            son_ham = str(obj.get("endDate") or obj.get("expireDate") or obj.get("validUntil") or "")
            son_t = son_ham[:10] if re.match(r"^20\d{2}-\d{2}-\d{2}", son_ham) else son_tarih_ayikla(f"{baslik_ham} {desc_ham}", bugun_key)
            url_ham = obj.get("url") or obj.get("link") or obj.get("slug") or obj.get("campaignUrl") or ""
            link = guvenli_link(url_ham, sayfa_url) if url_ham else sayfa_url

            ilgili = bool(kodlar) or (ef and yf and ef > yf) or bool(ir)
            if not ilgili and re.search(r"indirim|kupon|kampanya|firsat|outlet|hediye|sepette", tr_norm(f"{baslik_ham} {desc_ham}")):
                if desc_ham or url_ham:
                    ilgili = True

            if ilgili and son_t != "EXPIRED" and not (son_t and son_t < bugun_key):
                kayit = kayit_olustur(
                    kaynak=kaynak_adi,
                    baslik=baslik_ham,
                    link=link or sayfa_url,
                    kategori=kategori,
                    tur=tur,
                    kodlar=kodlar,
                    sart=sart_ayikla(desc_ham),
                    son_tarih=son_t if son_t != "EXPIRED" else "",
                    eski_fiyat=ef,
                    yeni_fiyat=yf,
                    indirim_orani=ir,
                )
                if kayit["baslik"] and not kayit_suresi_doldu_mu(kayit, bugun_key):
                    sonuclar.append(kayit)
                    return

        for _, v in list(obj.items())[:35]:
            if isinstance(v, (dict, list)):
                _tara(v, derinlik + 1)

    for ham in kaynak_bloklar:
        if len(ham) > 2_500_000:
            continue
        try:
            veri = json.loads(ham)
            _tara(veri)
        except Exception:
            continue

    return sonuclar


def kartlardan_firsat_olustur(
    sayfa_html: str,
    kaynak_adi: str,
    sayfa_url: str,
    kategori: str,
    tur: str,
    sayfa_tipi: str,
    bugun_key: str,
) -> Tuple[List[Dict[str, Any]], int]:
    """HTML kart/detay ayrıştırması yapar; (aktif_firsatlar, elenen_eski_sayisi) döndürür."""
    parser = KampanyaKartParser(sayfa_url)
    try:
        parser.feed(sayfa_html)
        parser.close()
    except Exception:
        pass

    sonuclar: List[Dict[str, Any]] = []
    elenen_eski = 0

    if sayfa_tipi == "detay":
        h1 = metin_kirp(parser.h1_metni(), 160)
        ana = parser.ana_metin()
        if not ana:
            ana = html_temizle(sayfa_html)
        if not h1:
            t_m = re.search(r"<title[^>]*>(.*?)</title>", sayfa_html, flags=re.IGNORECASE | re.DOTALL)
            if t_m:
                h1 = metin_kirp(t_m.group(1), 160)
        # Uzun detay metnini başlık civarından kes
        if h1 and h1[:20] in ana:
            bas_idx = ana.find(h1[:20])
            kesit = ana[bas_idx: bas_idx + 1800]
        else:
            kesit = ana[:2200]

        kodlar = list(parser.sayfa_kodlari)
        for k in kod_ayikla(f"{h1} {kesit}"):
            if k not in kodlar:
                kodlar.append(k)

        son_t = son_tarih_ayikla(f"{h1} {kesit}", bugun_key)
        if son_t == "EXPIRED" or (son_t and son_t < bugun_key):
            return [], 1
        if h1 and _firsat_metni_mi(f"{h1} {kesit}", kodlar):
            kayit = kayit_olustur(
                kaynak=kaynak_adi,
                baslik=h1,
                link=sayfa_url,
                kategori=kategori,
                tur=tur,
                kodlar=kodlar,
                sart=sart_ayikla(kesit),
                son_tarih=son_t,
            )
            sonuclar.append(kayit)
        return sonuclar, elenen_eski

    # Liste sayfası: toplanan kartlardan anlamlı indirimleri süz
    for krt in parser.kartlar:
        ham_metin = tekrarli_metin_temizle(yapisik_metin_duzelt(krt["metin"]))
        ipucu = tekrarli_metin_temizle(yapisik_metin_duzelt(krt.get("ipucu", "")))
        birlesik = f"{ipucu} {ham_metin}".strip() if ipucu and ipucu[:20] not in ham_metin else ham_metin

        if re.search(r"çerezleri\s*yönet|tümünü\s*kabul\s*et|cookie\s*policy|kvkk\s*aydınlatma", birlesik, flags=re.IGNORECASE):
            continue
        if len(birlesik) < 16:
            continue

        kodlar = list(krt.get("kodlar") or [])
        for k in kod_ayikla(birlesik):
            if k not in kodlar:
                kodlar.append(k)

        if not _firsat_metni_mi(birlesik, kodlar):
            continue

        son_t = son_tarih_ayikla(birlesik, bugun_key)
        if son_t == "EXPIRED" or (son_t and son_t < bugun_key):
            elenen_eski += 1
            continue

        # Başlık için gürültü kelimelerini temizle
        baslik = ipucu if 14 <= len(ipucu) <= 150 else ham_metin
        baslik = re.sub(r"\b(Ürünleri Gör|Kampanya Koşulları|Hemen İncele|Hemen Keşfet|Alışverişe Başla|Fırsatları Yakala|Sepete Ekle)\b", " ", baslik, flags=re.IGNORECASE)
        baslik = metin_kirp(baslik, 165)
        if len(baslik) < 14:
            continue

        link = krt.get("link") or sayfa_url
        ef, yf, ir = fiyat_ve_indirim_ayikla(birlesik)
        kayit = kayit_olustur(
            kaynak=kaynak_adi,
            baslik=baslik,
            link=link,
            kategori=kategori,
            tur=tur,
            kodlar=kodlar,
            sart=sart_ayikla(birlesik),
            son_tarih=son_t,
            eski_fiyat=ef,
            yeni_fiyat=yf,
            indirim_orani=ir,
        )
        if not kayit_suresi_doldu_mu(kayit, bugun_key):
            sonuclar.append(kayit)
        if len(sonuclar) >= 45:
            break

    return sonuclar, elenen_eski


# =============================================================================
# 5. TEKİLLEŞTİRME (JACCARD BENZERLİK & LİNK)
# =============================================================================
def _jaccard_benzerlik(a: str, b: str) -> float:
    sa = {w for w in tr_norm(a).split() if len(w) >= 2}
    sb = {w for w in tr_norm(b).split() if len(w) >= 2}
    if not sa or not sb:
        return 0.0
    kesisim = len(sa & sb)
    birlesim = len(sa | sb)
    return kesisim / birlesim if birlesim else 0.0


def _kayit_kalite_puani(k: Dict[str, Any]) -> int:
    puan = 0
    if k.get("olasi_kodlar"):
        puan += 10
    if k.get("son_tarih"):
        puan += 5
    if k.get("eski_fiyat") and k.get("yeni_fiyat"):
        puan += 4
    if k.get("indirim_orani"):
        puan += 3
    if k.get("sart"):
        puan += 2
    if k.get("link"):
        puan += 1
    return puan


def tekillestir(kayitlar: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    benzersiz: List[Dict[str, Any]] = []
    for aday in kayitlar:
        if not isinstance(aday, dict):
            continue
        baslik = str(aday.get("baslik") or "").strip()
        if len(baslik) < 8:
            continue
        kaynak_norm = tr_norm(aday.get("kaynak", ""))
        link = str(aday.get("link") or "").strip().rstrip("/")

        eslesti_idx = -1
        for i, mevcut in enumerate(benzersiz):
            if tr_norm(mevcut.get("kaynak", "")) != kaynak_norm:
                continue
            m_link = str(mevcut.get("link") or "").strip().rstrip("/")
            if link and m_link and link == m_link and _jaccard_benzerlik(baslik, mevcut.get("baslik", "")) >= 0.45:
                eslesti_idx = i
                break
            if _jaccard_benzerlik(baslik, mevcut.get("baslik", "")) >= 0.78:
                eslesti_idx = i
                break

        if eslesti_idx == -1:
            benzersiz.append(aday)
        else:
            if _kayit_kalite_puani(aday) > _kayit_kalite_puani(benzersiz[eslesti_idx]):
                benzersiz[eslesti_idx] = aday

    return benzersiz


# =============================================================================
# 6. OPSİYONEL YAPAY ZEKA (AI) KATMANI (Anahtar yoksa otomatik atlanır)
# =============================================================================
def aktif_ai_saglayicisi() -> str:
    if GEMINI_API_KEY:
        return "gemini"
    if AI_API_KEY:
        return "openai"
    return ""


def json_blok_ayikla(metin: str) -> Any:
    if not metin:
        return None
    temiz = str(metin).strip()
    temiz = re.sub(r"^```(?:json)?\s*", "", temiz, flags=re.IGNORECASE)
    temiz = re.sub(r"\s*```$", "", temiz)
    try:
        return json.loads(temiz)
    except json.JSONDecodeError:
        pass
    for ac, kap in (("[", "]"), ("{", "}")):
        i = temiz.find(ac)
        j = temiz.rfind(kap)
        if i != -1 and j > i:
            try:
                return json.loads(temiz[i: j + 1])
            except json.JSONDecodeError:
                continue
    return None


def _ai_istek_gonder(prompt: str, system_prompt: str) -> str:
    saglayici = aktif_ai_saglayicisi()
    if not saglayici:
        return ""

    if saglayici == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={urllib.parse.quote(GEMINI_API_KEY)}"
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 8192,
                "responseMimeType": "application/json",
            },
        }
        headers = {"Content-Type": "application/json"}
    else:
        url = f"{AI_BASE_URL}/chat/completions"
        payload = {
            "model": AI_MODEL,
            "temperature": 0.1,
            "max_tokens": 4096,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {AI_API_KEY}",
        }

    govde = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    for deneme in range(2):
        try:
            req = urllib.request.Request(url, data=govde, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                if saglayici == "gemini":
                    parcalar = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                    return "".join(str(p.get("text", "")) for p in parcalar)
                return str(data.get("choices", [{}])[0].get("message", {}).get("content", ""))
        except urllib.error.HTTPError as exc:
            if deneme == 0 and exc.code in (429, 500, 502, 503, 504):
                time.sleep(2.5)
                continue
            print(f"[!] AI API hatası ({saglayici}): HTTP {exc.code}")
            return ""
        except Exception as exc:
            print(f"[!] AI istek hatası ({saglayici}): {str(exc)[:120]}")
            return ""
    return ""


def ai_sayfadan_firsatlari_cikar(
    sayfa_html: str,
    kaynak_adi: str,
    sayfa_url: str,
    kategori: str,
    sayfa_tipi: str,
    tur: str,
) -> Optional[List[Dict[str, Any]]]:
    if not aktif_ai_saglayicisi():
        return None
    metin = yapisik_metin_duzelt(html_temizle(sayfa_html))[:24000]
    if len(metin) < 120:
        return None

    bugun = bugun_tr_key()
    system_prompt = (
        "Sen bir Türkiye e-ticaret kampanya çıkarıcısısın. "
        "Yalnızca verilen metinde gerçekten var olan, süresi geçmemiş fırsatları çıkar. "
        "Asla kupon kodu, fiyat veya tarih uydurma. Çıktı sadece geçerli JSON dizisi olmalı."
    )
    prompt = (
        f"Bugünün tarihi: {bugun}\n"
        f"Kaynak: {kaynak_adi} | Kategori: {kategori} | Sayfa tipi: {sayfa_tipi}\n"
        "Aşağıdaki metinden en fazla 15 aktif kampanya/indirim fırsatını şu JSON şemasıyla çıkar:\n"
        '[{"baslik": "...", "olasi_kodlar": ["..."], "sart": "...", '
        '"eski_fiyat": null, "yeni_fiyat": null, "indirim_orani": null, "son_tarih": "YYYY-MM-DD veya boş"}]\n'
        f"METİN:\n{metin}"
    )

    yanit = _ai_istek_gonder(prompt, system_prompt)
    veri = json_blok_ayikla(yanit)
    if not isinstance(veri, list):
        return None

    metin_ust = metin.upper()
    sonuclar: List[Dict[str, Any]] = []
    for raw in veri[:20]:
        if not isinstance(raw, dict):
            continue
        baslik = str(raw.get("baslik") or "").strip()
        if len(baslik) < 10:
            continue
        # Halüsinasyon önleme: AI'ın döndürdüğü kod gerçekten metinde geçmeli
        dogrulanmis_kodlar = [
            str(k).strip().upper()
            for k in (raw.get("olasi_kodlar") or [])
            if isinstance(k, str) and _kod_gecerli_mi(k) and k.strip().upper() in metin_ust
        ]
        son_t = str(raw.get("son_tarih") or "").strip()
        if not re.match(r"^20\d{2}-\d{2}-\d{2}$", son_t):
            son_t = ""
        kayit = kayit_olustur(
            kaynak=kaynak_adi,
            baslik=baslik,
            link=sayfa_url,
            kategori=kategori,
            tur=tur,
            kodlar=dogrulanmis_kodlar,
            sart=str(raw.get("sart") or ""),
            son_tarih=son_t,
            eski_fiyat=turkce_fiyat_cevir(raw.get("eski_fiyat")),
            yeni_fiyat=turkce_fiyat_cevir(raw.get("yeni_fiyat")),
            indirim_orani=int(raw["indirim_orani"]) if isinstance(raw.get("indirim_orani"), (int, float)) else None,
        )
        if not kayit_suresi_doldu_mu(kayit, bugun):
            sonuclar.append(kayit)
    return sonuclar


def ai_editor_ile_iyilestir(kayitlar: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """AI tanımlıysa fırsat başlıklarını sadeleştirir, geçersizleri eler; tanımlı değilse olduğu gibi döner."""
    if not aktif_ai_saglayicisi() or not kayitlar:
        return kayitlar

    bugun = bugun_tr_key()
    temiz_sonuc: List[Dict[str, Any]] = []
    elenenler: List[Dict[str, Any]] = []

    system_prompt = (
        "Sen bir kampanya editörüsün. Alakasız, reklam, menü parçası veya süresi dolmuş "
        "kayıtları gecerli: false olarak işaretle. Geçerli kayıtların başlığını sade Türkçe yaz. "
        "Çıktı yalnızca JSON dizisi olmalı."
    )

    for i in range(0, len(kayitlar), 20):
        paket = kayitlar[i: i + 20]
        girdi = [
            {
                "idx": idx,
                "kaynak": k.get("kaynak", ""),
                "baslik": k.get("baslik", ""),
                "kodlar": k.get("olasi_kodlar", []),
                "sart": k.get("sart", ""),
                "son_tarih": k.get("son_tarih", ""),
            }
            for idx, k in enumerate(paket)
        ]
        prompt = (
            f"Bugünün tarihi: {bugun}\n"
            "Her kayıt için şu JSON çıktısını üret:\n"
            '[{"idx": 0, "gecerli": true, "baslik": "...", "sart": "...", "sebep": ""}]\n'
            f"KAYITLAR:\n{json.dumps(girdi, ensure_ascii=False)}"
        )
        yanit = _ai_istek_gonder(prompt, system_prompt)
        veri = json_blok_ayikla(yanit)
        if not isinstance(veri, list):
            temiz_sonuc.extend(paket)
            continue

        harita: Dict[int, Dict[str, Any]] = {}
        for item in veri:
            if isinstance(item, dict) and isinstance(item.get("idx"), int):
                harita[item["idx"]] = item

        for idx, orijinal in enumerate(paket):
            duzeltme = harita.get(idx)
            if not duzeltme:
                temiz_sonuc.append(orijinal)
                continue
            if duzeltme.get("gecerli") is False:
                elenenler.append({
                    "kaynak": orijinal.get("kaynak", ""),
                    "baslik": orijinal.get("baslik", ""),
                    "sebep": str(duzeltme.get("sebep") or "AI tarafından elendi"),
                    "tarih": simdi_utc_str(),
                })
                continue
            yeni = dict(orijinal)
            if duzeltme.get("baslik"):
                yeni["baslik"] = metin_kirp(duzeltme["baslik"], 180)
            if duzeltme.get("sart"):
                yeni["sart"] = metin_kirp(duzeltme["sart"], 140)
            temiz_sonuc.append(yeni)

    if elenenler:
        eski_elenen = json_yukle(ELENENLER_DOSYASI)
        atomik_json_kaydet(ELENENLER_DOSYASI, (elenenler + eski_elenen)[:MAX_ELENEN])

    return temiz_sonuc


# =============================================================================
# 7. DOSYA İŞLEMLERİ, TEMİZLİK VE TELEGRAM ÖZETİ
# =============================================================================
def json_yukle(dosya_yolu: str) -> List[Dict[str, Any]]:
    if not os.path.exists(dosya_yolu):
        return []
    try:
        with open(dosya_yolu, "r", encoding="utf-8") as f:
            veri = json.load(f)
        if isinstance(veri, list):
            return [x for x in veri if isinstance(x, dict)]
    except Exception as exc:
        print(f"[!] {dosya_yolu} okunamadı: {exc}")
    return []


def atomik_json_kaydet(dosya_yolu: str, veri: List[Dict[str, Any]]) -> None:
    dizin = os.path.dirname(os.path.abspath(dosya_yolu)) or "."
    fd, tmp_yol = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=dizin)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(veri, f, ensure_ascii=False, indent=2)
        os.replace(tmp_yol, dosya_yolu)
    except Exception:
        try:
            os.unlink(tmp_yol)
        except OSError:
            pass
        raise


def suresi_dolanlari_temizle(dosya_yolu: str, bugun_key: str) -> Tuple[int, int]:
    """(silinen_sayisi, kalan_sayisi) döndürür."""
    if not os.path.exists(dosya_yolu):
        return 0, 0
    liste = json_yukle(dosya_yolu)
    kalan: List[Dict[str, Any]] = []
    silinen = 0
    degisti = False
    for kayit in liste:
        if kayit_suresi_doldu_mu(kayit, bugun_key):
            silinen += 1
            degisti = True
        else:
            if kayit_zenginlestir(kayit):
                degisti = True
            kalan.append(kayit)
    if degisti:
        atomik_json_kaydet(dosya_yolu, kalan)
    return silinen, len(kalan)


def arsiv_ile_birlestir(
    eski_liste: List[Dict[str, Any]],
    yeni_liste: List[Dict[str, Any]],
    bugun_key: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(birlesik_aktif_liste, gercekten_yeni_eklenenler) döndürür."""
    aktif_eski = [k for k in eski_liste if not kayit_suresi_doldu_mu(k, bugun_key)]
    for k in aktif_eski:
        kayit_zenginlestir(k)

    # Yeni taranan kaynakların güncel kaydı varsa arşivdeki eski sürümünü güncelle
    taranan_anahtarlar: Set[Tuple[str, str]] = set()
    gercekten_yeni: List[Dict[str, Any]] = []

    for yeni in yeni_liste:
        if kayit_suresi_doldu_mu(yeni, bugun_key):
            continue
        k_norm = tr_norm(yeni.get("kaynak", ""))
        b_norm = tr_norm(yeni.get("baslik", ""))
        eslesti = False
        for eski in aktif_eski:
            if tr_norm(eski.get("kaynak", "")) == k_norm:
                if b_norm == tr_norm(eski.get("baslik", "")) or _jaccard_benzerlik(b_norm, eski.get("baslik", "")) >= 0.78:
                    eslesti = True
                    # Orijinal eklenme zamanını koru, eksik fiyat/kod/tarihi tamamla
                    if eski.get("tarih"):
                        yeni["tarih"] = eski["tarih"]
                    if not yeni.get("olasi_kodlar") and eski.get("olasi_kodlar"):
                        yeni["olasi_kodlar"] = eski["olasi_kodlar"]
                    if not yeni.get("son_tarih") and eski.get("son_tarih"):
                        yeni["son_tarih"] = eski["son_tarih"]
                    break
        if not eslesti and (k_norm, b_norm) not in taranan_anahtarlar:
            taranan_anahtarlar.add((k_norm, b_norm))
            gercekten_yeni.append(yeni)

    birlesik = tekillestir(yeni_liste + aktif_eski)
    birlesik = [k for k in birlesik if not kayit_suresi_doldu_mu(k, bugun_key)]
    birlesik.sort(
        key=lambda x: (_tarih_obj_coz(x.get("tarih") or x.get("taranma_zamani")) or datetime(2000, 1, 1, tzinfo=timezone.utc)),
        reverse=True,
    )
    return birlesik[:MAX_KAYIT], gercekten_yeni


def _tg_kacis(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def telegram_ozet_gonder(toplam_aktif: int, yeni_kayitlar: List[Dict[str, Any]]) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    if not yeni_kayitlar and not TELEGRAM_BOS_OZET:
        print("[i] Telegram: Yeni fırsat olmadığı için özet mesajı atlandı.")
        return

    tarih_str = simdi_tr().strftime("%d.%m.%Y")
    kodlular = [k for k in yeni_kayitlar if k.get("olasi_kodlar")]
    kodsuz_yuksek = sorted(
        [k for k in yeni_kayitlar if not k.get("olasi_kodlar")],
        key=lambda x: int(x.get("indirim_orani") or 0),
        reverse=True,
    )

    satirlar = [
        f"<b>🛍️ FırsatRadar Günlük Özet ({tarih_str})</b>",
        f"• Toplam aktif: <b>{toplam_aktif}</b> | Yeni: <b>{len(yeni_kayitlar)}</b> | Kodlu: <b>{len(kodlular)}</b>",
    ]

    if kodlular:
        satirlar.append("\n<b>🎟️ Yeni Kupon Kodları</b>")
        for k in kodlular[:8]:
            kod = _tg_kacis(k["olasi_kodlar"][0])
            kaynak = _tg_kacis(k.get("kaynak", ""))
            baslik = _tg_kacis(metin_kirp(k.get("baslik", ""), 90))
            oran = f" (-%{k['indirim_orani']})" if k.get("indirim_orani") else ""
            link = guvenli_link(k.get("link", ""))
            bag = f' • <a href="{_tg_kacis(link)}">Git</a>' if link else ""
            satirlar.append(f"• <b>{kaynak}</b>{oran}: {baslik}\n  Kod: <code>{kod}</code>{bag}")

    if kodsuz_yuksek:
        satirlar.append("\n<b>🔥 En Yüksek Yeni İndirimler</b>")
        for k in kodsuz_yuksek[:5]:
            kaynak = _tg_kacis(k.get("kaynak", ""))
            baslik = _tg_kacis(metin_kirp(k.get("baslik", ""), 90))
            oran = f" (-%{k['indirim_orani']})" if k.get("indirim_orani") else ""
            fiyat_not = ""
            if k.get("eski_fiyat") and k.get("yeni_fiyat"):
                fiyat_not = f" ({k['eski_fiyat']:.0f} TL → {k['yeni_fiyat']:.0f} TL)"
            link = guvenli_link(k.get("link", ""))
            bag = f' • <a href="{_tg_kacis(link)}">Git</a>' if link else ""
            satirlar.append(f"• <b>{kaynak}</b>{oran}: {baslik}{fiyat_not}{bag}")

    mesaj = "\n".join(satirlar)[:3950]
    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": mesaj,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        req = urllib.request.Request(
            api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            if getattr(resp, "status", 200) == 200:
                print("[✓] Telegram günlük özeti gönderildi.")
    except Exception as exc:
        print(f"[!] Telegram özeti gönderilemedi: {str(exc)[:140]}")


# =============================================================================
# 8. TEK SİTE TARAYICI VE ANA AKIŞ
# =============================================================================
def web_sitesi_tara(
    hedef: Dict[str, str],
    tarayici: Optional[TarayiciYoneticisi],
    bugun_key: str,
) -> Tuple[List[Dict[str, Any]], str]:
    """(firsatlar, durum) döndürür. durum: ok | engel | bos | hata."""
    kaynak_adi = hedef["kaynak"]
    url = hedef["url"]
    kategori = hedef.get("kategori", "pazaryeri")
    sayfa_tipi = hedef.get("sayfa_tipi", "liste")
    tur = hedef.get("tur", "kampanya")

    sayfa, durum = sayfa_getir(url, kaynak_adi, tarayici)
    if durum == "engel":
        print(f"[!] [{kaynak_adi}] Bot/WAF/CAPTCHA engeli döndürdü.")
        return [], "engel"
    if not sayfa:
        print(f"[!] [{kaynak_adi}] Sayfa indirilemedi.")
        return [], "hata"

    def _klasik_ayristir(html_metin: str) -> Tuple[List[Dict[str, Any]], int]:
        ld = json_ld_firsatlari_cikar(html_metin, kaynak_adi, url, kategori, tur, bugun_key)
        gj = gomulu_json_firsatlari_cikar(html_metin, kaynak_adi, url, kategori, tur, bugun_key)
        kt, elenen = kartlardan_firsat_olustur(html_metin, kaynak_adi, url, kategori, tur, sayfa_tipi, bugun_key)
        return tekillestir(ld + gj + kt), elenen

    min_beklenen = 1 if sayfa_tipi == "detay" else 2
    pw_denendi = tarayici is not None and url in tarayici.denenen_urller
    sonuclar: List[Dict[str, Any]] = []
    elenen_eski = 0

    ai_sonuc = ai_sayfadan_firsatlari_cikar(sayfa, kaynak_adi, url, kategori, sayfa_tipi, tur)
    if ai_sonuc is not None and len(ai_sonuc) >= min_beklenen:
        sonuclar = ai_sonuc
    else:
        sonuclar, elenen_eski = _klasik_ayristir(sayfa)
        if ai_sonuc and len(ai_sonuc) > len(sonuclar):
            sonuclar = tekillestir(ai_sonuc + sonuclar)

    if len(sonuclar) < min_beklenen and tarayici is not None and USE_PLAYWRIGHT == "auto" and not pw_denendi:
        pw_html = tarayici.html_getir(url)
        if pw_html and pw_html != sayfa:
            if _bot_engeli_mi(pw_html):
                print(f"[!] [{kaynak_adi}] Playwright yanıtı da bot/WAF/CAPTCHA engeli içeriyor.")
                if not sonuclar:
                    return [], "engel"
            else:
                ai_pw = ai_sayfadan_firsatlari_cikar(pw_html, kaynak_adi, url, kategori, sayfa_tipi, tur)
                if ai_pw is not None and len(ai_pw) >= min_beklenen:
                    sonuclar = ai_pw
                else:
                    pw_sonuc, pw_elenen = _klasik_ayristir(pw_html)
                    if ai_pw and len(ai_pw) > len(pw_sonuc):
                        pw_sonuc = tekillestir(ai_pw + pw_sonuc)
                    if len(pw_sonuc) > len(sonuclar):
                        sonuclar = pw_sonuc
                        elenen_eski = pw_elenen

    if not sonuclar:
        print(
            f"[i] [{kaynak_adi}] HTML uzunluğu: {len(sayfa)} | "
            f"Görünür metin: {gorunur_metin_uzunlugu(sayfa)} karakter (kart/şema bulunamadı)."
        )
        return [], "bos"

    print(f"[+] [{kaynak_adi}]: {len(sonuclar)} aktif fırsat (eski/bitmiş elenen: {elenen_eski})")
    return sonuclar, "ok"


def main() -> None:
    parser = argparse.ArgumentParser(description="İndirim Avcısı Seçili 12 Site Botu")
    parser.add_argument("--temizle", action="store_true", help="Yalnızca süresi dolan kayıtları temizle")
    parser.add_argument("--test", action="store_true", help="Kaydetmeden ve Telegram atmadan test et")
    parser.add_argument("--site", type=str, default="", help="Sadece adı eşleşen siteleri tara")
    args = parser.parse_args()

    bugun_key = bugun_tr_key()
    print(f"=== İndirim Avcısı v4.3 ({simdi_tr().strftime('%d.%m.%Y %H:%M')} TSİ) ===")

    # 1) Sadece gece 00:00 TSİ temizlik modu
    if args.temizle:
        s1, k1 = suresi_dolanlari_temizle(CIKTI_DOSYASI, bugun_key)
        s2, k2 = suresi_dolanlari_temizle(TOPLULUK_DOSYASI, bugun_key)
        if not os.path.exists(CIKTI_DOSYASI):
            atomik_json_kaydet(CIKTI_DOSYASI, [])
        print(f"[✓] Temizlik tamam: {CIKTI_DOSYASI} (-{s1}, kalan {k1}) | {TOPLULUK_DOSYASI} (-{s2}, kalan {k2})")
        return

    # 2) AI durum bilgisi
    ai_saglayici = aktif_ai_saglayicisi()
    if ai_saglayici:
        print(f"[i] AI Tarayıcı aktif ({ai_saglayici}).")
    else:
        print("[i] AI API anahtarı tanımlı değil; doğrudan HTML/Regex modunda çalışıyor.")

    # 3) Hedef siteleri belirle
    filtre = tr_norm(args.site)
    hedefler = [s for s in WEB_SITELERI if not filtre or filtre in tr_norm(s["kaynak"]) or filtre in tr_norm(s["url"])]
    if not hedefler:
        print(f"[!] '{args.site}' ile eşleşen site bulunamadı.")
        return

    tarayici = TarayiciYoneticisi() if USE_PLAYWRIGHT != "off" else None
    tum_bulunanlar: List[Dict[str, Any]] = []
    ozet: List[Tuple[str, str, int]] = []

    try:
        for hedef in hedefler:
            ad = hedef["kaynak"]
            try:
                sonuc, durum = web_sitesi_tara(hedef, tarayici, bugun_key)
                tum_bulunanlar.extend(sonuc)
                ozet.append((ad, durum.upper(), len(sonuc)))
            except Exception as exc:
                print(f"[!] [{ad}] Beklenmeyen hata: {str(exc)[:160]}")
                ozet.append((ad, "HATA", 0))
    finally:
        if tarayici is not None:
            tarayici.kapat()

    tum_bulunanlar = tekillestir(tum_bulunanlar)
    if ai_saglayici and tum_bulunanlar:
        tum_bulunanlar = ai_editor_ile_iyilestir(tum_bulunanlar)

    print("\n--- SİTE ÖZETİ ---")
    for ad, durum, adet in ozet:
        print(f"  {durum:<5} | {adet:>3} fırsat | {ad}")
    print("------------------")
    print(f"[i] Toplam taranan benzersiz fırsat: {len(tum_bulunanlar)}")

    if args.test:
        print("[i] TEST MODU: Dosyaya yazılmadı ve Telegram gönderilmedi.")
        for k in tum_bulunanlar[:15]:
            kod_str = f" | Kod: {','.join(k['olasi_kodlar'])}" if k.get("olasi_kodlar") else ""
            son_str = f" | Son: {k['son_tarih']}" if k.get("son_tarih") else ""
            print(f"  - [{k['kaynak']}] {k['baslik']}{kod_str}{son_str}")
        return

    # 4) Topluluk dosyasından süresi dolanları da temizle
    s_top, k_top = suresi_dolanlari_temizle(TOPLULUK_DOSYASI, bugun_key)
    if s_top > 0:
        print(f"[i] {TOPLULUK_DOSYASI}: {s_top} süresi dolmuş kayıt silindi (kalan {k_top}).")

    # 5) Arşivle birleştir ve kaydet
    eski_liste = json_yukle(CIKTI_DOSYASI)
    birlesik, yeni_eklenenler = arsiv_ile_birlestir(eski_liste, tum_bulunanlar, bugun_key)
    atomik_json_kaydet(CIKTI_DOSYASI, birlesik)
    print(f"[✓] {CIKTI_DOSYASI} kaydedildi: {len(birlesik)} aktif fırsat ({len(yeni_eklenenler)} yeni).")

    # 6) Telegram özeti (sadece token ve chat_id tanımlıysa)
    telegram_ozet_gonder(len(birlesik), yeni_eklenenler)


if __name__ == "__main__":
    main()
