import asyncio
import ctypes
import datetime
import os
import random
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.parse
import webbrowser
import winsound

import edge_tts
import numpy as np
import sounddevice as sd
import speech_recognition as sr

# ---------------- Ovoz sozlamalari ----------------
OVOZ = "uz-UZ-MadinaNeural"
TEZLIK = "+5%"
INGICHKALIK = "+8Hz"

tanigich = sr.Recognizer()

SAMPLE_RATE = 16000
YOZISH_VAQTI = 4

winmm = ctypes.windll.winmm
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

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

# ---------------- Ovoz chiqarish ----------------
def mp3_chal(fayl):
    winmm.mciSendStringW("close alisa", None, 0, 0)
    winmm.mciSendStringW(f'open "{fayl}" type mpegvideo alias alisa', None, 0, 0)
    winmm.mciSendStringW("play alisa wait", None, 0, 0)
    winmm.mciSendStringW("close alisa", None, 0, 0)


async def _ovoz_yarat(matn, fayl):
    aloqa = edge_tts.Communicate(matn, OVOZ, rate=TEZLIK, pitch=INGICHKALIK)
    await aloqa.save(fayl)


def gapir(matn):
    print("Alisa:", matn)
    fayl = os.path.join(tempfile.gettempdir(), f"alisa_{int(time.time() * 1000)}.mp3")
    try:
        asyncio.run(_ovoz_yarat(matn, fayl))
        mp3_chal(fayl)
    except Exception as xato:
        print("Ovoz xatosi:", xato)
    finally:
        try:
            os.remove(fayl)
        except OSError:
            pass


# ---------------- Eshitish ----------------
def tingla():
    print("\nEshityapman.>>> Gapiring!")
    try:
        audio = sd.rec(
            int(YOZISH_VAQTI * SAMPLE_RATE),
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
        )
        sd.wait()

        audio_data = sr.AudioData(audio.tobytes(), SAMPLE_RATE, 2)
        matn = tanigich.recognize_google(audio_data, language="uz-UZ")

        print("Siz:", matn)
        return matn.lower()

    except sr.UnknownValueError:
        print("Gap tushunilmadi.")
        return ""
    except sr.RequestError:
        gapir("Internet yoki ovozni tanish xizmatida xato.")
        return ""
    except Exception as xato:
        print("Xato:", xato)
        return ""


# ---------------- Yordamchi funksiyalar ----------------
def bor(buyruq, *sozlar):
    """Buyruq ichida sozlardan biri bormi?"""
    return any(s in buyruq for s in sozlar)


def tasdiq():
    gapir("Ha yoki yo'q deng.")
    javob = tingla()
    return bor(javob, "ha", "xa", "ok", "ma'qul")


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
    gapir(f"Hozir soat {hozir.hour} va {hozir.minute} daqiqa.")


def sana_ayt():
    hozir = datetime.datetime.now()
    kun = HAFTA_KUNLARI[hozir.weekday()]
    gapir(f"Bugun {hozir.day} {OYLAR[hozir.month - 1]}, {hozir.year} yil, {kun}.")


def ishga_tushir(nishon):
    subprocess.Popen(["cmd", "/c", "start", "", nishon])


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


def taymer_qoy(buyruq):
    n = sonni_top(buyruq)
    koeff = 60
    if "soniya" in buyruq:
        koeff = 1
    elif "soat" in buyruq:
        koeff = 3600

    if n is None:
        gapir("Necha daqiqaga qo'yay?")
        n = sonni_top(tingla())
        koeff = 60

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


PAPKALAR = [
    (("yuklab olingan", "yuklamalar", "downloads", "zagruzka"), "Yuklamalar", "Downloads"),
    (("ish stoli", "desktop"), "Ish stoli", "Desktop"),
    (("hujjatlar", "dokument", "documents"), "Hujjatlar", "Documents"),
    (("rasmlar", "suratlar", "fotolar"), "Rasmlar", "Pictures"),
    (("videolar",), "Videolar", "Videos"),
    (("musiqalar",), "Musiqalar", "Music"),
]

SAYTLAR = [
    (("instagram",), "Instagram", "https://www.instagram.com"),
    (("facebook", "feysbuk"), "Facebook", "https://www.facebook.com"),
    (("gmail", "pochta", "elektron"), "Pochta", "https://mail.google.com"),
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
    (("paint", "peynt", "chizish"), "Paint", "mspaint"),
    (("buyruq satri", "terminal"), "Buyruq satri", "cmd"),
    (("powershell", "pauershell"), "PowerShell", "powershell"),
    (("vs code", "vscode", "vi es kod"), "VS Code", "code"),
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
    (("joylashtir", "qo'yish"), (0x11, 0x56), "Joylashtirildi."),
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
    if q.BatteryLifePercent == 255:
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
    """Faqat noutbuklarda ishlaydi."""
    foiz = max(0, min(100, foiz))
    subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods)"
         f".WmiSetBrightness(1,{foiz})"],
        capture_output=True,
    )


# ---------------- Hisoblash ----------------
def hisobla(matn):
    almashtirish = [
        ("qo'shuv", "+"), ("qo'shish", "+"), ("plyus", "+"), ("plus", "+"),
        ("ayiruv", "-"), ("ayirish", "-"), ("minus", "-"),
        ("ko'paytirish", "*"), ("karra", "*"), ("marta", "*"),
        ("bo'lish", "/"), ("bo'lin", "/"),
    ]
    for s, b in almashtirish:
        matn = matn.replace(s, b)
    matn = matn.replace(",", ".").replace("x", "*").replace("×", "*").replace(":", "/")
    if not re.fullmatch(r"[\d\s+\-*/().]+", matn):
        return None
    try:
        natija = eval(matn, {"__builtins__": {}}, {})
        return round(natija, 4) if isinstance(natija, float) else natija
    except Exception:
        return None
 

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
    buyruq = f"Set-Clipboard -Value '{matn.replace(chr(39), chr(39) * 2)}'"
    kodlangan = __import__("base64").b64encode(buyruq.encode("utf-16-le")).decode()
    subprocess.run(
        ["powershell", "-NoProfile", "-EncodedCommand", kodlangan],
        capture_output=True,
    )
    kombinatsiya(0x11, 0x56)


# ---------------- Boshlanish ----------------
gapir("Assalomu alaykum. Mening ismim Alisa. Ishga tayyorman.")

while True:
    buyruq = tingla()

    if not buyruq:
        continue

    # --- Yopish (ochishdan oldin tekshiriladi) ---
    if bor(buyruq, "yop") and "chrome" in buyruq:
        gapir("Chrome yopilmoqda.")
        subprocess.Popen(["taskkill", "/f", "/im", "chrome.exe"])

    elif bor(buyruq, "yop") and "telegram" in buyruq:
        gapir("Telegram yopilmoqda.")
        subprocess.Popen(["taskkill", "/f", "/im", "Telegram.exe"])

    elif bor(buyruq, "yop") and bor(buyruq, "bloknot", "notepad"):
        gapir("Bloknot yopilmoqda.")
        subprocess.Popen(["taskkill", "/f", "/im", "notepad.exe"])

    elif bor(buyruq, "yop") and bor(buyruq, "paint", "peynt"):
        gapir("Paint yopilmoqda.")
        subprocess.Popen(["taskkill", "/f", "/im", "mspaint.exe"])

    elif bor(buyruq, "yop") and bor(buyruq, "word", "vord"):
        gapir("Word yopilmoqda.")
        subprocess.Popen(["taskkill", "/f", "/im", "WINWORD.EXE"])

    elif bor(buyruq, "yop") and bor(buyruq, "excel", "eksel"):
        gapir("Excel yopilmoqda.")
        subprocess.Popen(["taskkill", "/f", "/im", "EXCEL.EXE"])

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
        gapir("Qaysi misolni hisoblaymiz?")
        misol = tingla()
        natija = hisobla(misol) if misol else None
        if natija is None:
            gapir("Misolni tushunmadim.")
        else:
            gapir(f"Javob: {natija}.")

    elif bor(buyruq, "yozib ber", "yozib tashla", "matn yoz"):
        gapir("Nimani yozay?")
        matn = tingla()
        if matn:
            gapir("Yoziladigan oynani tanlang. Uch soniya.")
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
        else:
            yorqinlik_qoy(n)
            gapir(f"Yorqinlik {min(n, 100)} foiz qilindi.")

    # --- Quvvat boshqaruvi ---
    elif bor(buyruq, "o'chirishni bekor", "ochirishni bekor"):
        subprocess.Popen(["shutdown", "/a"])
        gapir("Kompyuterni o'chirish bekor qilindi.")

    elif bor(buyruq, "uyqu rejimi", "uxla"):
        gapir("Kompyuter uyqu rejimiga o'tmoqda.")
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])

    elif bor(buyruq, "qayta ishga tushir", "perezagruzka", "restart"):
        gapir("Kompyuter qayta ishga tushirilsinmi?")
        if tasdiq():
            gapir("Qayta ishga tushirilmoqda.")
            subprocess.Popen(["shutdown", "/r", "/t", "5"])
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
    elif (yozuv := topish(DASTURLAR, buyruq)):
        gapir(f"{yozuv[1]} ochilmoqda.")
        ishga_tushir(yozuv[2])

    elif bor(buyruq, "och", "papka") and (yozuv := topish(PAPKALAR, buyruq)):
        gapir(f"{yozuv[1]} papkasi ochilmoqda.")
        os.startfile(papka_yoli(yozuv[2]))

    elif (yozuv := topish(SAYTLAR, buyruq)):
        gapir(f"{yozuv[1]} ochilmoqda.")
        brauzerda_och(yozuv[2])

    elif bor(buyruq, "xarita", "manzil top", "yo'l top"):
        gapir("Qaysi joyni qidiramiz?")
        joy = tingla()
        if joy:
            gapir("Xaritada qidirilmoqda.")
            brauzerda_och("https://www.google.com/maps/search/" + urllib.parse.quote(joy))

    # --- Dasturlarni ochish ---
    elif "chrome" in buyruq:
        gapir("Chrome ochilmoqda.")
        subprocess.Popen(["cmd", "/c", "start", "", "chrome"])

    elif "telegram" in buyruq:
        gapir("Telegram ochilmoqda.")
        try:
            telegram = os.path.expandvars(r"%APPDATA%\Telegram Desktop\Telegram.exe")
            os.startfile(telegram)
        except Exception:
            gapir("Telegram manzili topilmadi.")

    elif bor(buyruq, "bloknot", "notepad"):
        gapir("Bloknot ochilmoqda.")
        subprocess.Popen(["notepad.exe"])

    elif bor(buyruq, "kalkulyator", "hisoblagich"):
        gapir("Kalkulyator ochilmoqda.")
        subprocess.Popen(["calc.exe"])

    elif bor(buyruq, "word", "vord"):
        gapir("Word ochilmoqda.")
        subprocess.Popen(["cmd", "/c", "start", "", "winword"])

    elif bor(buyruq, "excel", "eksel"):
        gapir("Excel ochilmoqda.")
        subprocess.Popen(["cmd", "/c", "start", "", "excel"])

    elif bor(buyruq, "papka", "fayllar", "provodnik"):
        gapir("Fayllar oynasi ochilmoqda.")
        subprocess.Popen(["explorer.exe"])

    elif bor(buyruq, "sozlama", "nastroyka"):
        gapir("Sozlamalar ochilmoqda.")
        os.startfile("ms-settings:")

    elif bor(buyruq, "dispetcher", "task manager"):
        gapir("Vazifalar dispetcheri ochilmoqda.")
        subprocess.Popen(["taskmgr.exe"])

    # --- Internet va qidiruv ---
    elif "youtube" in buyruq or "yutub" in buyruq:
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
        user32.LockWorkStation()

    elif bor(buyruq, "kompyuterni o'chir", "kompyuterni ochir", "kompyuterni o'chirish"):
        gapir("Kompyuter o'chirilsinmi?")
        if tasdiq():
            gapir("Kompyuter o'chirilmoqda. Xayr!")
            subprocess.Popen(["shutdown", "/s", "/t", "5"])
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

    elif bor(buyruq, "isming nima", "ismingiz nima", "ism", "kimsan", "kimsiz"):
        gapir("Mening ismim Alisa. Men sizning ovozli yordamchingizman.")

    elif bor(buyruq, "rahmat", "tashakkur"):
        gapir("Arzimaydi! Doim yordamga tayyorman.")

    elif bor(buyruq, "nima qila olasan", "qanday yordam bera olasan", "buyruqlar"):
        gapir(
            "Men dasturlar va saytlarni ochaman, taymer qo'yaman, eslatma yozaman, "
            "misollarni hisoblayman va musiqani boshqaraman. "
            "Batareya, IP manzil, Wi-Fi, disk va xotira holatini aytaman. "
            "Yana latifa aytaman va kompyuterni boshqaraman."
        )

    # --- To'xtatish ---
    elif bor(buyruq, "to'xta", "toxta", "xayr"):
        gapir("Alisa to'xtadi. Xayr! Salomat bo'ling.")
        break

    else:
        gapir("Men bu buyruqni hali bilmayman.")