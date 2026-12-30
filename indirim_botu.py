#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
İndirim Avcısı - Seçili 12 Site Otomasyon Botu (v4.4)
- 12 hedef e-ticaret sayfasını tarar (urllib -> opsiyonel curl_cffi -> opsiyonel Playwright).
- Yalnızca fiyatı, indirim oranı veya kupon kodu bulunan fırsatları alır; yorum/değerlendirme sızıntılarını eler.
- AI anahtarı (GEMINI_API_KEY / AI_API_KEY) yoksa veya --no-ai verilirse doğrudan HTML/Regex modunda çalışır.
- Yapısal fiyat (eski_fiyat, yeni_fiyat, indirim_orani), kupon kodu ve son tarih çıkarımı yapar.
- --temizle ile yalnızca süresi dolan kayıtları siler.
- --dongu ile yerel çalıştırmada AI kapalıysa 6 saatte bir (360 dk) otomatik tekrarlar.
"""

import argparse
import html
import json
import os
import re
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Set, Tuple

# =============================================================================
# 1. GENEL AYARLAR VE 12 HEDEF SİTE
# =============================================================================
TURKIYE_TZ = timezone(timedelta(hours=3))
CIKTI_DOSYASI = "bulunan_kuponlar.json"
TOPLULUK_DOSYASI = "topluluk_kuponlar.json"
AI_ELENEN_DOSYASI = "ai_elenenler.json"

MAX_KAYIT = 1000
MAX_ELENEN = 500
SITE_KART_LIMITI = 100
JSONLD_LIMITI = 80
HTTP_TIMEOUT = 22
USE_PLAYWRIGHT = os.environ.get("USE_PLAYWRIGHT", "auto").strip().lower()

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
AI_API_KEY = os.environ.get("AI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash").strip()
AI_BASE_URL = os.environ.get("AI_BASE_URL", "").strip().rstrip("/")
AI_MODEL = os.environ.get("AI_MODEL", "").strip()

# GitHub Secrets içine Markdown link formatında ([https://...](https://...)) yapıştırıldıysa temizle
_url_match = re.search(r"https?://[^\s\)\]>\"']+", AI_BASE_URL)
if _url_match:
    AI_BASE_URL = _url_match.group(0).rstrip("/")

# OpenRouter anahtarı (sk-or-...) algılanırsa veya URL'de openrouter geçerse doğrudan OpenRouter kullan
if ("sk-or-" in AI_API_KEY) or ("openrouter" in AI_BASE_URL.lower()):
    AI_BASE_URL = "https://openrouter.ai/api/v1"
    if not AI_MODEL:
        AI_MODEL = "openrouter/free"
elif not AI_BASE_URL:
    AI_BASE_URL = "https://api.openai.com/v1"
    if not AI_MODEL:
        AI_MODEL = "gpt-4o-mini"

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
TELEGRAM_BOS_OZET = os.environ.get("TELEGRAM_BOS_OZET", "").strip().lower() in ("1", "true", "evet", "yes")
TELEGRAM_AKTIF = os.environ.get("TELEGRAM_AKTIF", "true").strip().lower() not in ("0", "false", "hayir", "no")
REGEX_DONGU_DAKIKA = 360
AI_DEVRE_DISI = False

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
}

WEB_SITELERI: List[Dict[str, str]] = [
    {"kaynak": "Teknosa Kampanyalar", "url": "https://www.teknosa.com/kampanyalar", "kategori": "teknoloji", "tur": "kampanya"},
    {"kaynak": "Teknosa Outlet", "url": "https://www.teknosa.com/outlet?sort=bestSellerPoint-desc", "kategori": "teknoloji", "tur": "outlet"},
    {"kaynak": "Vatan Bilgisayar Web'e Özel", "url": "https://www.vatanbilgisayar.com/webe-ozel-urunler/", "kategori": "teknoloji", "tur": "outlet"},
    {"kaynak": "Vatan Bilgisayar Fırsatlar", "url": "https://www.vatanbilgisayar.com/firsat-urunleri/", "kategori": "teknoloji", "tur": "kampanya"},
    {"kaynak": "Hepsiburada Kampanyalar", "url": "https://www.hepsiburada.com/kampanyalar", "kategori": "pazaryeri", "tur": "kampanya"},
    {"kaynak": "N11 Kampanyalar", "url": "https://www.n11.com/kampanyalar", "kategori": "pazaryeri", "tur": "kampanya"},
    {"kaynak": "Pazarama İlk Alışveriş", "url": "https://www.pazarama.com/kampanya/ilk-alisverise-kupon", "kategori": "pazaryeri", "tur": "kupon"},
    {"kaynak": "Amazon TR Fırsatlar", "url": "https://www.amazon.com.tr/deals", "kategori": "pazaryeri", "tur": "kampanya"},
    {"kaynak": "Boyner Outlet", "url": "https://www.boyner.com.tr/outlet-x-c3357225", "kategori": "giyim", "tur": "outlet"},
    {"kaynak": "Boyner Kampanyalar", "url": "https://www.boyner.com.tr/kampanyalar-c-3614", "kategori": "giyim", "tur": "kampanya"},
    {"kaynak": "Columbia İndirim", "url": "https://www.columbia.com.tr/indirim", "kategori": "giyim", "tur": "outlet"},
    {"kaynak": "Decathlon Fırsatlar", "url": "https://www.decathlon.com.tr/browse/c0-firsat-urunleri/_/N-1g3b24k", "kategori": "spor", "tur": "outlet"},
]

TR_AYLAR = {
    "ocak": 1, "oca": 1,
    "subat": 2, "sub": 2,
    "mart": 3, "mar": 3,
    "nisan": 4, "nis": 4,
    "mayis": 5, "may": 5,
    "haziran": 6, "haz": 6,
    "temmuz": 7, "tem": 7,
    "agustos": 8, "agu": 8,
    "eylul": 9, "eyl": 9,
    "ekim": 10, "eki": 10,
    "kasim": 11, "kas": 11,
    "aralik": 12, "ara": 12,
}

KOD_YASAK_KELIMELER = {
    "KAMPANYA", "INDIRIM", "FIRSAT", "OUTLET", "SEPETTE", "UCRETSIZ",
    "KARGO", "BUGUN", "YARIN", "ONLINE", "HEMEN", "DETAY", "BILGI",
    "TURKIYE", "ISTANBUL", "ANKARA", "IZMIR", "HTTPS", "HTTP", "WWW",
    "COM", "NET", "ORG", "HTML", "JSON", "TRUE", "FALSE", "NULL",
    "NONE", "PRICE", "TITLE", "CLASS", "STYLE", "SCRIPT", "COLOR",
    "WIDTH", "HEIGHT", "TAKSIT", "PESIN", "BONUS", "WORLD", "AXESS",
    "MAXIMUM", "PARAF", "BANKA", "KREDI", "KARTI", "STOKTA", "YENI",
}

WAF_ISARETLERI = (
    "cf-browser-verification",
    "attention required! | cloudflare",
    "checking your browser before accessing",
    "just a moment...",
    "ddos-guard",
    "access denied",
    "you don't have permission to access",
    "pardon our interruption",
    "request unsuccessful. incapsula",
    "bot detection",
    "robot olmadiginizi",
    "captcha",
)

IGNORED_TAGS = {"script", "style", "noscript", "svg", "path", "meta", "link", "iframe", "canvas"}
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

NOISE_CONTAINER_RE = re.compile(
    r"(?:^|[\s_-])("
    r"header|footer|navbar|nav|breadcrumb|cookie|consent|gdpr|modal|popup|drawer|sidebar|"
    r"mega[-_]?menu|sub[-_]?menu|search[-_]?bar|filter|pagination|newsletter|social"
    r")(?:$|[\s_-])",
    re.I,
)

DIS_KAPSAYICI_RE = re.compile(
    r"(?:^|[\s_-])("
    r"campaign[-_]?list|campaigns|product[-_]?list|products[-_]?list|deal[-_]?list|"
    r"card[-_]?list|card[-_]?grid|slider[-_]?wrapper|carousel[-_]?inner|owl[-_]?stage|"
    r"swiper[-_]?wrapper|grid[-_]?container|page[-_]?wrapper|main[-_]?wrapper|"
    r"section[-_]?wrapper|category[-_]?list|campaign[-_]?card[-_]?info"
    r")(?:$|[\s_-])",
    re.I,
)

KART_CLASS_RE = re.compile(
    r"(campaign|kampanya|deal|firsat|offer|promo|coupon|kupon|product[-_]?card|product[-_]?item|"
    r"prd[-_]?card|prd[-_]?item|item[-_]?card|plp[-_]?card|outlet[-_]?item|showcase[-_]?item|"
    r"benefit[-_]?card|banner[-_]?item)",
    re.I,
)

BASLIK_CLASS_RE = re.compile(
    r"(product[-_]?name|product[-_]?title|prd[-_]?name|prd[-_]?title|item[-_]?name|item[-_]?title|"
    r"card[-_]?title|campaign[-_]?title|campaign[-_]?name|deal[-_]?title|offer[-_]?title|"
    r"promo[-_]?title|m-productCard__title|p-card-wrppr|title)",
    re.I,
)

MARKA_CLASS_RE = re.compile(r"(?:^|[\s_-])(brand|prd[-_]?brand|product[-_]?brand|marka)(?:$|[\s_-])", re.I)

NOISE_TEXT_RE = re.compile(
    r"^(favorilere ekle|favoriye ekle|sepete ekle|hizli incele|hızlı incele|kargo bedava|"
    r"ücretsiz kargo|ucretsiz kargo|yeni|tükendi|tukendi|detaylı bilgi|detayli bilgi|"
    r"hemen incele|incele|kampanya detayları|kampanya detaylari|devamını gör|devamini gor)$",
    re.I,
)

# Yorum, değerlendirme ve soru-cevap bloklarını eleyen desenler
YORUM_DESEN_RE = re.compile(
    r"(\bdeğerlendirme\b|\bdegerlendirme\b|\byorum\b|\byorumlar\b|\binceleme\b|"
    r"\bmüşteri\s*yorumu\b|\bmusteri\s*yorumu\b|\bkullanıcı\s*yorumu\b|\bkullanici\s*yorumu\b|"
    r"\bsoru\s*&\s*cevap\b|\bsoru\s*cevap\b|\bpuan\s*ver\b|\byıldız\s*ver\b|"
    r"^\d[.,]\d\s*\(\d+\)|\bharika\s*ürün\b|\bçok\s*beğendim\b|\bcok\s*begendim\b|"
    r"\btavsiye\s*ederim\b|\bkargo\s*hızlıydı\b|\bkargo\s*hizliydi\b)",
    re.I,
)


# =============================================================================
# 2. TEMEL YARDIMCILAR (ZAMAN, METİN, JSON, URL, FİLTRE)
# =============================================================================
def simdi_tr() -> datetime:
    return datetime.now(TURKIYE_TZ)


def bugun_tr_key() -> str:
    return simdi_tr().strftime("%Y-%m-%d")


def simdi_utc_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def tr_norm(metin: Any) -> str:
    s = str(metin or "").replace("İ", "i").replace("I", "ı").lower()
    s = s.translate(str.maketrans("çğıöşü", "cgiosu"))
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def metin_temizle(metin: Any, max_uzunluk: int = 180) -> str:
    s = html.unescape(str(metin or ""))
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > max_uzunluk:
        s = s[:max_uzunluk].rstrip(" ,.;:-•|") + "..."
    return s


def yorum_veya_cop_mu(baslik: str, metin: str) -> bool:
    """Kartın bir kullanıcı yorumu, değerlendirme sayısı veya alakasız gürültü olup olmadığını kontrol eder."""
    b = metin_temizle(baslik, 200)
    if not b or len(b) < 6:
        return True
    if NOISE_TEXT_RE.match(b):
        return True
    if YORUM_DESEN_RE.search(b):
        return True
    if re.match(r"^[\d.,\s()/%+\-TL₺]+$", b):
        return True
    if len(metin) < 120 and YORUM_DESEN_RE.search(metin):
        return True
    return False


def gecerli_fiyat_veya_kupon_var_mi(k: Dict[str, Any]) -> bool:
    """Yalnızca fiyatı, indirim oranı veya kupon kodu bulunan fırsatları kabul eder."""
    if not isinstance(k, dict):
        return False
    if k.get("topluluk_onayli"):
        return True
    yeni_f = k.get("yeni_fiyat")
    eski_f = k.get("eski_fiyat")
    oran = k.get("indirim_orani")
    kodlar = k.get("olasi_kodlar") or []
    fiyat_var = (yeni_f is not None and yeni_f > 0) or (eski_f is not None and eski_f > 0)
    oran_var = isinstance(oran, (int, float)) and 1 <= oran <= 95
    kod_var = isinstance(kodlar, list) and len(kodlar) > 0
    return bool(fiyat_var or oran_var or kod_var)


def gecerli_link_var_mi(k: Dict[str, Any]) -> bool:
    """Kaydın çalışan bir http/https ürün veya kampanya linki olduğunu doğrular."""
    if not isinstance(k, dict):
        return False
    link = guvenli_link(str(k.get("link") or ""))
    if not link:
        return False
    if not k.get("topluluk_onayli") and _liste_sayfasi_mi(link):
        return False
    return True


def json_yukle(dosya: str) -> List[Dict[str, Any]]:
    if not os.path.exists(dosya):
        return []
    try:
        with open(dosya, "r", encoding="utf-8") as f:
            veri = json.load(f)
        return veri if isinstance(veri, list) else []
    except Exception:
        return []


def atomik_json_kaydet(dosya: str, veri: List[Dict[str, Any]]) -> None:
    dizin = os.path.dirname(os.path.abspath(dosya)) or "."
    fd, tmp_yol = tempfile.mkstemp(prefix=".tmp_ind_", suffix=".json", dir=dizin)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(veri, f, ensure_ascii=False, indent=2)
        os.replace(tmp_yol, dosya)
    except Exception:
        try:
            os.unlink(tmp_yol)
        except OSError:
            pass
        raise


def guvenli_link(link: str, base_url: str = "") -> str:
    s = metin_temizle(link, 600)
    if not s or s.startswith(("javascript:", "mailto:", "tel:", "#")):
        return ""
    try:
        tam = urllib.parse.urljoin(base_url, s) if base_url else s
        p = urllib.parse.urlparse(tam)
        if p.scheme not in ("http", "https") or not p.netloc:
            return ""
        q_pairs = urllib.parse.parse_qsl(p.query, keep_blank_values=False)
        temiz_q = [
            (k, v) for k, v in q_pairs
            if not k.lower().startswith(("utm_", "fbclid", "gclid", "ref_", "spm"))
        ]
        yeni_query = urllib.parse.urlencode(temiz_q, doseq=True)
        return urllib.parse.urlunparse((p.scheme, p.netloc, p.path, "", yeni_query, ""))
    except Exception:
        return ""


def _link_tekil_anahtari(link: str) -> str:
    s = guvenli_link(link)
    if not s:
        return ""
    try:
        p = urllib.parse.urlparse(s)
        yol = re.sub(r"/+$", "", p.path.lower())
        return f"{p.netloc.lower()}{yol}"
    except Exception:
        return ""


def _liste_sayfasi_mi(url: str) -> bool:
    s = str(url or "").lower()
    for hedef in WEB_SITELERI:
        h_url = hedef.get("url", "").lower().rstrip("/")
        if h_url and s.rstrip("/") == h_url:
            return True
    try:
        yol = urllib.parse.urlparse(s).path.rstrip("/")
        return yol in ("", "/kampanyalar", "/deals", "/outlet", "/indirim", "/firsat-urunleri", "/webe-ozel-urunler")
    except Exception:
        return False


def _urun_detay_linki_mi(url: str) -> bool:
    s = str(url or "").lower()
    if not s or _liste_sayfasi_mi(s):
        return False
    return bool(re.search(r"(/dp/|/gp/product/|-p-\d|-pm-\d|-c-\d|\burun\b|\bproduct\b|\bitem\b)", s))


def og_onizleme_getir(url: str, timeout: int = 8) -> Dict[str, Any]:
    """Sayfanın OpenGraph (og:title, og:image, og:price) ve JSON-LD Product fiyat verilerini çeker."""
    if not url or _liste_sayfasi_mi(url):
        return {}
    req = urllib.request.Request(url, headers=HTTP_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if int(resp.getcode() or 200) >= 400:
                return {}
            ham = resp.read(131072)
            charset = resp.headers.get_content_charset() or "utf-8"
            icerik = ham.decode(charset, errors="ignore")
    except Exception:
        return {}

    meta_bilgi: Dict[str, Any] = {}
    for m in re.finditer(r"<meta\s+([^>]+)>", icerik, re.I):
        attrs_raw = m.group(1)
        ad_m = re.search(r'(?:property|name)=["\']([^"\']+)["\']', attrs_raw, re.I)
        val_m = re.search(r'content=["\']([^"\']*)["\']', attrs_raw, re.I)
        if not ad_m or not val_m:
            continue
        anahtar = ad_m.group(1).strip().lower()
        deger = metin_temizle(val_m.group(1), 260)
        if not deger:
            continue
        if anahtar in ("og:title", "twitter:title") and not meta_bilgi.get("baslik"):
            meta_bilgi["baslik"] = baslik_temizle(deger)
        elif anahtar in ("og:description", "twitter:description", "description") and not meta_bilgi.get("aciklama"):
            meta_bilgi["aciklama"] = deger
        elif anahtar in ("og:image", "twitter:image", "twitter:image:src") and not meta_bilgi.get("gorsel"):
            g_link = guvenli_link(deger, url)
            if g_link:
                meta_bilgi["gorsel"] = g_link
        elif anahtar in ("product:price:amount", "og:price:amount", "price") and not meta_bilgi.get("fiyat"):
            f_val = tr_fiyat_coz(deger)
            if f_val and f_val >= 5:
                meta_bilgi["fiyat"] = f_val

    # JSON-LD Product bloğundan kesin fiyat/görsel/başlık desteği
    if not meta_bilgi.get("fiyat") or not meta_bilgi.get("gorsel") or not meta_bilgi.get("baslik"):
        for j_match in re.finditer(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', icerik, re.I | re.S):
            try:
                j_veri = json.loads(j_match.group(1).strip())
            except Exception:
                continue
            yigin: List[Any] = [j_veri]
            while yigin:
                obj = yigin.pop()
                if isinstance(obj, list):
                    yigin.extend(obj)
                    continue
                if not isinstance(obj, dict):
                    continue
                if str(obj.get("@type") or "").lower() == "product":
                    if not meta_bilgi.get("baslik") and obj.get("name"):
                        meta_bilgi["baslik"] = baslik_temizle(obj.get("name"))
                    if not meta_bilgi.get("gorsel") and obj.get("image"):
                        img_raw = obj["image"][0] if isinstance(obj["image"], list) and obj["image"] else obj["image"]
                        if isinstance(img_raw, str):
                            g_link = guvenli_link(img_raw, url)
                            if g_link:
                                meta_bilgi["gorsel"] = g_link
                    offers = obj.get("offers")
                    if isinstance(offers, list) and offers:
                        offers = offers[0]
                    if isinstance(offers, dict) and not meta_bilgi.get("fiyat"):
                        f_val = tr_fiyat_coz(offers.get("price") or offers.get("lowPrice"))
                        if f_val and f_val >= 5:
                            meta_bilgi["fiyat"] = f_val
                else:
                    for v in obj.values():
                        if isinstance(v, (dict, list)):
                            yigin.append(v)

    return meta_bilgi


def link_onizlemeleriyle_zenginlestir(
    kayitlar: List[Dict[str, Any]],
    max_istek: Optional[int] = None,
    sadece_eksik: bool = False,
) -> List[Dict[str, Any]]:
    """Sadece gerçek ön izlemesi (başlık + görsel + fiyat) alınan kayıtları kabul eder."""
    if not kayitlar:
        return []
    temiz_liste: List[Dict[str, Any]] = []
    guncellenen = 0
    elenen_eksik = 0
    istek_sayisi = 0
    for k in kayitlar:
        link = str(k.get("link") or "").strip()
        if not link or _liste_sayfasi_mi(link):
            elenen_eksik += 1
            continue
        if sadece_eksik and k.get("onizleme_tamam") and k.get("gorsel") and k.get("yeni_fiyat") and k["yeni_fiyat"] >= 5:
            temiz_liste.append(k)
            continue
        if max_istek is not None and istek_sayisi >= max_istek:
            elenen_eksik += 1
            continue

        istek_sayisi += 1
        og = og_onizleme_getir(link)
        baslik = og.get("baslik")
        gorsel = og.get("gorsel")
        fiyat = og.get("fiyat")

        if not baslik or not gorsel or not fiyat or fiyat < 5:
            elenen_eksik += 1
            continue

        k["baslik"] = baslik
        k["gorsel"] = gorsel
        k["yeni_fiyat"] = fiyat
        if k.get("eski_fiyat") is not None and k["eski_fiyat"] <= fiyat:
            k["eski_fiyat"] = None
        k["onizleme_tamam"] = True
        guncellenen += 1
        temiz_liste.append(k)

    print(
        f"[i] Link ön izleme özeti: {istek_sayisi} link tarandı, "
        f"{guncellenen} tam ön izleme alındı (başlık+görsel+fiyat), {elenen_eksik} eksik/doğrulanamayan kayıt elendi."
    )
    return temiz_liste


def marka_grubu_anahtari(kaynak: str) -> str:
    norm = tr_norm(kaynak)
    for m in ("teknosa", "vatan", "amazon", "hepsiburada", "n11", "pazarama", "decathlon", "boyner", "columbia", "trendyol"):
        if m in norm:
            return m
    return norm or "diger"


def _jaccard_benzerlik(a: str, b: str) -> float:
    ta = {w for w in tr_norm(a).split() if len(w) >= 2}
    tb = {w for w in tr_norm(b).split() if len(w) >= 2}
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


# =============================================================================
# 3. TARİH, FİYAT VE KUPON KODU ÇIKARIMI
# =============================================================================
def _tarih_obj_coz(raw: Any) -> Optional[datetime]:
    s = str(raw or "").strip()
    if not s:
        return None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?$", s)
    if m:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)), int(m.group(6) or 0), tzinfo=timezone.utc)
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _yil_tahmin_et(ay: int, ref_dt: datetime) -> int:
    if ay < ref_dt.month - 6:
        return ref_dt.year + 1
    if ay > ref_dt.month + 6:
        return ref_dt.year - 1
    return ref_dt.year


def son_tarih_cikar(metin: str, ref_dt: Optional[datetime] = None) -> str:
    if not metin:
        return ""
    ref = ref_dt or simdi_tr()
    norm = tr_norm(metin)
    if any(k in norm for k in ("suresi doldu", "sona erdi", "kampanya bitti", "gecerliligi doldu", "artik gecerli degil")):
        return "EXPIRED"

    raw = str(metin).replace("İ", "i").replace("I", "ı").lower()
    m = re.search(r"(?:son\s*gün|son\s*tarih|bitiş|bitis|geçerlilik\s*sonu)\s*[:\-]?\s*(20\d{2})-(\d{1,2})-(\d{1,2})", raw)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).strftime("%Y-%m-%d")
        except ValueError:
            pass

    m = re.search(r"(?:son\s*gün|son\s*tarih|bitiş|bitis|geçerlilik\s*sonu)\s*[:\-]?\s*(\d{1,2})[./](\d{1,2})[./](20\d{2})", raw)
    if m:
        try:
            return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1))).strftime("%Y-%m-%d")
        except ValueError:
            pass

    ay_deseni = "|".join(sorted(TR_AYLAR.keys(), key=len, reverse=True))
    mr = re.search(rf"\b\d{{1,2}}\s+(?:{ay_deseni})\s*(?:20\d{{2}})?\s+(\d{{1,2}})\s+({ay_deseni})\s*(20\d{{2}})?\b", norm)
    if mr:
        ay = TR_AYLAR.get(mr.group(2), 0)
        yil = int(mr.group(3)) if mr.group(3) else _yil_tahmin_et(ay, ref)
        try:
            return datetime(yil, ay, int(mr.group(1))).strftime("%Y-%m-%d")
        except ValueError:
            pass

    mr = re.search(rf"(?:son\s*gun|son\s*tarih|bitis)\s*[:\-]?\s*(\d{{1,2}})\s+({ay_deseni})\s*(20\d{{2}})?", norm)
    if mr:
        ay = TR_AYLAR.get(mr.group(2), 0)
        yil = int(mr.group(3)) if mr.group(3) else _yil_tahmin_et(ay, ref)
        try:
            return datetime(yil, ay, int(mr.group(1))).strftime("%Y-%m-%d")
        except ValueError:
            pass

    if any(k in norm for k in ("bugun bitiyor", "bugun son gun", "son gun bugun", "bu gece bitiyor")):
        return ref.strftime("%Y-%m-%d")
    if any(k in norm for k in ("yarin bitiyor", "yarin son gun")):
        return (ref + timedelta(days=1)).strftime("%Y-%m-%d")
    rel = re.search(r"\bson\s+(\d{1,3})\s+gun\b|\b(\d{1,3})\s+gun\s+kaldi\b", norm)
    if rel:
        gun = int(rel.group(1) or rel.group(2))
        if 0 <= gun <= 365:
            return (ref + timedelta(days=gun)).strftime("%Y-%m-%d")
    return ""


def kayit_suresi_doldu_mu(kayit: Dict[str, Any], bugun_key: str) -> bool:
    if not isinstance(kayit, dict):
        return True
    son = str(kayit.get("son_tarih") or "").strip()
    if son == "EXPIRED":
        return True
    if re.match(r"^20\d{2}-\d{2}-\d{2}$", son):
        return son < bugun_key
    metin_son = son_tarih_cikar(f"{kayit.get('baslik', '')} {kayit.get('sart', '')}")
    if metin_son == "EXPIRED":
        return True
    if re.match(r"^20\d{2}-\d{2}-\d{2}$", metin_son):
        return metin_son < bugun_key
    dt = _tarih_obj_coz(kayit.get("tarih") or kayit.get("taranma_zamani"))
    if dt and dt < datetime.now(timezone.utc) - timedelta(days=30):
        return True
    return False


def tr_fiyat_coz(raw: Any) -> Optional[float]:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return round(float(raw), 2) if 0 < float(raw) <= 500000 else None
    s = re.sub(r"(?:TL|₺|TRY)", "", str(raw), flags=re.I).strip()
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
        return round(val, 2) if 0 < val <= 500000 else None
    except ValueError:
        return None


def fiyat_ve_oran_cikar(metin: str) -> Tuple[Optional[float], Optional[float], Optional[int]]:
    if not metin:
        return None, None, None
    temiz = re.sub(r"(TL|₺)(?=%|\d|sepette|indirim|hediye)", r"\1 ", metin, flags=re.I)
    oran: Optional[int] = None
    pct_temiz = re.sub(
        r"%\s*100\s*(?:organik|pamuk\w*|deri|yün|yun|keten|polyester|viskon|ipek|orijinal|yerli|doğal|dogal|su\s*geçirmez)",
        " ",
        temiz,
        flags=re.I,
    )
    en_yuksek = 0
    for m in re.finditer(r"%\s*(\d{1,2})\s*(?:'?(?:y[ae]|e|a)\s*varan)?\s*(?:net\s+|ek\s+|ekstra\s+)?(?:indirim|fırsat|firsat|sepet)|%\s*(\d{1,2})\b", pct_temiz, re.I):
        val = int(m.group(1) or m.group(2))
        if 1 <= val <= 95 and val > en_yuksek:
            en_yuksek = val
    if en_yuksek > 0:
        oran = en_yuksek

    fiyatlar: List[float] = []
    fiyat_re = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?)\s*(?:TL|₺)(?![A-Za-zÇĞİÖŞÜçğıöşü])")
    sonrasi_kotu = re.compile(r"^\s*(?:ve\s*üzeri|ve\s*uzeri|üzeri|uzeri|indirim|kupon|hediye|değerinde|degerinde|puan|iade|cashback|taksit|kargo)", re.I)
    oncesi_kotu = re.compile(r"(?:\bmin\.?|\ben\s*az|\bekstra|\+)\s*$", re.I)
    for m in fiyat_re.finditer(temiz):
        once = temiz[max(0, m.start() - 16):m.start()]
        sonra = temiz[m.end():m.end() + 24]
        if sonrasi_kotu.search(sonra) or oncesi_kotu.search(once):
            continue
        f = tr_fiyat_coz(m.group(1))
        if f is not None and f >= 5 and f not in fiyatlar:
            fiyatlar.append(f)

    eski_f: Optional[float] = None
    yeni_f: Optional[float] = None
    if len(fiyatlar) >= 2:
        dusuk, yuksek = min(fiyatlar), max(fiyatlar)
        if yuksek > dusuk and dusuk >= yuksek * 0.05:
            eski_f, yeni_f = yuksek, dusuk
        else:
            yeni_f = fiyatlar[0]
    elif len(fiyatlar) == 1:
        yeni_f = fiyatlar[0]

    if oran is None and eski_f and yeni_f and eski_f > yeni_f:
        hesap = round((1.0 - yeni_f / eski_f) * 100)
        if 1 <= hesap <= 95:
            oran = hesap
    return eski_f, yeni_f, oran


def kodlari_cikar(metin: str) -> List[str]:
    if not metin:
        return []
    bulunan: List[str] = []
    # Sadece açıkça "kod:", "kupon:" veya "promosyon kodu:" olarak belirtilen gerçek kodları al
    desenler = (
        r"(?:kod[u:]?|kupon[u:]?|promosyon\s*kodu)\s*[:\-]\s*([A-Za-z0-9_-]{4,24})",
    )
    for des in desenler:
        for m in re.finditer(des, metin, re.I):
            aday = re.sub(r"[^A-Za-z0-9_-]", "", m.group(1)).upper()
            if 4 <= len(aday) <= 24 and aday not in KOD_YASAK_KELIMELER and aday not in bulunan:
                if aday.isdigit():
                    continue
                bulunan.append(aday)
    return bulunan[:3]


def sart_cikar(metin: str) -> str:
    if not metin:
        return ""
    eslesmeler = []
    m = re.search(r"(\d{1,3}(?:\.\d{3})*|\d+)\s*(?:TL|₺)\s*ve\s*üzeri", metin, re.I)
    if m:
        eslesmeler.append(f"Min. {m.group(1)} TL")
    alt = tr_norm(metin)
    if "ilk alisveris" in alt or "ilk siparis" in alt:
        eslesmeler.append("İlk siparişe özel")
    elif "sepette" in alt:
        eslesmeler.append("Sepette indirim")
    elif "stoklarla sinirli" in alt:
        eslesmeler.append("Stoklarla sınırlı")
    return " • ".join(eslesmeler[:2])


def kayit_zenginlestir(k: Dict[str, Any]) -> Dict[str, Any]:
    birlesik_metin = f"{k.get('baslik', '')} {k.get('sart', '')}"
    if k.get("eski_fiyat") is None and k.get("yeni_fiyat") is None and k.get("indirim_orani") is None:
        ef, yf, oran = fiyat_ve_oran_cikar(birlesik_metin)
        k["eski_fiyat"] = ef
        k["yeni_fiyat"] = yf
        k["indirim_orani"] = oran
    if not k.get("olasi_kodlar"):
        k["olasi_kodlar"] = kodlari_cikar(birlesik_metin)
    if not k.get("sart"):
        k["sart"] = sart_cikar(birlesik_metin)
    if not k.get("son_tarih"):
        st = son_tarih_cikar(birlesik_metin)
        if st and st != "EXPIRED":
            k["son_tarih"] = st
    return k


def aktif_ai_saglayicisi() -> str:
    if AI_DEVRE_DISI:
        return ""
    if GEMINI_API_KEY:
        return "gemini"
    if AI_API_KEY:
        return "openrouter" if "openrouter.ai" in AI_BASE_URL else "openai"
    return ""


# =============================================================================
# 4. HTML İNDİRME (urllib -> opsiyonel curl_cffi -> opsiyonel Playwright)
# =============================================================================
def waf_engeli_mi(icerik: str, http_kodu: int = 200) -> bool:
    if http_kodu in (403, 429, 503):
        return True
    if not icerik:
        return True
    alt = icerik[:12000].lower()
    if any(isaret in alt for isaret in WAF_ISARETLERI):
        return True
    gorunur = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", icerik, flags=re.I | re.S)
    gorunur = re.sub(r"<[^>]+>", " ", gorunur)
    gorunur = re.sub(r"\s+", " ", gorunur).strip()
    return len(gorunur) < 250


def html_basligi_cikar(icerik: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", icerik or "", re.I | re.S)
    return metin_temizle(m.group(1), 90) if m else ""


def html_indir_urllib(url: str) -> Tuple[str, int, str]:
    req = urllib.request.Request(url, headers=HTTP_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            ham = resp.read()
            charset = resp.headers.get_content_charset() or "utf-8"
            icerik = ham.decode(charset, errors="ignore")
            return icerik, int(resp.getcode() or 200), "urllib"
    except urllib.error.HTTPError as exc:
        govde = ""
        try:
            govde = exc.read().decode("utf-8", errors="ignore")
        except Exception:
            pass
        return govde, int(exc.code), "urllib"
    except Exception:
        return "", 0, "urllib"


def html_indir_curl_cffi(url: str) -> Tuple[str, int, str]:
    try:
        from curl_cffi import requests as cffi_requests  # type: ignore
    except Exception:
        return "", 0, "curl_cffi_yok"
    try:
        resp = cffi_requests.get(
            url,
            headers=HTTP_HEADERS,
            impersonate="chrome131",
            timeout=HTTP_TIMEOUT,
            allow_redirects=True,
        )
        return resp.text or "", int(resp.status_code or 0), "curl_cffi"
    except Exception:
        return "", 0, "curl_cffi"


class TarayiciYoneticisi:
    """Playwright (Chromium) oturumunu tek sefer başlatıp tüm sitelerde paylaşır."""

    def __init__(self) -> None:
        self._playwright = None
        self._browser = None
        self._context = None
        self._basarisiz = False

    def _route_filtrele(self, route: Any) -> None:
        try:
            if route.request.resource_type in ("image", "media", "font"):
                route.abort()
            else:
                route.continue_()
        except Exception:
            try:
                route.continue_()
            except Exception:
                pass

    def _baslat(self) -> bool:
        if self._context is not None:
            return True
        if self._basarisiz:
            return False
        try:
            from playwright.sync_api import sync_playwright  # type: ignore

            self._playwright = sync_playwright().start()
            self._browser = self._playwright.chromium.launch(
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
                viewport={"width": 1366, "height": 900},
                extra_http_headers={"Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"},
            )
            self._context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            self._context.route("**/*", self._route_filtrele)
            print("[i] Başsız tarayıcı (Playwright) hazır.")
            return True
        except Exception as exc:
            self._basarisiz = True
            print(f"[!] Playwright başlatılamadı: {str(exc)[:120]}")
            return False

    def html_getir(self, url: str) -> Tuple[str, int, str]:
        if not self._baslat() or self._context is None:
            return "", 0, "playwright_yok"
        page = None
        try:
            page = self._context.new_page()
            resp = page.goto(url, wait_until="domcontentloaded", timeout=35000)
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            page.wait_for_timeout(1500)
            try:
                page.evaluate("window.scrollTo(0, Math.min(document.body.scrollHeight, 2200))")
                page.wait_for_timeout(700)
            except Exception:
                pass
            icerik = page.content() or ""
            status = int(resp.status) if resp is not None else 200
            return icerik, status, "playwright"
        except Exception:
            return "", 0, "playwright"
        finally:
            if page is not None:
                try:
                    page.close()
                except Exception:
                    pass

    def kapat(self) -> None:
        for obj, metod in ((self._context, "close"), (self._browser, "close"), (self._playwright, "stop")):
            if obj is not None:
                try:
                    getattr(obj, metod)()
                except Exception:
                    pass
        self._context = None
        self._browser = None
        self._playwright = None


# =============================================================================
# 5. HTML / JSON-LD / KART AYRIŞTIRICI
# =============================================================================
def baslik_temizle(raw: str) -> str:
    # Sadece link ön izlemesinden gelen metni bozmadan döndür
    return metin_temizle(raw, 180)


def slug_dan_baslik(url: str) -> str:
    try:
        path = urllib.parse.urlparse(url).path.strip("/")
        parca = path.split("/")[-1] if path else ""
        parca = re.sub(r"\.(?:html?|php|aspx)$", "", parca, flags=re.I)
        parca = re.sub(r"[-_]+(?:p|pm|c|x)[-_]*\d.*$", "", parca, flags=re.I)
        parca = re.sub(r"[-_]+\d{5,}$", "", parca)
        parca = re.sub(r"[-_]+", " ", parca).strip()
        if len(parca) >= 8 and not parca.isdigit():
            return parca.title()[:140]
    except Exception:
        pass
    return ""


class KampanyaKartParser(HTMLParser):
    """Kart içi ürün/kampanya adını, linkini, markasını ve metnini temiz biçimde ayırır."""

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.kartlar: List[Dict[str, Any]] = []
        self._stack: List[Tuple[str, bool, bool]] = []
        self._aktif_kart: Optional[Dict[str, Any]] = None
        self._kart_derinlik = 0
        self._alt_etiket: List[Tuple[str, str]] = []
        self._jsonld_aktif = False
        self._jsonld_buf: List[str] = []
        self.jsonld_bloklari: List[str] = []

    def _yeni_kart_dict(self, attrs_dict: Dict[str, str]) -> Dict[str, Any]:
        data_ad = attrs_dict.get("data-product-name") or attrs_dict.get("data-item-name") or attrs_dict.get("data-name") or ""
        return {
            "data_ad": baslik_temizle(data_ad),
            "marka": "",
            "basliklar": [],
            "linkler": [],
            "img_alt": [],
            "metin_parcalari": [],
        }

    def _kart_tamamla(self) -> None:
        k = self._aktif_kart
        self._aktif_kart = None
        self._kart_derinlik = 0
        self._alt_etiket.clear()
        if not k:
            return
        ham_metin = metin_temizle(" ".join(k["metin_parcalari"]), 900)
        if len(ham_metin) < 10:
            return

        en_iyi_baslik = k["data_ad"]
        if not en_iyi_baslik and k["basliklar"]:
            adaylar = [b for b in k["basliklar"] if len(b) >= 6 and not NOISE_TEXT_RE.match(b)]
            if adaylar:
                en_iyi_baslik = adaylar[0]
        if not en_iyi_baslik:
            for _, l_metin in k["linkler"]:
                t = baslik_temizle(l_metin)
                if 8 <= len(t) <= 150 and not NOISE_TEXT_RE.match(t):
                    en_iyi_baslik = t
                    break
        if not en_iyi_baslik:
            for alt_txt in k["img_alt"]:
                t = baslik_temizle(alt_txt)
                if 8 <= len(t) <= 140 and not NOISE_TEXT_RE.match(t):
                    en_iyi_baslik = t
                    break
        if not en_iyi_baslik:
            en_iyi_baslik = baslik_temizle(ham_metin[:140])

        link = ""
        for href, _ in k["linkler"]:
            g = guvenli_link(href, self.base_url)
            if g:
                link = g
                if _urun_detay_linki_mi(g):
                    break
        if not en_iyi_baslik and link:
            en_iyi_baslik = slug_dan_baslik(link)
        if not en_iyi_baslik or len(en_iyi_baslik) < 6:
            return

        marka = metin_temizle(k["marka"], 40)
        if marka and tr_norm(marka) not in tr_norm(en_iyi_baslik):
            en_iyi_baslik = f"{marka} {en_iyi_baslik}"[:170]

        self.kartlar.append({
            "baslik": en_iyi_baslik,
            "metin": ham_metin,
            "link": link or self.base_url,
        })

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        ad = {k.lower(): (v or "") for k, v in attrs}

        if t == "script" and "ld+json" in ad.get("type", "").lower():
            self._jsonld_aktif = True
            self._jsonld_buf = []
            return

        if t in IGNORED_TAGS:
            return

        cls = ad.get("class", "")
        id_attr = ad.get("id", "")
        birlesik_cls = f"{cls} {id_attr}".strip()
        gurultu = bool(NOISE_CONTAINER_RE.search(birlesik_cls)) if self._aktif_kart is None else False

        if self._aktif_kart is None:
            if not gurultu and t in ("article", "li", "div", "a"):
                is_kart = (
                    (t == "article")
                    or (KART_CLASS_RE.search(birlesik_cls) and not DIS_KAPSAYICI_RE.search(birlesik_cls))
                    or bool(ad.get("data-product-name") or ad.get("data-item-name"))
                )
                if is_kart:
                    self._aktif_kart = self._yeni_kart_dict(ad)
                    self._kart_derinlik = 0 if t in VOID_TAGS else 1
                    if t == "a" and ad.get("href"):
                        self._aktif_kart["linkler"].append([ad["href"], ""])
                        self._alt_etiket.append(("a_link", ""))
                    return
            if t not in VOID_TAGS:
                self._stack.append((t, gurultu, False))
            return

        if t not in VOID_TAGS:
            self._kart_derinlik += 1

        if t == "a" and ad.get("href"):
            self._aktif_kart["linkler"].append([ad["href"], ""])
            self._alt_etiket.append(("a_link", ""))
        elif t == "img":
            alt_val = metin_temizle(ad.get("alt") or ad.get("title") or "", 140)
            if alt_val and not NOISE_TEXT_RE.match(alt_val):
                self._aktif_kart["img_alt"].append(alt_val)
        elif t in ("h1", "h2", "h3", "h4") or ad.get("itemprop", "").lower() == "name" or BASLIK_CLASS_RE.search(cls):
            self._alt_etiket.append(("baslik", ""))
        elif MARKA_CLASS_RE.search(cls):
            self._alt_etiket.append(("marka", ""))
        elif t not in VOID_TAGS:
            self._alt_etiket.append(("genel", ""))

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "script" and self._jsonld_aktif:
            self._jsonld_aktif = False
            blok = "".join(self._jsonld_buf).strip()
            if blok:
                self.jsonld_bloklari.append(blok)
            self._jsonld_buf = []
            return

        if t in IGNORED_TAGS or t in VOID_TAGS:
            return

        if self._aktif_kart is not None:
            if self._alt_etiket:
                tur, buf = self._alt_etiket.pop()
                temiz_buf = baslik_temizle(buf)
                if tur == "baslik" and temiz_buf:
                    self._aktif_kart["basliklar"].append(temiz_buf)
                elif tur == "marka" and temiz_buf and not self._aktif_kart["marka"]:
                    self._aktif_kart["marka"] = temiz_buf
                elif tur == "a_link" and self._aktif_kart["linkler"]:
                    self._aktif_kart["linkler"][-1][1] = temiz_buf
            self._kart_derinlik -= 1
            if self._kart_derinlik <= 0:
                self._kart_tamamla()
            return

        if self._stack:
            self._stack.pop()

    def handle_data(self, data: str) -> None:
        if self._jsonld_aktif:
            self._jsonld_buf.append(data)
            return
        if self._aktif_kart is None:
            return
        parca = re.sub(r"\s+", " ", data).strip()
        if not parca:
            return
        self._aktif_kart["metin_parcalari"].append(parca)
        if self._alt_etiket:
            tur, buf = self._alt_etiket[-1]
            if len(buf) < 200:
                self._alt_etiket[-1] = (tur, (buf + " " + parca).strip())


def jsonld_urunleri_cikar(bloklar: List[str], hedef: Dict[str, str], simdi_str: str) -> List[Dict[str, Any]]:
    sonuclar: List[Dict[str, Any]] = []

    def gez(obj: Any) -> None:
        if len(sonuclar) >= JSONLD_LIMITI:
            return
        if isinstance(obj, list):
            for el in obj:
                gez(el)
            return
        if not isinstance(obj, dict):
            return
        tip = str(obj.get("@type") or "").lower()
        if tip in ("product", "offer") and obj.get("name"):
            ad = baslik_temizle(obj.get("name", ""))
            url = guvenli_link(obj.get("url") or hedef["url"], hedef["url"])
            offers = obj.get("offers")
            yeni_f = None
            eski_f = None
            if isinstance(offers, dict):
                yeni_f = tr_fiyat_coz(offers.get("price") or offers.get("lowPrice"))
                eski_f = tr_fiyat_coz(offers.get("highPrice"))
            if ad and len(ad) >= 6 and not yorum_veya_cop_mu(ad, ad):
                kayit = {
                    "kaynak": hedef["kaynak"],
                    "kategori": hedef["kategori"],
                    "tur": hedef["tur"],
                    "baslik": ad,
                    "olasi_kodlar": kodlari_cikar(ad),
                    "sart": "",
                    "eski_fiyat": eski_f if (eski_f and yeni_f and eski_f > yeni_f) else None,
                    "yeni_fiyat": yeni_f,
                    "indirim_orani": None,
                    "son_tarih": "",
                    "link": url or hedef["url"],
                    "tarih": simdi_str,
                    "taranma_zamani": simdi_str,
                }
                kayit = kayit_zenginlestir(kayit)
                if gecerli_fiyat_veya_kupon_var_mi(kayit):
                    sonuclar.append(kayit)
            return
        for val in obj.values():
            if isinstance(val, (dict, list)):
                gez(val)

    for blok in bloklar:
        try:
            gez(json.loads(blok))
        except Exception:
            continue
    return sonuclar


def kartlari_kayda_donustur(
    kartlar: List[Dict[str, Any]],
    hedef: Dict[str, str],
    simdi_str: str,
    bugun_key: str,
) -> Tuple[List[Dict[str, Any]], int]:
    aktif: List[Dict[str, Any]] = []
    elenen = 0
    for kart in kartlar[:SITE_KART_LIMITI * 3]:
        baslik = baslik_temizle(kart.get("baslik", ""))
        metin = metin_temizle(kart.get("metin", ""), 900)
        if yorum_veya_cop_mu(baslik, metin):
            elenen += 1
            continue
        ef, yf, oran = fiyat_ve_oran_cikar(metin)
        kodlar = kodlari_cikar(metin)
        sart = sart_cikar(metin)
        son_tarih = son_tarih_cikar(metin)
        if son_tarih == "EXPIRED" or (re.match(r"^20\d{2}-\d{2}-\d{2}$", son_tarih) and son_tarih < bugun_key):
            elenen += 1
            continue
        kayit = {
            "kaynak": hedef["kaynak"],
            "kategori": hedef["kategori"],
            "tur": hedef["tur"],
            "baslik": baslik,
            "olasi_kodlar": kodlar,
            "sart": sart,
            "eski_fiyat": ef,
            "yeni_fiyat": yf,
            "indirim_orani": oran,
            "son_tarih": son_tarih,
            "link": guvenli_link(kart.get("link") or hedef["url"], hedef["url"]) or hedef["url"],
            "tarih": simdi_str,
            "taranma_zamani": simdi_str,
        }
        if not gecerli_fiyat_veya_kupon_var_mi(kayit):
            elenen += 1
            continue
        aktif.append(kayit)
        if len(aktif) >= SITE_KART_LIMITI:
            break
    return aktif, elenen


def web_sitesi_tara(
    hedef: Dict[str, str],
    tarayici: Optional[TarayiciYoneticisi],
    bugun_key: str,
) -> Tuple[List[Dict[str, Any]], str]:
    ad = hedef["kaynak"]
    url = hedef["url"]
    simdi_str = simdi_utc_str()

    icerik, http_kodu, yontem = html_indir_urllib(url)
    engelli = waf_engeli_mi(icerik, http_kodu)

    if engelli:
        c_html, c_kod, c_yontem = html_indir_curl_cffi(url)
        if c_yontem == "curl_cffi" and not waf_engeli_mi(c_html, c_kod):
            icerik, http_kodu, yontem, engelli = c_html, c_kod, c_yontem, False

    if engelli and tarayici is not None:
        print(f"[!] [{ad}] HTTP yanıtında bot/WAF engeli ({http_kodu}); Playwright deneniyor...")
        p_html, p_kod, p_yontem = tarayici.html_getir(url)
        if p_yontem == "playwright" and not waf_engeli_mi(p_html, p_kod):
            icerik, http_kodu, yontem, engelli = p_html, p_kod, p_yontem, False
        elif p_yontem == "playwright":
            print(f"[!] [{ad}] Playwright da bot/WAF/CAPTCHA engeline takıldı (GitHub Actions IP).")

    if engelli:
        print(f"[!] [{ad}] Bot/WAF/CAPTCHA engeli döndürdü.")
        return [], "engel"

    parser = KampanyaKartParser(url)
    try:
        parser.feed(icerik)
        parser.close()
    except Exception:
        pass

    sonuclar, elenen = kartlari_kayda_donustur(parser.kartlar, hedef, simdi_str, bugun_key)
    if len(sonuclar) < 2:
        j_sonuc = jsonld_urunleri_cikar(parser.jsonld_bloklari, hedef, simdi_str)
        sonuclar = tekillestir(sonuclar + j_sonuc)

    if len(sonuclar) < 2 and yontem != "playwright" and tarayici is not None:
        p_html, p_kod, p_yontem = tarayici.html_getir(url)
        if p_yontem == "playwright" and not waf_engeli_mi(p_html, p_kod):
            p_parser = KampanyaKartParser(url)
            try:
                p_parser.feed(p_html)
                p_parser.close()
            except Exception:
                pass
            p_sonuc, p_elenen = kartlari_kayda_donustur(p_parser.kartlar, hedef, simdi_str, bugun_key)
            if len(p_sonuc) < 2:
                p_sonuc = tekillestir(p_sonuc + jsonld_urunleri_cikar(p_parser.jsonld_bloklari, hedef, simdi_str))
            if len(p_sonuc) > len(sonuclar):
                sonuclar, elenen, icerik, http_kodu, yontem = p_sonuc, p_elenen, p_html, p_kod, p_yontem
        elif p_yontem == "playwright":
            print(f"[!] [{ad}] Playwright yanıtı bot/WAF/CAPTCHA engeli içeriyor.")

    if len(sonuclar) < 2:
        baslik_tag = html_basligi_cikar(icerik)
        print(f"[i] [{ad}] Teşhis: HTTP {http_kodu} | Yöntem: {yontem} | Ham kart: {len(parser.kartlar)} | Title: {baslik_tag}")

    print(f"[+] [{ad}]: {len(sonuclar)} aktif fırsat (elenen: {elenen})")
    return sonuclar, ("ok" if sonuclar else "bos")


# =============================================================================
# 6. TEKİLLEŞTİRME, ARŞİV BİRLEŞTİRME, OPSİYONEL AI VE TELEGRAM
# =============================================================================
def tekillestir(liste: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    sonuc: List[Dict[str, Any]] = []
    gorulen_baslik: Set[Tuple[str, str]] = set()
    gorulen_link: Set[Tuple[str, str]] = set()

    for kayit in liste:
        if not isinstance(kayit, dict):
            continue
        baslik = metin_temizle(kayit.get("baslik", ""), 180)
        if not baslik:
            continue
        m_key = marka_grubu_anahtari(kayit.get("kaynak", ""))
        b_norm = tr_norm(baslik)
        if (m_key, b_norm) in gorulen_baslik:
            continue

        link = kayit.get("link", "")
        l_norm = _link_tekil_anahtari(link)
        ozel_link = bool(l_norm) and not _liste_sayfasi_mi(link)
        if ozel_link and _urun_detay_linki_mi(link) and (m_key, l_norm) in gorulen_link:
            continue

        gorulen_baslik.add((m_key, b_norm))
        if ozel_link and _urun_detay_linki_mi(link):
            gorulen_link.add((m_key, l_norm))
        sonuc.append(kayit)
    return sonuc


def _icerik_imzasi(k: Dict[str, Any]) -> Tuple[Any, ...]:
    return (
        str(k.get("baslik") or "").strip(),
        tuple(k.get("olasi_kodlar") or []),
        str(k.get("sart") or "").strip(),
        k.get("eski_fiyat"),
        k.get("yeni_fiyat"),
        k.get("indirim_orani"),
        str(k.get("son_tarih") or ""),
        str(k.get("tur") or ""),
        str(k.get("link") or "").strip(),
    )


def arsiv_ile_birlestir(
    eski_liste: List[Dict[str, Any]],
    yeni_liste: List[Dict[str, Any]],
    bugun_key: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    aktif_eski = [
        k for k in eski_liste
        if not kayit_suresi_doldu_mu(k, bugun_key)
        and gecerli_link_var_mi(k)
        and k.get("onizleme_tamam")
        and k.get("gorsel")
        and k.get("yeni_fiyat") and k["yeni_fiyat"] >= 5
        and not yorum_veya_cop_mu(str(k.get("baslik") or ""), str(k.get("sart") or ""))
    ]
    for k in aktif_eski:
        kayit_zenginlestir(k)

    taranan_anahtarlar: Set[Tuple[str, str]] = set()
    gercekten_yeni: List[Dict[str, Any]] = []

    for yeni in yeni_liste:
        if kayit_suresi_doldu_mu(yeni, bugun_key):
            continue
        m_key = marka_grubu_anahtari(yeni.get("kaynak", ""))
        b_norm = tr_norm(yeni.get("baslik", ""))
        y_link_norm = _link_tekil_anahtari(yeni.get("link", ""))
        y_ozel = bool(y_link_norm) and not _liste_sayfasi_mi(yeni.get("link", ""))
        eslesti = False
        for eski in aktif_eski:
            if marka_grubu_anahtari(eski.get("kaynak", "")) == m_key:
                e_link_norm = _link_tekil_anahtari(eski.get("link", ""))
                ayni_urun_link = y_ozel and e_link_norm == y_link_norm and _urun_detay_linki_mi(yeni.get("link", ""))
                if ayni_urun_link or b_norm == tr_norm(eski.get("baslik", "")) or _jaccard_benzerlik(b_norm, eski.get("baslik", "")) >= 0.78:
                    eslesti = True
                    if eski.get("tarih"):
                        yeni["tarih"] = eski["tarih"]
                    if not yeni.get("olasi_kodlar") and eski.get("olasi_kodlar"):
                        yeni["olasi_kodlar"] = eski["olasi_kodlar"]
                    if not yeni.get("son_tarih") and eski.get("son_tarih"):
                        yeni["son_tarih"] = eski["son_tarih"]
                    if _icerik_imzasi(yeni) == _icerik_imzasi(eski) and eski.get("taranma_zamani"):
                        yeni["taranma_zamani"] = eski["taranma_zamani"]
                    break
        if not eslesti and (m_key, b_norm) not in taranan_anahtarlar:
            taranan_anahtarlar.add((m_key, b_norm))
            gercekten_yeni.append(yeni)

    birlesik = tekillestir(yeni_liste + aktif_eski)
    birlesik = [
        k for k in birlesik
        if not kayit_suresi_doldu_mu(k, bugun_key)
        and gecerli_link_var_mi(k)
        and gecerli_fiyat_veya_kupon_var_mi(k)
        and not yorum_veya_cop_mu(str(k.get("baslik") or ""), str(k.get("sart") or ""))
    ]
    birlesik.sort(
        key=lambda x: (
            _tarih_obj_coz(x.get("tarih") or x.get("taranma_zamani")) or datetime(2000, 1, 1, tzinfo=timezone.utc),
            tr_norm(x.get("kaynak", "")),
            tr_norm(x.get("baslik", "")),
            str(x.get("link") or ""),
        ),
        reverse=True,
    )
    return birlesik[:MAX_KAYIT], gercekten_yeni


def suresi_dolanlari_temizle(dosya: str, bugun_key: str) -> Tuple[int, int]:
    if not os.path.exists(dosya):
        return 0, 0
    mevcut = json_yukle(dosya)
    kalan = [k for k in mevcut if not kayit_suresi_doldu_mu(k, bugun_key)]
    silinen = len(mevcut) - len(kalan)
    if silinen > 0:
        atomik_json_kaydet(dosya, kalan)
    return silinen, len(kalan)


def ai_editor_ile_iyilestir(kayitlar: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    saglayici = aktif_ai_saglayicisi()
    if not saglayici or not kayitlar:
        return kayitlar

    # OpenRouter ücretsiz model yoğunluk/404/429 verirse sırayla yedek ücretsiz modellere geç
    denenecek_modeller: List[str] = [AI_MODEL]
    if saglayici == "openrouter":
        for yedek in (
            "openrouter/free",
            "google/gemini-2.5-flash",
        ):
            if yedek not in denenecek_modeller:
                denenecek_modeller.append(yedek)
    denenecek_modeller = denenecek_modeller[:2]

    sistem_mesaji = (
        "Sen bir Türkiye e-ticaret fırsat editörüsün. Sana JSON dizisi olarak ürün/kampanya kayıtları verilecek. "
        "Her kayıt için yalnızca gerçekten indirim, fırsat veya kupon içerenleri 'gecerli': true olarak işaretle; "
        "yorum, değerlendirme, reklam, menü parçası, alakasız veya çöp metinleri 'gecerli': false yap. "
        "Geçerli kayıtların 'baslik' alanını gereksiz kelimelerden arındırıp kısa, net ve anlaşılır Türkçe ürün/kampanya adı yap (en fazla 100 karakter). "
        "SADECE JSON dizisi döndür: [{\"i\":0,\"gecerli\":true,\"baslik\":\"...\"}]"
    )

    paket_boyutu = 40
    sonuc: List[Dict[str, Any]] = []
    toplam_elenen = 0
    toplam_duzenlenen = 0

    for bas in range(0, len(kayitlar), paket_boyutu):
        paket = kayitlar[bas:bas + paket_boyutu]
        ozet_girdi = [
            {
                "i": idx,
                "kaynak": k.get("kaynak", ""),
                "baslik": k.get("baslik", ""),
                "eski_fiyat": k.get("eski_fiyat"),
                "yeni_fiyat": k.get("yeni_fiyat"),
                "indirim_orani": k.get("indirim_orani"),
                "kodlar": k.get("olasi_kodlar") or [],
            }
            for idx, k in enumerate(paket)
        ]

        basarili = False
        for model_adi in denenecek_modeller:
            try:
                if saglayici not in ("openrouter", "openai"):
                    return kayitlar

                payload = json.dumps({
                    "model": model_adi,
                    "messages": [
                        {"role": "system", "content": sistem_mesaji},
                        {"role": "user", "content": json.dumps(ozet_girdi, ensure_ascii=False)},
                    ],
                    "temperature": 0.1,
                }).encode("utf-8")
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {AI_API_KEY}",
                }
                if saglayici == "openrouter":
                    headers["HTTP-Referer"] = "https://github.com/Staniss7/indirim-avcisi"
                    headers["X-Title"] = "Indirim Avcisi"

                req = urllib.request.Request(
                    f"{AI_BASE_URL}/chat/completions",
                    data=payload,
                    headers=headers,
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    veri = json.loads(resp.read().decode("utf-8", errors="ignore"))
                ham_yanit = str(((veri.get("choices") or [{}])[0].get("message") or {}).get("content") or "")

                eslesme = re.search(r"\[.*\]", ham_yanit, re.S)
                if not eslesme:
                    print(f"[!] AI yanıtı JSON dizisi içermiyor ({model_adi}); sıradaki model deneniyor...")
                    continue

                duzenlemeler = json.loads(eslesme.group(0))
                harita = {int(d["i"]): d for d in duzenlemeler if isinstance(d, dict) and "i" in d}

                for idx, k in enumerate(paket):
                    karar = harita.get(idx)
                    if karar and karar.get("gecerli") is False:
                        toplam_elenen += 1
                        continue
                    eski_baslik = str(k.get("baslik") or "")
                    yeni_baslik = metin_temizle(karar.get("baslik", ""), 170) if karar else ""
                    if yeni_baslik and len(yeni_baslik) >= 6:
                        if yeni_baslik != eski_baslik:
                            toplam_duzenlenen += 1
                        k["baslik"] = yeni_baslik
                    sonuc.append(k)

                basarili = True
                break
            except Exception as exc:
                print(f"[!] AI çağrısı başarısız ({model_adi}): {str(exc)[:120]}")

        if not basarili:
            sonuc.extend(paket)

    print(f"[i] AI editör özeti: {toplam_duzenlenen} başlık sadeleştirildi, {toplam_elenen} alakasız kayıt elendi.")
    return sonuc


def _tg_kacis(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def telegram_ozet_gonder(toplam_aktif: int, yeni_kayitlar: List[Dict[str, Any]]) -> None:
    if not TELEGRAM_AKTIF:
        print("[i] Telegram: Bu çalıştırmada devre dışı (6 saatlik Regex modu).")
        return
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    if not yeni_kayitlar and not TELEGRAM_BOS_OZET:
        return

    satirlar = [f"<b>İndirim Avcısı Özeti</b> ({simdi_tr().strftime('%d.%m %H:%M')} TSİ)"]
    satirlar.append(f"Aktif fırsat: <b>{toplam_aktif}</b> | Yeni: <b>{len(yeni_kayitlar)}</b>")
    for k in yeni_kayitlar[:8]:
        kod = f" [{_tg_kacis(','.join(k['olasi_kodlar']))}]" if k.get("olasi_kodlar") else ""
        satirlar.append(f"• <b>{_tg_kacis(k.get('kaynak'))}:</b> {_tg_kacis(k.get('baslik'))}{kod}")

    payload = json.dumps({
        "chat_id": TELEGRAM_CHAT_ID,
        "text": "\n".join(satirlar),
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as _:
            print("[✓] Telegram özeti gönderildi.")
    except Exception as exc:
        print(f"[!] Telegram gönderilemedi: {str(exc)[:120]}")


# =============================================================================
# 7. ANA ÇALIŞTIRMA VE 6 SAATLİK DÖNGÜ
# =============================================================================
def tarama_turu_calistir(args: argparse.Namespace) -> None:
    bugun_key = bugun_tr_key()
    print(f"=== İndirim Avcısı v4.4 ({simdi_tr().strftime('%d.%m.%Y %H:%M')} TSİ) ===")

    if args.temizle:
        s1, k1 = suresi_dolanlari_temizle(CIKTI_DOSYASI, bugun_key)
        s2, k2 = suresi_dolanlari_temizle(TOPLULUK_DOSYASI, bugun_key)
        if not os.path.exists(CIKTI_DOSYASI):
            atomik_json_kaydet(CIKTI_DOSYASI, [])
        print(f"[✓] Temizlik tamam: {CIKTI_DOSYASI} (-{s1}, kalan {k1}) | {TOPLULUK_DOSYASI} (-{s2}, kalan {k2})")
        return

    ai_saglayici = aktif_ai_saglayicisi()
    if ai_saglayici:
        print(f"[i] AI Tarayıcı aktif ({ai_saglayici}).")
    elif AI_DEVRE_DISI:
        print("[i] --no-ai aktif; doğrudan HTML/Regex modunda çalışıyor.")
    else:
        print("[i] AI API anahtarı tanımlı değil; doğrudan HTML/Regex modunda çalışıyor.")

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

    ham_toplam = sum(adet for _, _, adet in ozet)
    tum_bulunanlar = tekillestir(tum_bulunanlar)
    tekil_toplam = len(tum_bulunanlar)
    if tum_bulunanlar:
        tum_bulunanlar = link_onizlemeleriyle_zenginlestir(tum_bulunanlar, max_istek=None)
    if ai_saglayici and tum_bulunanlar:
        tum_bulunanlar = ai_editor_ile_iyilestir(tum_bulunanlar)
    ai_sonrasi_toplam = len(tum_bulunanlar)

    print("\n--- SİTE ÖZETİ (Ham Tarama) ---")
    for ad, durum, adet in ozet:
        print(f"  {durum:<5} | {adet:>3} fırsat | {ad}")
    print("-------------------------------")
    print(f"[i] Ham özet toplamı: {ham_toplam} | Marka/link tekilleştirme sonrası: {tekil_toplam}")
    if ai_saglayici:
        print(f"[i] AI editör elemesi sonrası: {ai_sonrasi_toplam} (elenen: {max(0, tekil_toplam - ai_sonrasi_toplam)})")

    if args.test:
        print("[i] TEST MODU: Dosyaya yazılmadı ve Telegram gönderilmedi.")
        for k in tum_bulunanlar[:20]:
            kod_str = f" | Kod: {','.join(k['olasi_kodlar'])}" if k.get("olasi_kodlar") else ""
            son_str = f" | Son: {k['son_tarih']}" if k.get("son_tarih") else ""
            print(f"  - [{k['kaynak']}] {k['baslik']}{kod_str}{son_str}")
        return

    s_top, k_top = suresi_dolanlari_temizle(TOPLULUK_DOSYASI, bugun_key)
    if s_top > 0:
        print(f"[i] {TOPLULUK_DOSYASI}: {s_top} süresi dolmuş kayıt silindi (kalan {k_top}).")

    eski_liste = json_yukle(CIKTI_DOSYASI)
    eski_json_metin = json.dumps(eski_liste, ensure_ascii=False, sort_keys=True)
    birlesik, yeni_eklenenler = arsiv_ile_birlestir(eski_liste, tum_bulunanlar, bugun_key)
    # Arşivdeki eski/görselsiz kayıtları da link ön izleme ve fiyat doğrulamadan geçir
    birlesik = link_onizlemeleriyle_zenginlestir(birlesik, max_istek=None, sadece_eksik=True)
    yeni_json_metin = json.dumps(birlesik, ensure_ascii=False, sort_keys=True)
    if os.path.exists(CIKTI_DOSYASI) and yeni_json_metin == eski_json_metin:
        print(f"[i] {CIKTI_DOSYASI} için değişiklik yok ({len(birlesik)}/{MAX_KAYIT} aktif fırsat).")
    else:
        atomik_json_kaydet(CIKTI_DOSYASI, birlesik)
        print(
            f"[✓] {CIKTI_DOSYASI} kaydedildi: {len(birlesik)}/{MAX_KAYIT} aktif fırsat "
            f"({len(yeni_eklenenler)} yeni)."
        )

    telegram_ozet_gonder(len(birlesik), yeni_eklenenler)


def main() -> None:
    global AI_DEVRE_DISI
    parser = argparse.ArgumentParser(description="İndirim Avcısı Seçili 12 Site Botu")
    parser.add_argument("--temizle", action="store_true", help="Yalnızca süresi dolan kayıtları temizle")
    parser.add_argument("--test", action="store_true", help="Kaydetmeden ve Telegram atmadan test et")
    parser.add_argument("--site", type=str, default="", help="Sadece adı eşleşen siteleri tara")
    parser.add_argument("--no-ai", action="store_true", help="AI anahtarı olsa bile yalnızca HTML/Regex modunda tara")
    parser.add_argument("--dongu", action="store_true", help="AI kapalıysa taramayı düzenli aralıkla (varsayılan 360 dk / 6 saat) tekrarla")
    parser.add_argument("--aralik", type=int, default=REGEX_DONGU_DAKIKA, help="Döngü bekleme süresi (dakika, varsayılan: 360)")
    args = parser.parse_args()

    AI_DEVRE_DISI = bool(args.no_ai)
    tarama_turu_calistir(args)

    if args.temizle or not args.dongu:
        return
    if args.test:
        print("[i] TEST MODU: --dongu yoksayıldı.")
        return
    if aktif_ai_saglayicisi():
        print("[i] AI modu aktif olduğu için 6 saatlik otomatik Regex döngüsü başlatılmadı.")
        return

    dakika = max(1, int(args.aralik or REGEX_DONGU_DAKIKA))
    while True:
        try:
            sonraki = (simdi_tr() + timedelta(minutes=dakika)).strftime("%H:%M")
            print(f"\n[i] Regex modu aktif: sonraki tarama {dakika} dk sonra (~{sonraki} TSİ). Çıkmak için Ctrl+C.")
            time.sleep(dakika * 60)
            tarama_turu_calistir(args)
        except KeyboardInterrupt:
            print("\n[i] Döngü kullanıcı tarafından durduruldu.")
            break
        except Exception as exc:
            print(f"[!] Döngü turunda beklenmeyen hata: {str(exc)[:160]}")


if __name__ == "__main__":
    main()
