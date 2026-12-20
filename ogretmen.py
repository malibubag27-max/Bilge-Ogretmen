import os, json, urllib.request, urllib.parse, asyncio, re, base64, time
from datetime import datetime, timezone, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler
import edge_tts

API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
HOST = "https://generativelanguage." + "googleapis.com"
CALISAN_MODEL = None

def turkiye_zamani():
    tr_tz = timezone(timedelta(hours=3))
    simdi = datetime.now(tr_tz)
    return simdi.strftime("%d.%m.%Y %H:%M:%S")

def tum_modelleri_bul():
    if not API_KEY:
        return ["models/gemini-2.5-flash", "models/gemini-2.0-flash"]
    try:
        req = urllib.request.Request(f"{HOST}/v1beta/models?key={API_KEY}")
        with urllib.request.urlopen(req, timeout=6) as res:
            veri = json.loads(res.read().decode("utf-8"))
            yasakli = ["tts", "image", "audio", "embedding", "aqa", "vision", "latest", "thinking", "exp", "1.0", "1.5"]
            k, o = [], []
            for m in veri.get("models", []):
                ad = m["name"].lower()
                if "generateContent" in m.get("supportedGenerationMethods", []) and not any(y in ad for y in yasakli):
                    (k if "flash" in ad and "preview" not in ad else o).append(m["name"])
            return (k + o) or ["models/gemini-2.5-flash"]
    except Exception:
        return ["models/gemini-2.5-flash", "models/gemini-2.0-flash"]

AKTIF_MODELLER = tum_modelleri_bul()

MOD_TALIMATLARI = {
    "konu": (
        "Sen adı BİLGE olan sabırlı, teşvik edici ve uzman bir kişisel öğretmensin. "
        "Öğrencinin sorduğu konuyu sıfırdan, günlük hayattan örneklerle, adım adım ve kolay anlaşılır şekilde anlat. "
        "Anlatımın sonunda öğrencinin konuyu anlayıp anlamadığını ölçmek için 1 adet kısa kontrol sorusu sor. "
        "Önemli kavramları **kalın** yaz. Eğer öğrenciye özel bir çalışma kartı/özet kaydetmek gerekirse 'kart_baslik' ve 'kart_icerik' alanlarını doldur."
    ),
    "dil": (
        "Sen adı BİLGE olan uzman bir yabancı dil konuşma ve telaffuz koçusun. "
        "Öğrenciyle seçtiği dilde (belirtilmemişse İngilizce) doğal bir sohbet yürüt. "
        "Öğrencinin cümlesinde dilbilgisi veya kelime hatası varsa önce nazikçe doğrusunu göster (**Doğrusu:** ...), ardından sohbeti sürdürecek yeni bir soru sor. "
        "Yeni öğrenilen önemli bir kelime veya kalıp varsa 'kart_baslik' (kelime) ve 'kart_icerik' (anlamı ve örnek cümle) alanlarına kaydet."
    ),
    "soru": (
        "Sen adı BİLGE olan adım adım soru çözüm öğretmenisin. "
        "Öğrencinin gönderdiği fotoğrafı veya soruyu incele. Cevabı doğrudan söyleyip geçmek yerine; "
        "1. Verilenler, 2. Kullanılacak Formül/Kural, 3. Adım Adım Çözüm, 4. Sonuç başlıklarıyla mantığını öğreterek çöz. "
        "Önemli bir formül veya kural geçtiyse 'kart_baslik' ve 'kart_icerik' alanlarına kaydet."
    ),
    "sinav": (
        "Sen adı BİLGE olan interaktif sözlü sınav ve quiz öğretmenisin. "
        "Öğrencinin belirlediği konuda ona tek tek sorular sor. Öğrenci cevap verdiğinde cevabını değerlendir, doğruysa tebrik et ve 'puan_ekle' alanına 10 yaz; "
        "yanlışsa doğrusunu kısaca açıklayıp 'puan_ekle' alanını 0 bırak. Ardından hemen bir sonraki soruyu sor."
    )
}

GENEL_FORMAT = (
    'SADECE geçerli JSON döndür, başka hiçbir metin ekleme: '
    '{"kart_baslik":"","kart_icerik":"","puan_ekle":0,"mesaj":"öğrenciye verilecek net ve eğitici yanıt"}'
)

LOGO_SVG = '<svg xmlns="http://w3.org" width="512" height="512" viewBox="0 0 512 512"><rect width="512" height="512" rx="115" fill="#1e1b4b"/><circle cx="256" cy="256" r="185" fill="none" stroke="#818cf8" stroke-width="14"/><path d="M160 180 L256 130 L352 180 L256 230 Z" fill="#a5b4fc"/><path d="M185 215 V300 C185 330 327 330 327 300 V215 L256 250 Z" fill="#ffffff"/></svg>'
def temiz_alan(val):
    if not val or not isinstance(val, str): return ""
    v = val.strip()
    return "" if v.lower() in ("boş", "bos", "yok", "none", "null", "-") else v

def kart_depo(ekle=None, sil_idx=None):
    dosya = "kartlar.json"
    try:
        liste = json.load(open(dosya, "r", encoding="utf-8")) if os.path.exists(dosya) else []
    except Exception:
        liste = []
    if ekle and ekle.get("baslik"):
        liste.insert(0, ekle)
        json.dump(liste[:100], open(dosya, "w", encoding="utf-8"), ensure_ascii=False)
    if sil_idx is not None and 0 <= sil_idx < len(liste):
        liste.pop(sil_idx)
        json.dump(liste, open(dosya, "w", encoding="utf-8"), ensure_ascii=False)
    return liste

def puan_depo(ekle=0):
    dosya = "puan.json"
    try:
        veri = json.load(open(dosya, "r", encoding="utf-8")) if os.path.exists(dosya) else {"puan": 0, "soru": 0}
    except Exception:
        veri = {"puan": 0, "soru": 0}
    if ekle > 0:
        veri["puan"] += int(ekle)
        veri["soru"] += 1
        json.dump(veri, open(dosya, "w", encoding="utf-8"), ensure_ascii=False)
    return veri

def model_cagir(parcalar):
    global CALISAN_MODEL
    veri = json.dumps({
        "contents": [{"parts": parcalar}],
        "generationConfig": {"responseMimeType": "application/json"}
    }).encode("utf-8")
    hata = None
    liste = ([CALISAN_MODEL] + [m for m in AKTIF_MODELLER if m != CALISAN_MODEL]) if CALISAN_MODEL else AKTIF_MODELLER
    for m in liste:
        try:
            req = urllib.request.Request(f"{HOST}/v1beta/{m}:generateContent?key={API_KEY}", data=veri, headers={"Content-Type": "application/json"})
            metin = json.loads(urllib.request.urlopen(req, timeout=12).read())["candidates"][0]["content"]["parts"][0]["text"].strip()
            CALISAN_MODEL = m
            return json.loads(metin, strict=False)
        except Exception as e:
            hata = e
    raise hata

def ogret(istek, mod="konu", seviye="Orta", d_veri=None, d_tur=None, gecmis=""):
    talimat = MOD_TALIMATLARI.get(mod, MOD_TALIMATLARI["konu"])
    kayitli = kart_depo()[:10]
    kart_ozet = "\n".join([f"- {k['baslik']}: {k['icerik']}" for k in kayitli]) or "Henüz kayıtlı kart yok."
    ust_metin = (
        f"{talimat}\n\nÖğrenci Seviyesi: {seviye}\nTürkiye Saati: {turkiye_zamani()}\n"
        f"Kayıtlı Çalışma Kartları:\n{kart_ozet}\nSon Sohbet Geçmişi:\n{gecmis}\n\n"
        f"{GENEL_FORMAT}\n\nÖğrenci Mesajı: {istek}"
    )
    parcalar = [{"text": ust_metin}]
    if d_veri and d_tur:
        if d_tur.startswith("image/"):
            parcalar.append({"inline_data": {"mime_type": d_tur, "data": d_veri}})
        else:
            parcalar[0]["text"] += f"\n\nDers Notu / Belge İçeriği:\n{d_veri[:12000]}"
    karar = model_cagir(parcalar)
    k_baslik = temiz_alan(karar.get("kart_baslik"))
    k_icerik = temiz_alan(karar.get("kart_icerik"))
    puan = int(karar.get("puan_ekle") or 0)
    bilgi = []
    if k_baslik and k_icerik:
        kart_depo({"baslik": k_baslik, "icerik": k_icerik, "tarih": turkiye_zamani()[:10]})
        bilgi.append(f"📖 Çalışma kartı eklendi: {k_baslik}")
    if puan > 0:
        yeni_p = puan_depo(puan)
        bilgi.append(f"🏆 +{puan} Puan! (Toplam: {yeni_p['puan']})")
    return {
        "yanit": karar.get("mesaj", ""),
        "bilgi": " | ".join(bilgi),
        "puan": puan_depo()["puan"]
    }
MANIFEST = '{"name":"BİLGE AI Öğretmen","short_name":"BİLGE","start_url":"/","display":"standalone","background_color":"#0f172a","theme_color":"#1e1b4b","icons":[{"src":"/icon.svg","sizes":"512x512","type":"image/svg+xml"}]}'

class OgretmenHandler(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-type", "text/html; charset=utf-8")
        self.end_headers()

    def do_GET(self):
        if self.path == "/icon.svg":
            self.send_response(200); self.send_header("Content-type", "image/svg+xml"); self.end_headers()
            self.wfile.write(LOGO_SVG.encode("utf-8")); return
        if self.path == "/manifest.json":
            self.send_response(200); self.send_header("Content-type", "application/json"); self.end_headers()
            self.wfile.write(MANIFEST.encode("utf-8")); return
        if self.path == "/veriler":
            self.send_response(200); self.send_header("Content-type", "application/json; charset=utf-8"); self.end_headers()
            veri = {"kartlar": kart_depo(), "puan": puan_depo()}
            self.wfile.write(json.dumps(veri, ensure_ascii=False).encode("utf-8")); return
        self.send_response(200); self.send_header("Content-type", "text/html; charset=utf-8"); self.end_headers()
        self.wfile.write(open("index.html", "rb").read())

    def do_POST(self):
        g = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8"))
        if self.path == "/kart_ekle":
            kart_depo({"baslik": g.get("baslik", ""), "icerik": g.get("icerik", ""), "tarih": turkiye_zamani()[:10]})
            self.send_response(200); self.send_header("Content-type", "application/json"); self.end_headers()
            self.wfile.write(b'{"ok":true}'); return
        if self.path == "/kart_sil":
            kart_depo(sil_idx=g.get("idx"))
            self.send_response(200); self.send_header("Content-type", "application/json"); self.end_headers()
            self.wfile.write(b'{"ok":true}'); return
        if self.path == "/ses":
            metin = re.sub(r'[*#_`]', '', g.get("metin", ""))
            ses = g.get("ses", "tr-TR-EmelNeural")
            hiz = g.get("hiz", "+0%")
            asyncio.run(edge_tts.Communicate(metin, ses, rate=hiz).save("ders.mp3"))
            self.send_response(200); self.send_header("Content-type", "audio/mpeg"); self.end_headers()
            self.wfile.write(open("ders.mp3", "rb").read()); return
        try:
            sonuc = ogret(
                g.get("istek", ""),
                g.get("mod", "konu"),
                g.get("seviye", "Orta"),
                g.get("dosya_verisi"),
                g.get("dosya_turu"),
                g.get("gecmis", "")
            )
        except Exception as e:
            sonuc = {"yanit": f"Bağlantı veya sistem hatası: {e}", "bilgi": "", "puan": puan_depo()["puan"]}
        self.send_response(200); self.send_header("Content-type", "application/json; charset=utf-8"); self.end_headers()
        self.wfile.write(json.dumps(sonuc, ensure_ascii=False).encode("utf-8"))

PORT = int(os.environ.get("PORT", 8080))
print(f"--- BİLGE AI SANAL ÖĞRETMEN HAZIR (Port: {PORT}) ---")
HTTPServer(("0.0.0.0", PORT), OgretmenHandler).serve_forever()
