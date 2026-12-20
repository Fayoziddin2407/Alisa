import ast
import asyncio
import base64
import ctypes
import ctypes.wintypes as wt
import datetime
import difflib
import hashlib
import json
import operator
import os
import queue
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
import winsound
from collections import deque

try:
    import tkinter as tk
except ImportError:
    tk = None

import edge_tts
import numpy as np
import requests
import sounddevice as sd
import speech_recognition as sr

# Konsolda g'alati belgilar chiqsa, dastur yiqilmasin
try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

# ---------------- Ovoz sozlamalari ----------------
OVOZ = "uz-UZ-MadinaNeural"
TEZLIK = "+5%"
INGICHKALIK = "+8Hz"

tanigich = sr.Recognizer()
SAMPLE_RATE = 16000

# ---------------- Windows API ----------------
winmm = ctypes.windll.winmm
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
powrprof = ctypes.windll.powrprof

WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.GetForegroundWindow.restype = wt.HWND
kernel32.GetConsoleWindow.restype = wt.HWND

# Tushunilmagan buyruqlar shu faylga yoziladi (kod turgan papkada)
TUSHUNILMAGAN_FAYL = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "tushunilmagan.txt"
)

OYLAR = [
    "yanvar", "fevral", "mart", "aprel", "may", "iyun",
    "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr",
]
HAFTA_KUNLARI = [
    "dushanba", "seshanba", "chorshanba", "payshanba",
    "juma", "shanba", "yakshanba",
]

LATIFALAR = [
    "Dasturchi do'konga boradi. Xotini aytadi: bitta non ol, agar tuxum bo'lsa, o'nta ol. "
    "U o'nta non bilan qaytadi. Chunki tuxum bor edi.",
    "Kompyuter nima uchun shamollamaydi? Chunki unda doim oynalar ochiq turadi, lekin u hech qachon sovqotmaydi.",
    "Bir dasturchidan so'rashdi: nega qorong'ida ishlaysiz? U dedi: chunki xatolar yorug'likda ko'rinadi.",
]


# ---------------- Kichik oyna bilan aloqa ----------------
# Boshqa oqimlar oynaga to'g'ridan-to'g'ri tegmaydi, faqat navbatga yozadi.
oyna_navbat = queue.Queue()
OYNA_BOR = False


def oynaga(kim, matn):
    """kim: "Siz", "Alisa", "holat" (yuqoridagi qator) yoki "chiqish"."""
    if OYNA_BOR:
        oyna_navbat.put((kim, matn))


# ---------------- Ovoz chiqarish (orqa fonda, kesh bilan) ----------------
def mp3_chal(fayl):
    winmm.mciSendStringW("close alisa", None, 0, 0)
    winmm.mciSendStringW(f'open "{fayl}" type mpegvideo alias alisa', None, 0, 0)
    winmm.mciSendStringW("play alisa wait", None, 0, 0)
    winmm.mciSendStringW("close alisa", None, 0, 0)


KESH = os.path.join(tempfile.gettempdir(), "alisa_kesh")
os.makedirs(KESH, exist_ok=True)


async def _ovoz_yarat(matn, fayl):
    aloqa = edge_tts.Communicate(matn, OVOZ, rate=TEZLIK, pitch=INGICHKALIK)
    await aloqa.save(fayl)


def _fayl_tayyorla(matn):
    """Gap uchun mp3 yaratadi. Oldin yaratilgan bo'lsa, qayta yaratmaydi."""
    nom = hashlib.md5(f"{OVOZ}{TEZLIK}{INGICHKALIK}{matn}".encode()).hexdigest()
    fayl = os.path.join(KESH, nom + ".mp3")
    if not os.path.exists(fayl):
        vaqtincha = f"{fayl}.{threading.get_ident()}.tmp"
        asyncio.run(_ovoz_yarat(matn, vaqtincha))
        try:
            os.replace(vaqtincha, fayl)
        except OSError:
            if not os.path.exists(fayl):
                raise
    return fayl


# Ikki bosqichli konveyer: bitta gap yaratilayotganda oldingisi chalinadi
gap_navbat = queue.Queue()
fayl_navbat = queue.Queue()


def _yaratuvchi():
    while True:
        matn = gap_navbat.get()
        try:
            fayl = _fayl_tayyorla(matn)
        except Exception as xato:
            print("Ovoz xatosi:", xato)
            fayl = None
        fayl_navbat.put(fayl)
        gap_navbat.task_done()


def _chaluvchi():
    while True:
        fayl = fayl_navbat.get()
        if fayl:
            try:
                mp3_chal(fayl)
            except Exception as xato:
                print("Ovoz xatosi:", xato)
        fayl_navbat.task_done()


def gapir(matn):
    """Gapni navbatga qo'yadi va darhol qaytadi (kutmaydi)."""
    print("Alisa:", matn)
    oynaga("Alisa", matn)
    gap_navbat.put(matn)


def gapir_kut():
    """Aytilayotgan hamma gaplar tugashini kutadi."""
    gap_navbat.join()
    fayl_navbat.join()


# Tez-tez aytiladigan gaplar orqa fonda oldindan tayyorlab qo'yiladi
ILIK_GAPLAR = [
    "Ha yoki yo'q deng.", "Chrome ochilmoqda.", "Telegram ochilmoqda.",
    "Bloknot ochilmoqda.", "Kalkulyator ochilmoqda.", "Word ochilmoqda.",
    "Excel ochilmoqda.", "Sozlamalar ochilmoqda.", "Fayllar oynasi ochilmoqda.",
    "VS Code ochilmoqda.",
    "Ovoz balandlatildi.", "Ovoz pasaytirildi.", "Ovoz o'chirildi.",
    "Buyruqni tushunmadim. Qaytadan ayting yoki boshqa buyruq bering.",
    "Nimani qidiramiz?", "YouTube'da nimani qidiramiz?", "YouTube'da qidirilmoqda.",
    "Qaysi qo'shiqni qo'yaylik?", "Qo'shiq qidirilmoqda.",
    "Vaalaykum assalom! Sizga qanday yordam beray?", "Arzimaydi! Doim yordamga tayyorman.",
    "Bajarildi.", "Yaxshi, bekor qildim.", "Raqamni tushunmadim.",
    "Yaxshi, rahmat! O'zingiz qalaysiz?", "Hammasi joyida. Sizga qanday yordam beray?",
    "Assalomu alaykum. Mening ismim Alisa. Ishga tayyorman.",
    "Xatolik yuz berdi.", "Internet yoki ovozni tanish xizmatida xato.",
]


def _oldindan_yarat():
    for m in ILIK_GAPLAR:
        try:
            _fayl_tayyorla(m)
        except Exception:
            pass


# ---------------- Eshitish (gap tugashini tez aniqlaydi) ----------------
ESHIK = None   # shovqin darajasi


def shovqinni_ol():
    """Xona shovqinini o'lchaydi. Alisa gapirib bo'lgandan keyin, jim paytda chaqiriladi."""
    global ESHIK
    gapir_kut()
    time.sleep(0.3)
    blok = int(0.05 * SAMPLE_RATE)
    qiymatlar = []
    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1,
                            dtype="int16", blocksize=blok) as oqim:
            for _ in range(10):                       # 0,5 soniya
                data, _ = oqim.read(blok)
                qiymatlar.append(np.abs(data.astype(np.int32)).mean())
        ESHIK = max(400, min(float(np.median(qiymatlar)) * 3, 1500))
    except Exception as xato:
        print("Shovqinni o'lchab bo'lmadi:", xato)
        ESHIK = 600


def normallash(matn):
    """Google qaytargan har xil apostroflarni bitta ' ga keltiradi."""
    for b in "‘’ʻʼ`´":
        matn = matn.replace(b, "'")
    return " ".join(matn.lower().split())


def tingla():
    oynaga("holat", "Alisa gapirmoqda...")
    gapir_kut()   # Alisa gapirib bo'lguncha kutadi (o'z ovozini eshitmasligi uchun)
    if ESHIK is None:
        shovqinni_ol()
    print("\nEshityapman.>>> Gapiring!")
    oynaga("holat", "Eshityapman... gapiring")
    try:
        blok = int(0.05 * SAMPLE_RATE)         # 0,05 soniyalik bo'laklar
        oldingi = deque(maxlen=6)              # gap boshidan oldingi 0,3 soniya
        yozilgan = []
        gapirdi = False
        jim = 0
        boshlandi = time.time()

        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1,
                            dtype="int16", blocksize=blok) as oqim:
            while True:
                data, _ = oqim.read(blok)
                kuch = np.abs(data.astype(np.int32)).mean()

                if kuch > ESHIK:
                    if not gapirdi:
                        yozilgan.extend(oldingi)
                        gapirdi = True
                    jim = 0
                elif gapirdi:
                    jim += 1
                else:
                    oldingi.append(data)

                if gapirdi:
                    yozilgan.append(data)
                    if jim >= 12:              # 0,6 soniya jimlik, tugadi
                        break
                    if len(yozilgan) > 240:    # eng ko'pi bilan 12 soniya
                        break
                elif time.time() - boshlandi > 6:
                    print("Gap eshitilmadi.")
                    oynaga("holat", "Gap eshitilmadi")
                    return ""

        # oxiridagi ortiqcha jimlikni kesamiz: Google'ga kamroq yuboriladi
        if jim > 4:
            yozilgan = yozilgan[:-(jim - 4)]

        audio = np.concatenate(yozilgan)
        audio_data = sr.AudioData(audio.tobytes(), SAMPLE_RATE, 2)
        matn = tanigich.recognize_google(audio_data, language="uz-UZ")

        matn = normallash(matn)
        print("Siz:", matn)
        oynaga("Siz", matn)
        return matn

    except sr.UnknownValueError:
        print("Gap tushunilmadi.")
        oynaga("holat", "Gap tushunilmadi")
        return ""
    except sr.RequestError:
        gapir("Internet yoki ovozni tanish xizmatida xato.")
        gapir_kut()
        time.sleep(5)      # internet yo'q bo'lsa, har 6 soniyada gapirib turmasin
        return ""
    except Exception as xato:
        print("Xato:", xato)
        return ""


# ---------------- Yordamchi funksiyalar ----------------
def bor(buyruq, *sozlar):
    """Buyruq ichida sozlardan biri bormi?
    - Qisqa so'zlar (<=4 harf) so'z boshida va ko'pi bilan 2 ta qo'shimcha harf bilan mos keladi
      ("disk" -> "diskda", lekin "ram" -> "ramazon" emas).
    - Uzun iboralar buyruq ichida to'g'ridan-to'g'ri qidiriladi.
    - Uzun bitta so'zlar (>=6 harf) xato yozilgan bo'lsa ham tutiladi (85% o'xshash)."""
    suzlar = buyruq.split()
    for s in sozlar:
        if len(s) <= 4 and " " not in s:
            if re.search(r"\b" + re.escape(s) + r"\w{0,2}\b", buyruq):
                return True
            continue
        if s in buyruq:
            return True
        if " " not in s and len(s) >= 6:
            for w in suzlar:
                if abs(len(w) - len(s)) <= 2 and \
                        difflib.SequenceMatcher(None, w, s).ratio() >= 0.85:
                    return True
    return False


# --- Savollarni buyruqlardan ajratish ---
SAVOL_RE = re.compile(
    r"\b(nima\w*|qanday\w*|qanaqa\w*|qaysi\w*|nega|nechun|kim|kimning|kimga|kimdan|kimni|"
    r"qayer\w*|qaerda|qachon|nechta|qancha|nechi|haqida|tushuntir\w*)\b"
)
# Savol so'zi bor, lekin aslida buyruq bo'lgan iboralar
BUYRUQ_ISTISNO = (
    "isming nima", "ismingiz nima", "kimsan", "kimsiz", "nima qila olasan",
    "qanday yordam", "nima gap", "qaysi wifi", "wifi nomi", "vayfay nomi",
    "qaysi tarmoq", "qaysi kun", "bugun nechanchi", "necha bo'ladi", "qancha bo'ladi",
    "soat nechi", "soat necha", "soat qancha", "vaqt nechi", "hozir soat",
    "batareya", "zaryad", "disk", "bo'sh joy", "ip manzil", "ob-havo", "ob havo", "obhavo",
    "operativ xotira", "yorqinlik",
)


def savol_mi(buyruq):
    for i in BUYRUQ_ISTISNO:
        if re.search(r"\b" + re.escape(i), buyruq):
            return False
    return bool(SAVOL_RE.search(buyruq))


# Ochish fe'li: "och", "ochib ber", "ishga tushir". "ochir" (o'chir) bunga kirmaydi.
OCH_RE = re.compile(r"\b(och|ochib|ochgin|oching|ochish|ochsang|ishga tushir\w*)\b")


def ochish_niyati(buyruq):
    """Ochish fe'li bor yoki buyruq juda qisqa (masalan, faqat "telegram")."""
    return bool(OCH_RE.search(buyruq)) or len(buyruq.split()) <= 3


HA_SOZLARI = {"ha", "xa", "ok", "okey", "ma'qul", "mayli", "xo'p", "albatta", "xop"}
YOQ_SOZLARI = {"yo'q", "yoq", "yo'", "yok", "bekor", "kerakmas", "kerak", "emas"}


def tasdiq():
    gapir("Ha yoki yo'q deng.")
    javob = tingla()
    sozlar = set(re.findall(r"[\w']+", javob))
    return bool(sozlar & HA_SOZLARI) and not (sozlar & YOQ_SOZLARI)


def tugma_bos(kod, marta=1):
    for _ in range(marta):
        user32.keybd_event(kod, 0, 0, 0)
        user32.keybd_event(kod, 0, 2, 0)


def kombinatsiya(*kodlar):
    """Bir nechta tugmani birga bosadi (masalan Ctrl+C)."""
    for k in kodlar:
        user32.keybd_event(k, 0, 0, 0)
    for k in reversed(kodlar):
        user32.keybd_event(k, 0, 2, 0)


def brauzerda_och(url):
    webbrowser.open(url)


def qidir(sorov, sayt="google"):
    q = urllib.parse.quote(sorov)
    if sayt == "youtube":
        brauzerda_och("https://www.youtube.com/results?search_query=" + q)
    else:
        brauzerda_och("https://www.google.com/search?q=" + q)


def soat_ayt():
    hozir = datetime.datetime.now()
    gapir(f"Hozir soat {hozir.hour} dan {hozir.minute} daqiqa o'tdi.")


def sana_ayt():
    hozir = datetime.datetime.now()
    kun = HAFTA_KUNLARI[hozir.weekday()]
    gapir(f"Bugun {hozir.day} inchi {OYLAR[hozir.month - 1]}, {hozir.year} inchi yil, Haftaning {kun} kuni.")


def tushunilmagan_yoz(matn):
    try:
        with open(TUSHUNILMAGAN_FAYL, "a", encoding="utf-8") as f:
            f.write(matn + "\n")
    except OSError:
        pass


# ---------------- Ilovalarni ochish ----------------
def ilova_och(*variantlar):
    """Variantlarni ketma-ket sinaydi: nom yoki to'liq yo'l.
    Birinchi ishlagani bilan ochadi. Topilmasa False qaytaradi."""
    for v in variantlar:
        v = os.path.expandvars(v)
        try:
            if os.path.isabs(v) and not os.path.exists(v):
                continue
            os.startfile(v)
            print("Ochildi:", v)
            return True
        except Exception:
            continue
    return False


def ochish(nom, *variantlar):
    """Dastur ochilsa "ochilmoqda" deydi, ochilmasa "topilmadi" deydi."""
    if ilova_och(*variantlar):
        gapir(f"{nom} ochilmoqda.")
        return True
    for v in variantlar:                      # PATH dan qidirish
        yol = shutil.which(os.path.expandvars(v))
        if yol:
            try:
                os.startfile(yol)
                gapir(f"{nom} ochilmoqda.")
                return True
            except OSError:
                pass
    gapir(f"{nom} topilmadi. O'rnatilganini tekshiring.")
    return False


CHROME_YOLLARI = (
    "chrome",
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
)
VSCODE_YOLLARI = (
    r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
    r"%ProgramFiles%\Microsoft VS Code\Code.exe",
    r"%ProgramFiles(x86)%\Microsoft VS Code\Code.exe",
    "code",
)
TELEGRAM_YOLLARI = (
    r"%APPDATA%\Telegram Desktop\Telegram.exe",
    r"%LOCALAPPDATA%\Telegram Desktop\Telegram.exe",
    "tg://",
)

# DASTURLAR ro'yxatidagi nomlar uchun maxsus yo'llar
MAXSUS_YOLLAR = {
    "code": VSCODE_YOLLARI,
    "chrome": CHROME_YOLLARI,
}


def ishga_tushir(nishon, nom=""):
    yollar = MAXSUS_YOLLAR.get(nishon, (nishon,))
    ochish(nom or nishon, *yollar)


# ---------------- Raqamlarni tanish ----------------
BIRLIK = {
    "nol": 0, "bir": 1, "ikki": 2, "uch": 3, "to'rt": 4, "tort": 4,
    "besh": 5, "olti": 6, "yetti": 7, "sakkiz": 8, "to'qqiz": 9, "toqqiz": 9,
}
ONLIK = {
    "o'n": 10, "on": 10, "yigirma": 20, "o'ttiz": 30, "ottiz": 30,
    "qirq": 40, "ellik": 50, "oltmish": 60, "yetmish": 70,
    "sakson": 80, "to'qson": 90, "toqson": 90,
}


def sonni_top(matn):
    m = re.search(r"\d+", matn)
    if m:
        return int(m.group())
    jami, topildi = 0, False
    for s in matn.split():
        if s in ONLIK:
            jami += ONLIK[s]
            topildi = True
        elif s in BIRLIK:
            jami += BIRLIK[s]
            topildi = True
    return jami if topildi else None


# ---------------- Taymer ----------------
def taymer_tugadi(xabar):
    for _ in range(3):
        winsound.Beep(1000, 400)
    gapir(xabar)


def birlik_top(matn, default=60):
    if "soniya" in matn or "sekund" in matn:
        return 1
    if "soat" in matn:
        return 3600
    if "daqiqa" in matn or "minut" in matn:
        return 60
    return default


def taymer_qoy(buyruq):
    n = sonni_top(buyruq)
    koeff = birlik_top(buyruq)

    if n is None:
        gapir("Necha daqiqaga qo'yay?")
        javob = tingla()
        n = sonni_top(javob)
        koeff = birlik_top(javob)

    if not n:
        gapir("Raqamni tushunmadim.")
        return

    birlik = {1: "soniya", 60: "daqiqa", 3600: "soat"}[koeff]
    gapir(f"{n} {birlik}ga taymer qo'ydim.")
    t = threading.Timer(n * koeff, taymer_tugadi, args=(f"{n} {birlik} o'tdi. Vaqt tugadi!",))
    t.daemon = True
    t.start()


# ---------------- Papkalar va saytlar ----------------
def papka_yoli(nom):
    uy = os.path.expanduser("~")
    for yol in (os.path.join(uy, "OneDrive", nom), os.path.join(uy, nom)):
        if os.path.isdir(yol):
            return yol
    return uy


# Windows "shell:" nomlari papka boshqa joyga ko'chirilgan bo'lsa ham to'g'ri ishlaydi
PAPKALAR = [
    (("yuklab olingan", "yuklamalar", "downloads", "zagruzka"), "Yuklamalar", "shell:Downloads"),
    (("ish stoli", "desktop"), "Ish stoli", "shell:Desktop"),
    (("hujjatlar", "dokument", "documents"), "Hujjatlar", "shell:Personal"),
    (("rasmlar", "suratlar", "fotolar"), "Rasmlar", "shell:My Pictures"),
    (("videolar",), "Videolar", "shell:My Video"),
    (("musiqalar",), "Musiqalar", "shell:My Music"),
]

SAYTLAR = [
    (("instagram", "instagrem", "instagramm"), "Instagram", "https://www.instagram.com"),
    (("facebook", "feysbuk"), "Facebook", "https://www.facebook.com"),
    (("gmail", "pochta"), "Pochta", "https://mail.google.com"),
    (("github", "gitxab"), "GitHub", "https://github.com"),
    (("vikipediya", "wikipedia"), "Vikipediya", "https://uz.wikipedia.org"),
    (("chatgpt", "chat gpt"), "ChatGPT", "https://chatgpt.com"),
    (("gemini", "jemini"), "Gemini", "https://gemini.google.com"),
    (("claude", "klod"), "Claude", "https://claude.ai"),
    (("tiktok", "tik tok"), "TikTok", "https://www.tiktok.com"),
    (("linkedin",), "LinkedIn", "https://www.linkedin.com"),
    (("spotify",), "Spotify", "https://open.spotify.com"),
    (("kun.uz", "kun uz"), "Kun.uz", "https://kun.uz"),
    (("olx",), "OLX", "https://www.olx.uz"),
]

DASTURLAR = [
    (("vs code", "vscode", "vi es kod", "vs kod", "vs cod", "vskod",
      "visual studio", "vijual studio"), "VS Code", "code"),
    (("paint", "peynt", "chizish"), "Paint", "mspaint"),
    (("buyruq satri", "terminal"), "Buyruq satri", "cmd"),
    (("powershell", "pauershell"), "PowerShell", "powershell"),
    (("boshqaruv paneli",), "Boshqaruv paneli", "control"),
    (("qaychi", "snip"), "Qaychi", "snippingtool"),
    (("kamera",), "Kamera", "microsoft.windows.camera:"),
    (("wifi sozlama", "vayfay sozlama"), "Wi-Fi sozlamalari", "ms-settings:network-wifi"),
    (("bluetooth", "blyutuz"), "Bluetooth sozlamalari", "ms-settings:bluetooth"),
    (("yangilanish",), "Windows yangilanishi", "ms-settings:windowsupdate"),
    (("dasturlar ro'yxati", "dasturlarni o'chirish"), "Dasturlar ro'yxati", "appwiz.cpl"),
]

KLAVISHLAR = [
    (("oynalarni yig'", "oynalarni yig", "ish stolini ko'rsat"), (0x5B, 0x44), "Oynalar yig'ildi."),
    (("oynani almashtir", "keyingi oyna"), (0x12, 0x09), "Oyna almashtirildi."),
    (("yangi varaq", "yangi vkladka"), (0x11, 0x54), "Yangi varaq ochildi."),
    (("sahifani yangila",), (0x74,), "Sahifa yangilandi."),
    (("to'liq ekran", "tuliq ekran"), (0x7A,), "To'liq ekran."),
    (("nusxa ol", "nusxalash"), (0x11, 0x43), "Nusxa olindi."),
    (("joylashtir",), (0x11, 0x56), "Joylashtirildi."),
    (("hammasini tanla",), (0x11, 0x41), "Hammasi tanlandi."),
    (("saqla",), (0x11, 0x53), "Saqlandi."),
    (("ortga qayt",), (0x11, 0x5A), "Ortga qaytarildi."),
]

MEDIA = [
    (("pauza", "musiqani to'xtat", "musiqani toxtat", "davom et"), 0xB3, "Bajarildi."),
    (("keyingi qo'shiq", "keyingi musiqa", "keyingisi"), 0xB0, "Keyingi qo'shiq."),
    (("oldingi qo'shiq", "oldingi musiqa", "oldingisi"), 0xB1, "Oldingi qo'shiq."),
]


def topish(royxat, buyruq):
    for yozuv in royxat:
        if bor(buyruq, *yozuv[0]):
            return yozuv
    return None


# ---------------- Tizim ma'lumotlari ----------------
class QUVVAT(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


class XOTIRA(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def batareya_ayt():
    q = QUVVAT()
    kernel32.GetSystemPowerStatus(ctypes.byref(q))
    if q.BatteryLifePercent == 255 or q.BatteryFlag == 128:
        gapir("Batareya topilmadi. Kompyuter tarmoqdan ishlayapti.")
    else:
        holat = "zaryadlanmoqda" if q.ACLineStatus == 1 else "zaryadlanmayapti"
        gapir(f"Batareya {q.BatteryLifePercent} foiz, {holat}.")


def ip_ayt():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        gapir(f"Sizning IP manzilingiz {ip.replace('.', ' nuqta ')}.")
    except Exception:
        gapir("IP manzilni aniqlab bo'lmadi. Internetni tekshiring.")


def wifi_ayt():
    try:
        c = subprocess.run(
            ["netsh", "wlan", "show", "interfaces"],
            capture_output=True, text=True, errors="ignore",
        ).stdout
        m = re.search(r"^\s*SSID\s*:\s*(.+)$", c, re.M)
        if m:
            gapir(f"Siz {m.group(1).strip()} tarmog'iga ulangansiz.")
        else:
            gapir("Wi-Fi'ga ulanmagansiz.")
    except Exception:
        gapir("Wi-Fi ma'lumotini olib bo'lmadi.")


def disk_ayt():
    j = shutil.disk_usage("C:\\")
    gb = 1024 ** 3
    gapir(f"C diskda {j.free // gb} gigabayt bo'sh joy bor. Jami {j.total // gb} gigabayt.")


def xotira_ayt():
    x = XOTIRA()
    x.dwLength = ctypes.sizeof(XOTIRA)
    kernel32.GlobalMemoryStatusEx(ctypes.byref(x))
    gb = 1024 ** 3
    gapir(
        f"Xotira {x.dwMemoryLoad} foiz band. "
        f"Jami {round(x.ullTotalPhys / gb, 1)} gigabayt, "
        f"bo'sh {round(x.ullAvailPhys / gb, 1)} gigabayt."
    )


def yorqinlik_qoy(foiz):
    """Faqat noutbuklarda ishlaydi. Muvaffaqiyatli bo'lsa True qaytaradi."""
    foiz = max(0, min(100, foiz))
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods)"
             f".WmiSetBrightness(1,{foiz})"],
            capture_output=True, text=True, errors="ignore",
        )
        return r.returncode == 0 and not r.stderr.strip()
    except Exception:
        return False


# ---------------- Hisoblash (xavfsiz, eval ishlatilmaydi) ----------------
_AMALLAR = {
    ast.Add: operator.add, ast.Sub: operator.sub,
    ast.Mult: operator.mul, ast.Div: operator.truediv,
}

OPERATSIYA = {
    "qo'shuv": "+", "qo'shish": "+", "qo'sh": "+", "plyus": "+", "plus": "+",
    "ayiruv": "-", "ayirish": "-", "ayir": "-", "minus": "-",
    "ko'paytirish": "*", "ko'paytir": "*", "karra": "*", "marta": "*", "x": "*",
    "bo'lish": "/", "bo'lin": "/", "bo'l": "/",
}


def _hisob(tugun):
    if isinstance(tugun, ast.Expression):
        return _hisob(tugun.body)
    if isinstance(tugun, ast.Constant) and type(tugun.value) in (int, float):
        return tugun.value
    if isinstance(tugun, ast.UnaryOp) and isinstance(tugun.op, (ast.UAdd, ast.USub)):
        v = _hisob(tugun.operand)
        return v if isinstance(tugun.op, ast.UAdd) else -v
    if isinstance(tugun, ast.BinOp) and type(tugun.op) in _AMALLAR:
        return _AMALLAR[type(tugun.op)](_hisob(tugun.left), _hisob(tugun.right))
    raise ValueError("ruxsat etilmagan ifoda")


def hisobla(matn):
    """So'z yoki belgi bilan aytilgan misolni hisoblaydi. Tushunmasa None qaytaradi."""
    belgilar = re.findall(
        r"\d+(?:[.,]\d+)?|[^\W\d_]+(?:'[^\W\d_]+)*|[+\-*/()×:]", matn.lower()
    )
    chiqish, joriy = [], None
    for t in belgilar:
        if t in ONLIK or t in BIRLIK:                 # "yigirma besh" -> 25
            joriy = (joriy or 0) + (ONLIK[t] if t in ONLIK else BIRLIK[t])
            continue
        if joriy is not None:
            chiqish.append(str(joriy))
            joriy = None
        if t == "×":
            t = "*"
        elif t == ":":
            t = "/"
        t = OPERATSIYA.get(t, t)
        chiqish.append(t.replace(",", "."))
    if joriy is not None:
        chiqish.append(str(joriy))

    ifoda = " ".join(chiqish)
    if not ifoda or len(ifoda) > 60 or not re.fullmatch(r"[\d\s+\-*/().]+", ifoda):
        return None
    try:
        natija = _hisob(ast.parse(ifoda, mode="eval"))
    except Exception:
        return None
    if isinstance(natija, float):
        natija = round(natija, 4)
        if natija == int(natija):
            natija = int(natija)
    return natija


# ---------------- Eslatma daftari va matn yozish ----------------
def eslatma_fayli():
    return os.path.join(papka_yoli("Desktop"), "alisa_eslatmalar.txt")


def eslatma_yoz(matn):
    vaqt = datetime.datetime.now().strftime("%d.%m.%Y %H:%M")
    with open(eslatma_fayli(), "a", encoding="utf-8") as f:
        f.write(f"[{vaqt}] {matn}\n")


def eslatma_oqi():
    try:
        with open(eslatma_fayli(), encoding="utf-8") as f:
            qatorlar = [q.strip() for q in f if q.strip()][-5:]
        if qatorlar:
            gapir("Oxirgi eslatmalaringiz. " + ". ".join(qatorlar))
        else:
            gapir("Eslatmalar yo'q.")
    except FileNotFoundError:
        gapir("Hali eslatma yozilmagan.")


def matn_yoz(matn):
    """Matnni almashish buferiga qo'yib, faol oynaga joylaydi."""
    buyruq = "Set-Clipboard -Value '" + matn.replace("'", "''") + "'"
    kodlangan = base64.b64encode(buyruq.encode("utf-16-le")).decode()
    subprocess.run(
        ["powershell", "-NoProfile", "-EncodedCommand", kodlangan],
        capture_output=True,
    )
    kombinatsiya(0x11, 0x56)


# ---------------- Ollama (gap-gap qilib oqim bilan) ----------------
OLLAMA_MODEL = "gemma3:4b"
OLLAMA_URL = "http://localhost:11434/api/chat"
TIZIM_XABARI = (
    "Sen Alisa ismli, o'zbek tilida gapiradigan ovozli yordamchisan. "
    "Foydalanuvchi o'zbekcha gapiradi, savol ovoz orqali yozib olingani uchun "
    "so'zlar xato bo'lishi mumkin. Javobni faqat o'zbek tilida, juda qisqa (1-2 gap) ber. "
    "Emoji, ro'yxat, havola, yulduzcha va boshqa belgilarni ishlatma. "
    "Agar javobni aniq bilmasang, to'qima, 'Bilmayman' de."
)
suhbat = []


def tozala(matn):
    return re.sub(r"[*_#`>]", "", matn).strip()


def ollama_gapir(savol):
    """Javobni oqim bilan oladi va birinchi gap tayyor bo'lishi bilan ayta boshlaydi.
    Biror narsa aytilgan bo'lsa True qaytaradi."""
    suhbat.append({"role": "user", "content": savol})
    oxirgilar = suhbat[-4:]
    while oxirgilar and oxirgilar[0]["role"] != "user":
        oxirgilar = oxirgilar[1:]
    xabarlar = [{"role": "system", "content": TIZIM_XABARI}] + oxirgilar
    toliq, buf = "", ""
    try:
        with requests.post(
            OLLAMA_URL,
            json={
                "model": OLLAMA_MODEL,
                "messages": xabarlar,
                "stream": True,
                "keep_alive": "30m",
                "options": {"num_predict": 100, "temperature": 0.3, "num_ctx": 1024},
            },
            stream=True,
            timeout=90,
        ) as r:
            for qator in r.iter_lines():
                if not qator:
                    continue
                bolak = json.loads(qator)
                matn = bolak.get("message", {}).get("content", "")
                toliq += matn
                buf += matn
                while True:
                    m = re.search(r"(.+?[.!?])\s", buf, re.S)
                    if not m:
                        break
                    gap = tozala(m.group(1))
                    buf = buf[m.end():]
                    if gap:
                        gapir(gap)
                if bolak.get("done"):
                    break
        qoldiq = tozala(buf)
        if qoldiq:
            gapir(qoldiq)
    except Exception as xato:
        print("Ollama xatosi:", xato)

    if toliq.strip():
        suhbat.append({"role": "assistant", "content": tozala(toliq)})
        del suhbat[:-8]            # suhbat cheksiz o'sib ketmasin
        return True
    suhbat.pop()
    return False


def _ollama_qizdir():
    """Modelni oldindan xotiraga yuklaydi, birinchi javob sekin bo'lmasin."""
    try:
        requests.post(
            OLLAMA_URL,
            json={"model": OLLAMA_MODEL, "messages": [], "keep_alive": "30m"},
            timeout=120,
        )
    except Exception:
        pass


# ---------------- Oyna, dastur va saytlarni yopish ----------------
# tur:
#   "process" - jarayon nomi bo'yicha taskkill (nishon = .exe nomi)
#   "window"  - kerakli oynaga WM_CLOSE yuboriladi (nishon = OYNALAR kaliti)
#   "tab"     - faol brauzer varag'i (Ctrl+W), faqat sarlavhada nishon so'zi bo'lsa
YOPISH_BUYRUGI = {
    "chrome": (("chrome", "google chrome", "xrom", "krom", "hrom"), "window", "chrome", "Chrome"),
    "telegram": (("telegram", "telegramm", "telegrem"), "process", "Telegram.exe", "Telegram"),
    "bloknot": (("bloknot", "bloknod", "notepad"), "process", "notepad.exe", "Bloknot"),
    "paint": (("paint", "peynt"), "process", "mspaint.exe", "Paint"),
    "word": (("word", "vord"), "process", "WINWORD.EXE", "Word"),
    "excel": (("excel", "eksel"), "process", "EXCEL.EXE", "Excel"),
    "vscode": (("vs code", "vs kod", "vscode", "vi es kod", "visual studio"), "process", "Code.exe", "VS Code"),
    "calculator": (("kalkulyator", "kalkulator", "hisoblagich"), "process", "CalculatorApp.exe", "Kalkulyator"),
    "cmd": (("buyruq satri", "cmd", "terminal"), "process", "cmd.exe", "Buyruq satri"),
    "powershell": (("powershell", "pauershell"), "process", "powershell.exe", "PowerShell"),
    "snip": (("qaychi", "snipping tool", "snip"), "process", "SnippingTool.exe", "Qaychi"),
    "camera": (("kamera", "camera"), "process", "WindowsCamera.exe", "Kamera"),
    "wifi": (("wifi sozlama", "vayfay sozlama", "wi-fi sozlama"), "process", "SystemSettings.exe", "Wi-Fi sozlamalari"),
    "bluetooth": (("bluetooth", "blyutuz"), "process", "SystemSettings.exe", "Bluetooth sozlamalari"),
    "update": (("windows update", "yangilanish", "windows yangilanishi"), "process", "SystemSettings.exe", "Windows yangilanishi"),
    "settings": (("sozlamalar", "sozlama", "nastroyka"), "process", "SystemSettings.exe", "Sozlamalar"),
    "taskmgr": (("dispetcher", "task manager", "vazifalar dispetcheri"), "process", "Taskmgr.exe", "Vazifalar dispetcheri"),
    "control": (("boshqaruv paneli", "control panel"), "window", "control", "Boshqaruv paneli"),
    "programs": (("dasturlar ro'yxati", "dasturlarni ochirish", "dasturlarni o'chirish"), "window", "programs", "Dasturlar ro'yxati"),
    "explorer": (("fayllar oynasi", "fayl oynasi", "provodnik", "fayllar", "papka"), "window", "explorer", "Fayllar oynasi"),
    "downloads": (("yuklab olingan", "yuklamalar", "downloads", "zagruzka"), "window", "downloads", "Yuklamalar"),
    "desktop": (("ish stoli", "desktop"), "window", "desktop", "Ish stoli"),
    "documents": (("hujjatlar", "dokument", "documents"), "window", "documents", "Hujjatlar"),
    "pictures": (("rasmlar", "suratlar", "fotolar", "pictures"), "window", "pictures", "Rasmlar"),
    "videos": (("videolar", "videos"), "window", "videos", "Videolar"),
    "musicfolder": (("musiqalar", "music"), "window", "music", "Musiqalar"),
    "instagram": (("instagram", "instagrem", "instagramm"), "tab", ("instagram",), "Instagram"),
    "facebook": (("facebook", "feysbuk"), "tab", ("facebook",), "Facebook"),
    "gmail": (("gmail", "pochta", "elektron pochta"), "tab", ("gmail",), "Gmail"),
    "github": (("github", "gitxab"), "tab", ("github",), "GitHub"),
    "wikipedia": (("vikipediya", "wikipedia"), "tab", ("vikipediya", "wikipedia"), "Vikipediya"),
    "chatgpt": (("chatgpt", "chat gpt"), "tab", ("chatgpt",), "ChatGPT"),
    "gemini": (("gemini", "jemini"), "tab", ("gemini",), "Gemini"),
    "claude": (("claude", "klod"), "tab", ("claude",), "Claude"),
    "tiktok": (("tiktok", "tik tok"), "tab", ("tiktok",), "TikTok"),
    "linkedin": (("linkedin",), "tab", ("linkedin",), "LinkedIn"),
    "spotify": (("spotify",), "tab", ("spotify",), "Spotify"),
    "kunuz": (("kun.uz", "kun uz"), "tab", ("kun.uz", "kun uz"), "Kun.uz"),
    "olx": (("olx",), "tab", ("olx",), "OLX"),
    "youtube": (("youtube", "youtub", "yutub"), "tab", ("youtube",), "YouTube"),
    "maps": (("google maps", "xarita", "xaritani"), "tab", ("maps", "xarita"), "Google Maps"),
    "google": (("google qidiruv", "google", "qidiruv"), "tab", ("google",), "Google qidiruvi"),
    "translate": (("google translate", "tarjimon", "tarjima"), "tab", ("translate", "tarjimon"), "Google tarjimon"),
}

WM_CLOSE = 0x0010
EXPLORER = {"CabinetWClass"}

# kalit: (oyna sarlavhalari, oyna klasslari, taqqoslash usuli)
#   "teng"   - sarlavha ro'yxatdagilardan biriga aynan teng
#   "ichida" - sarlavhada ro'yxatdagilardan biri bor
# Sarlavha Windows tiliga bog'liq: boshqa tilda bo'lsa, shu yerga qo'shing.
OYNALAR = {
    "chrome": (("google chrome",), {"Chrome_WidgetWin_1"}, "ichida"),
    "control": (("control panel", "all control panel items", "boshqaruv paneli",
                 "панель управления", "все элементы панели управления"), EXPLORER, "teng"),
    "programs": (("programs and features", "dasturlar va komponentlar",
                  "программы и компоненты"), EXPLORER, "teng"),
    "explorer": (None, EXPLORER, "teng"),
    "downloads": (("downloads", "yuklamalar", "загрузки"), EXPLORER, "teng"),
    "desktop": (("desktop", "ish stoli", "рабочий стол"), EXPLORER, "teng"),
    "documents": (("documents", "hujjatlar", "документы"), EXPLORER, "teng"),
    "pictures": (("pictures", "rasmlar", "изображения"), EXPLORER, "teng"),
    "videos": (("videos", "videolar", "видео"), EXPLORER, "teng"),
    "music": (("music", "musiqalar", "музыка"), EXPLORER, "teng"),
}

# Saqlanadigan narsasi yo'q dasturlar majburan yopiladi.
# Telegram oddiy yopishda trayga ketadi, konsol dasturlari esa /f siz yopilmaydi.
MAJBURIY = {"Telegram.exe", "CalculatorApp.exe", "SnippingTool.exe", "WindowsCamera.exe",
            "SystemSettings.exe", "cmd.exe", "powershell.exe"}


def oyna_matni(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def oyna_klassi(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def oynani_yop(kalit):
    """Kerakli oynalarga WM_CLOSE yuboradi. Alisa'ning konsol oynasiga tegmaydi."""
    sarlavhalar, klasslar, usul = OYNALAR[kalit]
    o_zi = kernel32.GetConsoleWindow()
    topilgan = []

    def tekshir(hwnd, _):
        if hwnd == o_zi or not user32.IsWindowVisible(hwnd):
            return True
        if oyna_klassi(hwnd) not in klasslar:
            return True
        if sarlavhalar is None:
            topilgan.append(hwnd)
        else:
            m = oyna_matni(hwnd).strip().lower()
            if (usul == "teng" and m in sarlavhalar) or \
                    (usul == "ichida" and any(s in m for s in sarlavhalar)):
                topilgan.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(tekshir), 0)
    for h in topilgan:
        user32.PostMessageW(h, WM_CLOSE, 0, 0)
    return len(topilgan)


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


def o_zimning_jarayonlari():
    """Alisa jarayoni va uning barcha ota jarayonlari (terminal, py.exe va h.k.).
    "Buyruq satrini yoping" deganda Alisa ishlayotgan oyna yopilib ketmasligi uchun."""
    zanjir = {os.getpid(), os.getppid()}
    try:
        kernel32.CreateToolhelp32Snapshot.restype = wt.HANDLE
        kernel32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
        kernel32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.CloseHandle.argtypes = [wt.HANDLE]

        snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)     # TH32CS_SNAPPROCESS
        if snap in (None, 0, ctypes.c_void_p(-1).value):
            return zanjir
        ota = {}
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if kernel32.Process32FirstW(snap, ctypes.byref(pe)):
            while True:
                ota[pe.th32ProcessID] = pe.th32ParentProcessID
                if not kernel32.Process32NextW(snap, ctypes.byref(pe)):
                    break
        kernel32.CloseHandle(snap)

        korilgan = set()
        p = os.getpid()
        while p and p not in korilgan and len(korilgan) < 20:
            korilgan.add(p)
            zanjir.add(p)
            p = ota.get(p, 0)
    except Exception:
        pass
    return zanjir


def jarayon_bor(nom):
    try:
        c = subprocess.run(
            ["tasklist", "/fi", f"IMAGENAME eq {nom}", "/nh"],
            capture_output=True, text=True, errors="ignore",
        ).stdout
        return nom.lower() in c.lower()
    except Exception:
        return False


def jarayonni_yop(nishon, nom):
    majbur = nishon in MAJBURIY
    qator = ["taskkill", "/im", nishon]
    for pid in o_zimning_jarayonlari():            # Alisa va uning terminalini o'ldirmaymiz
        qator += ["/fi", f"PID ne {pid}"]
    if majbur:
        qator.insert(1, "/f")
    natija = subprocess.run(qator, capture_output=True, text=True, errors="ignore")
    if natija.returncode == 0:
        if majbur:
            gapir(f"{nom} yopildi.")
        else:
            gapir(f"{nom} yopilmoqda. Saqlash so'ralsa, javob bering.")
    elif not jarayon_bor(nishon):
        gapir(f"{nom} hozir ochiq emas.")
    else:
        gapir(f"{nom} yopilmadi.")


def varaqni_yop(kalitlar, nom):
    """Faqat faol oyna sarlavhasida shu sayt bo'lsa Ctrl+W bosadi."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd or hwnd == kernel32.GetConsoleWindow():
        gapir(f"Faol oynada {nom} ochiq emas, shuning uchun yopmadim.")
        return
    sarlavha = oyna_matni(hwnd).lower()
    if any(k in sarlavha for k in kalitlar):
        gapir(f"{nom} sahifasi yopilmoqda.")
        kombinatsiya(0x11, 0x57)                   # Ctrl+W
    else:
        gapir(f"Faol oynada {nom} ochiq emas, shuning uchun yopmadim.")


def yopish_buyruqni_bajar(buyruq):
    """Faqat aniq yopish fe'li bo'lsa ishlaydi."""
    if not re.search(r"\b(yop|berkit)", buyruq) or re.search(r"\b(yopma|berkitma)", buyruq):
        return False

    # Eng uzun mos kelgan so'z yutadi: "google chrome" -> Chrome, "wifi sozlama" -> Wi-Fi
    eng = None
    for yozuv in YOPISH_BUYRUGI.values():
        for alias in yozuv[0]:
            if re.search(r"\b" + re.escape(alias), buyruq):
                if eng is None or len(alias) > eng[0]:
                    eng = (len(alias), yozuv)
    if eng is None:
        return False

    _, (_, tur, nishon, nom) = eng
    if tur == "process":
        jarayonni_yop(nishon, nom)
    elif tur == "tab":
        varaqni_yop(nishon, nom)
    else:
        if oynani_yop(nishon):
            gapir(f"{nom} oynasi yopilmoqda.")
        else:
            gapir(f"{nom} oynasi topilmadi.")
    return True


# "yutubni och", "yutubga kir" kabi gaplarni tanish uchun
YT_OCH_RE = re.compile(r"\b(och|ochib|ochgin|oching|ochish|kir|kiring|kirgin|kirib)\b")


# ---------------- Bitta buyruqni bajarish ----------------
def ishla(buyruq):
    """Buyruqni bajaradi. Dasturni to'xtatish kerak bo'lsa True qaytaradi."""
    OCH = ochish_niyati(buyruq)

    # --- Yopish buyruqlari savollardan va ochish buyruqlaridan oldin tekshiriladi ---
    if yopish_buyruqni_bajar(buyruq):
        return False

    # --- Savollar to'g'ridan-to'g'ri Ollama'ga ketadi ---
    if savol_mi(buyruq):
        if not ollama_gapir(buyruq):
            gapir("Savolga javob topa olmadim. Ollama ishlayotganini tekshiring.")

    # --- Kalkulyator (hisoblashdan oldin: "hisoblagich" ichida "hisobla" bor) ---
    elif bor(buyruq, "kalkulyator", "kalkulator", "hisoblagich"):
        ochish("Kalkulyator", "calc.exe")

    # --- Eslatma, taymer, hisob ---
    elif bor(buyruq, "eslatmalarni o'qi", "eslatmalarni oqi", "eslatmalarim"):
        eslatma_oqi()

    elif bor(buyruq, "eslatma yoz", "yozib qo'y", "yozib qoy", "eslatma qo'y"):
        gapir("Nimani yozib qo'yay?")
        matn = tingla()
        if matn:
            eslatma_yoz(matn)
            gapir("Eslatma daftarga yozildi.")

    elif "taymer" in buyruq or (bor(buyruq, "eslat") and bor(buyruq, "daqiqa", "soniya", "soat")):
        taymer_qoy(buyruq)

    elif bor(buyruq, "hisobla", "hisoblab ber", "necha bo'ladi"):
        misol = re.sub(r"\b(hisoblab|hisobla|ber|necha|bo'ladi)\b", " ", buyruq)
        natija = hisobla(misol)
        if natija is None:
            gapir("Qaysi misolni hisoblaymiz?")
            misol = tingla()
            natija = hisobla(misol) if misol else None
        if natija is None:
            gapir("Misolni tushunmadim.")
        else:
            gapir(f"Javob: {str(natija).replace('.', ' nuqta ')}.")

    elif bor(buyruq, "yozib ber", "yozib tashla", "matn yoz"):
        gapir("Nimani yozay?")
        matn = tingla()
        if matn:
            gapir("Yoziladigan oynani tanlang. Uch soniya.")
            gapir_kut()
            time.sleep(3)
            matn_yoz(matn)

    # --- Tizim ma'lumotlari ---
    elif bor(buyruq, "batareya", "zaryad"):
        batareya_ayt()

    elif bor(buyruq, "ip manzil", "ay pi"):
        ip_ayt()

    elif bor(buyruq, "wifi nomi", "qaysi wifi", "vayfay nomi", "qaysi tarmoq"):
        wifi_ayt()

    elif bor(buyruq, "disk", "xotirada joy", "bo'sh joy"):
        disk_ayt()

    elif bor(buyruq, "operativ xotira", "ram", "xotira holati"):
        xotira_ayt()

    elif bor(buyruq, "yorqinlik", "yorug'lik"):
        n = sonni_top(buyruq)
        if n is None:
            gapir("Necha foiz qilay?")
            n = sonni_top(tingla())
        if n is None:
            gapir("Raqamni tushunmadim.")
        elif yorqinlik_qoy(n):
            gapir(f"Yorqinlik {min(n, 100)} foiz qilindi.")
        else:
            gapir("Yorqinlikni o'zgartirib bo'lmadi. Bu faqat noutbuklarda ishlaydi.")

    # --- Quvvat boshqaruvi ---
    elif bor(buyruq, "o'chirishni bekor", "ochirishni bekor"):
        subprocess.Popen(["shutdown", "/a"])
        gapir("Kompyuterni o'chirish bekor qilindi.")

    elif bor(buyruq, "uyqu rejimi", "uxla"):
        gapir("Kompyuter uyqu rejimiga o'tmoqda.")
        gapir_kut()
        powrprof.SetSuspendState(False, False, False)   # uyqu (gibernatsiya emas)

    elif bor(buyruq, "qayta ishga tushir", "perezagruzka", "restart"):
        gapir("Kompyuter qayta ishga tushirilsinmi?")
        if tasdiq():
            gapir("Qayta ishga tushirilmoqda.")
            gapir_kut()
            subprocess.Popen(["shutdown", "/r", "/t", "10"])
        else:
            gapir("Yaxshi, bekor qildim.")

    elif bor(buyruq, "tizimdan chiq", "akkauntdan chiq"):
        gapir("Tizimdan chiqilsinmi?")
        if tasdiq():
            subprocess.Popen(["shutdown", "/l"])
        else:
            gapir("Yaxshi, bekor qildim.")

    elif bor(buyruq, "savatni tozala", "korzinani tozala"):
        gapir("Chiqindi savati tozalansinmi?")
        if tasdiq():
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Clear-RecycleBin -Force"],
                capture_output=True,
            )
            gapir("Savat tozalandi.")
        else:
            gapir("Yaxshi, tegmadim.")

    # --- Musiqa tugmalari (musiqa qidiruvidan oldin) ---
    elif (yozuv := topish(MEDIA, buyruq)):
        tugma_bos(yozuv[1])
        gapir(yozuv[2])

    # --- Klavishlar ---
    elif (yozuv := topish(KLAVISHLAR, buyruq)):
        kombinatsiya(*yozuv[1])
        gapir(yozuv[2])

    # --- Papkalar, saytlar, qo'shimcha dasturlar ---
    elif OCH and (yozuv := topish(DASTURLAR, buyruq)):
        ishga_tushir(yozuv[2], yozuv[1])

    elif OCH and (yozuv := topish(PAPKALAR, buyruq)):
        try:
            os.startfile(yozuv[2])
            gapir(f"{yozuv[1]} papkasi ochilmoqda.")
        except OSError:
            gapir(f"{yozuv[1]} papkasini ochib bo'lmadi.")

    elif OCH and (yozuv := topish(SAYTLAR, buyruq)):
        gapir(f"{yozuv[1]} ochilmoqda.")
        brauzerda_och(yozuv[2])

    elif bor(buyruq, "xarita", "manzil top", "yo'l top", "google maps"):
        gapir("Qaysi joyni qidiramiz?")
        joy = tingla()
        if joy:
            gapir("Xaritada qidirilmoqda.")
            brauzerda_och("https://www.google.com/maps/search/" + urllib.parse.quote(joy))

    # --- Dasturlarni ochish ---
    elif OCH and bor(buyruq, "chrome", "xrom", "krom", "hrom"):
        ochish("Chrome", *CHROME_YOLLARI)

    elif OCH and bor(buyruq, "telegram", "telegramm", "telegrem"):
        ochish("Telegram", *TELEGRAM_YOLLARI)

    elif OCH and bor(buyruq, "bloknot", "bloknod", "notepad"):
        ochish("Bloknot", "notepad.exe")

    elif OCH and bor(buyruq, "word", "vord"):
        ochish("Word", "winword")

    elif OCH and bor(buyruq, "excel", "eksel"):
        ochish("Excel", "excel")

    elif OCH and bor(buyruq, "papka", "fayllar", "provodnik"):
        ochish("Fayllar oynasi", "explorer.exe")

    elif OCH and bor(buyruq, "sozlama", "nastroyka"):
        ochish("Sozlamalar", "ms-settings:")

    elif OCH and bor(buyruq, "dispetcher", "task manager"):
        ochish("Vazifalar dispetcheri", "taskmgr.exe")

    # --- Internet va qidiruv ---
    elif "youtub" in buyruq or "yutub" in buyruq:
        if YT_OCH_RE.search(buyruq):                  # "yutubni och", "yutubga kir"
            brauzerda_och("https://www.youtube.com")
        else:
            gapir("YouTube'da nimani qidiramiz?")
            savol = tingla()
            if savol:
                gapir("YouTube'da qidirilmoqda.")
                qidir(savol, "youtube")
            else:
                brauzerda_och("https://www.youtube.com")

    elif bor(buyruq, "musiqa", "qo'shiq", "qoshiq"):
        gapir("Qaysi qo'shiqni qo'yaylik?")
        savol = tingla()
        if savol:
            gapir("Qo'shiq qidirilmoqda.")
            qidir(savol, "youtube")

    elif bor(buyruq, "ob-havo", "ob havo", "obhavo"):
        gapir("Ob-havo ma'lumoti ochilmoqda.")
        qidir("Toshkent ob-havo")

    elif bor(buyruq, "tarjima"):
        gapir("Nimani tarjima qilamiz?")
        savol = tingla()
        if savol:
            gapir("Tarjima ochilmoqda.")
            brauzerda_och(
                "https://translate.google.com/?sl=auto&tl=uz&text="
                + urllib.parse.quote(savol)
            )

    elif bor(buyruq, "google", "qidir"):
        gapir("Nimani qidiramiz?")
        savol = tingla()
        if savol:
            qidir(savol)

    # --- Vaqt va sana ---
    elif bor(buyruq, "soat", "vaqt"):
        soat_ayt()

    elif bor(buyruq, "sana", "bugun nechanchi", "qaysi kun"):
        sana_ayt()

    # --- Ovoz balandligi ---
    elif bor(buyruq, "ovozni balandlat", "ovozni oshir", "baland"):
        gapir("Ovoz balandlatildi.")
        tugma_bos(0xAF, 5)

    elif bor(buyruq, "ovozni pasaytir", "ovozni kamaytir", "past"):
        gapir("Ovoz pasaytirildi.")
        tugma_bos(0xAE, 5)

    elif bor(buyruq, "ovozni o'chir", "ovozni ochir", "jim"):
        gapir("Ovoz o'chirildi.")
        tugma_bos(0xAD)

    # --- Kompyuter boshqaruvi ---
    elif bor(buyruq, "skrinshot", "ekran rasmi"):
        gapir("Ekran rasmi olinmoqda.")
        kombinatsiya(0x5B, 0x2C)   # Win + PrintScreen

    elif bor(buyruq, "kompyuterni qulfla", "kompyuterni blokla", "kompyuter qulflash"):
        gapir("Kompyuter qulflanmoqda.")
        gapir_kut()
        user32.LockWorkStation()

    elif bor(buyruq, "kompyuterni o'chir", "kompyuterni ochir", "kompyuterni o'chirish"):
        gapir("Kompyuter o'chirilsinmi?")
        if tasdiq():
            gapir("Kompyuter o'chirilmoqda. Xayr! Bekor qilish uchun o'chirishni bekor deng.")
            gapir_kut()
            subprocess.Popen(["shutdown", "/s", "/t", "15"])
        else:
            gapir("Yaxshi, o'chirmayman.")

    # --- Oddiy suhbat va o'yin-kulgi ---
    elif bor(buyruq, "latifa", "hazil"):
        gapir(random.choice(LATIFALAR))

    elif bor(buyruq, "tanga tashla", "yoki yolg'on", "gerb"):
        gapir(random.choice(["Gerb tushdi.", "Raqam tushdi."]))

    elif bor(buyruq, "tasodifiy son", "random son"):
        gapir(f"Tasodifiy son: {random.randint(1, 100)}.")

    elif bor(buyruq, "salom", "assalomu alaykum"):
        gapir("Vaalaykum assalom! Sizga qanday yordam beray?")

    elif bor(buyruq, "nima gap", "qalaysan", "qalaysiz", "yaxshimisan", "ishlar qalay"):
        gapir(random.choice([
            "Yaxshi, rahmat! O'zingiz qalaysiz?",
            "Hammasi joyida. Sizga qanday yordam beray?",
        ]))

    elif bor(buyruq, "isming", "ismingiz", "kimsan", "kimsiz"):
        gapir("Mening ismim Alisa. Men sizning ovozli yordamchingizman.")

    elif bor(buyruq, "rahmat", "tashakkur"):
        gapir("Arzimaydi! Doim yordamga tayyorman.")

    elif bor(buyruq, "nima qila olasan", "qanday yordam bera olasan", "buyruqlar"):
        gapir(
            "Men dasturlar va saytlarni ochaman va yopaman, taymer qo'yaman, eslatma yozaman, "
            "misollarni hisoblayman va musiqani boshqaraman. "
            "Batareya, IP manzil, Wi-Fi, disk va xotira holatini aytaman. "
            "Yana latifa aytaman va kompyuterni boshqaraman."
        )

    # --- To'xtatish (taymerni to'xtat kabi gaplar dasturni o'chirmasligi uchun aniq iboralar) ---
    elif bor(buyruq, "xayr", "dasturni to'xtat", "dasturni toxtat", "alisa to'xta", "alisa toxta"):
        gapir("Alisa to'xtadi. Xayr! Salomat bo'ling.")
        return True

    # --- Boshqa hamma narsa Ollama'ga ketadi ---
    else:
        tushunilmagan_yoz(buyruq)
        if not ollama_gapir(buyruq):
            gapir("Buyruqni tushunmadim. Qaytadan ayting yoki boshqa buyruq bering.")

    return False


# ---------------- Kichik oyna (ekran burchagida, doim ustda) ----------------
class KichikOyna:
    """Alisa nima eshitganini va nima deganini ko'rsatadigan kichik oyna.
    Faqat asosiy oqimda yaratiladi va yangilanadi (tkinter shuni talab qiladi)."""
    KENGLIK, BALANDLIK = 360, 200      # piksel, xohlaganingizcha o'zgartiring

    def __init__(self):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)     # matn xira chiqmasligi uchun
        except Exception:
            pass
        self.root = tk.Tk()
        self.root.title("Alisa")
        self.root.attributes("-topmost", True)
        self.root.configure(bg="#1e1e1e")
        self.root.resizable(False, False)
        w = self._joylashtir()

        self.holat = tk.Label(self.root, text="Ishga tushmoqda...", anchor="w",
                              fg="#7fdc7f", bg="#1e1e1e", font=("Segoe UI", 10, "bold"))
        self.holat.pack(fill="x", padx=10, pady=(8, 2))
        self.matn = tk.Label(self.root, text="", anchor="nw", justify="left",
                             fg="white", bg="#1e1e1e", font=("Segoe UI", 10),
                             wraplength=w - 20)
        self.matn.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        self.satrlar = deque(maxlen=3)
        self.root.protocol("WM_DELETE_WINDOW", self.root.destroy)
        self.root.update_idletasks()
        self._fokus_olmasin()
        self.root.after(100, self._yangila)

    def _joylashtir(self):
        olcham = self.root.winfo_fpixels("1i") / 96            # ekran masshtabi
        w, h = int(self.KENGLIK * olcham), int(self.BALANDLIK * olcham)
        ish_joyi = wt.RECT()
        try:
            ok = ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(ish_joyi), 0)
        except Exception:
            ok = 0
        if ok:                                                 # vazifalar paneli hisobga olinadi
            ong, past = ish_joyi.right, ish_joyi.bottom
        else:
            ong, past = self.root.winfo_screenwidth(), self.root.winfo_screenheight() - 48
        self.root.geometry(f"{w}x{h}+{ong - w - 10}+{past - h - 10}")
        return w

    def _fokus_olmasin(self):
        """Oynaga bosilganda fokus olmasin: Ctrl+W, Ctrl+V kabi tugmalar boshqa oynaga tushsin."""
        try:
            u = ctypes.windll.user32
            u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
            u.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
            u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
            u.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
            hwnd = u.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            stil = u.GetWindowLongPtrW(hwnd, -20)                 # GWL_EXSTYLE
            u.SetWindowLongPtrW(hwnd, -20, stil | 0x08000000)     # WS_EX_NOACTIVATE
        except Exception:
            pass

    def _yangila(self):
        chiqish = False
        try:
            while True:
                kim, matn = oyna_navbat.get_nowait()
                if kim == "chiqish":
                    chiqish = True
                elif kim == "holat":
                    self.holat.config(text=matn)
                else:
                    self.satrlar.append(f"{kim}: {matn}")
        except queue.Empty:
            pass
        self.matn.config(text="\n".join(self.satrlar))
        if chiqish:
            self.root.destroy()
            return
        self.root.after(100, self._yangila)


# ---------------- Boshlanish ----------------
def main():
    global OYNA_BOR
    threading.Thread(target=_yaratuvchi, daemon=True).start()
    threading.Thread(target=_chaluvchi, daemon=True).start()
    threading.Thread(target=_oldindan_yarat, daemon=True).start()
    threading.Thread(target=_ollama_qizdir, daemon=True).start()

    oyna = None
    if tk is not None:
        try:
            oyna = KichikOyna()
            OYNA_BOR = True
        except Exception as xato:
            print("Kichik oynani ochib bo'lmadi:", xato)

    def ish():
        try:
            gapir("Assalomu alaykum. Mening ismim Alisa. Sizga qanday yordam bera olaman?")
            shovqinni_ol()      # salomlashuv tugagach, jim paytda shovqin o'lchanadi
            while True:
                try:
                    buyruq = tingla()
                    if not buyruq:
                        continue
                    if ishla(buyruq):
                        break
                except KeyboardInterrupt:
                    break
                except Exception as xato:
                    print("Buyruq xatosi:", xato)
                    gapir("Xatolik yuz berdi.")
        finally:
            gapir_kut()         # dastur yopilishidan oldin oxirgi gap aytilib bo'lsin
            oynaga("chiqish", "")

    if oyna is None:
        ish()
        return
    # Alisa alohida oqimda ishlaydi, oyna esa asosiy oqimda
    threading.Thread(target=ish, daemon=True).start()
    try:
        oyna.root.mainloop()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()