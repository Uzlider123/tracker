#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tracker server (Windows + Linux): /api/img?doc=... so'rovini Telegramga yuboradi.
Hujjat: Hisobot_yakuniy.docx — Word/LibreOffice ochilganda tashqi 1x1 piksel
serverga so'rov yuboradi, ma'lumotlar Telegramga boradi.

Qo'shimcha:
  /api/stats       — barcha tashriflar statistikasi (HTML)
  /api/report      — kunlik hisobot (Telegramga yuboriladi)
  /api/debug       — holat tekshiruvi

Ishlatish: TG_TOKEN=... TG_CHAT_ID=... python3 server.py
"""
import os
import json
import re
import time
import threading
import socket as socket_module
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from datetime import datetime, timezone, timedelta

# Token va chat_id faqat muhit o'zgaruvchilari orqali (Render dashboard'da o'rnatilgan)
TOKEN = os.environ.get("TG_TOKEN", "")
CHAT_ID = os.environ.get("TG_CHAT_ID", "")

# 1x1 shaffof GIF (42 bayt)
GIF = bytes.fromhex(
    "47494638396101000100800000000000ffffff21f90401000000002c000000000100010000020144003b"
)

UZT = timezone(timedelta(hours=5))
VERSION = "6.3"

LAST_TG_RESULT = "hali yuborilmagan"

# Oxirgi tashriflar (eng yangi oldinda, ko'pi bilan 100 ta) — /api/stats uchun
VISITS = []
MAX_VISITS = 100


def format_dms(lat, lon):
    """O'nli kasrni daraja-miniya-sekundga aylantirish."""
    if lat is None or lon is None:
        return "?"

    def dms(v, is_lat):
        hemi = ("N", "S") if is_lat else ("E", "W")
        idx = 0 if v >= 0 else 1
        v = abs(v)
        d = int(v)
        m_f = (v - d) * 60
        m = int(m_f)
        s = (m_f - m) * 60
        return f"{d}\u00b0{m:02d}'{s:04.1f}\"{hemi[idx]}"
    return f"{dms(lat, True)} {dms(lon, False)}"


def _tz_from_lon(lon):
    """Uzunlikdan taqribiy vaqt zonasi (UTC+X) — API tz qaytarmasa ishlatiladi."""
    if lon is None:
        return "?"
    offset = round(lon / 15.0)
    sign = "+" if offset >= 0 else "-"
    return f"Etc/GMT{sign}{abs(offset):02d}"


def reverse_dns(ip):
    """IP uchun teskari DNS (PTR) — provayder nomini beradi."""
    try:
        import socket
        return socket.gethostbyaddr(ip)[0]
    except Exception:
        return ""


# --- GEO KESH va PARALLEL API ---
_GEO_CACHE = {}          # ip -> (natija, vaqt)
_GEO_CACHE_TTL = 3600    # 1 soat — shu IP ga qayta so'ramaymiz
_GEO_LAST_OK = "ipapi.co"  # oxirgi ishlagan API (birinchi sinab ko'riladi)

# --- DEDUP: 1 ochilish = 1 xabar (piksel 2-4 marta yuklansa ham) ---
# IP kalitga KIRMAydi: foydalanuvchi NAT/proxy havuzi orqali ulanishi mumkin,
# har so'rovda boshqa IP chiqadi (203.188.168.x). Shuning uchun faqat (doc, k).
_DEDUP = {}              # (doc, k) -> timestamp
_DEDUP_TTL = 120         # 2 daqiqa — bir ochilishdagi barcha yuklanishlarni bitta xabarga qo'shamiz
_DEDUP_LOCK = threading.Lock()
_DEDUP_DEBUG = {"last_key": None, "last_dup": None, "count": 0}  # debug


def _geo_fetch_api(name, ip):
    """Bitta geo API dan ma'lumot olish — formatlangan 8-tuple."""
    if name == "ipapi.co":
        with urllib.request.urlopen(f"https://ipapi.co/{ip}/json/", timeout=5) as r:
            g = json.loads(r.read())
            if g.get("city") or g.get("timezone"):
                return (
                    g.get("city") or "?",
                    g.get("country_name") or "?",
                    g.get("latitude"),
                    g.get("longitude"),
                    g.get("timezone") or _tz_from_lon(g.get("longitude")),
                    g.get("org") or "?",
                    (g.get("asn") or "?").split(" ")[0],
                    "",
                )
    elif name == "ip-api.com":
        with urllib.request.urlopen(f"http://ip-api.com/json/{ip}?fields=status,city,country,lat,lon,tz,isp,as,org", timeout=5) as r:
            g = json.loads(r.read())
            if g.get("status") == "success":
                return (
                    g.get("city") or "?",
                    g.get("country") or "?",
                    g.get("lat"),
                    g.get("lon"),
                    g.get("tz") or _tz_from_lon(g.get("lon")),
                    g.get("isp") or "?",
                    (g.get("as") or "?").split(" ")[0],
                    "",
                )
    elif name == "ipwho.is":
        with urllib.request.urlopen(f"https://ipwho.is/{ip}", timeout=5) as r:
            g = json.loads(r.read())
            if g.get("success"):
                vpn_flag = ""
                if g.get("vpn"):
                    vpn_flag = "vpn"
                elif g.get("proxy"):
                    vpn_flag = "proxy"
                return (
                    g.get("city") or "?",
                    g.get("country_code") or "?",
                    g.get("latitude"),
                    g.get("longitude"),
                    (g.get("timezone") or {}).get("id") or _tz_from_lon(g.get("longitude")),
                    (g.get("connection") or {}).get("isp") or "?",
                    (g.get("connection") or {}).get("asn") or "?",
                    vpn_flag,
                )
    return None


def get_ip_geo(ip):
    """IP bo'yicha joylashuv — KESH + PARALLEL API (eng tez javob bergan yutadi).
    Qaytaradi: (city, country, lat, lon, tz, isp, asn, vpn_flag)."""
    import time as _time

    # 1) Kesh — shu IP allaqachon tekshirilgan bo'lsa, darhol qaytarish
    cached = _GEO_CACHE.get(ip)
    if cached and (_time.time() - cached[1]) < _GEO_CACHE_TTL:
        return cached[0]

    # 2) Parallel: oxirgi ishlagan API birinchi navbatda, qolganlari fonda
    global _GEO_LAST_OK
    order = ["ipapi.co", "ip-api.com", "ipwho.is"]
    if _GEO_LAST_OK in order:
        order.remove(_GEO_LAST_OK)
        order.insert(0, _GEO_LAST_OK)

    results = [None] * len(order)

    def _worker(idx, name):
        try:
            results[idx] = _geo_fetch_api(name, ip)
        except Exception:
            results[idx] = None

    threads = [threading.Thread(target=_worker, args=(i, n), daemon=True) for i, n in enumerate(order)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=6)

    # 3) Birinchi (ustuvorlik tartibida) ishlagan natijani olish
    for idx in range(len(order)):
        if results[idx]:
            _GEO_CACHE[ip] = (results[idx], _time.time())
            if len(_GEO_CACHE) > 500:
                # Eng eski yozuvlarni olib tashlash
                oldest = sorted(_GEO_CACHE.items(), key=lambda kv: kv[1][1])[:100]
                for k, _ in oldest:
                    _GEO_CACHE.pop(k, None)
            _GEO_LAST_OK = order[idx]
            return results[idx]

    return "?", "?", None, None, "?", "?", "?", ""


VPN_ASN_ONLAYNER = {
    "AS16509": "Amazon AWS", "AS14618": "Amazon AWS",
    "AS16276": "OVH", "AS14061": "DigitalOcean",
    "AS396982": "Google Cloud", "AS13335": "Cloudflare",
    "AS20473": "Choopa/Vultr", "AS63949": "Linode/Akamai",
    "AS9009": "M247 (VPN provayderi)", "AS205759": "PrivateLayer VPN",
    "AS6939": "Hurricane Electric",
    # Kengaytirilgan VPN/datacenter ASNlar
    "AS208046": "HostHatch", "AS49505": "Selectel", "AS47583": "Hostinger",
    "AS51852": "Private Layer", "AS60068": "DataCity/Cypernet (CDN)",
    "AS212238": "CDMon", "AS209242": "Cloudflare Spectrum",
    "AS40021": "Nexevo", "AS30633": "Leaseweb",
    "AS8075": "Microsoft (Azure)", "AS8365": "HostUS",
    "AS26277": "Veteran", "AS395973": "Google LLC",
}


def detect_vpn(tz_ip, asn=None):
    """VPN aniqlash: ASN ma'lum VPN/datacenter host bo'lsa yoki
    IP geo'si 'VPN' yoki 'Proxy' deb ko'rsatgan bo'lsa."""
    reasons = []
    if asn and asn.strip() in VPN_ASN_ONLAYNER:
        reasons.append(f"ASN datacenter/VPN: {VPN_ASN_ONLAYNER[asn.strip()]}")
    return reasons


def parse_office(ua):
    """UA'dan ofis dasturi: NOM, VERSIYA, YIL — aniq ajratib beradi.
    Word (MSOffice), LibreOffice, WPS, Google Sheets/Docs, Kingsoft, OpenOffice."""
    ua_l = ua.lower()
    out = {"nom": "?", "versiya": "?", "yil": "?"}

    # --- Microsoft Word / Office ---
    m = re.search(r"msoffice\s*(\d+)", ua_l)
    if m:
        v = m.group(1)
        out["nom"] = "Microsoft Word"
        word_ver = {
            "12": ("Office 2007", "2007"),
            "14": ("Office 2010", "2010"),
            "15": ("Office 2013", "2013"),
            "16": ("Office 2016/2019/2021/365", "2015+"),
        }
        out["versiya"], out["yil"] = word_ver.get(v, (f"Office (MSOffice {v})", f"MSOffice {v}"))
        return out
    if "microsoft office" in ua_l or "microsoft office word" in ua_l:
        out["nom"] = "Microsoft Word"
        return out

    # --- LibreOffice (versiya YY.MM sxemasi: 24.2=2024, 26.8=2026) ---
    if "libreoffice" in ua_l:
        m = re.search(r"libreoffice[\s/]+([\d]+(?:\.[\d]+)*)", ua_l)
        ver = m.group(1) if m else ""
        out["nom"] = "LibreOffice Writer"
        out["versiya"] = f"LibreOffice {ver}" if ver else "LibreOffice"
        if ver:
            try:
                parts_v = ver.split(".")
                major = int(parts_v[0])
                if major >= 20:          # yangi sxema: YY.MM
                    out["yil"] = str(2000 + major)
                else:                    # eski sxema (7.x): taxminiy
                    mm = f"{major}.{parts_v[1]}" if len(parts_v) > 1 else major
                    out["yil"] = {"7.0": "2020", "7.1": "2021", "7.2": "2022",
                                  "7.3": "2022", "7.4": "2022", "7.5": "2022",
                                  "7.6": "2023"}.get(mm, "")
            except (ValueError, IndexError):
                pass
        return out

    # --- WPS Office / Kingsoft ---
    if "wps" in ua_l or "kingsoft" in ua_l:
        out["nom"] = "WPS Office"
        m = re.search(r"(?:wps|kingsoft)[\w\s./-]*?(\d+\.[\d.]+\d)", ua_l)
        if m:
            out["versiya"] = f"WPS {m.group(1)}"
        return out

    # --- Google Docs / Sheets (web) ---
    if "googledocs" in ua_l or "googlesheets" in ua_l or "googleslides" in ua_l \
       or "google docs" in ua_l or "google sheets" in ua_l or "google slides" in ua_l:
        out["nom"] = "Google Docs (web)"
        return out

    # --- OpenOffice ---
    if "openoffice" in ua_l:
        out["nom"] = "OpenOffice"
        return out

    return out


def tcp_os_fingerprint(handler):
    """TCP/IP parmak izi — OS'ni VPN'dan QAT'I Nazar aniqlash.
    To'g'ridan-to'g'ri VPS'da (Oracle Cloud) ishlaydi: mijozning TCP ulanishi
    servergacha yetib keladi, IP_TTL saqlanadi (VPN tunel ichidagi paket o'z
    TTL'ini yo'qotmaydi — tashqi qatlam yangi TTL bilan keladi, lekin NAT/VPN
    o'zgarishsiz o'tkazsa ichki TTL saqlanadi... aniqlik: tunnel TTL'ini
    o'zgartirmaydi, shuning uchun OS oilasi ishonchli).
    Render (L7 proxy) da ISHLAMAYDI — proxy o'z TTL'i bilan keladi.
    Qaytaradi: (os_xulosa, ttl, izoh) yoki ("", 0, "")"""
    try:
        sock = handler.connection
        ttl = sock.getsockopt(socket_module.IPPROTO_IP, socket_module.IP_TTL)
        if not ttl:
            return "", 0, ""
        # Boshlang'ich TTL: eng yaqin 64/128/255 ga yaxlitlash (yo'lda kamaygan)
        if ttl > 200:
            init = 255
        elif ttl > 100:
            init = 128
        else:
            init = 64
        # OS oilalari (p0f uslubidagi standart):
        #   128 → Windows (barcha versiyalar)
        #   64  → Linux, Android, macOS, iOS
        #   255 →Cisco/uskuna (nodir)
        if init == 128:
            os_x = "Windows (TTL 128 — TCP parmak izi)"
        elif init == 64:
            os_x = "Linux/macOS/Android (TTL 64 — TCP parmak izi)"
        else:
            os_x = f"Noma'lum (TTL {init})"
        # MSS va window size — OS'ni TTL'dan aniqroq farqlaydi
        # (Linux MSS ~1460, Windows ~1460, macOS ~1460 — lekin window scale farqli)
        mss = 0
        try:
            mss = sock.getsockopt(socket_module.IPPROTO_TCP, socket_module.TCP_MAXSEG)
        except Exception:
            pass
        return os_x, ttl, f"MSS={mss}"
    except Exception:
        return "", 0, ""


def os_local_time(tz_name):
    """Qabul qiluvchining O'Z vaqt zonasidagi haqiqiy sana va vaqtni qaytaradi.
    tz_name: IANA nom ('Asia/Tashkent') yoki Etc/GMT sxemasi ('Etc/GMT+5', 'Etc/GMT-3').
    Etc/GMT+X = UTC-X (teskari ishora!). IANA bo'lmasa — offset orqali hisoblaydi."""
    if not tz_name or tz_name == "?":
        return None
    # 1) To'g'ridan-to'g'ri IANA
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(tz_name))
    except Exception:
        pass
    # 2) Etc/GMT+X / Etc/GMT-X sxemasi: + = UTC- X, - = UTC+ X
    m = re.match(r"^Etc/GMT([+-])(\d{1,2})$", tz_name)
    if m:
        sign = 1 if m.group(1) == "-" else -1
        return datetime.now(timezone(timedelta(hours=sign * int(m.group(2)))))
    # 3) Oddiy "UTC+5" kabi
    m = re.match(r"^UTC([+-])(\d{1,2})$", tz_name)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        return datetime.now(timezone(timedelta(hours=sign * int(m.group(2)))))
    return None


def parse_user_agent(ua):
    """User-Agent'dan qurilma, OS, brauzer — imkon qadar aniq.
    OS-vaqti alohida hisoblanadi: qabul qiluvchining o'z vaqt zonasi."""
    info = {"os": "?", "os_ver": "", "brauzer": "?", "qurilma": "?", "versiya": "?"}
    ua_l = ua.lower()

    if "libreoffice" in ua_l:
        # LO'ning haqiqiy UA'si OS ma'lumotini bermaydi:
        # "LibreOffice 26.8.3.1 denylistedbackend/... OpenSSL/..." (sof) yoki
        # "Mozilla/5.0 (Windows NT 10.0; Win64) LibreOffice/24.2.5.2 (X11; Linux x86_64)"
        m = re.search(r"libreoffice[\s/]+([\d]+(?:\.[\d]+)*)", ua_l)
        ver = m.group(1) if m else ""
        # UA ichidagi real OS (LO o'z UA'sida ko'pincha beradi)
        if "windows nt 10" in ua_l:
            info["os"] = "Windows 10/11 (LibreOffice ichida)"; info["os_ver"] = "10/11"
        elif "windows nt" in ua_l:
            info["os"] = "Windows (LibreOffice ichida)"
        elif "mac os x" in ua_l or "macintosh" in ua_l:
            info["os"] = "macOS (LibreOffice ichida)"
        else:
            info["os"] = "Linux (LibreOffice ichida)"
        info["brauzer"] = "LibreOffice" + (" " + ver if ver else "")
        info["qurilma"] = "Kompyuter"
        info["versiya"] = ""
        return info

    if "ms-office" in ua_l or "msoffice" in ua_l:
        info["os"] = "Windows (Word ichida)"
        info["os_ver"] = ""
        info["brauzer"] = "Microsoft Word"
        info["qurilma"] = "Kompyuter"
        # Word versiyasini aniqlash: MSOffice 16 = Office 2016/2019/365
        m = re.search(r"msoffice\s*(\d+)", ua_l)
        if m:
            v = m.group(1)
            word_ver = {"14": "Office 2010", "15": "Office 2013", "16": "Office 2016/2019/365"}.get(v, f"Office (MSOffice {v})")
            info["versiya"] = word_ver
        return info

    if "windows nt 10.0" in ua_l:
        info["os"] = "Windows 10/11"
    elif "windows nt 6.3" in ua_l:
        info["os"] = "Windows 8.1"
    elif "windows nt 6.2" in ua_l:
        info["os"] = "Windows 8"
    elif "windows" in ua_l:
        info["os"] = "Windows (eski)"
    elif "android" in ua_l:
        info["os"] = "Android"
    elif "iphone" in ua_l or "ipad" in ua_l:
        info["os"] = "iOS (iPhone/iPad)"
    elif "mac os x" in ua_l or "macintosh" in ua_l:
        info["os"] = "macOS"
    elif "linux" in ua_l:
        info["os"] = "Linux"
    else:
        info["os"] = "Noma'lum OS"

    if "edg/" in ua_l:
        m = re.search(r"edg/[\d.]+", ua_l)
        info["brauzer"] = "Edge" + (" " + m.group(0).split("/")[1] if m else "")
    elif "chrome/" in ua_l:
        m = re.search(r"chrome/([\d.]+)", ua_l)
        info["brauzer"] = "Chrome " + m.group(1).split(".")[0] if m else "Chrome"
    elif "firefox/" in ua_l:
        m = re.search(r"firefox/([\d.]+)", ua_l)
        info["brauzer"] = "Firefox " + m.group(1).split(".")[0] if m else "Firefox"
    elif "safari/" in ua_l and "chrome" not in ua_l:
        m = re.search(r"version/([\d.]+)", ua_l)
        info["brauzer"] = "Safari " + m.group(1).split(".")[0] if m else "Safari"
    elif "curl/" in ua_l:
        info["brauzer"] = "cURL"
    else:
        info["brauzer"] = "Boshqa"

    if "mobile" in ua_l:
        info["qurilma"] = "Mobil"
    elif "ipad" in ua_l or "tablet" in ua_l:
        info["qurilma"] = "Planshet"
    elif "windows" in ua_l or "mac os x" in ua_l or "macintosh" in ua_l:
        info["qurilma"] = "Kompyuter"
    elif "linux" in ua_l:
        info["qurilma"] = "Kompyuter (Linux)"
    else:
        info["qurilma"] = "Noma'lum"

    return info


def send_telegram(text):
    """Telegramga matn xabar."""
    global LAST_TG_RESULT
    try:
        data = json.dumps({"chat_id": CHAT_ID, "text": text}).encode()
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            data=data,
            headers={"Content-Type": "application/json"},
        )
        resp = json.loads(urllib.request.urlopen(req, timeout=10).read())
        LAST_TG_RESULT = "OK" if resp.get("ok") else f"ERROR: {resp}"
    except Exception as e:
        LAST_TG_RESULT = f"EXCEPTION: {e}"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)

        # Debug
        if u.path == "/api/debug":
            info = (
                f"VERSIA={VERSION}\n"
                f"CHAT_ID={CHAT_ID}\n"
                f"Tashriflar={len(VISITS)}\n"
                f"Oxirgi_TG={LAST_TG_RESULT}\n"
                f"DEDUP_last_key={_DEDUP_DEBUG['last_key']}\n"
                f"DEDUP_last_dup={_DEDUP_DEBUG['last_dup']}\n"
                f"DEDUP_count={_DEDUP_DEBUG['count']}\n"
            )
            self._send(200, info.encode(), "text/plain; charset=utf-8")
            return

        # Statistika sahifasi (HTML)
        if u.path == "/api/stats":
            rows = []
            for v in VISITS:
                rows.append(
                    f"<tr><td>{v['time']}</td><td>{v['doc']}</td>"
                    f"<td>{v['city']}, {v['country']}</td>"
                    f"<td>{v['device_os']}</td><td>{v['loc']}</td></tr>"
                )
            html = (
                "<html><head><meta charset='utf-8'>"
                "<style>body{font-family:sans-serif}table{border-collapse:collapse;width:100%}"
                "td,th{border:1px solid #ccc;padding:6px;font-size:13px}th{background:#f5f5f5}</style>"
                "</head><body>"
                f"<h2>🗂 Tashriflar statistikasi ({len(VISITS)} ta)</h2>"
                "<table><tr><th>Vaqt (UZT)</th><th>Hujjat</th><th>Shahar</th><th>Qurilma</th><th>Lokatsiya</th></tr>"
                + "".join(rows) +
                "</table></body></html>"
            ).encode()
            self._send(200, html, "text/html; charset=utf-8")
            return

        # Kunlik hisobot
        if u.path == "/api/report":
            today = datetime.now(UZT).strftime("%Y-%m-%d")
            today_visits = [v for v in VISITS if v["time"].startswith(today)]
            cities = {}
            for v in today_visits:
                key = f"{v['city']}, {v['country']}"
                cities[key] = cities.get(key, 0) + 1
            city_lines = "\n".join(f"  • {c}: {n}" for c, n in sorted(cities.items(), key=lambda x: -x[1]))
            text = (
                f"📊 Kunlik hisobot — {today}\n"
                f"Jami ochilishlar: {len(today_visits)} ta\n"
                f"Shaharlar:\n{city_lines or '  (yo\'q)'}"
            )
            send_telegram(text)
            self._send(200, text.encode(), "text/plain; charset=utf-8")
            return

        if u.path != "/api/img":
            self.send_response(404)
            self.end_headers()
            return

        # === /api/img — asosiy kuzatuv ===
        def q(name, default=""):
            return re.sub(r"[^\w.,\-+:/ ]", "", parse_qs(u.query).get(name, [default])[0])[:80]

        doc = re.sub(r"[^\w.\-\u0400-\u04FF ]", "", q("doc", "hujjat"))[:100] or "hujjat"
        ua = self.headers.get("User-Agent", "Noma'lum")[:300]
        ip = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        # IPv6 aniqlash: XFF zanjirida IPv6 manzil bo'lsa — haqiqiy manzil bo'lishi mumkin
        # (VPN ko'pincha faqat IPv4 ni qamraydi — IPv6 orqali haqiqiy tarmoq ko'rinadi)
        ipv6_note = ""
        xff = self.headers.get("X-Forwarded-For", "")
        if xff and ":" in xff:
            for part in xff.split(","):
                p = part.strip()
                if ":" in p and not p.startswith(("10.", "192.168.", "172.")):
                    ipv6_note = p
                    break
        if not ip:
            ip = self.client_address[0]
        lang = self.headers.get("Accept-Language", "N/A")
        referer = self.headers.get("Referer", "")[:200]
        # Foydalanuvchi qurilmasining chiquvchi (epsiztik) porti
        cliport = self.client_address[1] if self.client_address else "?"
        # KOMPYUTERDAN KELGAN HAQIQIY VAQT (eng ishonchli manba):
        #   Tekshirilgan: Word 16 (MSOffice 16) If-Modified-Since YUBORMAYDI (lokal test)
        #                 LO 26.8.3 Date/If-Modified-Since YUBORMAYDI (lokal test)
        #   Kelsa ishlaydi: Date / If-Modified-Since / X-Client-Time — har qanday
        #                 dastur yuborsa, kompyuter vaqti olinadi.
        #   Zaxira: IP vaqt zonasi (NAT/VPN bo'lsa aldab chiqishi mumkin)
        client_dt = None
        for hdr in ("If-Modified-Since", "Date"):
            raw = self.headers.get(hdr)
            if raw:
                try:
                    from email.utils import parsedate_to_datetime
                    client_dt = parsedate_to_datetime(raw).astimezone()
                    break
                except Exception:
                    pass
        if client_dt is None:
            raw = self.headers.get("X-Client-Time")
            if raw:
                try:
                    client_dt = datetime.strptime(raw, "%Y-%m-%dT%H:%M:%S%z")
                except Exception:
                    pass

        # === DEDUP: xuddi shu fayl + k uchun 2 daqiqa ichida faqat 1 xabar ===
        # (muarrir tashqi pikselni 2-4 marta yuklashi mumkin — bitta xabar yetarli)
        # IP kalitga kirmaydi (NAT havuzi har so'rovda boshqa IP beradi)
        k = q("k")
        dedup_key = (doc, k) if k else (doc,)
        now_ts = time.time()
        with _DEDUP_LOCK:
            _last = _DEDUP.get(dedup_key)
            _is_dup = bool(_last and (now_ts - _last) < _DEDUP_TTL)
            _DEDUP[dedup_key] = now_ts
            _DEDUP_DEBUG["last_key"] = dedup_key
            _DEDUP_DEBUG["last_dup"] = _is_dup
            _DEDUP_DEBUG["count"] = len(_DEDUP)
            if len(_DEDUP) > 1000:
                _cutoff = now_ts - _DEDUP_TTL
                for _kk in [kk for kk, vv in _DEDUP.items() if vv < _cutoff]:
                    _DEDUP.pop(_kk, None)
        if _is_dup:
            print(f"DEDUP: takroriy so'rov o'tkazib yuborildi | doc={doc} | ip={ip}")
            self._send(
                200, GIF, "image/gif",
                extra_headers=[
                    ("Cache-Control", "no-store, no-cache, must-revalidate"),
                    ("Pragma", "no-cache"),
                ],
            )
            return

        dev = parse_user_agent(ua)
        office = parse_office(ua)
        city, country, lat, lon, tz, isp, asn, vpn_flag = get_ip_geo(ip)

        # Hujjat metama'lumotlari (generator URL'ga yozadi): turi, ver, yil
        doc_turi = re.sub(r"[^\w.,\-+:/ ]", "", parse_qs(u.query).get("turi", [""])[0])[:80]
        doc_ver = re.sub(r"[^\w.\- ]", "", parse_qs(u.query).get("ver", [""])[0])[:40]
        doc_yil = re.sub(r"[^\d]", "", parse_qs(u.query).get("yil", [""])[0])[:4]

        # VPN tekshiruvi: ASN ma'lum VPN/datacenter host bo'lsa
        vpn_reasons = detect_vpn(tz, asn)
        # Geo API "vpn/proxy" deb belgilagan bo'lsa — qo'shimcha dalil
        if vpn_flag:
            vpn_reasons.append(f"Geo API: {vpn_flag}")
        if vpn_reasons:
            vpn_line = "🛡 VPN: ISHLATILGAN ⚠️ (" + "; ".join(vpn_reasons) + ")"
        else:
            vpn_line = None

        now = datetime.now(UZT)
        # Qabul qiluvchining O'Z vaqt zonasidagi haqiqiy vaqt/sana (IP'dan)
        os_dt = os_local_time(tz)
        # KOMPYUTERDAN KELGAN VAQT ustuvor (Word If-Modified-Since / LO Date / X-Client-Time)
        if client_dt:
            _uz_days = ["yakshanba", "dushanba", "seshanba", "chorshanba",
                        "payshanba", "juma", "shanba"]
            off = client_dt.astimezone().utcoffset()
            oh = int(off.total_seconds() // 3600)
            os_tz_line = (f"🕒 Kompyuter soati: {client_dt.strftime('%d-%m-%Y %H:%M:%S')} "
                          f"({_uz_days[client_dt.weekday()]}, UTC{oh:+d})")
            os_tz_line += "\n🌐 IP vaqt zonasi: " + tz + (
                f" | IP bo'yicha vaqt: {os_dt.strftime('%d-%m-%Y %H:%M:%S')}" if os_dt else "")
        else:
            os_tz_line = ""
            if os_dt:
                _uz_days = ["yakshanba", "dushanba", "seshanba", "chorshanba",
                            "payshanba", "juma", "shanba"]
                # IP vaqt zonasi — NAT/VPN bo'lsa aldab chiqishi mumkin
                os_tz_line = (f"🕒 {tz} bo'yicha (IP manba): {os_dt.strftime('%d-%m-%Y %H:%M:%S')} "
                              f"({_uz_days[os_dt.weekday()]})")
        # Reverse DNS — IP ning host nomi (provayder ko'pincha o'z nomini yozadi)
        ptr = reverse_dns(ip) if not re.match(r"^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.|127\.)", ip) else ""
        # Qurilma qatorini qisqa va aniq qilish
        dev_line = f"{dev['os']}"
        if dev.get('versiya') and dev['versiya'] != "?":
            dev_line += f" | {dev['versiya']}"
        if client_dt:
            dev_line += f" | kompyuter vaqti: {client_dt.strftime('%H:%M')}"
        elif os_dt:
            dev_line += f" | vaqt: {os_dt.strftime('%H:%M')}"
        lines = [
            f"📱 Qurilma: {dev['qurilma']}",
            f"📄 Hujjat: {doc}",
            f"💻 Tizim: {dev_line}",
            f"🖥 User-Agent: {ua[:120]}",
            f"🌍 Public IP: {ip}" + (f" (PTR: {ptr})" if ptr else ""),
        ]
        # TCP/IP parmak izi — OS'ni VPN'dan qat'i nazar tekshirish (VPS'da ishlaydi)
        # UA + TTL birga: mos bo'lsa "tasdiqlangan", zid bo'lsa "ziddiyat"
        tcp_os, tcp_ttl, tcp_extra = tcp_os_fingerprint(self)
        if tcp_os and tcp_ttl >= 32:
            # TTL >= 32 — internet orqali kelgan haqiqiy ulanish (proxy/local emas)
            ua_os = dev['os']
            ttl_family = "Windows" if "128" in tcp_os else ("Linux/macOS/Android" if "64" in tcp_os else "?")
            if ua_os == "?":
                # UA'dan OS aniqlanmagan — faqat TCP oilasi
                lines.append(f"🧬 TCP parmak izi: {ttl_family} oilasi (TTL {tcp_ttl}" + (f", {tcp_extra}" if tcp_extra else "") + ")")
            elif ("Windows" in ua_os) == ("Windows" in tcp_os):
                # Mos — OS tasdiqlangan
                lines.append(f"🧬 TCP parmak izi: {ua_os} [TTL {tcp_ttl} — tasdiqlangan]" + (f", {tcp_extra}" if tcp_extra else ""))
            else:
                # Ziddiyat — soxta UA yoki NAT/proxy
                lines.append(f"🧬 TCP parmak izi: {ttl_family} oilasi (TTL {tcp_ttl}" + (f", {tcp_extra}" if tcp_extra else "") + ")")
                lines.append("⚠️ ZIDDIYAT: UA '" + ua_os + "' va TCP izi har xil! (VPN/proxy mumkin)")
        if ipv6_note:
            # IPv6 — VPN IPv4'ni qamramagan bo'lsa, bu haqiqiy manzil
            lines.append(f"🌐 IPv6 manzil: {ipv6_note} (VPN IPv4'dan mustaqil)")
        lines.append(f"🔌 Port: {cliport}")
        # Ofis dasturi: NOM | VERSIYA | YILI (Word/LO/WPS/Google)
        if office["nom"] != "?":
            ofis_line = f"🏢 Ofis dasturi: {office['nom']}"
            if office["versiya"] != "?":
                ofis_line += f" | {office['versiya']}"
            if office["yil"] != "?":
                ofis_line += f" | {office['yil']}" + ("" if office["yil"].endswith("+") else "-yil")
            lines.insert(3, ofis_line)
        # Hujjat turi / versiyasi / yili (generator tomonidan URL'ga yozilgan)
        if doc_turi:
            lines.insert(4, f"📑 Hujjat turi: {doc_turi}")
        if doc_ver:
            lines.insert(5, f"🔖 Hujjat versiyasi: {doc_ver}")
        if doc_yil:
            lines.insert(6, f"📆 Hujjat yili: {doc_yil}")
        if vpn_line:
            lines.append(vpn_line)
        if city != "?":
            lines.append(f"🌐 IP lokatsiya: {city}, {country}")
        if lat is not None:
            lines.append(f"📍 Joylashuv: {lat:.5f}, {lon:.5f}")
            lines.append("📡 Manba: IP (IP-manzildan hisoblandi)")
            lines.append(f"🧭 DMS: {format_dms(lat, lon)}")
            lines.append(f"🗺 Xarita: https://maps.google.com/?q={lat:.5f},{lon:.5f}")
        lines.append(f"📶 Provayder: {isp} ({asn})")
        uz_months = ["yanvar", "fevral", "mart", "aprel", "may", "iyun",
                     "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr"]
        uz_days = ["yakshanba", "dushanba", "seshanba", "chorshanba",
                   "payshanba", "juma", "shanba"]
        # Asosiy sana: O'zbekiston vaqti (isketma sifatida qoladi)
        date_str = (
            f"{uz_days[now.weekday()]}, {now.day}-{uz_months[now.month - 1]}, "
            f"{now.year}, {now.strftime('%H:%M:%S')} (O'zbekiston standart vaqti)"
        )
        lines.append(f"📆 Sana (UZT): {date_str}")
        if os_tz_line:
            # Qabul qiluvchining O'Z vaqt zonasidagi real vaqt (misol: "03:54 America/Sao_Paulo")
            lines.append(os_tz_line)
        if lang and lang != "N/A":
            # Til: faqat asosiy kodni ajratish (uz,qru,en-US;q=0.9 → uz)
            langs = [p.split(";")[0].split("-")[0].strip() for p in lang.split(",") if p.strip()]
            langs = [x for x in langs if re.fullmatch(r"[a-z]{2}", x)][:3]
            if langs:
                lines.append(f"🗣 Til: {', '.join(langs)}")
        if referer:
            # Referer tahlili — qayerdan ochilgani (Telegram, brauzer, fayl menejeri)
            ref_src = "noma'lum manba"
            ref_l = referer.lower()
            if "telegram" in ref_l:
                ref_src = "Telegram (ichida ochilgan)"
            elif "web.telegram" in ref_l:
                ref_src = "Telegram Web"
            elif "mail.google" in ref_l or "gmail" in ref_l:
                ref_src = "Gmail (biriktirma orqali)"
            elif "outlook" in ref_l or "office.live" in ref_l:
                ref_src = "Outlook (biriktirma orqali)"
            elif "drive.google" in ref_l:
                ref_src = "Google Drive"
            elif "dropbox" in ref_l:
                ref_src = "Dropbox"
            elif "chrome" in ref_l or "safari" in ref_l or "firefox" in ref_l or "edge" in ref_l:
                ref_src = "Brauzer (yuklab olingan fayl)"
            elif "file://" in ref_l or ref_l.startswith("/"):
                ref_src = "Fayl menejeri (local ochilgan)"
            lines.append(f"🔗 Manba: {ref_src} ({referer[:80]})")

        msg = "\n\n".join(lines)

        # Tashriflarni saqlash (statistika uchun)
        VISITS.insert(0, {
            "time": now.strftime("%Y-%m-%d %H:%M:%S"),
            "doc": doc,
            "city": city,
            "country": country,
            "device_os": f"{dev['os']}",
            "loc": f"{lat:.4f},{lon:.4f}" if lat is not None else "noma'lum",
        })
        del VISITS[MAX_VISITS:]

        # Asosiy xabar — fon qo'shimchasida yuborish (HTTP javobi tez qaytadi)
        def send_async(text):
            global LAST_TG_RESULT
            try:
                send_telegram(text)
                LAST_TG_RESULT = f"OK (doc={doc})"
            except Exception as e:
                LAST_TG_RESULT = f"EXCEPTION: {e}"

        threading.Thread(target=send_async, args=(msg,), daemon=True).start()
        print(f"Telegram: yuborilmoqda | doc={doc} | ip={ip}")

        self._send(
            200, GIF, "image/gif",
            extra_headers=[
                ("Cache-Control", "no-store, no-cache, must-revalidate"),
                ("Pragma", "no-cache"),
            ],
        )

    def _send(self, code, body, ctype, extra_headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(f"Server {port}-portda ishlayapti (VERSIA {VERSION})...")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()