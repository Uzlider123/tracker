---
name: Tracker Deploy & Test
description: Hujjat-tracker loyihasini (tracker-w2aw.onrender.com) deploy qilish, tekshirish va Word/LibreOffice test o'tkazish tartibi
---

# Tracker: deploy, tekshiruv va testlar

## Deploy tartibi
1. `server.py` da `VERSION` ni oshir (masalan "5.5" → "5.6").
2. Commit + push: `https://x-access-token:${GH_PAT}@github.com/Uzlider123/tracker.git HEAD:main`
   (PAT da `workflow` scope YO'Q — `.github/workflows/*` fayllarini push qila olmaysan,
   ular faqat GitHub web UI orqali qo'shiladi).
3. Foydalanuvchidan Render dashboard'da "Manual Deploy" → "Deploy latest commit" so'ra.
4. Tekshiruv: `curl https://tracker-w2aw.onrender.com/api/debug` → `VERSIA=x.y` mos kelsa deploy muvaffaqiyatli (1-2 daqiqa kut).
5. Agar 503/cold start bo'lsa — 60s kutib qayta urин (keep-alive har 10 daqiqada uyg'on holatda saqlaydi).

## Telegram tekshiruvi
- `/api/debug`: `Tashriflar=N`, `Oxirgi_TG=OK (doc=...)`, `DEDUP_last_key`, `DEDUP_last_dup`.
- `/api/stats` — HTML jadval (oxirgi tashriflar: vaqt, doc, shahar, OS).
- Bitta fayl ochilishi = bitta xabar; 120s ichida qayta ochilsa — xabar KELMAYDI (dedup, normal).

## LO lokal test (Xvfb)
```bash
pkill -9 -x soffice.bin; pkill -f "log_serve[r].py"
rm -f /home/bluefox/tracker/.~lock.* /tmp/opencode/lo_click_test.log
cd /tmp/opencode && python3 log_server.py &   # port 8768, log: lo_click_test.log
DISPLAY=:99 nohup soffice --norestore -env:UserInstallation=file:///tmp/opencode/<profil> /tmp/opencode/test_local.docx &
sleep 35; cat /tmp/opencode/lo_click_test.log
```
- Test hujjat (lokal serverga): `python3 /home/bluefox/tracker/make_full_docx.py /tmp/opencode/test_local.docx http://127.0.0.1:8768/api/img`
- Profillar: `lo_stock_profile` (stock, banner chiqadi), `lo_ctrl_profile` (Low+Always, jim).
- Xona bosish: skrinshot (`import -window root`) + PIL tahlili; banner foni RGB≈(254,239,179).
  python-xlib 3.14 bilan key/button event ishonchsiz — XTEST (libXtst ctypes) ishlaydi.
- DIQQAT: `Hisobot_yakuniy.docx` ning pikseli Render'ga boradi; LOKAL test uchun
  `test_local.docx` (127.0.0.1:8768) ishlat.

## Word (Windows) eslatma
- Protected View faqat MOTW bo'lsa chiqadi; Telegram orqali yuborilgan faylda MOTW yo'q → jim.
- "Enable Editing" faqat brauzer yuklamasida chiqadi — fayl tomonidan aylanib o'tib bo'lmaydi.