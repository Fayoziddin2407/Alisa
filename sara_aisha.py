"""Sara + Aisha (STT/TTS) + Ollama agent. sara.py bilan bitta papkada turadi.
Ishga tushirish:  python sara_aisha.py"""
import ctypes, difflib, json, os, re, subprocess, sys, urllib.parse, winsound

import requests
import speech_recognition as sr
import yt_dlp
from aisha_ai import AishaClient

import sara

KALIT = os.environ.get("AISHA_API_KEY")
if not KALIT:
    sys.exit("AISHA_API_KEY topilmadi. space.aisha.group dan kalit olib, setx bilan yozing.")
aisha = AishaClient(api_key=KALIT, timeout=30)
OVOZ_MODELI = "Gulnoza"

# ---------- Eshitish: Aisha STT (xato bo'lsa Google) ----------
_google = sara.tanigich.recognize_google

def stt(audio, language="uz-UZ", show_all=True):
    try:
        matn = aisha.stt(audio.get_wav_data(), language="uz").get("transcript", "")
        return {"alternative": [{"transcript": matn}]} if matn.strip() else {}
    except Exception as xato:
        print("Aisha STT xatosi, Google ishlatiladi:", xato)
        return _google(audio, language=language, show_all=show_all)

sara.tanigich.recognize_google = stt

# ---------- Gapirish: Aisha TTS (xato bo'lsa edge-tts) ----------
_edge, _mp3 = sara._fayl_tayyorla, sara.mp3_chal

def tts(matn):
    nom = sara.hashlib.md5(f"aisha{OVOZ_MODELI}{matn}".encode()).hexdigest()
    fayl = os.path.join(sara.KESH, nom + ".wav")
    if os.path.exists(fayl):
        return fayl
    try:
        aisha.tts(matn[:1000], model=OVOZ_MODELI, output_path=fayl + ".tmp")
        os.replace(fayl + ".tmp", fayl)
        return fayl
    except Exception as xato:
        print("Aisha TTS xatosi, edge-tts ishlatiladi:", xato)
        return _edge(matn)

def chal(fayl):
    if fayl.endswith(".wav"):
        winsound.PlaySound(fayl, winsound.SND_FILENAME)
    else:
        _mp3(fayl)

sara._fayl_tayyorla, sara.mp3_chal = tts, chal
sara.ILIK_GAPLAR = []          # oldindan yaratish balansni sarflamasin

# ---------- YouTube: topib, o'zi qo'yadi ----------
def qoshiq_qoy(sorov):
    if not sorov:
        sara.gapir("Qaysi qo'shiqni qo'yay?")
        sorov = sara.tingla()
    if not sorov:
        return
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": True}) as y:
            video = y.extract_info(f"ytsearch1:{sorov}", download=False)["entries"][0]
        sara.gapir("Qo'shiqni qo'yaman.")
        sara.gapir_kut()
        sara.brauzerda_och(f"https://www.youtube.com/watch?v={video['id']}")
    except Exception as xato:
        print("YouTube xatosi:", xato)
        sara.gapir("Qo'shiqni topa olmadim.")

MUSIQA = re.compile(r"\b(youtube\w*|yutub\w*|musiqa\w*|qo'shiq[\w']*|qo'shig[\w']*|klip\w*)")
QOY = re.compile(r"\b(qo'y\w*|qoy\w*|qidir\w*|chal\w*|eshit\w*|top\w*|izla\w*|yoq(ib)?)\b")
BOSHQA = re.compile(r"to'xta|keyingi|oldingi|o'chir|yop|papka|pauza")
KERAKSIZ = re.compile(r"\b(sara|youtube\w*|yutub\w*|musiqa\w*|qo'shiq[\w']*|qo'shig[\w']*|klip\w*|"
                      r"qo'y\w*|qoy\w*|qidir\w*|chal\w*|eshit\w*|top(ib)?|izla\w*|yoq(ib)?|"
                      r"ber\w*|menga|iltimos|och\w*|bitta)\b")

def musiqa_sorovi(matn):
    """Musiqa buyrug'i bo'lsa qidiruv matnini, bo'lmasa None qaytaradi."""
    m = sara.normallash(matn)
    if MUSIQA.search(m) and QOY.search(m) and not BOSHQA.search(m):
        return " ".join(KERAKSIZ.sub(" ", m).split())
    return None

_ishla = sara.ishla

def ishla(variantlar):
    sorov = musiqa_sorovi(variantlar[0])
    if sorov is not None:
        qoshiq_qoy(sorov)
        return False
    return _ishla(variantlar)

sara.ishla = ishla

# ---------- Ollama agent: yangi amallar ----------
def ruxsat(savol):
    """Xavfli amal: faqat sichqoncha/klaviatura bilan tasdiqlanadi (standart: Yo'q)."""
    sara.gapir("Ekranda tasdiqlang.")
    return ctypes.windll.user32.MessageBoxW(0, savol, "Sara ruxsat so'rayapti",
                                            0x4 | 0x30 | 0x100 | 0x40000) == 6

def eng_yaqin(nom, papkalar, faqat=None):
    topildi = {}
    for p in papkalar:
        for ildiz, ichki, fayllar in os.walk(p):
            ichki[:] = [d for d in ichki if not d.startswith(".") and d != "node_modules"]
            for f in fayllar:
                asos, kengaytma = os.path.splitext(f.lower())
                if (not faqat or kengaytma == faqat) and "uninstall" not in asos:
                    topildi.setdefault(asos, os.path.join(ildiz, f))
    nom = nom.lower().strip()
    mos = [k for k in topildi if nom and nom in k] or difflib.get_close_matches(nom, topildi, 1, 0.7)
    return topildi[min(mos, key=len)] if mos else None

def dastur_och(nom):
    papkalar = [os.path.expandvars(p + r"\Microsoft\Windows\Start Menu\Programs")
                for p in ("%ProgramData%", "%APPDATA%")]
    yol = eng_yaqin(nom, papkalar, ".lnk")
    if not yol:
        return f"{nom} dasturi topilmadi."
    os.startfile(yol)
    return f"{nom} ochilmoqda."

def fayl_och(nom):
    yol = eng_yaqin(nom, [sara.papka_yoli(p) for p in
                          ("Desktop", "Documents", "Downloads", "Music", "Videos", "Pictures")
                          if sara.papka_yoli(p) != os.path.expanduser("~")])
    if not yol:
        return "Fayl topilmadi."
    xavfli = yol.lower().endswith((".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".lnk", ".reg"))
    if xavfli and not ruxsat(f"Shu fayl ishga tushirilsinmi?\n{yol}"):
        return "Bekor qildim."
    os.startfile(yol)
    return "Fayl ochilmoqda."

def papka_yarat(nom):
    nom = re.sub(r'[\\/:*?"<>|.]', "", nom).strip() or "Yangi papka"
    os.makedirs(os.path.join(sara.papka_yoli("Desktop"), nom), exist_ok=True)
    return f"{nom} papkasi yaratildi."

TUGMALAR = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "enter": 0x0D, "esc": 0x1B,
            "tab": 0x09, "space": 0x20, "delete": 0x2E, "backspace": 0x08, "up": 0x26,
            "down": 0x28, "left": 0x25, "right": 0x27, "f4": 0x73, "f5": 0x74, "f11": 0x7A}
XAVFSIZ = {"esc", "tab", "space", "up", "down", "left", "right", "f5", "f11",
           "ctrl+c", "ctrl+t", "ctrl+a", "ctrl+s", "ctrl+z", "alt+tab", "win+d"}

def tugma(nom):
    nom = nom.lower().replace(" ", "")
    kodlar = [TUGMALAR.get(k) or (ord(k.upper()) if len(k) == 1 else None) for k in nom.split("+")]
    if None in kodlar:
        return "Bunday tugmani bilmayman."
    if nom not in XAVFSIZ and not ruxsat(f"{nom} tugmasi bosilsinmi?"):
        return "Bekor qildim."
    sara.kombinatsiya(*kodlar)
    return "Bajarildi."

def aylantir(yon):
    ctypes.windll.user32.mouse_event(0x0800, 0, 0, -600 if "past" in yon.lower() else 600, 0)
    return "Bajarildi."

def sayt_och(url):
    url = url if url.startswith(("http://", "https://")) else "https://" + url
    sara.brauzerda_och(url)
    return "Sayt ochilmoqda."

def yozish(matn):
    sara.gapir("Oynani tanlang, uch soniya.")
    sara.gapir_kut()
    sara.time.sleep(3)
    sara.matn_yoz(" ".join(matn.split()))
    return "Yozdim."

def buyruq(kod):
    if not ruxsat(f"PowerShell buyrug'i bajarilsinmi? Tushunmasangiz Yo'q bosing.\n\n{kod}"):
        return "Bekor qildim."
    r = subprocess.run(["powershell", "-NoProfile", "-Command", kod],
                       capture_output=True, text=True, errors="ignore", timeout=60)
    print(r.stdout, r.stderr)
    return "Buyruq bajarildi." if r.returncode == 0 else "Buyruqda xato chiqdi."

AMALLAR = {"musiqa": qoshiq_qoy, "dastur": dastur_och, "fayl": fayl_och, "papka": papka_yarat,
           "tugma": tugma, "aylantir": aylantir, "sayt": sayt_och, "yoz": yozish, "powershell": buyruq}

TIZIM = """Sen Windows kompyuterini boshqaradigan yordamchisan. Faqat JSON qaytar:
{"amal": "...", "qiymat": "..."}
amal turlari: musiqa (qo'shiq nomi), dastur (dastur nomi), fayl (fayl nomi), papka (yangi papka nomi),
tugma (masalan ctrl+w, enter), aylantir (past yoki tepa), sayt (manzil), yoz (yoziladigan matn),
powershell (boshqa amal uchun bitta buyruq), javob (oddiy savol yoki tushunarsiz gap).
Aniq buyruq bo'lmasa, javob tanla."""

_suhbat = sara.ollama_gapir

def agent(gap):
    try:
        r = requests.post(sara.OLLAMA_URL, timeout=90, json={
            "model": sara.OLLAMA_MODEL, "stream": False, "format": "json", "keep_alive": "30m",
            "options": {"temperature": 0, "num_ctx": 2048},
            "messages": [{"role": "system", "content": TIZIM}, {"role": "user", "content": gap}]})
        j = json.loads(r.json()["message"]["content"])
        amal = AMALLAR.get(j.get("amal"))
        if not amal:
            return _suhbat(gap)
        natija = amal(str(j.get("qiymat", "")))
        if natija:
            sara.gapir(natija)
        return True
    except Exception as xato:
        print("Agent xatosi:", xato)
        return _suhbat(gap)

sara.ollama_gapir = agent

if __name__ == "__main__":
    sara.main()