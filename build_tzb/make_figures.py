# -*- coding: utf-8 -*-
from PIL import Image, ImageDraw, ImageFont

FONT = "/System/Library/Fonts/Hiragino Sans GB.ttc"
def font(size): return ImageFont.truetype(FONT, size, index=0)

INK = (40, 40, 40)
BLUE = (59, 110, 165)
LIGHT = (234, 241, 251)
GREY = (245, 245, 245)

def wrap(draw, text, f, maxw):
    lines = []
    for raw in text.split("\n"):
        line = ""
        for ch in raw:
            if draw.textlength(line + ch, font=f) <= maxw:
                line += ch
            else:
                lines.append(line); line = ch
        lines.append(line)
    return lines

def box(draw, xy, text, f, fill=LIGHT, outline=BLUE, radius=14, width=3, align="center"):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)
    x0, y0, x1, y1 = xy
    lines = wrap(draw, text, f, (x1 - x0) - 28)
    lh = f.size + 10
    total = lh * len(lines)
    y = y0 + ((y1 - y0) - total) / 2
    for line in lines:
        w = draw.textlength(line, font=f)
        x = x0 + ((x1 - x0) - w) / 2 if align == "center" else x0 + 14
        draw.text((x, y), line, font=f, fill=INK)
        y += lh

def arrow(draw, x, y0, y1, label=None, f=None):
    draw.line([(x, y0), (x, y1 - 12)], fill=INK, width=3)
    draw.polygon([(x - 9, y1 - 14), (x + 9, y1 - 14), (x, y1)], fill=INK)
    if label:
        w = draw.textlength(label, font=f)
        draw.rectangle([(x + 14, (y0 + y1) / 2 - 18), (x + 26 + w, (y0 + y1) / 2 + 10)], fill="white")
        draw.text((x + 20, (y0 + y1) / 2 - 16), label, font=f, fill=(80, 80, 80))

# ---------- figure 1: architecture ----------
W, H = 1240, 820
img = Image.new("RGB", (W, H), "white")
d = ImageDraw.Draw(img)
f = font(26); fs = font(20)

box(d, (320, 30, 920, 130), "AI 客户端\n（Claude Desktop / LangChain / 自写脚本）", f)
arrow(d, 620, 130, 200, "MCP 协议（stdio）", fs)
d.rounded_rectangle((120, 200, 1120, 590), radius=16, outline=BLUE, width=3, fill=GREY)
d.text((150, 214), "Mail163 Community 服务（本机进程）", font=f, fill=BLUE)
box(d, (160, 262, 1080, 350), "工具层 server.py：16 个工具，readonly / send / full 三档权限", fs)
box(d, (160, 372, 1080, 460), "业务层 service.py：搜索、分页、邮件 ID、附件、写操作规则", fs)
box(d, (160, 482, 1080, 570), "接入层 imap_box.py / smtp_sender.py：TLS、登录、读取、发送", fs)
arrow(d, 620, 590, 660, "IMAP 993 / SMTP 465（TLS）", fs)
box(d, (320, 660, 920, 760), "网易 163 邮箱", f)
img.save("fig_arch.png")

# ---------- figure 2: confirm flow ----------
W, H = 1240, 480
img = Image.new("RGB", (W, H), "white")
d = ImageDraw.Draw(img)
f = font(24); fs = font(19)
box(d, (210, 24, 1030, 104), "Agent 调用 send_email / delete_emails 等工具", f)
d.line([(620, 104), (620, 150)], fill=INK, width=3)
d.polygon([(611, 150), (629, 150), (620, 166)], fill=INK)
box(d, (170, 166, 1070, 278), "confirm=false：只校验参数并返回预览\n不连接 SMTP、不修改邮箱", f)
d.line([(1070, 222), (1096, 222)], fill=INK, width=3)
d.polygon([(1096, 213), (1096, 231), (1112, 222)], fill=INK)
box(d, (1112, 166, 1236, 278), "参数不合法\n返回错误", fs, fill="white")
d.line([(620, 278), (620, 324)], fill=INK, width=3)
d.polygon([(611, 324), (629, 324), (620, 340)], fill=INK)
d.text((636, 290), "用户确认后", font=fs, fill=(80, 80, 80))
box(d, (260, 340, 980, 420), "confirm=true：真正发送 / 移入垃圾箱", f)
img.save("fig_flow.png")
print("figures ok")
