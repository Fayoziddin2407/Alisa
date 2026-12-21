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
from functools import lru_cache

try:
    import tkinter as tk
except ImportError:
    tk = None

import edge_tts
import numpy as np
import requests
import sounddevice as sd
import speech_recognition as sr

try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

# ======================= SOZLAMALAR (xohlaganingizcha o'zgartiring) =======================
ISM = "Sara"                      # yordamchining ismi
OVOZ = "uz-UZ-SardorNeural"         # erkak ovozi uchun: "uz-UZ-SardorNeural"
TEZLIK = "+5%"
INGICHKALIK = "+8Hz"

ISHONCH_YUQORI = 0.80    # shundan yuqori bo'lsa, so'ramasdan bajaradi
ISHONCH_SAVOL = 0.90     # gap savolga o'xshasa, shuncha ishonch kerak
ISHONCH_XAVFLI = 0.72    # o'chirish/qayta yuklash kabilar (ularning o'zi ham so'raydi)
ISHONCH_PAST = 0.58      # shundan past bo'lsa, Ollama'ga beriladi; oralig'ida "demoqchimisiz?"

OLLAMA_MODEL = "gemma3:4b"
OLLAMA_URL = "http://localhost:11434/api/chat"
SHAHAR = "Toshkent"                 # ob-havo uchun standart shahar
# ===========================================================================================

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

TUSHUNILMAGAN_FAYL = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "tushunilmagan.txt"
)

OYLAR = ["yanvar", "fevral", "mart", "aprel", "may", "iyun",
         "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr"]
HAFTA_KUNLARI = ["dushanba", "seshanba", "chorshanba", "payshanba",
                 "juma", "shanba", "yakshanba"]

LATIFALAR = [
    "Dasturchi do'konga boradi. Xotini aytadi: bitta non ol, agar tuxum bo'lsa, o'nta ol. "
    "U o'nta non bilan qaytadi. Chunki tuxum bor edi.",
    "Kompyuter nima uchun shamollamaydi? Chunki unda doim oynalar ochiq turadi, lekin u hech qachon sovqotmaydi.",
    "Bir dasturchidan so'rashdi: nega qorong'ida ishlaysiz? U dedi: chunki xatolar yorug'likda ko'rinadi.",
]

# ---------------- Kichik oyna bilan aloqa ----------------
oyna_navbat = queue.Queue()
OYNA_BOR = False


def oynaga(kim, matn):
    """kim: ism, "Siz", "holat" (yuqoridagi qator) yoki "chiqish"."""
    if OYNA_BOR:
        oyna_navbat.put((kim, matn))


# ---------------- Ovoz chiqarish (orqa fonda, kesh bilan) ----------------
def mp3_chal(fayl):
    winmm.mciSendStringW("close sara", None, 0, 0)
    winmm.mciSendStringW(f'open "{fayl}" type mpegvideo alias sara', None, 0, 0)
    winmm.mciSendStringW("play sara wait", None, 0, 0)
    winmm.mciSendStringW("close sara", None, 0, 0)


KESH = os.path.join(tempfile.gettempdir(), "sara_kesh")
os.makedirs(KESH, exist_ok=True)

# Ingliz nomlari o'zbekcha ovozda to'g'ri o'qilishi uchun (faqat aytilganda, ekranda emas)
TALAFFUZ = [
    ("Wi-Fi", "Vay-fay"), ("WiFi", "Vay-fay"), ("YouTube", "Yutub"), ("IP", "Ay-pi"),
    ("VS Code", "Vi-es kod"), ("Chrome", "Xrom"), ("Word", "Vord"), ("Excel", "Eksel"),
    ("GitHub", "Gitxab"), ("Bluetooth", "Blyutuz"), ("TikTok", "Tik-tok"),
    ("ChatGPT", "Chat-ji-pi-ti"), ("Gemini", "Jemini"), ("Windows", "Vindovs"),
    ("PowerShell", "Pauer-shell"), ("Instagram", "Instagram"), ("Google", "Gugl"),
    ("OLX", "Oel-iks"), ("RAM", "Ram"),
]


def talaffuz(matn):
    for a, b in TALAFFUZ:
        matn = re.sub(r"\b" + re.escape(a) + r"\b", b, matn)
    return matn


async def _ovoz_yarat(matn, fayl):
    aloqa = edge_tts.Communicate(matn, OVOZ, rate=TEZLIK, pitch=INGICHKALIK)
    await aloqa.save(fayl)


def _fayl_tayyorla(matn):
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


gap_navbat = queue.Queue()
fayl_navbat = queue.Queue()


def _yaratuvchi():
    while True:
        matn = gap_navbat.get()
        try:
            fayl = _fayl_tayyorla(talaffuz(matn))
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
    """Gapni navbatga qo'yadi va darhol qaytadi."""
    print(f"{ISM}:", matn)
    oynaga(ISM, matn)
    gap_navbat.put(matn)


def gapir_kut():
    gap_navbat.join()
    fayl_navbat.join()


ILIK_GAPLAR = [
    "Ha yoki yo'q deng.", "Chrome ochilmoqda.", "Telegram ochilmoqda.",
    "Bloknot ochilmoqda.", "Kalkulyator ochilmoqda.", "Word ochilmoqda.",
    "Excel ochilmoqda.", "Sozlamalar ochilmoqda.", "VS Code ochilmoqda.",
    "Ovoz balandlatildi.", "Ovoz pasaytirildi.", "Ovoz o'chirildi.",
    "Nimani qidiramiz?", "Qaysi qo'shiqni qo'yaylik?", "Bajarildi.",
    "Yaxshi, bekor qildim.", "Raqamni tushunmadim.",
    "Vaalaykum assalom! Sizga qanday yordam beray?",
    "Arzimaydi! Doim yordamga tayyorman.",
    "Yaxshi, rahmat! O'zingiz qalaysiz?", "Hammasi joyida. Sizga qanday yordam beray?",
    f"Mening ismim {ISM}. Men sizning ovozli yordamchingizman.",
    "Xatolik yuz berdi.", "Internet yoki ovozni tanish xizmatida xato.",
]


def _oldindan_yarat():
    for m in ILIK_GAPLAR:
        try:
            _fayl_tayyorla(talaffuz(m))
        except Exception:
            pass


# =================== MATNNI TUSHUNISH: tozalash, qo'shimchalar, o'xshashlik ===================
KIRILL = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "x", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "'", "ы": "i", "ь": "", "э": "e", "ю": "yu",
    "я": "ya", "ў": "o'", "қ": "q", "ғ": "g'", "ҳ": "h",
}

# Google ba'zan so'zlarni ajratib yozadi: ularni birlashtiramiz
OLDINDAN = [
    (re.compile(r"\bwi[\s\-]?fi\b"), "wifi"),
    (re.compile(r"\bvay[\s\-]?fay\b"), "wifi"),
    (re.compile(r"\byou[\s\-]?tube\b"), "youtube"),
    (re.compile(r"\byu[\s\-]?tub\b"), "youtube"),
    (re.compile(r"\btik[\s\-]?tok\b"), "tiktok"),
    (re.compile(r"\bchat[\s\-]?gpt\b"), "chatgpt"),
    (re.compile(r"\bvs[\s\-]?code\b"), "vscode"),
    (re.compile(r"\bob[\s\-]havo"), "obhavo"),
    (re.compile(r"\bkun[\s.]uz\b"), "kunuz"),
]


def normallash(matn):
    """Kirill -> lotin, har xil apostroflar -> ', ortiqcha belgilar olib tashlanadi."""
    matn = "".join(KIRILL.get(c, c) for c in matn.lower())
    for b in "‘’ʻʼ`´":
        matn = matn.replace(b, "'")
    matn = re.sub(r"(?<!\d)[.,!?;:]+|[.,!?;:]+(?!\d)", " ", matn)
    matn = " ".join(matn.split())
    for r, a in OLDINDAN:
        matn = r.sub(a, matn)
    return matn


def _toza(s):
    return s.replace("'", "").replace("x", "h").replace("w", "v")


def asos(soz):
    """Imloviy farqlarni yo'qotadi: o'/o, g'/g, x/h, ikkilangan harflar."""
    return re.sub(r"([a-z])\1+", r"\1", _toza(soz))


QOSHIMCHALAR = tuple(sorted([
    "larning", "lardan", "larni", "larga", "lari", "lar", "ningiz", "ning", "ingiz",
    "ngiz", "imiz", "moqchiman", "moqchi", "sangiz", "sang", "aylik", "gin", "sin",
    "dan", "ni", "ga", "ka", "qa", "da", "ing", "im", "ib", "roq", "mi",
    "san", "siz", "man", "ish", "moq", "si",
], key=len, reverse=True))


@lru_cache(maxsize=None)
def negiz(soz):
    """So'zning "tanasi": ochib -> och, telegramni -> telegram, diskda -> disk."""
    s = _toza(soz)
    if s.isalpha() and len(s) > 4:
        for _ in range(2):
            for q in QOSHIMCHALAR:
                if s.endswith(q) and len(s) - len(q) >= 3:
                    s = s[:-len(q)]
                    break
            else:
                break
    return re.sub(r"([a-z])\1+", r"\1", s)


@lru_cache(maxsize=None)
def oxshash(a, b):
    """Ikki so'z tanasi qanchalik o'xshash (0 yoki 0.78..1)."""
    if a == b:
        return 1.0
    kichik = min(len(a), len(b))
    if kichik <= 3:
        return 0.0
    r = difflib.SequenceMatcher(None, a, b).ratio()
    if (a.startswith(b) or b.startswith(a)) and abs(len(a) - len(b)) <= 3:
        r = max(r, 0.88)
    elif kichik >= 5 and len(os.path.commonprefix([a, b])) >= kichik - 1:
        r = max(r, 0.85)                       # qo'shiq ~ qo'shig'ini
    if r < (0.85 if kichik <= 4 else 0.78):
        return 0.0
    return r * 0.96                            # aniq bo'lmagan moslik biroz past baholanadi


def yaqin(a, b):
    return oxshash(a, b) > 0 or (len(a) >= 4 and len(b) >= 4 and a[:4] == b[:4])


FILLER = {negiz(s) for s in (
    "hozir iltimos menga bering ber ayt ayting qil qilib qilgin mumkinmi boldi endi shu uchun "
    "ham yana tezroq darhol bugun marhamat hoy hey mayli da dan ga ni ning bilan").split()}
SAVOL_SOZLAR = {negiz(s) for s in (
    "nima qanday qanaqa qaysi qancha necha nechi nechta kim qayer qaerda qachon nega nechun "
    "daqiqa soniya soat sekund minut").split()}
JARIMASIZ = FILLER | SAVOL_SOZLAR


def moslik(kal, ibora):
    """ibora (tanalar ro'yxati) buyruq tanalariga qanchalik mos: (o'rtacha, eng kam, ishlatilgan indekslar)."""
    jami, kam, ishlatilgan = 0.0, 1.0, set()
    for p in ibora:
        eng, j = 0.0, -1
        for i, c in enumerate(kal):
            s = oxshash(p, c)
            if s > eng:
                eng, j = s, i
        jami += eng
        kam = min(kam, eng)
        if j >= 0:
            ishlatilgan.add(j)
    return jami / len(ibora), kam, ishlatilgan


def ibora_bali(kal, ibora, jarima=0.09):
    """Ibora bo'yicha ball. Buyruqdagi ortiqcha (kerakmas) so'zlar ballni biroz tushiradi."""
    asosiy, _, ishl = moslik(kal, ibora)
    ortiqcha = [c for i, c in enumerate(kal)
                if i not in ishl and c not in JARIMASIZ and not c.isdigit()]
    return asosiy * (1 - min(0.45, jarima * len(ortiqcha)))


# ---------------- Raqamlar ----------------
BIRLIK = {
    "nol": 0, "bir": 1, "ikki": 2, "uch": 3, "to'rt": 4, "tort": 4, "turt": 4,
    "besh": 5, "olti": 6, "yetti": 7, "sakkiz": 8, "to'qqiz": 9, "toqqiz": 9,
}
ONLIK = {
    "o'n": 10, "on": 10, "yigirma": 20, "o'ttiz": 30, "ottiz": 30,
    "qirq": 40, "ellik": 50, "oltmish": 60, "yetmish": 70,
    "sakson": 80, "to'qson": 90, "toqson": 90,
}


def raqamlash(matn):
    """"yigirma besh daqiqa" -> "25 daqiqa"."""
    chiq, joriy, bor_ = [], 0, False
    for s in matn.split():
        if s in ONLIK:
            joriy += ONLIK[s]
            bor_ = True
        elif s in BIRLIK:
            joriy += BIRLIK[s]
            bor_ = True
        elif s == "yuz":
            joriy = (joriy or 1) * 100
            bor_ = True
        else:
            if bor_:
                chiq.append(str(joriy))
                joriy, bor_ = 0, False
            chiq.append(s)
    if bor_:
        chiq.append(str(joriy))
    return " ".join(chiq)


def sonni_top(matn):
    m = re.search(r"\d+", raqamlash(matn))
    return int(m.group()) if m else None


# ---------------- Buyruq konteksti ----------------
class Kontekst:
    """Bitta buyruq: matn, so'zlar va ularning tanalari."""

    def __init__(self, matn):
        m = raqamlash(normallash(matn))
        sozlar = m.split()
        nom = negiz(ISM.lower())
        if sozlar:                                  # "Sara, chrome och" -> ismni olib tashlaymiz
            if oxshash(negiz(sozlar[0]), nom) >= 0.8:
                sozlar = sozlar[1:]
            elif len(sozlar) > 1 and oxshash(negiz(sozlar[-1]), nom) >= 0.8:
                sozlar = sozlar[:-1]
        self.sozlar = sozlar
        self.m = " ".join(sozlar)
        self.kal = [negiz(s) for s in sozlar]

    def qoldiq(self, olib):
        """Buyruqdan 'olib' dagi so'zlarni chiqarib tashlab, qolganini (masalan qidiruv matnini) qaytaradi."""
        chiq = []
        for s, k in zip(self.sozlar, self.kal):
            if k in FILLER or any(yaqin(k, t) for t in olib):
                continue
            chiq.append(s)
        return " ".join(chiq).strip()


class Reja:
    """Buyruqdan chiqarilgan harakat rejasi va uning ishonch bali."""

    def __init__(self, ball, tur, tasdiq_matni, bajar, xavfli=False):
        self.ball, self.tur, self.tasdiq_matni = ball, tur, tasdiq_matni
        self.bajar, self.xavfli = bajar, xavfli


# ---------------- Yordamchi funksiyalar ----------------
SAVOL_RE = re.compile(
    r"\b(nima\w*|qanday\w*|qanaqa\w*|qaysi\w*|nega|nechun|kim|kimning|kimga|kimdan|kimni|"
    r"qayer\w*|qaerda|qachon|nechta|qancha|nechi|haqida|tushuntir\w*)\b"
)


def savol_mi(m):
    return bool(SAVOL_RE.search(m))


HA_SOZLARI = {asos(s) for s in ("ha", "xa", "ok", "okey", "ma'qul", "mayli", "xo'p", "xop",
                                "albatta", "to'g'ri", "aynan", "yes", "bajar")}
YOQ_SOZLARI = {asos(s) for s in ("yo'q", "yoq", "yo'", "yok", "bekor", "kerakmas", "emas")}


def tasdiq():
    gapir("Ha yoki yo'q deng.")
    javob = tingla()
    sozlar = {asos(s) for s in re.findall(r"[\w']+", javob)}
    return bool(sozlar & HA_SOZLARI) and not (sozlar & YOQ_SOZLARI)


def tugma_bos(kod, marta=1):
    for _ in range(marta):
        user32.keybd_event(kod, 0, 0, 0)
        user32.keybd_event(kod, 0, 2, 0)


def kombinatsiya(*kodlar):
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
    h = datetime.datetime.now()
    if h.minute == 0:
        gapir(f"Hozir soat roppa-rosa {h.hour}.")
    else:
        gapir(f"Hozir soat {h.hour} dan {h.minute} daqiqa o'tdi.")


def sana_ayt():
    h = datetime.datetime.now()
    gapir(f"Bugun {h.year} inchi yil {h.day} inchi {OYLAR[h.month - 1]}, Haftaning {HAFTA_KUNLARI[h.weekday()]} kuni.")


def tushunilmagan_yoz(matn, ball=0.0):
    try:
        with open(TUSHUNILMAGAN_FAYL, "a", encoding="utf-8") as f:
            f.write(f"{matn}\t(ball {ball:.2f})\n")
    except OSError:
        pass


# ---------------- Ilovalarni ochish ----------------
def ilova_och(*variantlar):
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
    if ilova_och(*variantlar):
        gapir(f"{nom} ochilmoqda.")
        return True
    for v in variantlar:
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


def papka_yoli(nom):
    uy = os.path.expanduser("~")
    for yol in (os.path.join(uy, "OneDrive", nom), os.path.join(uy, nom)):
        if os.path.isdir(yol):
            return yol
    return uy


# ---------------- Taymer ----------------
def taymer_tugadi(xabar):
    for _ in range(3):
        winsound.Beep(1000, 400)
    gapir(xabar)


BIRLIKLAR = {"soat": 3600, "soniya": 1, "sekund": 1, "daqiqa": 60, "minut": 60}


def vaqt_oraligi(matn):
    """"1 soat 30 daqiqa", "yarim soat", "yigirma soniya" -> soniyalar."""
    m = raqamlash(matn)
    jami = 0
    for n, b in re.findall(r"(\d+)\s*(soat|soniya|sekund|daqiqa|minut)", m):
        jami += int(n) * BIRLIKLAR[b]
    k = re.search(r"(\d+)\s+yarim\s+soat", m)
    if k:
        jami += int(k.group(1)) * 3600 + 1800
    elif re.search(r"\byarim\s+soat", m):
        jami += 1800
    return jami


def vaqt_matni(son):
    soat, qol = divmod(int(son), 3600)
    daq, sek = divmod(qol, 60)
    q = []
    if soat:
        q.append(f"{soat} soat")
    if daq:
        q.append(f"{daq} daqiqa")
    if sek:
        q.append(f"{sek} soniya")
    return " ".join(q) or "0 soniya"


def taymer_qoy(m):
    soniya = vaqt_oraligi(m)
    if not soniya:
        gapir("Necha daqiqaga qo'yay?")
        javob = tingla()
        soniya = vaqt_oraligi(javob)
        if not soniya:
            n = sonni_top(javob)
            soniya = n * 60 if n else 0
    if not soniya:
        gapir("Raqamni tushunmadim.")
        return
    matn = vaqt_matni(soniya)
    gapir(f"{matn}ga taymer qo'ydim.")
    t = threading.Timer(soniya, taymer_tugadi, args=(f"{matn} o'tdi. Vaqt tugadi!",))
    t.daemon = True
    t.start()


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
        c = subprocess.run(["netsh", "wlan", "show", "interfaces"],
                           capture_output=True, text=True, errors="ignore").stdout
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
    gapir(f"Xotira {x.dwMemoryLoad} foiz band. Jami {round(x.ullTotalPhys / gb, 1)} gigabayt, "
          f"bo'sh {round(x.ullAvailPhys / gb, 1)} gigabayt.")


def yorqinlik_qoy(foiz):
    foiz = max(0, min(100, foiz))
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods)"
             f".WmiSetBrightness(1,{foiz})"],
            capture_output=True, text=True, errors="ignore")
        return r.returncode == 0 and not r.stderr.strip()
    except Exception:
        return False


# ---------------- Hisoblash (xavfsiz, eval ishlatilmaydi) ----------------
_AMALLAR = {ast.Add: operator.add, ast.Sub: operator.sub,
            ast.Mult: operator.mul, ast.Div: operator.truediv}
OPERATSIYA = {"qosh": "+", "plyus": "+", "plus": "+", "ayir": "-", "minus": "-",
              "karra": "*", "marta": "*", "bol": "/"}
SON_RE = r"\d+(?:[.,]\d+)?"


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
    """So'z yoki belgi bilan aytilgan misolni hisoblaydi.
    "besh ga uch ni qo'sh", "10 ni 2 ga bo'l", "2 + 3 * 4", "yigirma ko'paytirish uch" ...
    Tushunmasa None, nolga bo'linsa "NOL" qaytaradi."""
    belgilar = re.findall(SON_RE + r"|[^\W\d_]+(?:'[^\W\d_]+)*|[+\-*/×:]", matn.lower())
    sonlar, amallar, ifoda = [], [], []
    for t in belgilar:
        if re.fullmatch(SON_RE, t):
            t = t.replace(",", ".")
            sonlar.append(t)
            ifoda.append(t)
            continue
        if t in ("+", "-", "*", "/"):
            a = t
        elif t in ("×", "x"):
            a = "*"
        elif t == ":":
            a = "/"
        else:
            k = negiz(t)
            a = OPERATSIYA.get(k) or ("*" if k.startswith("kopayt") else None)
        if a:
            amallar.append(a)
            ifoda.append(a)

    if len(sonlar) < 2 or not amallar:
        return None
    ketma = len(ifoda) == 2 * len(sonlar) - 1 and all(
        (i % 2 == 0) == bool(re.fullmatch(SON_RE, x)) for i, x in enumerate(ifoda))
    if ketma:
        ifodasi = " ".join(ifoda)
    elif len(sonlar) == 2 and len(amallar) == 1:
        ifodasi = f"{sonlar[0]} {amallar[0]} {sonlar[1]}"
    else:
        return None
    try:
        natija = _hisob(ast.parse(ifodasi, mode="eval"))
    except ZeroDivisionError:
        return "NOL"
    except Exception:
        return None
    if isinstance(natija, float):
        natija = round(natija, 4)
        if natija == int(natija):
            natija = int(natija)
    return natija


def hisob_ayt(natija):
    if natija == "NOL":
        gapir("Nolga bo'lib bo'lmaydi.")
    else:
        gapir(f"Javob: {str(natija).replace('.', ' nuqta ')}.")


# ---------------- Eslatma daftari va matn yozish ----------------
def eslatma_fayli():
    return os.path.join(papka_yoli("Desktop"), f"{ISM.lower()}_eslatmalar.txt")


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
    buyruq = "Set-Clipboard -Value '" + matn.replace("'", "''") + "'"
    kodlangan = base64.b64encode(buyruq.encode("utf-16-le")).decode()
    subprocess.run(["powershell", "-NoProfile", "-EncodedCommand", kodlangan],
                   capture_output=True)
    kombinatsiya(0x11, 0x56)


# ---------------- Ollama (gap-gap qilib oqim bilan) ----------------
TIZIM_XABARI = (
    f"Sen {ISM} ismli, o'zbek tilida gapiradigan ovozli yordamchisan. "
    "Foydalanuvchi o'zbekcha gapiradi, savol ovoz orqali yozib olingani uchun "
    "so'zlar xato bo'lishi mumkin. Javobni faqat o'zbek tilida, kitobiy qilib, juda qisqa (1-2 gap) ber. "
    "Emoji, ro'yxat, havola, yulduzcha va boshqa belgilarni ishlatma. "
    "Agar javobni aniq bilmasang, to'qima, 'Bilmayman' de."
)
suhbat = []


def tozala(matn):
    return re.sub(r"[*_#`>]", "", matn).strip()


def ollama_gapir(savol):
    suhbat.append({"role": "user", "content": savol})
    oxirgilar = suhbat[-4:]
    while oxirgilar and oxirgilar[0]["role"] != "user":
        oxirgilar = oxirgilar[1:]
    xabarlar = [{"role": "system", "content": TIZIM_XABARI}] + oxirgilar
    toliq, buf = "", ""
    try:
        with requests.post(
            OLLAMA_URL,
            json={"model": OLLAMA_MODEL, "messages": xabarlar, "stream": True,
                  "keep_alive": "30m",
                  "options": {"num_predict": 100, "temperature": 0.3, "num_ctx": 1024}},
            stream=True, timeout=90,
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
        del suhbat[:-8]
        return True
    suhbat.pop()
    return False


def _ollama_qizdir():
    try:
        requests.post(OLLAMA_URL, json={"model": OLLAMA_MODEL, "messages": [],
                                        "keep_alive": "30m"}, timeout=120)
    except Exception:
        pass


# ---------------- Oyna, dastur va saytlarni yopish ----------------
WM_CLOSE = 0x0010
EXPLORER = {"CabinetWClass"}

# kalit: (oyna sarlavhalari, oyna klasslari, taqqoslash usuli)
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
    """Sara jarayoni va uning ota jarayonlari (terminal va h.k.): ularni yopib yubormaslik uchun."""
    zanjir = {os.getpid(), os.getppid()}
    try:
        kernel32.CreateToolhelp32Snapshot.restype = wt.HANDLE
        kernel32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
        kernel32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.CloseHandle.argtypes = [wt.HANDLE]
        snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)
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
        korilgan, p = set(), os.getpid()
        while p and p not in korilgan and len(korilgan) < 20:
            korilgan.add(p)
            zanjir.add(p)
            p = ota.get(p, 0)
    except Exception:
        pass
    return zanjir


def jarayon_bor(nom):
    try:
        c = subprocess.run(["tasklist", "/fi", f"IMAGENAME eq {nom}", "/nh"],
                           capture_output=True, text=True, errors="ignore").stdout
        return nom.lower() in c.lower()
    except Exception:
        return False


def jarayonni_yop(nishon, nom):
    majbur = nishon in MAJBURIY
    qator = ["taskkill", "/im", nishon]
    for pid in o_zimning_jarayonlari():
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


def oyna_matni_kichik(hwnd):
    return oyna_matni(hwnd).lower()


def varaqni_yop(kalitlar, nom):
    hwnd = user32.GetForegroundWindow()
    if not hwnd or hwnd == kernel32.GetConsoleWindow():
        gapir(f"Faol oynada {nom} ochiq emas, shuning uchun yopmadim.")
        return
    if any(k in oyna_matni_kichik(hwnd) for k in kalitlar):
        gapir(f"{nom} sahifasi yopilmoqda.")
        kombinatsiya(0x11, 0x57)
    else:
        gapir(f"Faol oynada {nom} ochiq emas, shuning uchun yopmadim.")


# =================== MAQSADLAR: dastur, papka va saytlar ===================
class Maqsad:
    """Ochiladigan/yopiladigan narsa. Aliaslar - uni har xil aytish usullari.
    sorov: saytda qidiruv shabloni ({} o'rniga so'rov qo'yiladi), sorov_savol: so'rov aytilmasa nima deyiladi."""

    def __init__(self, nom, aliaslar, och, yop, sorov=None, sorov_savol=None):
        self.nom = nom
        self.aliaslar = [[negiz(s) for s in a.split()] for a in aliaslar]
        self.och, self.yop = och, yop
        self.sorov, self.sorov_savol = sorov, sorov_savol


def _sayt(nom, aliaslar, url, tab=None, **kw):
    return Maqsad(nom, aliaslar, ("url", url), ("tab", tab or (aliaslar[0],)), **kw)


def _papka(nom, aliaslar, shell, oyna):
    return Maqsad(nom, aliaslar, ("shell", shell), ("window", oyna))


MAQSADLAR = [
    Maqsad("Chrome", ["chrome", "google chrome", "xrom", "krom", "hrom", "brauzer"],
           ("app",) + CHROME_YOLLARI, ("window", "chrome")),
    Maqsad("Telegram", ["telegram", "telegrem", "telegramm"],
           ("app",) + TELEGRAM_YOLLARI, ("process", "Telegram.exe")),
    Maqsad("Bloknot", ["bloknot", "bloknod", "notepad", "bloknut"],
           ("app", "notepad.exe"), ("process", "notepad.exe")),
    Maqsad("Word", ["word", "vord"], ("app", "winword"), ("process", "WINWORD.EXE")),
    Maqsad("Excel", ["excel", "eksel", "ekcel"], ("app", "excel"), ("process", "EXCEL.EXE")),
    Maqsad("Kalkulyator", ["kalkulyator", "kalkulator", "hisoblagich"],
           ("app", "calc.exe"), ("process", "CalculatorApp.exe")),
    Maqsad("VS Code", ["vscode", "vs kod", "vs cod", "vi es kod", "visual studio", "vijual studio"],
           ("app",) + VSCODE_YOLLARI, ("process", "Code.exe")),
    Maqsad("Paint", ["paint", "peynt", "chizish"], ("app", "mspaint"), ("process", "mspaint.exe")),
    Maqsad("Buyruq satri", ["buyruq satri", "terminal", "cmd", "komanda satri"],
           ("app", "cmd"), ("process", "cmd.exe")),
    Maqsad("PowerShell", ["powershell", "pauershell", "paurshell"],
           ("app", "powershell"), ("process", "powershell.exe")),
    Maqsad("Boshqaruv paneli", ["boshqaruv paneli", "control panel"],
           ("app", "control"), ("window", "control")),
    Maqsad("Qaychi", ["qaychi", "snipping tool", "snip"],
           ("app", "snippingtool"), ("process", "SnippingTool.exe")),
    Maqsad("Kamera", ["kamera", "camera"],
           ("app", "microsoft.windows.camera:"), ("process", "WindowsCamera.exe")),
    Maqsad("Wi-Fi sozlamalari", ["wifi sozlama", "vayfay sozlama"],
           ("app", "ms-settings:network-wifi"), ("process", "SystemSettings.exe")),
    Maqsad("Bluetooth sozlamalari", ["bluetooth", "blyutuz", "blutuz"],
           ("app", "ms-settings:bluetooth"), ("process", "SystemSettings.exe")),
    Maqsad("Windows yangilanishi", ["windows update", "yangilanish", "windows yangilanish"],
           ("app", "ms-settings:windowsupdate"), ("process", "SystemSettings.exe")),
    Maqsad("Sozlamalar", ["sozlama", "nastroyka", "parametr"],
           ("app", "ms-settings:"), ("process", "SystemSettings.exe")),
    Maqsad("Vazifalar dispetcheri", ["dispetcher", "task manager", "vazifalar dispetcheri"],
           ("app", "taskmgr.exe"), ("process", "Taskmgr.exe")),
    Maqsad("Dasturlar ro'yxati", ["dasturlar ro'yxati", "dasturlarni o'chirish", "dasturlar va komponentlar"],
           ("app", "appwiz.cpl"), ("window", "programs")),
    Maqsad("Fayllar oynasi", ["fayllar oynasi", "fayl oynasi", "provodnik", "fayl", "papka", "explorer"],
           ("app", "explorer.exe"), ("window", "explorer")),
    # Papkalar (Windows "shell:" nomlari ko'chirilgan papkalar bilan ham ishlaydi)
    _papka("Yuklamalar", ["yuklab olingan", "yuklamalar", "downloads", "zagruzka"], "shell:Downloads", "downloads"),
    _papka("Ish stoli", ["ish stoli", "desktop"], "shell:Desktop", "desktop"),
    _papka("Hujjatlar", ["hujjatlar", "dokument", "documents"], "shell:Personal", "documents"),
    _papka("Rasmlar", ["rasmlar", "suratlar", "fotolar", "pictures"], "shell:My Pictures", "pictures"),
    _papka("Videolar", ["videolar", "videos"], "shell:My Video", "videos"),
    _papka("Musiqalar", ["musiqalar papkasi", "musiqa papkasi"], "shell:My Music", "music"),
    # Saytlar
    _sayt("Instagram", ["instagram", "instagrem"], "https://www.instagram.com"),
    _sayt("Facebook", ["facebook", "feysbuk"], "https://www.facebook.com"),
    _sayt("Pochta", ["gmail", "pochta", "elektron pochta"], "https://mail.google.com", tab=("gmail",)),
    _sayt("GitHub", ["github", "gitxab"], "https://github.com"),
    _sayt("Vikipediya", ["vikipediya", "wikipedia"], "https://uz.wikipedia.org",
          tab=("vikipediya", "wikipedia")),
    _sayt("ChatGPT", ["chatgpt"], "https://chatgpt.com"),
    _sayt("Gemini", ["gemini", "jemini"], "https://gemini.google.com"),
    _sayt("Claude", ["claude", "klod", "kloud"], "https://claude.ai"),
    _sayt("TikTok", ["tiktok"], "https://www.tiktok.com"),
    _sayt("LinkedIn", ["linkedin"], "https://www.linkedin.com"),
    _sayt("Spotify", ["spotify"], "https://open.spotify.com"),
    _sayt("Kun.uz", ["kunuz"], "https://kun.uz", tab=("kun.uz", "kun uz")),
    _sayt("OLX", ["olx"], "https://www.olx.uz"),
    _sayt("YouTube", ["youtube", "yutub"], "https://www.youtube.com",
          sorov="https://www.youtube.com/results?search_query={}"),
    _sayt("Google xaritasi", ["google maps", "xarita", "maps"], "https://www.google.com/maps",
          tab=("maps", "xarita"), sorov="https://www.google.com/maps/search/{}",
          sorov_savol="Qaysi joyni qidiramiz?"),
    _sayt("Google tarjimon", ["google translate", "tarjimon", "tarjima"], "https://translate.google.com",
          tab=("translate", "tarjimon"),
          sorov="https://translate.google.com/?sl=auto&tl=uz&text={}",
          sorov_savol="Nimani tarjima qilamiz?"),
    _sayt("Google", ["google", "gugl"], "https://www.google.com", tab=("google",),
          sorov="https://www.google.com/search?q={}"),
]


def maqsad_top(kal):
    """Buyruqda qaysi maqsad nomi aytilgan: (ball, maqsad, alias) yoki None."""
    eng = None
    for mq in MAQSADLAR:
        for alias in mq.aliaslar:
            ball, kam, _ = moslik(kal, alias)
            if kam <= 0 or ball < 0.8:
                continue
            kalit = (ball, len(alias))
            if eng is None or kalit > eng[0]:
                eng = (kalit, ball, mq, alias)
    return None if eng is None else (eng[1], eng[2], eng[3])


def ochish_bajar(mq, qoldiq):
    t = mq.och
    if mq.sorov and qoldiq:
        gapir(f"{mq.nom} orqali qidirilmoqda.")
        brauzerda_och(mq.sorov.format(urllib.parse.quote(qoldiq)))
    elif mq.sorov_savol:
        gapir(mq.sorov_savol)
        javob = tingla()
        if javob:
            brauzerda_och(mq.sorov.format(urllib.parse.quote(javob)))
    elif t[0] == "app":
        ochish(mq.nom, *t[1:])
    elif t[0] == "url":
        gapir(f"{mq.nom} ochilmoqda.")
        brauzerda_och(t[1])
    else:  # shell
        try:
            os.startfile(t[1])
            gapir(f"{mq.nom} papkasi ochilmoqda.")
        except OSError:
            gapir(f"{mq.nom} papkasini ochib bo'lmadi.")


def yopish_bajar(mq):
    tur, nishon = mq.yop
    if tur == "process":
        jarayonni_yop(nishon, mq.nom)
    elif tur == "tab":
        varaqni_yop(nishon, mq.nom)
    elif oynani_yop(nishon):
        gapir(f"{mq.nom} oynasi yopilmoqda.")
    else:
        gapir(f"{mq.nom} oynasi topilmadi.")


OCH_F = {negiz(s) for s in ("och", "kir", "tushir")}
YOP_F = {negiz(s) for s in ("yop", "berkit", "tugat")}
YOPMA_F = {negiz(s) for s in ("yopma", "yopmang", "berkitma")}
QIDIR_F = {negiz(s) for s in ("qidir", "izla", "top")}


def fel_bor(kal, fe_llar):
    for k in kal:
        if k in fe_llar:
            return True
        if len(k) >= 4 and any(len(f) >= 4 and oxshash(k, f) >= 0.85 for f in fe_llar):
            return True
    return False


# =================== NIYATLAR: boshqa buyruqlar (ibora bo'yicha mos kelish) ===================
class Niyat:
    def __init__(self, nom, tavsif, iboralar, bajar, xavfli=False, sorovli=False):
        self.nom, self.tavsif, self.bajar, self.xavfli = nom, tavsif, bajar, xavfli
        self.sorovli = sorovli                 # buyruq ichida so'rov/nom bo'lishi mumkin (qo'shiq, shahar...)
        self.iboralar = [[negiz(s) for s in i.split()] for i in iboralar]
        self.barcha = {t for i in self.iboralar for t in i}


NIYATLAR = []


def N(nom, tavsif, iboralar, bajar, xavfli=False, sorovli=False):
    NIYATLAR.append(Niyat(nom, tavsif, iboralar, bajar, xavfli, sorovli))


def _xayr(c):
    gapir(f"{ISM} to'xtadi. Xayr! Salomat bo'ling.")
    return True


def _eslatma_yoz(c):
    gapir("Nimani yozib qo'yay?")
    matn = tingla()
    if matn:
        eslatma_yoz(matn)
        gapir("Eslatma daftarga yozildi.")


def _hisobla(c):
    natija = hisobla(c.m)
    if natija is None:
        gapir("Qaysi misolni hisoblaymiz?")
        misol = tingla()
        natija = hisobla(raqamlash(normallash(misol))) if misol else None
    if natija is None:
        gapir("Misolni tushunmadim.")
    else:
        hisob_ayt(natija)


def _yozib_ber(c):
    gapir("Nimani yozay?")
    matn = tingla()
    if matn:
        gapir("Yoziladigan oynani tanlang. Uch soniya.")
        gapir_kut()
        time.sleep(3)
        matn_yoz(matn)


def _yorqinlik(c):
    n = sonni_top(c.m)
    if n is None:
        gapir("Necha foiz qilay?")
        n = sonni_top(tingla())
    if n is None:
        gapir("Raqamni tushunmadim.")
    elif yorqinlik_qoy(n):
        gapir(f"Yorqinlik {min(n, 100)} foiz qilindi.")
    else:
        gapir("Yorqinlikni o'zgartirib bo'lmadi. Bu faqat noutbuklarda ishlaydi.")


def _uyqu(c):
    gapir("Kompyuter uyqu rejimiga o'tmoqda.")
    gapir_kut()
    powrprof.SetSuspendState(False, False, False)


def _so_rab(savol, harakat, rad="Yaxshi, bekor qildim."):
    gapir(savol)
    if tasdiq():
        harakat()
    else:
        gapir(rad)


def _qayta(c):
    def h():
        gapir("Qayta ishga tushirilmoqda.")
        gapir_kut()
        subprocess.Popen(["shutdown", "/r", "/t", "10"])
    _so_rab("Kompyuter qayta ishga tushirilsinmi?", h)


def _chiqish(c):
    _so_rab("Tizimdan chiqilsinmi?", lambda: subprocess.Popen(["shutdown", "/l"]))


def _savat(c):
    def h():
        subprocess.run(["powershell", "-NoProfile", "-Command", "Clear-RecycleBin -Force"],
                       capture_output=True)
        gapir("Savat tozalandi.")
    _so_rab("Chiqindi savati tozalansinmi?", h, "Yaxshi, tegmadim.")


def _ochirish(c):
    def h():
        gapir("Kompyuter o'chirilmoqda. Xayr! Bekor qilish uchun o'chirishni bekor deng.")
        gapir_kut()
        subprocess.Popen(["shutdown", "/s", "/t", "15"])
    _so_rab("Kompyuter o'chirilsinmi?", h, "Yaxshi, o'chirmayman.")


def _bekor_ochirish(c):
    subprocess.Popen(["shutdown", "/a"])
    gapir("Kompyuterni o'chirish bekor qilindi.")


def _qulf(c):
    gapir("Kompyuter qulflanmoqda.")
    gapir_kut()
    user32.LockWorkStation()


def _tugma(kod, xabar, marta=1):
    def h(c):
        tugma_bos(kod, marta)
        gapir(xabar)
    return h


def _kombo(kodlar, xabar):
    def h(c):
        kombinatsiya(*kodlar)
        gapir(xabar)
    return h


def _musiqa(c):
    sorov = c.qoldiq(c.niyat.barcha)
    if not sorov:
        gapir("Qaysi qo'shiqni qo'yaylik?")
        sorov = tingla()
    if sorov:
        gapir("Qo'shiq qidirilmoqda.")
        qidir(sorov, "youtube")


def _obhavo(c):
    shahar = c.qoldiq(c.niyat.barcha) or SHAHAR
    gapir("Ob-havo ma'lumoti ochilmoqda.")
    qidir(f"{shahar} ob-havo")


def _qidir(c):
    sorov = c.qoldiq(c.niyat.barcha)
    if not sorov:
        gapir("Nimani qidiramiz?")
        sorov = tingla()
    if sorov:
        gapir("Qidirilmoqda.")
        qidir(sorov)


# --- Eslatma, taymer, hisob ---
N("eslatma_oqi", "eslatmalarni o'qish",
  ["eslatmalarni o'qi", "eslatmalarim", "eslatmalarni ayt", "yozilgan eslatmalar", "eslatmalarni ko'rsat"],
  lambda c: eslatma_oqi())
N("eslatma_yoz", "eslatma yozish",
  ["eslatma yoz", "yozib qo'y", "eslatma qo'y", "daftarga yoz", "eslab qol"], _eslatma_yoz)
N("taymer", "taymer qo'yish",
  ["taymer", "taymer qo'y", "taymer o'rnat", "vaqt o'rnat", "eslat", "daqiqadan keyin eslat"],
  lambda c: taymer_qoy(c.m))
N("hisobla", "misolni hisoblash",
  ["hisobla", "hisoblab ber", "misol yech", "necha bo'ladi", "qancha bo'ladi"], _hisobla)
N("yozib_ber", "matn yozib berish",
  ["yozib ber", "yozib tashla", "matn yoz", "diktant", "yozdir"], _yozib_ber)

# --- Tizim ma'lumotlari ---
N("batareya", "batareya holatini aytish",
  ["batareya", "zaryad", "batareya necha foiz", "zaryadi qancha"], lambda c: batareya_ayt())
N("ip", "IP manzilni aytish",
  ["ip manzil", "ay pi", "ip adres", "ip raqam", "internet manzil"], lambda c: ip_ayt())
N("wifi", "Wi-Fi nomini aytish",
  ["wifi nomi", "qaysi wifi", "wifi nima", "wifi holati", "tarmoq nomi", "qaysi tarmoq"],
  lambda c: wifi_ayt())
N("disk", "disk joyini aytish",
  ["disk", "diskda joy", "bo'sh joy", "xotirada joy", "disk hajmi", "c disk"], lambda c: disk_ayt())
N("ram", "operativ xotirani aytish",
  ["operativ xotira", "ram", "xotira holati", "xotira band", "kompyuter xotirasi"],
  lambda c: xotira_ayt())
N("yorqinlik", "ekran yorqinligini o'zgartirish",
  ["yorqinlik", "yorug'lik", "ekran yorqinligi", "yorqinlikni qo'y"], _yorqinlik)

# --- Quvvat boshqaruvi (xavfli: ularning o'zi ham tasdiq so'raydi) ---
N("ochirish_bekor", "o'chirishni bekor qilish",
  ["o'chirishni bekor", "o'chirishni bekor qil", "kompyuter o'chirishni bekor", "shutdown bekor"],
  _bekor_ochirish)
N("uyqu", "uyqu rejimiga o'tish", ["uyqu rejimi", "uxla", "kompyuterni uxlat", "uyquga ket"], _uyqu)
N("restart", "kompyuterni qayta ishga tushirish",
  ["qayta ishga tushir", "kompyuterni qayta yoq", "perezagruzka", "restart", "kompyuterni qayta yukla"],
  _qayta, xavfli=True)
N("chiqish", "tizimdan chiqish",
  ["tizimdan chiq", "akkauntdan chiq", "sessiyani tugat", "hisobdan chiq", "logout"],
  _chiqish, xavfli=True)
N("savat", "chiqindi savatini tozalash",
  ["savatni tozala", "korzinani tozala", "chiqindi savatini bo'shat", "savatni bo'shat"],
  _savat, xavfli=True)
N("qulf", "kompyuterni qulflash",
  ["kompyuterni qulfla", "ekranni qulfla", "kompyuterni blokla", "kompyuter qulflash", "qulfla"], _qulf)
N("ochirish", "kompyuterni o'chirish",
  ["kompyuterni o'chir", "kompyuterni o'chirish", "kompyuter o'chir", "kompyuterni o'chirib qo'y"],
  _ochirish, xavfli=True)

# --- Musiqa tugmalari ---
N("pauza", "musiqani to'xtatish yoki davom ettirish",
  ["pauza", "musiqani to'xtat", "qo'shiqni to'xtat", "davom et", "davom ettir", "play"],
  _tugma(0xB3, "Bajarildi."))
N("keyingi", "keyingi qo'shiq",
  ["keyingi qo'shiq", "keyingi musiqa", "keyingisi", "boshqa qo'shiq"], _tugma(0xB0, "Keyingi qo'shiq."))
N("oldingi", "oldingi qo'shiq",
  ["oldingi qo'shiq", "oldingi musiqa", "oldingisi", "orqaga qo'shiq"], _tugma(0xB1, "Oldingi qo'shiq."))

# --- Klavisha buyruqlari ---
N("yigish", "oynalarni yig'ish", ["oynalarni yig'ish", "oynalarni yig'", "ish stolini ko'rsat", "ish stoliga chiq"],
  _kombo((0x5B, 0x44), "Oynalar yig'ildi."))
N("almashtir", "oynani almashtirish", ["oynani almashtir", "keyingi oyna", "oynalarni almashtir", "alt tab"],
  _kombo((0x12, 0x09), "Oyna almashtirildi."))
N("varaq", "yangi varaq ochish", ["yangi varaq", "yangi vkladka", "yangi tab"],
  _kombo((0x11, 0x54), "Yangi varaq ochildi."))
N("yangila", "sahifani yangilash", ["sahifani yangila", "sahifani yangilash", "refresh", "sahifani qayta yukla"],
  _kombo((0x74,), "Sahifa yangilandi."))
N("ekran", "to'liq ekran", ["to'liq ekran", "tuliq ekran", "fullscreen", "ekranni kattalashtir"],
  _kombo((0x7A,), "To'liq ekran."))
N("nusxa", "nusxa olish", ["nusxa ol", "nusxalash", "kopiya ol", "copy"],
  _kombo((0x11, 0x43), "Nusxa olindi."))
N("joylash", "joylashtirish", ["joylashtir", "paste"], _kombo((0x11, 0x56), "Joylashtirildi."))
N("tanla", "hammasini tanlash", ["hammasini tanla", "hammasini belgila", "barchasini tanla"],
  _kombo((0x11, 0x41), "Hammasi tanlandi."))
N("saqla", "saqlash", ["saqla", "saqlab qo'y", "faylni saqla"], _kombo((0x11, 0x53), "Saqlandi."))
N("ortga", "ortga qaytarish", ["ortga qayt", "ortga qaytar", "undo"], _kombo((0x11, 0x5A), "Ortga qaytarildi."))
N("skrinshot", "ekran rasmini olish",
  ["skrinshot", "ekran rasmi", "ekranni suratga ol", "ekran surati", "screenshot"],
  lambda c: (gapir("Ekran rasmi olinmoqda."), kombinatsiya(0x5B, 0x2C)))

# --- Ovoz balandligi ---
N("ovoz_baland", "ovozni balandlatish",
  ["ovozni balandlat", "ovozni oshir", "ovoz baland", "ovozni ko'tar"], _tugma(0xAF, "Ovoz balandlatildi.", 5))
N("ovoz_past", "ovozni pasaytirish",
  ["ovozni pasaytir", "ovozni kamaytir", "ovoz past", "ovozni tushir"], _tugma(0xAE, "Ovoz pasaytirildi.", 5))
N("ovoz_ochir", "ovozni o'chirish",
  ["ovozni o'chir", "ovozni o'chirish", "jim bo'l", "mute"], _tugma(0xAD, "Ovoz o'chirildi."))

# --- Internet ---
N("musiqa", "musiqa qo'yish",
  ["musiqa qo'y", "qo'shiq qo'y", "qo'shiq top", "musiqa top", "musiqa", "qo'shiq",
   "qo'shiq chal", "musiqa chal", "qo'shiq qo'yib ber"], _musiqa, sorovli=True)
N("obhavo", "ob-havoni ko'rsatish",
  ["obhavo", "ob havo", "obhavo qanday", "bugun obhavo", "havo qanday", "havo harorati"], _obhavo, sorovli=True)
N("qidir", "internetdan qidirish",
  ["qidir", "izla", "internetdan qidir", "googledan qidir"], _qidir, sorovli=True)

# --- Vaqt va sana ---
N("soat", "soatni aytish",
  ["soat", "vaqt", "soat nechi", "soat necha", "soat qancha", "vaqt nechi", "hozir soat nechi"],
  lambda c: soat_ayt())
N("sana", "sanani aytish",
  ["sana", "bugun nechanchi", "qaysi kun", "bugun hafta kuni", "bugungi sana", "hafta kuni"],
  lambda c: sana_ayt())

# --- Suhbat va o'yin-kulgi ---
N("latifa", "latifa aytish", ["latifa", "hazil", "latifa ayt", "kuldir", "hazil ayt"],
  lambda c: gapir(random.choice(LATIFALAR)))
N("tanga", "tanga tashlash", ["tanga tashla", "yoki yolg'on", "gerb", "gerb yoki raqam", "tanga"],
  lambda c: gapir(random.choice(["Gerb tushdi.", "Raqam tushdi."])))
N("tasodifiy", "tasodifiy son aytish", ["tasodifiy son", "random son", "tasodifiy raqam"],
  lambda c: gapir(f"Tasodifiy son: {random.randint(1, 100)}."))
N("salom", "salomlashish",
  ["salom", "salam", "assalomu alaykum", "assalom", "salom alaykum", "hayrli kun", "hayrli tong"],
  lambda c: gapir("Vaalaykum assalom! Sizga qanday yordam beray?"))
N("ahvol", "hol-ahvol so'rash",
  ["nima gap", "qalaysan", "qalaysiz", "yaxshimisan", "yaxshimisiz", "ishlar qalay", "ahvol qalay", "hol ahvol"],
  lambda c: gapir(random.choice(["Yaxshi, rahmat! O'zingiz qalaysiz?",
                                 "Hammasi joyida. Sizga qanday yordam beray?"])))
N("ism", "ismimni aytish",
  ["isming nima", "ismingiz nima", "sen kimsan", "siz kimsiz", "isming kim", "ismingni ayt"],
  lambda c: gapir(f"Mening ismim {ISM}. Men sizning ovozli yordamchingizman."))
N("rahmat", "rahmatga javob berish", ["rahmat", "tashakkur", "raxmat", "katta rahmat", "rahmat sizga"],
  lambda c: gapir("Arzimaydi! Doim yordamga tayyorman."))
N("yordam", "imkoniyatlarimni aytish",
  ["nima qila olasan", "qanday yordam bera olasan", "buyruqlar", "nimalar qila olasan",
   "yordam ber", "qanday buyruqlar bor"],
  lambda c: gapir(
      "Men dasturlar va saytlarni ochaman va yopaman, taymer qo'yaman, eslatma yozaman, "
      "misollarni hisoblayman va musiqani boshqaraman. "
      "Batareya, IP manzil, Wi-Fi, disk va xotira holatini aytaman. "
      "Yana latifa aytaman va kompyuterni boshqaraman."))
N("xayr", "dasturni to'xtatish",
  ["xayr", "dasturni to'xtat", "dasturni yop", "ishni tugat", "sog' bo'l"], _xayr)


# =================== TAHLIL: buyruqdan reja tuzish ===================
def _yopish_rejasi(c):
    if not fel_bor(c.kal, YOP_F) or fel_bor(c.kal, YOPMA_F):
        return None
    t = maqsad_top(c.kal)
    if not t or not t[1].yop:
        return None
    ball, mq, _ = t
    return Reja(ball, "yopish", f"{mq.nom} yopilsinmi?", lambda: yopish_bajar(mq))


def _hisob_rejasi(c):
    if any(k in SAVOL_SOZLAR for k in c.kal if k in ("daqiqa", "soniya", "soat", "sekund", "minut")):
        return None
    natija = hisobla(c.m)
    if natija is None:
        return None
    return Reja(1.0, "hisob", "Misolni hisoblaymi?", lambda: hisob_ayt(natija))


def _ochish_rejasi(c):
    t = maqsad_top(c.kal)
    if not t or fel_bor(c.kal, YOP_F):
        return None
    ball, mq, alias = t
    verb = fel_bor(c.kal, OCH_F | QIDIR_F)
    qoldiq = c.qoldiq(set(alias) | OCH_F | YOP_F | QIDIR_F)
    if mq.sorov and qoldiq:
        b = ball * (1.0 if verb else 0.95)
    elif verb:
        b = ball
    else:
        asosiy = [k for k in c.kal if k not in JARIMASIZ and not k.isdigit()]
        if len(asosiy) > 3:
            return None
        b = ball * 0.85
    if not (mq.sorov and qoldiq):
        qoldiq = ""
    return Reja(b, "ochish", f"{mq.nom} ochilsinmi?", lambda: ochish_bajar(mq, qoldiq))


def _niyat_rejasi(c):
    eng = None
    for n in NIYATLAR:
        for ib in n.iboralar:
            b = ibora_bali(c.kal, ib, 0.03 if n.sorovli else 0.09) + 0.001 * len(ib)
            if eng is None or b > eng[0]:
                eng = (b, n)
    if eng is None or eng[0] < 0.3:
        return None
    b, n = eng

    def bajar():
        c.niyat = n
        return n.bajar(c)
    return Reja(min(b, 1.0), "niyat", f"Siz «{n.tavsif}» demoqchimisiz?", bajar, n.xavfli)


def tahlil(buyruq):
    """Buyruq matnini eng mos rejaga aylantiradi (yoki None)."""
    c = Kontekst(buyruq)
    if not c.kal:
        return None
    eng = None
    for f in (_yopish_rejasi, _hisob_rejasi, _ochish_rejasi, _niyat_rejasi):
        r = f(c)
        if r and (eng is None or r.ball > eng.ball + 1e-9):
            eng = r
    return eng


def ishla(variantlar):
    """Google bergan variantlardan eng mosini tanlab bajaradi. Dasturni to'xtatish kerak bo'lsa True."""
    eng, buyruq = None, variantlar[0]
    for v in variantlar:
        r = tahlil(v)
        if r and (eng is None or r.ball > eng.ball + 1e-9):
            eng, buyruq = r, v
    if buyruq != variantlar[0]:
        print(f"(Tuzatildi: «{variantlar[0]}» -> «{buyruq}»)")

    m = normallash(buyruq)
    savol = savol_mi(m)
    ball = eng.ball if eng else 0.0
    print(f"[tushunish: {eng.tur if eng else '-'} {ball:.2f}]")

    if eng:
        yuqori = ISHONCH_SAVOL if savol else (ISHONCH_XAVFLI if eng.xavfli else ISHONCH_YUQORI)
        if ball >= yuqori:
            return bool(eng.bajar())
        if not savol and ball >= ISHONCH_PAST:       # taxminan tushundi: tasdiq so'raymiz
            gapir(eng.tasdiq_matni)
            if tasdiq():
                return bool(eng.bajar())
            gapir("Yaxshi, bekor qildim.")
            return False

    # Hech narsaga mos kelmadi: Ollama'ga beramiz
    tushunilmagan_yoz(buyruq, ball)
    if not ollama_gapir(m):
        gapir("Buyruqni tushunmadim. Qaytadan ayting yoki boshqa buyruq bering.")
    return False


# =================== ESHITISH ===================
ESHIK = None


def shovqinni_ol():
    global ESHIK
    gapir_kut()
    time.sleep(0.3)
    blok = int(0.05 * SAMPLE_RATE)
    qiymatlar = []
    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=blok) as oqim:
            for _ in range(10):
                data, _ = oqim.read(blok)
                qiymatlar.append(np.abs(data.astype(np.int32)).mean())
        ESHIK = max(400, min(float(np.median(qiymatlar)) * 3, 1500))
    except Exception as xato:
        print("Shovqinni o'lchab bo'lmadi:", xato)
        ESHIK = 600


def tingla_variantlar():
    """Mikrofondan eshitadi va Google'ning BARCHA taxminiy variantlarini qaytaradi (eng ishonchlisi birinchi)."""
    oynaga("holat", f"{ISM} gapirmoqda...")
    gapir_kut()
    if ESHIK is None:
        shovqinni_ol()
    print("\nEshityapman >>> Gapiring!")
    oynaga("holat", "Eshityapman... gapiring")
    try:
        blok = int(0.05 * SAMPLE_RATE)
        oldingi = deque(maxlen=6)
        yozilgan, gapirdi, jim = [], False, 0
        boshlandi = time.time()

        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=blok) as oqim:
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
                    if jim >= 12 or len(yozilgan) > 240:
                        break
                elif time.time() - boshlandi > 6:
                    print("Gap eshitilmadi.")
                    oynaga("holat", "Gap eshitilmadi")
                    return []

        if jim > 4:
            yozilgan = yozilgan[:-(jim - 4)]

        audio = np.concatenate(yozilgan)
        audio_data = sr.AudioData(audio.tobytes(), SAMPLE_RATE, 2)
        natija = tanigich.recognize_google(audio_data, language="uz-UZ", show_all=True)

        variantlar = []
        if isinstance(natija, dict):
            for a in natija.get("alternative", []):
                t = normallash(a.get("transcript", ""))
                if t and t not in variantlar:
                    variantlar.append(t)
        if not variantlar:
            raise sr.UnknownValueError()

        print("Siz:", variantlar[0], "| boshqa variantlar:", variantlar[1:3])
        oynaga("Siz", variantlar[0])
        return variantlar

    except sr.UnknownValueError:
        print("Gap tushunilmadi.")
        oynaga("holat", "Gap tushunilmadi")
        return []
    except sr.RequestError:
        gapir("Internet yoki ovozni tanish xizmatida xato.")
        gapir_kut()
        time.sleep(5)
        return []
    except Exception as xato:
        print("Xato:", xato)
        return []


def tingla():
    """Oddiy savol-javob uchun: faqat birinchi variantni qaytaradi."""
    v = tingla_variantlar()
    return v[0] if v else ""


# =================== KICHIK OYNA ===================
class KichikOyna:
    """Sara nima eshitganini va nima deganini ko'rsatadigan kichik oyna (ekran burchagida, doim ustda)."""
    KENGLIK, BALANDLIK = 360, 200

    def __init__(self):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        self.root = tk.Tk()
        self.root.title(ISM)
        self.root.attributes("-topmost", True)
        self.root.configure(bg="#1e1e1e")
        self.root.resizable(False, False)
        w = self._joylashtir()

        self.holat = tk.Label(self.root, text="Ishga tushmoqda...", anchor="w",
                              fg="#7fdc7f", bg="#1e1e1e", font=("Segoe UI", 10, "bold"))
        self.holat.pack(fill="x", padx=10, pady=(8, 2))
        self.matn = tk.Label(self.root, text="", anchor="nw", justify="left",
                             fg="white", bg="#1e1e1e", font=("Segoe UI", 10), wraplength=w - 20)
        self.matn.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        self.satrlar = deque(maxlen=3)
        self.root.protocol("WM_DELETE_WINDOW", self.root.destroy)
        self.root.update_idletasks()
        self._fokus_olmasin()
        self.root.after(100, self._yangila)

    def _joylashtir(self):
        olcham = self.root.winfo_fpixels("1i") / 96
        w, h = int(self.KENGLIK * olcham), int(self.BALANDLIK * olcham)
        ish_joyi = wt.RECT()
        try:
            ok = ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(ish_joyi), 0)
        except Exception:
            ok = 0
        if ok:
            ong, past = ish_joyi.right, ish_joyi.bottom
        else:
            ong, past = self.root.winfo_screenwidth(), self.root.winfo_screenheight() - 48
        self.root.geometry(f"{w}x{h}+{ong - w - 10}+{past - h - 10}")
        return w

    def _fokus_olmasin(self):
        try:
            u = ctypes.windll.user32
            u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
            u.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
            u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
            u.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
            hwnd = u.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            stil = u.GetWindowLongPtrW(hwnd, -20)
            u.SetWindowLongPtrW(hwnd, -20, stil | 0x08000000)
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


# =================== BOSHLANISH ===================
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
            gapir(f"Assalomu alaykum. Mening ismim {ISM}. Sizga yordam berishga tayyorman?")
            shovqinni_ol()
            while True:
                try:
                    variantlar = tingla_variantlar()
                    if not variantlar:
                        continue
                    if ishla(variantlar):
                        break
                except KeyboardInterrupt:
                    break
                except Exception as xato:
                    print("Buyruq xatosi:", xato)
                    gapir("Xatolik yuz berdi.")
        finally:
            gapir_kut()
            oynaga("chiqish", "")

    if oyna is None:
        ish()
        return
    threading.Thread(target=ish, daemon=True).start()
    try:
        oyna.root.mainloop()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()