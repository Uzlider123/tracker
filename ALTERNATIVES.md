# Bepul VPS alternativalari — tracker uchun (Oracle o'rniga)

Oracle Cloud signup barcha mamlakatlarda rad etmoqda (2026 dekabrdagi fraud
tekshiruvi: VPN IP + kartasiz email + tutamail domain sababli).
Quyidagi bepul variantlar tekshirilgan (2026-12-31):

## 1. Fly.io — ENG TAVSIYA (bepul + real IP + TTL ishlaydi)

- **Narx:** yangi hisob = $1 credit (7 kun); karta qo'shsangiz = **har oy $5**
  (eng kichik 256MB Machine = $2.19/oy — $5 dan ancha kam!)
- **Chegara:** 3 tagacha Machine, `--ha=false` bilan 1 taga = 3 app
- **TTL/mijoz IP:** ✅ **ISHLEYDI** — Fly direct public IP beradi
  (proxy yo'q, mijozning haqiqiy TCP ulanishi keladi)
- **Karta kerakmi:** ha, lekin $5 limit ichida — hech qachan pul yechilmaydi
  (agar $5 dan oshmasangiz). Karta qo'shilgandan keyin Machine'lar
  5 daqiqada to'xtamaydi (kartasiz rejimda to'xtaydi).

### Deploy tartibi (Fly.io)
```bash
# 1) Fly CLI (Linux/Mac):
curl -L https://fly.io/install.sh | sh

# 2) Ro'yxatdan o'tish (brauzer): https://fly.io/sign-up
#    (Gmail/Outlook bilan — tutamail emas!)

# 3) Login:
fly auth login

# 4) Loyihani yaratish:
cd ~/tracker
fly launch --ha=false --no-deploy   # app nomini so'raydi

# fly.toml'ni tahrirlash (256MB, avto-start):
#   [vm]
#     size = "shared-cpu-1x"
#     memory = "256"
#   [experimental]
#     autostart = true
#   [env]
#     TG_TOKEN = "..."   ← YOKI secrets orqali

# 5) Deploy:
fly deploy

# 6) Tekshirish:
curl https://<app>.fly.dev/api/debug   # VERSIA=6.1
```

### Dockerfile kerak (Fly uchun):
```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY server.py .
CMD ["python3", "server.py"]
```

### Telegram tokeni (secrets):
```bash
fly secrets set TG_TOKEN=xxxx TG_CHAT_ID=9155041388
```

## 2. Google Cloud e2-micro — zaxira (bepul, lekin IP uchun ~$3.65/oy)

- **Narx:** 1 ta e2-micro VM (us-west1/us-central1/us-east1) + 30GB disk — **$0**
- **Lekin:** external IPv4 = $0.005/soat ≈ **$3.65/oy** (karta kerak, pul yechiladi)
- **TTL/mijoz IP:** ✅ ishlaydi (direct IP)
- **Kamchiligi:** IPv4 uchun REAL pul to'lanadi; $300/90 kunlik credit bilan boshlanadi

## 3. Render — hozirgi (TTL ishlamaydi)

- Bepul, lekin L7 proxy — mijozning TCP ulanishi proxy'da tugaydi
- TTL fingerprint ishlamaydi (`ttl >= 32` filtri bloklab qo'yadi)
- Barcha qolgan ma'lumotlar (UA, IP-geo, vaqt) ishlayapti

## Xulosa

| Variant | Bepulmi | TTL ishlaydi | Karta |
|---|---|---|---|
| **Fly.io ($5/oy limit)** | ✅ ($2.19 dan kam ishlatadi) | ✅ | Kerak (limit ichida) |
| Google e2-micro | ❌ (IPv4 $3.65/oy) | ✅ | Kerak |
| Render | ✅ | ❌ | Kerakmas |

**Tavsiya:** Fly.io — eng arzon va to'liq imkoniyatli.