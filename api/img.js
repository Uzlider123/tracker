// Vercel serverless funksiya: /api/img?doc=hujjat_nomi.docx
// Word bu URL'ga murojaat qilganda -> IP, User-Agent va boshqalarni
// yozib, Telegram botga yuboradi va 1x1 piksellik rasm qaytaradi.

export default async function handler(req, res) {
  const ua     = req.headers["user-agent"] || "Noma'lum";
  const ip     = (req.headers["x-forwarded-for"] || "").split(",")[0].trim()
                 || req.socket?.remoteAddress || "N/A";
  const referer = req.headers["referer"] || req.headers["refer"] || "";
  const lang   = req.headers["accept-language"] || "N/A";
  const doc    = (req.query.doc || "hujjat").toString().slice(0, 100);

  // IP bo'yicha shahar (bepul, kalitsiz)
  let geo = "";
  try {
    const g = await (await fetch("https://ipapi.co/json/", { signal: AbortSignal.timeout(3000) })).json();
    geo = `\n🌐 Joylashuv: ${g.city || "?"}, ${g.country_name || "?"} (${g.latitude}, ${g.longitude})`;
  } catch {}

  const msg =
    `📄 Hujjat ochildi: ${doc}\n` +
    `🌍 IP: ${ip}\n` +
    `💻 Agent: ${ua}\n` +
    `🗺 Til: ${lang}${geo}\n` +
    `🕒 ${new Date().toLocaleString("uz-UZ", { timeZone: "Asia/Tashkent" })} (UZT)`;

  // Telegramga yuborish (xato bo'lsa ham rasm qaytaramiz)
  try {
    await fetch(`https://api.telegram.org/bot${process.env.TG_TOKEN}/sendMessage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id: process.env.TG_CHAT_ID, text: msg }),
      signal: AbortSignal.timeout(5000),
    });
  } catch {}

  // 1x1 shaffof GIF — Word buni "rasm" deb qabul qiladi, ko'zga ko'rinmaydi
  const gif = Buffer.from(
    "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7",
    "base64"
  );
  res.setHeader("Content-Type", "image/gif");
  res.setHeader("Cache-Control", "no-store, no-cache, must-revalidate");
  res.setHeader("Pragma", "no-cache");
  res.end(gif);
}
