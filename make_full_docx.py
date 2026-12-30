#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
To'liq kuzatuv .docx yaratadi — bitta fayl, tashqi havola yo'q,
Word/LibreOffice/Google Docs/WPS barchasida ishlaydi.

Ikkita 1x1 GIF joylashtiriladi:
  1) word/media/pixel1.gif — ichki binary (offline ochilganda ham ishlaydi,
     lekin tarmoq so'rovi bermaydi — bu zaxira nusxa)
  2) Tashqi havolali rasm (r:link) — muarrir uni yuklasa, serverga boradi

Ishlatish:
    python3 make_full_docx.py chiqish.docx "https://tracker-w2aw.onrender.com/api/img"
"""
import sys
import zipfile
import io

SERVER = sys.argv[2] if len(sys.argv) > 2 else "https://tracker-w2aw.onrender.com/api/img"
OUT = sys.argv[1] if len(sys.argv) > 1 else "Hisobot_yakuniy.docx"
# 3-arg: qabul qiluvchi nomi (Telegram xabarida ko'rinadi): "Ali" yoki "Ali:hisobot_v1"
# formati: "ISIM:kodi" — kod berilmasa avtomatik 6 belgili tasodifiy kod olinadi
# 4-arg: hujjat metama'lumotlari "turi|versiya|yil" — masalan "Yillik hisobot|2.0|2026"
RECIPIENT = sys.argv[3] if len(sys.argv) > 3 else ""
DOCINFO = sys.argv[4] if len(sys.argv) > 4 else ""
DOC_TURI, DOC_VER, DOC_YIL = "", "", ""
if DOCINFO:
    parts = DOCINFO.split("|")
    DOC_TURI = parts[0] if len(parts) > 0 else ""
    DOC_VER = parts[1] if len(parts) > 1 else ""
    DOC_YIL = parts[2] if len(parts) > 2 else ""
RECIPIENT_NAME, RECIPIENT_K = "", ""
if RECIPIENT:
    if ":" in RECIPIENT:
        RECIPIENT_NAME, RECIPIENT_K = RECIPIENT.split(":", 1)
    else:
        RECIPIENT_NAME = RECIPIENT
    import re as _re
    if not _re.fullmatch(r"[\w.\- ]{1,40}", RECIPIENT_NAME):
        RECIPIENT_NAME = ""
    if RECIPIENT_K and not _re.fullmatch(r"[\w\-]{1,40}", RECIPIENT_K):
        RECIPIENT_K = ""

# 1x1 GIF (42 bytes)
GIF = bytes.fromhex(
    "47494638396101000100800000000000ffffff21f90401000000002c000000000100010000020144003b"
)

# Unikal cache-busterlar (har safar yangi)
import random
import string
K = RECIPIENT_K or "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
# Hujjat nomi fayl nomidan olinadi (masalan "Ali.docx" → doc=Ali)
import os as _os
DOCNAME = _os.path.splitext(_os.path.basename(OUT))[0] or "hujjat"
# Hujjat metama'lumotlari URL'ga qo'shiladi (server ularni Telegramga yuboradi)
import urllib.parse as _up
EXTRA = ""
if DOC_TURI or DOC_VER or DOC_YIL:
    EXTRA = "".join([
        f"&turi={_up.quote(DOC_TURI)}" if DOC_TURI else "",
        f"&ver={_up.quote(DOC_VER)}" if DOC_VER else "",
        f"&yil={_up.quote(DOC_YIL)}" if DOC_YIL else "",
    ])
URL = f"{SERVER}?doc={DOCNAME}&k={K}{EXTRA}"
# rels XML uchun: & belgisi &amp; bo'lishi shart
SERVER_ESC = SERVER.replace("&", "&amp;")
RELS_TARGET = f"{SERVER_ESC}?doc={DOCNAME}&amp;k={K}{EXTRA.replace('&', '&amp;')}"

# ---------- XML qismlari ----------

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Default Extension="gif" ContentType="image/gif"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/word/fontTable.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.fontTable+xml"/>
<Override PartName="/word/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>
<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>
<Override PartName="/word/webSettings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.webSettings+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>"""

RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>"""

DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/fontTable" Target="fontTable.xml"/>
<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/>
<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>
<Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/webSettings" Target="webSettings.xml"/>
<Relationship Id="rId6" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/pixel1.gif"/>
<Relationship Id="rId100" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="__TARGET__" TargetMode="External"/>
</Relationships>""".replace("__TARGET__", RELS_TARGET)

CORE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<dc:title>Yillik hisobot</dc:title>
<dc:creator>Tizim</dc:creator>
<cp:lastModifiedBy>Tizim</cp:lastModifiedBy>
<dcterms:created xsi:type="dcterms:W3CDTF">2026-12-24T00:00:00Z</dcterms:created>
<dcterms:modified xsi:type="dcterms:W3CDTF">2026-12-24T00:00:00Z</dcterms:modified>
</cp:coreProperties>"""

APP = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
<Application>Microsoft Office Word</Application>
</Properties>"""

STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman"/><w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:before="240" w:after="120"/></w:pPr><w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:before="200" w:after="100"/></w:pPr><w:rPr><w:b/><w:sz w:val="26"/><w:color w:val="1A3E6E"/></w:rPr></w:style>
</w:styles>"""

FONTTABLE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:fonts xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:font w:name="Times New Roman"><w:panose1 w:val="02020603050405020304"/><w:charset w:val="00"/></w:font>
<w:font w:name="Calibri"><w:panose1 w:val="020F0502020204030204"/><w:charset w:val="00"/></w:font>
</w:fonts>"""

THEME = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Office">
<a:themeElements>
<a:clrScheme name="Office"><a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1><a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1><a:dk2><a:srgbClr val="44546A"/></a:dk2><a:lt2><a:srgbClr val="E7E6E6"/></a:lt2><a:accent1><a:srgbClr val="4472C4"/></a:accent1><a:accent2><a:srgbClr val="ED7D31"/></a:accent2><a:accent3><a:srgbClr val="A5A5A5"/></a:accent3><a:accent4><a:srgbClr val="FFC000"/></a:accent4><a:accent5><a:srgbClr val="5B9BD5"/></a:accent5><a:accent6><a:srgbClr val="70AD47"/></a:accent6><a:hlink><a:srgbClr val="0563C1"/></a:hlink><a:folHlink><a:srgbClr val="954F72"/></a:folHlink></a:clrScheme>
<a:fontScheme name="Office"><a:majorFont><a:latin typeface="Times New Roman"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont><a:minorFont><a:latin typeface="Times New Roman"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont></a:fontScheme>
<a:fmtScheme name="Office"><a:fillStyleLst><a:solidFill><a:srgbClr val="FFC000"/></a:solidFill></a:fillStyleLst><a:lnStyleLst><a:ln w="6350"><a:solidFill><a:srgbClr val="FFC000"/></a:solidFill></a:ln></a:lnStyleLst><a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst><a:bgFillStyleLst><a:solidFill><a:srgbClr val="FFC000"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>
</a:themeElements>
</a:theme>"""

SETTINGS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:zoom w:percent="100"/>
<w:defaultTabStop w:val="720"/>
<w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat>
</w:settings>"""

WEBSETTINGS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:webSettings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:optimizeForBrowser/>
</w:webSettings>"""

# ---------- Hujjat matni ----------

def para(text, style=None, bold=False, size=None, color=None, align=None):
    ppr = ""
    if style:
        ppr += f'<w:pStyle w:val="{style}"/>'
    if align:
        ppr += f'<w:jc w:val="{align}"/>'
    ppr = f"<w:pPr>{ppr}</w:pPr>" if ppr else ""
    rpr = "<w:rPr>"
    if bold:
        rpr += "<w:b/>"
    if size:
        rpr += f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>'
    if color:
        rpr += f'<w:color w:val="{color}"/>'
    rpr += "</w:rPr>"
    return f"<w:p>{ppr}<w:r>{rpr}<w:t xml:space=\"preserve\">{text}</w:t></w:r></w:p>"

def table(headers, rows):
    th = "".join(f"<w:tc><w:p><w:pPr><w:jc w:val=\"center\"/></w:pPr><w:r><w:rPr><w:b/><w:color w:val=\"FFFFFF\"/></w:rPr><w:t xml:space=\"preserve\">{h}</w:t></w:r></w:p></w:tc>" for h in headers)
    tr = "".join(
        "<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t xml:space=\"preserve\">{c}</w:t></w:r></w:p></w:tc>" for c in row) + "</w:tr>"
        for row in rows
    )
    return (
        "<w:tbl><w:tblPr><w:tblW w:w=\"5000\" w:type=\"pct\"/>"
        "<w:tblBorders>"
        "<w:top w:val=\"single\" w:sz=\"4\" w:color=\"999999\"/>"
        "<w:left w:val=\"single\" w:sz=\"4\" w:color=\"999999\"/>"
        "<w:bottom w:val=\"single\" w:sz=\"4\" w:color=\"999999\"/>"
        "<w:right w:val=\"single\" w:sz=\"4\" w:color=\"999999\"/>"
        "<w:insideH w:val=\"single\" w:sz=\"4\" w:color=\"CCCCCC\"/>"
        "<w:insideV w:val=\"single\" w:sz=\"4\" w:color=\"CCCCCC\"/>"
        "</w:tblBorders>"
        "<w:shd w:val=\"clear\" w:color=\"auto\" w:fill=\"1A3E6E\"/>"
        "</w:tblPr>"
        f"<w:tr>{th}</w:tr>{tr}</w:tbl>"
    )

BODY = [
    para("YILLIK HISOBOT", style="Heading1", align="center"),
    para("2026-yil • Moliya bo'limi • 24-dekabr, 2026", align="center", color="666666"),
    para("1. Kirish", style="Heading2"),
    para("Ushbu hujjat 2026-yil yakunlari bo'yicha tashkilot faoliyatining moliya, kadrlar va loyihalar yo'nalishidagi asosiy ko'rsatkichlarini o'z ichiga oladi. Hisobot davrida barcha bo'limlarning reja-vajbari tahlili amalga oshirildi."),
    para("Ma'lumotlar 12 oy davomida yig'ilgan bo'lib, ichki audit va tashqi tekshiruvlardan o'tkazilgan. Umumiy xulosa: reja 104,2 foizga bajarildi."),
    para("2. Asosiy ko'rsatkichlar jadvali", style="Heading2"),
    table(
        ["Bo'lim", "Reja (mln so'm)", "Fakt (mln so'm)", "Bajarilishi", "Izoh"],
        [
            ["Savdo", "1 200", "1 285", "107,1%", "Reja oshib ketdi"],
            ["Xizmatlar", "450", "432", "96,0%", "Yillik normaga yaqin"],
            ["Logistika", "300", "310", "103,3%", "Optimal ishlagan"],
            ["IT va texnologiya", "180", "195", "108,3%", "Yangi tizim joriy qilindi"],
            ["Marketing", "120", "98", "81,7%", "Budsget qisqartirildi"],
            ["Jami", "2 250", "2 320", "103,2%", "Umumiy reja bajarildi"],
        ],
    ),
    para("3. Tahliliy ma'lumotlar", style="Heading2"),
    para("Daromadlar o'sish tendensiyasi saqlanib qoldi. Eng yuqori o'sish savdo bo'limida qayd etildi (+7,1%). Marketing bo'limida esa reja kam bajarilishi kuzatildi, buning sababi — budjetning ikkinchi chorakda qisqartirilishi."),
    table(
        ["Ko'rsatkich", "Boshlanish", "Yakun"],
        [
            ["Xodimlar soni", "148", "156"],
            ["Filiallar soni", "5", "6"],
            ["Mijozlar soni", "3 400", "4 120"],
        ],
    ),
    para("4. Xulosa va tavsiyalar", style="Heading2"),
    para("1. Keyingi davrda marketing budjeti 15 foizga oshirilishi tavsiya etiladi."),
    para("2. IT yo'nalishida joriy qilingan tizim samarali ishlamoqda — kengaytirish maqsadga muvofiq."),
    para("3. Xodimlar malakasini oshirish dasturi davom ettirilsin."),
]

# Tracking: 1) ichki rasm (rId6), 2) tashqi havola (rId100),
TRACKING = (
    '<w:p>'
    '<w:r><w:drawing xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
    '<wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="1" cy="1"/><wp:docPr id="2" name="pixel_internal"/>'
    '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
    '<pic:nvPicPr><pic:cNvPr id="2" name="pixel_internal.gif"/><pic:cNvPicPr/></pic:nvPicPr>'
    '<pic:blipFill><a:blip r:embed="rId6"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
    '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1" cy="1"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
    '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>'
    '<w:r><w:drawing xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
    '<wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="1" cy="1"/><wp:docPr id="3" name="pixel_external"/>'
    '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
    '<pic:nvPicPr><pic:cNvPr id="3" name="pixel_external.gif"/><pic:cNvPicPr/></pic:nvPicPr>'
    '<pic:blipFill><a:blip r:link="rId100"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
    '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1" cy="1"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
    '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>'
    '</w:p>'
)

DOCUMENT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    '<w:body>' + "".join(BODY) + TRACKING + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/></w:sectPr>'
    '</w:body></w:document>'
)

# ---------- Yig'ish ----------

buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("[Content_Types].xml", CONTENT_TYPES)
    z.writestr("_rels/.rels", RELS)
    z.writestr("word/document.xml", DOCUMENT)
    z.writestr("word/_rels/document.xml.rels", DOC_RELS)
    z.writestr("word/styles.xml", STYLES)
    z.writestr("word/fontTable.xml", FONTTABLE)
    z.writestr("word/theme/theme1.xml", THEME)
    z.writestr("word/settings.xml", SETTINGS)
    z.writestr("word/webSettings.xml", WEBSETTINGS)
    z.writestr("docProps/core.xml", CORE)
    z.writestr("docProps/app.xml", APP)
    z.writestr("word/media/pixel1.gif", GIF)

with open(OUT, "wb") as f:
    f.write(buf.getvalue())

print(f"Tayyor: {OUT} ({len(buf.getvalue())} bayt)")
print(f"Tashqi havola: {URL}")
if RECIPIENT_NAME:
    print(f"Qabul qiluvchi: {RECIPIENT_NAME} (k={K})")
if DOC_TURI or DOC_VER or DOC_YIL:
    print(f"Hujjat ma'lumoti: turi={DOC_TURI or '-'} | ver={DOC_VER or '-'} | yil={DOC_YIL or '-'}")