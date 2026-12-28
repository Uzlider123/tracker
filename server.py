#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tracker server: /api/img?doc=... so'rovini Telegramga yuboradi.
Qo'shimcha:
  /api/stats       — barcha tashriflar statistikasi (HTML)
  /api/map.png     — oxirgi GPS nuqtasi xarita rasmi (Telegramga yuboriladi)
  /api/report      — kunlik hisobot (Telegramga yuboriladi)
  /api/debug       — holat tekshiruvi

Ishlatish: TG_TOKEN=... TG_CHAT_ID=... python3 server.py
"""
import os
import json
import re
import io
import time
import threading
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
VERSION = "5.3"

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


def is_private_ip(ip):
    """Lokal/maxfiy IP emasligini tekshirish."""
    return not re.match(r"^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.|127\.|169\.254\.|0:\/\/|::1)", ip)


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


def detect_vpn(tz_ip, tz_browser, asn=None):
    """VPN aniqlash: (1) IP zonasi != brauzer zonasi, (2) ASN ma'lum VPN/datacenter host bo'lsa,
    (3) IP geo'si 'VPN' yoki 'Proxy' deb ko'rsatgan bo'lsa."""
    reasons = []
    if tz_ip not in ("?", None, "") and tz_browser not in ("?", "", None):
        if tz_ip != tz_browser:
            reasons.append("IP zonasi ≠ brauzer zonasi")
    if asn and asn.strip() in VPN_ASN_ONLAYNER:
        reasons.append(f"ASN datacenter/VPN: {VPN_ASN_ONLAYNER[asn.strip()]}")
    return reasons


def asn_is_vpn(asn):
    return bool(asn and asn.strip() in VPN_ASN_ONLAYNER)


def parse_user_agent(ua):
    """User-Agent'dan qurilma, OS, brauzer — imkon qadar aniq."""
    info = {"os": "?", "brauzer": "?", "qurilma": "?", "versiya": "?"}
    ua_l = ua.lower()

    if "ms-office" in ua_l or "msoffice" in ua_l:
        info["os"] = "Windows (Word ichida)"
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


def fetch(url, headers=None, timeout=5):
    """HTTP GET — User-Agent bilan (OSM ba'zi IP'lardan UA'siz so'rovni 403 qiladi)."""
    req = urllib.request.Request(url, headers=headers or {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36 TrackerBot/5.0"
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def make_map_png(lat, lon):
    """Joylashuvni ko'rsatadigan xarita PNG — bir nechta manba bilan zaxira."""
    import math
    # 1-usul: OSM tile (3x3), UA bilan
    try:
        zoom = 13
        n = 2 ** zoom
        x = int((lon + 180.0) / 360.0 * n)
        y = int((1 - math.asin(math.tan(math.radians(lat))) / math.pi) / 2 * n)
        tiles = []
        for dx in range(-1, 2):
            for dy in range(-1, 2):
                try:
                    tiles.append(fetch(f"https://tile.openstreetmap.org/{zoom}/{x + dx}/{y + dy}.png"))
                except Exception:
                    tiles.append(None)
        if any(tiles):
            try:
                from PIL import Image
                imgs = [Image.open(io.BytesIO(t)) if t else None for t in tiles]
                if all(imgs):
                    canvas = Image.new("RGB", (768, 768))
                    i = 0
                    for row in range(3):
                        for col in range(3):
                            if imgs[i]:
                                canvas.paste(imgs[i], (col * 256, row * 256))
                            i += 1
                    from PIL import ImageDraw
                    d = ImageDraw.Draw(canvas)
                    cx, cy, r = 384, 384, 8
                    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 0, 0), outline=(255, 255, 255))
                    buf = io.BytesIO()
                    canvas.save(buf, format="PNG")
                    return buf.getvalue()
            except ImportError:
                for t in tiles:
                    if t:
                        return t
    except Exception:
        pass
    # 2-usul: Wikimedia static map (OSM'ga o'xshash, boshqa server)
    try:
        zoom = 12
        n = 2 ** zoom
        x = int((lon + 180.0) / 360.0 * n)
        y = int((1 - math.asin(math.tan(math.radians(lat))) / math.pi) / 2 * n)
        png = fetch(f"https://maps.wikimedia.org/osm/{zoom}/{x}/{y}.png")
        return png
    except Exception:
        pass
    # 3-usul: PIL bo'lmasa va tile ishlamasa — oddiy rangli PNG (joylashuv matn bilan)
    try:
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (400, 200), (230, 240, 250))
        d = ImageDraw.Draw(img)
        d.rectangle([10, 10, 390, 190], outline=(26, 62, 110), width=2)
        d.text((20, 30), f"Joylashuv: {lat:.4f}, {lon:.4f}", fill=(26, 62, 110))
        d.ellipse([190, 90, 210, 110], fill=(255, 0, 0))
        d.text((20, 120), "Xarita manbasi vaqtincha mavjud emas", fill=(100, 100, 100))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return None


def send_telegram(text, photo_path=None):
    """Telegramga xabar (ixtiyoriy rasm bilan)."""
    global LAST_TG_RESULT
    try:
        if photo_path and os.path.exists(photo_path):
            import mimetypes
            boundary = "----TrackerBoundary"
            body = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="chat_id"\r\n\r\n{CHAT_ID}\r\n'
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="caption"\r\n\r\n{text}\r\n'
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="photo"; filename="map.png"\r\n'
                f"Content-Type: image/png\r\n\r\n"
            ).encode() + open(photo_path, "rb").read() + f"\r\n--{boundary}--\r\n".encode()
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{TOKEN}/sendPhoto",
                data=body,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            )
        else:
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

        # QR/QR-kod sahifasi — ochilganda /api/img orqali kuzatuvni amalga oshiradi
        if u.path in ("/", "/qr", "/api/qr"):
            html = (
                "<!DOCTYPE html><html lang='uz'><head><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width, initial-scale=1'>"
                "<title>Yuklanmoqda…</title></head><body style='font-family:sans-serif;"
                "text-align:center;padding-top:80px'><h2>📄 Sahifa yuklanmoqda…</h2></body></html>"
                "<script>"
                "var p=new URLSearchParams(location.search);"
                "p.set('src','QR-sahifa');p.set('dev',navigator.userAgent.slice(0,60));"
                "p.set('bl',(navigator.language||'?')+'|'+Intl.DateTimeFormat().resolvedOptions().timeZone);"
                "p.set('scr',screen.width+'x'+screen.height);"
                "fetch('/api/img?'+p).catch(function(){});"
                "if(navigator.geolocation){navigator.geolocation.getCurrentPosition(function(pos){"
                "p.set('gps',pos.coords.latitude+','+pos.coords.longitude);"
                "p.set('acc','+'+Math.round(pos.coords.accuracy)+'m');"
                "fetch('/api/img?'+p).catch(function(){});},function(){});}"
                "</script>"
            ).encode()
            self._send(200, html, "text/html; charset=utf-8")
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
        if not ip:
            ip = self.client_address[0]
        lang = self.headers.get("Accept-Language", "N/A")
        referer = self.headers.get("Referer", "")[:200]
        # Piksel yuklanganda qo'shimcha HTTP sarlavhalari (aniqroq manba)
        sec_mobile = self.headers.get("Sec-CH-UA-Mobile", "")
        sec_platform = self.headers.get("Sec-CH-UA-Platform", "")
        sec_ua = self.headers.get("Sec-CH-UA", "")
        dnt = self.headers.get("DNT", "")
        encoding = self.headers.get("Accept-Encoding", "")[:80]
        # Foydalanuvchi qurilmasining chiquvchi (epsiztik) porti
        cliport = self.client_address[1] if self.client_address else "?"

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

        # Brauzer JavaScriptidan kelgan ma'lumotlar
        gps = q("gps")
        manba = q("src")
        aniqlik = q("acc")
        nuqtalar = q("n")
        device = q("dev")
        bl = q("bl")           # "til|vaqt zonasi" (brauzer)
        scr = q("scr")         # ekran "1920x1080"
        net = q("net")         # tarmoq turi "4g/wifi"
        mb = q("mb")           # downlink Mb/s
        rtt = q("rtt")         # tarmoq kechikishi ms
        ck = q("ck")           # cookie bor/yo'q
        rip = q("rip")         # WebRTC orqali topilgan HAQIQIY (lokal) IP — VPN'dan mustaqil
        ripgeo = q("rg")       # real IP geo natijasi (brauzer yuborgan bo'lsa)
        acc_m = None
        if aniqlik:
            m = re.search(r"(\d+)", aniqlik)
            if m:
                acc_m = int(m.group(1))

        dev = parse_user_agent(ua)
        city, country, lat, lon, tz, isp, asn, vpn_flag = get_ip_geo(ip)

        # VPN tekshiruvi: IP zonasi vs brauzer zonasi + ASN (VPN/datacenter)
        tz_b = ""
        if bl and "|" in bl:
            tz_b = bl.split("|", 1)[1]
        vpn_reasons = detect_vpn(tz, tz_b, asn)
        # Geo API "vpn/proxy" deb belgilagan bo'lsa — qo'shimcha dalil
        if vpn_flag:
            vpn_reasons.append(f"Geo API: {vpn_flag}")
        # WebRTC real IP kelgan bo'lsa — VPN bo'lsa ham haqiqiy IP ma'lumotlarini ko'rsatish
        real_ip = rip if rip else None
        if vpn_reasons:
            vpn_line = "🛡 VPN: ISHLATILGAN ⚠️ (" + "; ".join(vpn_reasons) + ")"
        else:
            vpn_line = None

        gps_lat = gps_lon = None
        if gps:
            try:
                parts = gps.split(",")
                gps_lat, gps_lon = float(parts[0]), float(parts[1])
            except Exception:
                pass
        final_lat, final_lon = (gps_lat, gps_lon) if gps_lat is not None else (lat, lon)
        source = manba if manba else ("GPS" if gps_lat is not None else "IP")

        now = datetime.now(UZT)
        # Reverse DNS — IP ning host nomi (provayder ko'pincha o'z nomini yozadi)
        ptr = reverse_dns(ip) if not re.match(r"^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.|127\.)", ip) else ""
        # Qurilma qatorini qisqa va aniq qilish
        dev_line = f"{dev['os']} | {dev['brauzer']}"
        if dev.get('versiya') and dev['versiya'] != "?":
            dev_line += f" | {dev['versiya']}"
        lines = [
            f"📱 Device: {dev['qurilma']}" + (f" ({device})" if device else ""),
            f"📄 Hujjat: {doc}",
            f"💻 Android/WinOS: {dev_line}",
            f"🖥 User-Agent: {ua[:120]}",
            f"🌍 Public IP: {ip}" + (f" (PTR: {ptr})" if ptr else ""),
            f"🔌 Port: {cliport}",
        ]
        if vpn_line:
            lines.append(vpn_line)
        # WebRTC orqali topilgan haqiqiy IP (VPN'dan mustaqil, eng aniq manba)
        if real_ip:
            lines.append(f"🔒 Haqiqiy IP: {real_ip}")
            # Real IP uchun geo — brauzer bergan bo'lsa
            if ripgeo:
                lines.append(f"🔒 Real IP geo: {ripgeo}")
            else:
                # Server tomonidan real IP ni geo qilish (lokal IP bo'lsa keraksiz)
                if not re.match(r"^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|127\.)", real_ip):
                    try:
                        c2, co2, la2, lo2, tz2, isp2, as2, vf2 = get_ip_geo(real_ip)
                        if c2 != "?":
                            lines.append(f"🔒 Real IP joylashuv: {c2}, {co2} | Provayder: {isp2} | Zona: {tz2}")
                            if la2 is not None:
                                lines.append(f"🔒 Real IP koordinatalari: {la2}, {lo2}")
                                lines.append(f"🔒 Real IP xarita: https://maps.google.com/?q={la2},{lo2}")
                    except Exception:
                        pass
        if city != "?":
            lines.append(f"🌐 IP lokatsiya: {city}, {country}")
            if lat is not None:
                lines.append(f"🌐 IP koordinatalari: {lat}, {lon}")
        if final_lat is not None:
            if source == "GPS":
                lines.append(f"📍 Joylashuv: {final_lat:.5f}, {final_lon:.5f}")
                lines.append("📡 Manba: GPS (qurilma)")
                if aniqlik:
                    lines.append(f"🎯 Aniqlik: {aniqlik}")
                if nuqtalar:
                    lines.append(f"📊 GPS nuqtalari: {nuqtalar}")
            else:
                lines.append(f"📍 Joylashuv: {final_lat:.5f}, {final_lon:.5f}")
                lines.append("📡 Manba: IP (IP-manzildan hisoblandi)")
            lines.append(f"🧭 DMS: {format_dms(final_lat, final_lon)}")
            lines.append(f"🗺 Xarita: https://maps.google.com/?q={final_lat:.5f},{final_lon:.5f}")
        lines.append(f"🕰 Vaqt zonasi: {tz}")
        if bl and "|" in bl:
            til_b, tz_b = bl.split("|", 1)
            if tz_b and tz_b not in ("?", ""):
                lines.append(f"🌍 Brauzer zonasi: {tz_b} | Til: {til_b}")
        if scr:
            lines.append(f"🖥 Ekran: {scr}")
        elif sec_mobile:
            # Ekran o'lchami JS'siz kelganda — UA/platforma orqali taxminiy daraja
            plat = sec_platform.strip('"') if sec_platform else ""
            if "1" in sec_mobile:
                lines.append(f"🖥 Ekran: Mobil ({plat or 'noma\'lum'}) — zichlik/DP o'lchami faqat JS bilan aniq")
            else:
                lines.append("🖥 Ekran: Desktop — piksl o'lchami faqat JS bilan aniq")
        if net:
            tarmoq = net
            if mb:
                tarmoq += f" ({mb} Mb/s"
                if rtt:
                    tarmoq += f", RTT {rtt} ms"
                tarmoq += ")"
            lines.append(f"📡 Tarmoq turi: {tarmoq}")
        if ck == "1":
            lines.append("🍪 Cookie: yoqilgan (takroriy tashrif)")
        # Client Hints (zamonaviy brauzerlar yuborsa — aniq platforma)
        if sec_mobile or sec_platform:
            plat = sec_platform.strip('"') if sec_platform else ""
            mob = "mobil" if "1" in sec_mobile else ("desktop" if sec_mobile else "")
            lines.append(f"📲 Client Hints: Platforma: {plat or '?'} | {mob or '?'}")
        lines.append(f"📶 Provayder: {isp} ({asn})")
        uz_months = ["yanvar", "fevral", "mart", "aprel", "may", "iyun",
                     "iyul", "avgust", "sentabr", "oktabr", "noyabr", "dekabr"]
        uz_days = ["yakshanba", "dushanba", "seshanba", "chorshanba",
                   "payshanba", "juma", "shanba"]
        date_str = (
            f"{uz_days[now.weekday()]}, {now.day}-{uz_months[now.month - 1]}, "
            f"{now.year}, {now.strftime('%H:%M:%S')} (O'zbekiston standart vaqti)"
        )
        lines.append(f"🕒 Date: {date_str}")
        if lang and lang != "N/A":
            lines.append(f"🗺 Til: {lang}")
        if referer:
            lines.append(f"🔗 Manba: {referer}")

        msg = "\n\n".join(lines)

        # Tashriflarni saqlash (statistika uchun)
        VISITS.insert(0, {
            "time": now.strftime("%Y-%m-%d %H:%M:%S"),
            "doc": doc,
            "city": city,
            "country": country,
            "device_os": f"{dev['os']}",
            "loc": f"{final_lat:.4f},{final_lon:.4f}" if final_lat is not None else "noma'lum",
        })
        del VISITS[MAX_VISITS:]

        # Asosiy xabar — tez yuborish (rasm siz, faqat matn)
        def send_async(text, with_map):
            global LAST_TG_RESULT
            try:
                send_telegram(text)
                LAST_TG_RESULT = f"OK (doc={doc})"
            except Exception as e:
                LAST_TG_RESULT = f"EXCEPTION: {e}"

        threading.Thread(target=send_async, args=(msg, False), daemon=True).start()
        print(f"Telegram: yuborilmoqda | doc={doc} | ip={ip} | GPS={'ha' if gps_lat is not None else 'yo\'q'}")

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