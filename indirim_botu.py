import re
import json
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
    "gununfirsatlari"
]

# Doğrudan HTML olarak taranacak kampanya ve kupon web siteleri
WEB_SITELERI = [
    {"isim": "Teknosa Kampanyalar", "url": "https://www.teknosa.com/kampanyalar"},
    {"isim": "Tatilsepeti Kampanyalar", "url": "https://www.tatilsepeti.com/kampanya"},
    {"isim": "KuponCepte", "url": "https://www.kuponcepte.com.tr"},
    {"isim": "Kuponla (Market)", "url": "https://kuponla.com/kategori/market/"},
    {"isim": "İndirim.in (Market & Gıda)", "url": "https://indirimkodu.indirim.in/kategori/market-gida"},
    {"isim": "İndirimKuponum (Market)", "url": "https://indirimkuponum.net/kupon-kategorisi/market/"},
    {"isim": "KuponBurada (Market & Gıda)", "url": "https://www.kuponburada.com/kategori/market-gida/"}
]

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


def rss_kaynagini_tara(kaynak_adi: str, rss_url: str) -> List[Dict]:
    """
    Belirtilen RSS adresine istek atar, XML verisini ayrıştırır ve 
    içinde indirim/kupon geçen fırsatları ayıklar.
    """
    bulunan_firsatlar = []
    
    # Sunucuların bot olduğumuzu anlayıp engellememesi için daha gerçekçi tarayıcı başlıkları
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"
    }

    try:
        print(f"[*] '{kaynak_adi}' taranıyor: {rss_url}")
        istek = urllib.request.Request(rss_url, headers=headers)
        
        with urllib.request.urlopen(istek, timeout=15) as yanit:
            print(f"[+] Bağlantı başarılı! Durum Kodu: {yanit.status}")
            xml_verisi = yanit.read()
            
        # XML ağacını parse et
        kok = ET.fromstring(xml_verisi)
        ogeler = kok.findall(".//item")
        
        print(f"[+] {len(ogeler)} adet güncel içerik bulundu. Analiz ediliyor...")

        for oge in ogeler:
            baslik = oge.findtext("title", default="")
            link = oge.findtext("link", default="")
            aciklama = oge.findtext("description", default="")
            tarih = oge.findtext("pubDate", default="")

            tam_metin = f"{baslik} {aciklama}"
            
            # Sadece gerçek indirim, kupon ve fırsat haberlerini yakalamak için net anahtar kelimeler
            anahtar_kelimeler = ["indirim", "kupon", "promosyon", "indirim kodu", "ücretsiz", "bedava", "kampanya", "fırsat", "bedavaya"]
            if any(re.search(rf"\b{kelime}\b", tam_metin.lower()) for kelime in anahtar_kelimeler):
                kodlar = metinden_kod_cikar(tam_metin)
                
                firsat = {
                    "kaynak": kaynak_adi,
                    "baslik": baslik.strip(),
                    "olasi_kodlar": kodlar,
                    "link": link.strip(),
                    "tarih": tarih.strip(),
                    "taranma_zamani": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                }
                bulunan_firsatlar.append(firsat)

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
    Herkese açık Telegram kanalının web önizleme sayfasını (t.me/s/kanal) tarar.
    Hiçbir API anahtarı veya ek kütüphane gerektirmez.
    """
    bulunan_firsatlar = []
    url = f"https://t.me/s/{kanal_adi}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"
    }

    try:
        print(f"[*] Telegram kanalı taranıyor: @{kanal_adi}")
        istek = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(istek, timeout=15) as yanit:
            html_icerik = yanit.read().decode("utf-8", errors="ignore")

        # Telegram web önizlemesindeki mesaj metinlerini ayıkla
        mesajlar = re.findall(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', html_icerik, re.DOTALL)
        
        if not mesajlar:
            print(f"[i] @{kanal_adi} kanalında herkese açık mesaj bulunamadı veya kanal adı geçersiz.")
            return []

        print(f"[+] @{kanal_adi} kanalından son {len(mesajlar)} mesaj çekildi. Analiz ediliyor...")

        for ham_mesaj in mesajlar:
            # HTML etiketlerini temizleyip düz metin haline getir
            temiz_mesaj = re.sub(r"<[^>]+>", " ", ham_mesaj)
            temiz_mesaj = re.sub(r"\s+", " ", temiz_mesaj).strip()

            kodlar = metinden_kod_cikar(temiz_mesaj)
            if kodlar:  # Sadece içinde indirim kodu yakalanan mesajları al
                firsat = {
                    "kaynak": f"Telegram (@{kanal_adi})",
                    "baslik": temiz_mesaj[:120] + ("..." if len(temiz_mesaj) > 120 else ""),
                    "olasi_kodlar": kodlar,
                    "link": url,
                    "tarih": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "taranma_zamani": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                }
                bulunan_firsatlar.append(firsat)

    except Exception as e:
        print(f"[!] Telegram tarama hatası (@{kanal_adi}): {e}")

    return bulunan_firsatlar


def web_sitesi_tara(site_adi: str, site_url: str) -> List[Dict]:
    """
    Belirtilen kampanya veya kupon web sitesinin HTML sayfasını tarar,
    başlık/link ikililerini ve olası indirim kodlarını ayıklar.
    """
    bulunan_firsatlar = []
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"
    }
    anahtar_kelimeler = ["indirim", "kupon", "kod", "kampanya", "fırsat", "tl", "%", "bedava", "hediye", "taksit"]

    try:
        print(f"[*] Web sitesi taranıyor: '{site_adi}' ({site_url})")
        istek = urllib.request.Request(site_url, headers=headers)
        with urllib.request.urlopen(istek, timeout=15) as yanit:
            html_icerik = yanit.read().decode("utf-8", errors="ignore")

        # <a href="...">...</a> bloklarını yakala
        link_eslesmeleri = re.findall(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html_icerik, re.DOTALL | re.IGNORECASE)
        gorulen_basliklar = set()

        for href, icerik in link_eslesmeleri:
            # HTML etiketlerini ve fazla boşlukları temizle
            temiz_baslik = re.sub(r"<[^>]+>", " ", icerik)
            temiz_baslik = re.sub(r"\s+", " ", temiz_baslik).strip()

            # Çok kısa veya çok uzun alakasız linkleri atla
            if len(temiz_baslik) < 18 or len(temiz_baslik) > 140:
                continue
            if temiz_baslik in gorulen_basliklar:
                continue

            if any(k in temiz_baslik.lower() for k in anahtar_kelimeler):
                gorulen_basliklar.add(temiz_baslik)
                tam_link = href
                if href.startswith("/"):
                    temel = re.match(r"^(https?://[^/]+)", site_url)
                    if temel:
                        tam_link = temel.group(1) + href

                kodlar = metinden_kod_cikar(temiz_baslik)
                bulunan_firsatlar.append({
                    "kaynak": site_adi,
                    "baslik": temiz_baslik,
                    "olasi_kodlar": kodlar,
                    "link": tam_link if tam_link.startswith("http") else site_url,
                    "tarih": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "taranma_zamani": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                })

                # Her siteden en güncel/alakalı 12 fırsatı al (şişmeyi önlemek için)
                if len(bulunan_firsatlar) >= 12:
                    break

        print(f"[+] '{site_adi}' üzerinden {len(bulunan_firsatlar)} fırsat bulundu.")
    except urllib.error.HTTPError as e:
        print(f"[!] HTTP Engeli/Hatası ({site_adi}): {e.code} - {e.reason}")
    except Exception as e:
        print(f"[!] Web sitesi tarama hatası ({site_adi}): {e}")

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
    kayıtları temizler ve yeni gelen fırsatları listenin en üstüne ekleyerek biriktirir.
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
        if not tarih_son_1_ay_mi(firsat.get("tarih", "")):
            continue
        anahtar = (firsat.get("kaynak", ""), firsat.get("baslik", ""))
        if anahtar not in mevcut_anahtarlar:
            yeni_eklenenler.append(firsat)
            mevcut_anahtarlar.add(anahtar)

    # Eski veriler içinden de son 1 ay içinde olanları tut
    guncel_eski_veriler = [
        v for v in eski_veriler
        if tarih_son_1_ay_mi(v.get("tarih", "") or v.get("taranma_zamani", ""))
    ]

    birlesik_liste = (yeni_eklenenler + guncel_eski_veriler)[:200]

    try:
        with open(dosya_adi, "w", encoding="utf-8") as f:
            json.dump(birlesik_liste, f, ensure_ascii=False, indent=4)
        print(f"[✓] {len(yeni_eklenenler)} yeni fırsat eklendi. Son 1 aya ait toplam: {len(birlesik_liste)} kayıt ('{dosya_adi}').")
    except IOError as e:
        print(f"[!] Dosya kaydetme hatası: {e}")


# ==============================================================================
# ANA ÇALIŞTIRMA BLOĞU
# ==============================================================================

if __name__ == "__main__":
    print("==================================================")
    print("  TÜRKİYE E-TİCARET İNDİRİM KODU BOTU v1.0")
    print("==================================================\n")

    tum_sonuclar = []

    # 1. Gerçek RSS kaynaklarını tara
    for kaynak in KAYNAKLAR:
        sonuc = rss_kaynagini_tara(kaynak["isim"], kaynak["url"])
        tum_sonuclar.extend(sonuc)

    # 1.5. Herkese açık Telegram kanallarını tara
    for kanal in TELEGRAM_KANALLARI:
        tg_sonuc = telegram_kanalini_tara(kanal)
        tum_sonuclar.extend(tg_sonuc)

    # 1.6. Özel eklenen kampanya ve kupon web sitelerini tara
    for site in WEB_SITELERI:
        web_sonuc = web_sitesi_tara(site["isim"], site["url"])
        tum_sonuclar.extend(web_sonuc)

    # 2. Eğer gerçek kaynaklardan sonuç geldiyse ekrana yazdır ve kaydet
    if tum_sonuclar:
        print(f"\n[*] Canlı taramadan {len(tum_sonuclar)} potansiyel fırsat yakalandı:")
        for firsat in tum_sonuclar[:5]:  # Örnek olarak ilk 5 tanesini göster
            print(f"  - {firsat['baslik']}")
            if firsat['olasi_kodlar']:
                print(f"    Bulunan Kodlar: {', '.join(firsat['olasi_kodlar'])}")
        sonuclari_kaydet(tum_sonuclar)
    else:
        print("\n[i] Canlı taramadan şu an yeni veri çekilemedi (site engeli veya uygun içerik yok).")

    # 3. Kod yakalama algoritmasını örnek verilerle doğrula
    demo_test_calistir()
