# Oracle Cloud (Always Free) — tracker deploy yo'riqnomasi

Maqsad: trackerni Render'dan **to'g'ridan-to'g'ri VPS**ga ko'chirish.
Foyda: TCP/IP parmak izi (TTL) ishlaydi → **OS'ni VPN'dan qat'i nazar** tasdiqlash,
haqiqiy mijoz IP (proxy yo'q), IP_TTL/IPv6 to'liq ma'lumot.

## 1-qadam: Oracle Cloud hisob (bir martalik, ~10 daqiqa)

1. https://www.oracle.com/cloud/free/ → "Start for free"
2. Ro'yxatdan o'tish (karta talab qilinishi mumkin — pul yechilmaydi, Always Free)
3. **Home Region tanlang** — yaqin region (Frankfurt/Frankfurt-equivalent yoki Jeddah).
   Diqqat: regionni keyin o'zgartirib bo'lmaydi!

## 2-qadam: VM yaratish (Always Free ARM)

1. Console → Compute → Instances → "Create instance"
2. Sozlamalar:
   - Name: `tracker`
   - Image: **Ubuntu 22.04 or 24.04** (aarch64/ARM)
   - Shape: **Ampere A1 Flex** → "Always free" belgisi bo'lsin
     (4 OCPU, 24 GB RAM bepul — yetarli)
   - Network: public IP bo'lsin (avtomatik beriladi)
   - SSH key: o'zingiznikini yuklang (yoki parol)
3. "Create" → 2-3 daqiqada ishga tushadi
4. **Public IP'ni yozib oling** (masalan 129.158.x.x)

## 3-qadam: Port ochish (iki qatlamda!)

Oracle'ning own firewall'i bor:

1. **VCN security list** (Console → Networking → VCN → default → Security Lists →
   Default Security List → "Add Ingress Rules"):
   - Source: `0.0.0.0/0`, Port: `8000`, Protocol: TCP
2. **VM ichida** (SSH orqali):
   ```bash
   sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 8000 -j ACCEPT
   sudo netfilter-persistent save
   ```

## 4-qadam: Serverni o'rnatish

SSH: `ssh ubuntu@<PUBLIC_IP>`

```bash
# Kodni olish
git clone https://github.com/Uzlider123/tracker.git ~/tracker
cd ~/tracker

# Doimiy ishga tushirish (systemd)
sudo tee /etc/systemd/system/tracker.service > /dev/null <<'EOF'
[Unit]
Description=Hujjat tracker
After=network.target

[Service]
User=ubuntu
Environment=TG_TOKEN=SIZNING_TOKEN
Environment=TG_CHAT_ID=9155041388
Environment=PORT=8000
WorkingDirectory=/home/ubuntu/tracker
ExecStart=/usr/bin/python3 server.py
Restart=always

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now tracker
sudo systemctl status tracker   # "active (running)" bo'lishi kerak
```

## 5-qadam: Tekshirish

```bash
curl "http://<PUBLIC_IP>:8000/api/debug"     # VERSIA=6.1
curl "http://<PUBLIC_IP>:8000/api/img?doc=test&k=oracle1"
```

Keyin `make_full_docx.py` ni yangi URL bilan ishlatish:
```bash
python3 make_full_docx.py "Ali_hisobot.docx" "http://<PUBLIC_IP>:8000/api/img" "Ali:ali_vip"
```

## 6-qadam: HTTPS (ixtiyoriy, tavsiya etiladi)

Word/LO oddiy HTTP'ga ham boradi. HTTPS kerak bo'lsa — Caddy (avtomatik sertifikat):
```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update && sudo apt install -y caddy
# Caddyfile: tracker-domen.ru { reverse_proxy localhost:8000 }
```
(Domen kerak bo'ladi — bepul: DuckDNS yoki ishost.uz subdomeni.)

## Render bilan qanday bo'ladi?

- Render o'chirilmaydi — zaxira sifatida qoladi (ikala parallel ishlashi mumkin)
- Yangi fayllar VPS URL' bilan yaratiladi
- Keep-alive workflow'ni VPS'ga qaratish mumkin (yoki systemd o'zi ushlab turadi —
  `Restart=always` + Oracle o'zi uxlatmaydi, Always Free VM'lar 24/7 ishlaydi)

## Xavfsizlik eslatmalari

- TG_TOKEN faqat systemd faylida (VM'da, GitHub'da emas!)
- Port 8000 faqat tracker uchun ochilsin (boshqa servis kerak emas)
- `Restart=always` — server yiqilsa o'zi tiklanadi