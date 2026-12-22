#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tunnel uchun oddiy server: /api/img?doc=... so'rovini Telegramga yuboradi.
Ishlatish: TG_TOKEN=... TG_CHAT_ID=... python3 server.py
"""
import os
import json
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs
from datetime import datetime, timezone, timedelta

TOKEN = os.environ.get("TG_TOKEN", "9146516665:AAFx6i529rsdHNow20Dqf1CK-kyR6ZetGJw")
CHAT_ID = os.environ.get("TG_CHAT_ID", "9155041388")

# 1x1 shaffof GIF
GIF = bytes.fromhex(
    "47494638396101000100800000ffffff00000021f90401000000002c00000000010001000002024401003b"
)

UZT = timezone(timedelta(hours=5))

# Oxirgi Telegram yuborish natijasi (debug uchun)
LAST_TG_RESULT = "hali yuborilmagan"


def get_ip_geo(ip):
    """IP bo'yicha joylashuv (bepul API, kalitsiz)."""
    try:
        with urllib.request.urlopen(f"https://ipapi.co/{ip}/json/", timeout=4) as r:
            g = json.loads(r.read())
            return f"\n🌐 Joylashuv: {g.get('city')}, {g.get('country_name')} ({g.get('latitude')}, {g.get('longitude')})"
    except Exception:
        return ""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        # Debug endpoint: env holatini va oxirgi Telegram natijasini ko'rsatish
        if u.path == "/api/debug":
            info = (
                f"TOKEN_boshi={TOKEN[:15]}...\n"
                f"CHAT_ID={CHAT_ID}\n"
                f"PORT={os.environ.get('PORT')}\n"
                f"Oxirgi_TG_natija={LAST_TG_RESULT}\n"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(info.encode())
            return
        if u.path not in ("/api/img", "/"):
            self.send_response(404)
            self.end_headers()
            return

        doc = parse_qs(u.query).get("doc", ["hujjat"])[0]
        ua = self.headers.get("User-Agent", "Noma'lum")
        ip = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if not ip:
            ip = self.client_address[0]
        lang = self.headers.get("Accept-Language", "N/A")

        msg = (
            f"📄 Hujjat ochildi: {doc}\n"
            f"🌍 IP: {ip}\n"
            f"💻 Agent: {ua}\n"
            f"🗺 Til: {lang}\n"
            f"🕒 {datetime.now(UZT).strftime('%Y-%m-%d %H:%M:%S')} (UZT)"
        )
        msg += get_ip_geo(ip)

        # Telegramga yuborish (javobni ham saqlaymiz — log uchun)
        tg_status = "?"
        try:
            data = json.dumps({"chat_id": CHAT_ID, "text": msg}).encode()
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                data=data,
                headers={"Content-Type": "application/json"},
            )
            resp = json.loads(urllib.request.urlopen(req, timeout=8).read())
            tg_status = "OK" if resp.get("ok") else f"ERROR: {resp}"
        except Exception as e:
            tg_status = f"EXCEPTION: {e}"
        global LAST_TG_RESULT
        LAST_TG_RESULT = tg_status
        print(f"Telegram: {tg_status} | chat_id={CHAT_ID} | token_bosh={TOKEN[:12]}...")

        # 1x1 GIF qaytarish
        self.send_response(200)
        self.send_header("Content-Type", "image/gif")
        self.send_header("Content-Length", str(len(GIF)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.end_headers()
        self.wfile.write(GIF)

    def log_message(self, fmt, *args):
        pass  # jim (stdout'da o'zimiz yozamiz)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(f"Server {port}-portda ishlayapti...")
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()
