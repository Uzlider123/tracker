# Tracker loyihasi — agent qoidalari

Silent hujjat-kuzatuv tizimi: `Hisobot_yakuniy.docx` ochilganda ichki tashqi 1x1
piksel serverga so'rov yuboradi, ma'lumotlar Telegram botiga (@GaniGaniGanibot) boradi.

## Arxitektura

- `server.py` — Python standart kutubxonasi (ThreadingHTTPServer, urllib). Bootstrap: `TG_TOKEN`, `TG_CHAT_ID`, `PORT` env.
- `make_full_docx.py` — hujjat generatori: `argv[1]=OUT, argv[2]=SERVER_URL,
  argv[3]="ISIM:kodi", argv[4]="turi|versiya|yil"`. rId6 (ichki piksel) +
  rId100 (tashqi r:link piksel). URL'ga `turi,ver,yil` parametrlari qo'shiladi.
- `server.py parse_office()` — UA'dan ofis dasturi: Word (MSOffice 12-16 → 2007-365),
  LibreOffice (YY.MM versiyasi → chiqish yili), WPS, Google Docs, OpenOffice.
  Telegram xabarida: "🏢 Ofis dasturi: NOM | VERSIYA | YIL" qatori.
- `Hisobot_yakuniy.docx` — yagona yetkaziladigan fayl (k=uvmkta cache-buster).
- GitHub: `Uzlider123/tracker` (public). Render free tier: `https://tracker-w2aw.onrender.com`.
- Keep-alive: `.github/workflows/keepalive.yml` — har 10 daqiqada `/api/debug` ga ping (Render ~15 daqiqasiz uxlaydi, cold start ~50s).
- Telegram formati: qisqa, emoji+label qatorlar, `**` belgilarsiz, qatorlar orasida `\n\n` (bo'sh qator).

## Kritik qoidalar (buzmaslik kerak!)

1. **Rels XML'da `&` → `&amp;`** — aks holda docx buziladi (`EntityRef: expecting ';'`).
2. **Dedup kaliti `(doc, k)`, IP kalitga KIRMAYDI** — foydalanuvchi NAT havuzidan
   (203.188.168.x) har so'rovda boshqa IP oladi. TTL 120s.
3. **Deploy tekshiruvi:** server.py'da `VERSION` ni oshir → push → foydalanuvchi
   Render'da "Manual Deploy" bosadi → `curl https://tracker-w2aw.onrender.com/api/debug`
   da `VERSIA=x.y` ni tekshir.
4. **Telegram tokeni faqat env'da** — kodda yoki logda ko'rsatilmaydi.
5. **Bitta fayl ochilishi = bitta xabar** — ikkilanmasdan dedup'ni saqla.

## Platforma xatti-harakati (test qilingan, 2026-12)

- **Windows Word:** Protected View faqat MOTW (internet belgisi) bo'lsa chiqadi.
  Telegram orqali yuborilganda MOTW yo'q → hammasi jim, "Enable Editing" shart emas.
- **LibreOffice 26.8.3 (stock):** sarig' "Allow updating" banneri chiqadi;
  piksel faqat tugma bosilgandan keyin yuklanadi (CVE-2026-5202 tuzatuvi —
  fayl ichidagi sozlama e'tiborga olinmaydi, 2015'dan beri).
- **LibreOffice jim rejim:** profil sozlamalari — `MacroSecurityLevel=0` (Low) +
  Writer `Content/Link=2` (Always). registrymodifications.xcu'da:
  ```xml
  <item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>0</value></prop></item>
  <item oor:path="/org.openoffice.Office.Writer/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>2</value></prop></item>
  ```
- **LO User-Agent'i OS bermaydi:** `LibreOffice 26.8.3.1 denylistedbackend/...` —
  server buni "LibreOffice 26.x" deb qayta ishlaydi (VERSIA 5.5+).
- **Android** keyingi bosqich: Waydroid'da gms yo'q → Google Docs ochmaydi.

## Lokal test retseptlari

- Log server: `cd /tmp/opencode && python3 log_server.py` (port 8768, server.py ni
  `/home/bluefox/tracker` dan import qiladi, TG dummy).
- Test hujjat: `python3 make_full_docx.py /tmp/opencode/test_local.docx http://127.0.0.1:8768/api/img`
- LO testi: `pkill -9 -x soffice.bin; rm -f *.~lock.*` → `Xvfb :99` →
  `DISPLAY=:99 soffice --norestore -env:UserInstallation=file:///tmp/opencode/<profil> FAYL`
  → 30-50s kut → log/debug tekshir.
- Xona (X11) bosish: `import -window root` screenshot + PIL piksel tahlili
  (banner foni RGB≈(254,239,179); python-xlib 3.14'da buzilgan — key event
  yuborish ishonchsiz, skrinshot tahlili ishonchli).
- Ehtiyot: `pkill -f log_server` o'z shell'ini o'ldiradi — pattern `log_serve[r]` ishla.

## Geokoding va VPN

- Parallel API: ipapi.co → ip-api.com → ipwho.is (threadlar, birinchi yutadi).
- 1 soatlik IP-kesh (`_GEO_CACHE`, max 500), oxirgi muvaffaqiyatli API avval.
- VPN aniqlash: ASN ro'yxati (VPN_ASN_ONLAYNER) + geo "vpn/proxy" bayrog'i.