# -*- coding: utf-8 -*-
"""
ui_render.py —— 纯 Pillow 绘制面板，输出带透明通道的 RGBA 位图。

尺寸以「逻辑像素」为单位，按 dpi_scale 放大并用 2 倍超采样绘制后缩小，
圆角、文字、滑块边缘因此都是干净的（除 Pillow 外无任何依赖）。
"""
import math
import os

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

# ---------------- 布局（逻辑像素） ----------------
PAD = 20                     # 四周留给投影的透明边
W, H = 326, 134              # 面板本体
TOTAL_W, TOTAL_H = W + PAD * 2, H + PAD * 2
RADIUS = 16
SS = 2                       # 超采样倍数

# ---------------- 配色 ----------------
C_BODY_TOP = (33, 36, 43)
C_BODY_BOT = (20, 22, 26)
C_BODY_A = 250
C_TITLE = (170, 177, 188)
C_TEXT = (241, 244, 248)
C_MUTED = (140, 148, 160)
C_HINT = (118, 126, 138)
C_TRACK = (255, 255, 255, 30)
C_ACCENT_A = (255, 192, 104)
C_ACCENT_B = (255, 133, 72)
C_SUN_OFF = (128, 136, 148)

FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
_font_cache = {}


def _font(filename, size):
    key = (filename, size)
    if key not in _font_cache:
        try:
            _font_cache[key] = ImageFont.truetype(os.path.join(FONT_DIR, filename), size)
        except Exception:
            _font_cache[key] = ImageFont.load_default()
    return _font_cache[key]


def _vgrad(size, c1, c2, alpha):
    w, h = size
    strip = Image.new("RGB", (1, max(h, 2)))
    px = strip.load()
    for y in range(strip.height):
        t = y / (strip.height - 1)
        px[0, y] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
    g = strip.resize((w, h), Image.BILINEAR).convert("RGBA")
    g.putalpha(alpha)
    return g


def _hgrad(size, c1, c2):
    w, h = size
    strip = Image.new("RGB", (max(w, 2), 1))
    px = strip.load()
    for x in range(strip.width):
        t = x / (strip.width - 1)
        px[x, 0] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
    g = strip.resize((w, max(h, 1)), Image.BILINEAR).convert("RGBA")
    g.putalpha(255)
    return g


def render(percent, name="", hdr=False, scale=1.0, hover_slider=False,
           hover_close=False, pressing=False):
    """画一张面板图。percent 0~100。返回 RGBA Image（尺寸 = 逻辑尺寸 × scale）。"""
    k = scale * SS
    size = (max(1, round(TOTAL_W * k)), max(1, round(TOTAL_H * k)))
    P = lambda v: max(1, int(round(v * k)))   # noqa: E731

    img = Image.new("RGBA", size, (0, 0, 0, 0))

    # ---------- 投影（低分辨率模糊后放大，够快也够柔） ----------
    q = 4
    ss = (max(1, size[0] // q), max(1, size[1] // q))
    m = Image.new("L", ss, 0)
    ImageDraw.Draw(m).rounded_rectangle(
        [P(PAD) // q, P(PAD + 3) // q, P(PAD + W) // q, P(PAD + H + 7) // q],
        max(1, P(RADIUS) // q), fill=255)
    m = m.filter(ImageFilter.GaussianBlur(max(1, P(8) // q))).resize(size, Image.BILINEAR)
    shadow = Image.new("RGBA", size, (0, 0, 0, 0))
    shadow.putalpha(m.point(lambda v: int(v * 0.45)))
    img = Image.alpha_composite(img, shadow)

    # ---------- 面板主体 ----------
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [P(PAD), P(PAD), P(PAD + W), P(PAD + H)], P(RADIUS), fill=255)
    body = _vgrad(size, C_BODY_TOP, C_BODY_BOT, C_BODY_A)
    img = Image.composite(body, img, mask)

    ov = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    ox, oy = PAD, PAD

    # ---------- 标题：太阳 + 文字 ----------
    sun_c = (P(ox + 27), P(oy + 25))
    sun_r = P(5.4)
    sun_col = C_ACCENT_A if hdr else C_SUN_OFF
    for i in range(8):
        a = math.radians(i * 45 + 22.5)
        dx, dy = math.cos(a), math.sin(a)
        d.line([(sun_c[0] + dx * sun_r * 1.32, sun_c[1] + dy * sun_r * 1.32),
                (sun_c[0] + dx * sun_r * 2.0, sun_c[1] + dy * sun_r * 2.0)],
               fill=sun_col + (240,), width=max(1, P(1.5)))
    d.ellipse([sun_c[0] - sun_r, sun_c[1] - sun_r, sun_c[0] + sun_r, sun_c[1] + sun_r],
              fill=sun_col + (255,))
    d.text((P(ox + 42), P(oy + 25)), "SDR 内容亮度", font=_font("msyh.ttc", P(13)),
           fill=C_TITLE + (255,), anchor="lm")

    # 关闭按钮
    cb = (P(ox + W - 26), P(oy + 25))
    if hover_close:
        d.ellipse([cb[0] - P(13), cb[1] - P(13), cb[0] + P(13), cb[1] + P(13)],
                  fill=(255, 255, 255, 22))
    xc = (208, 214, 224, 255) if hover_close else (128, 136, 148, 230)
    s = P(3.9)
    d.line([(cb[0] - s, cb[1] - s), (cb[0] + s, cb[1] + s)], fill=xc, width=max(1, P(1.4)))
    d.line([(cb[0] + s, cb[1] - s), (cb[0] - s, cb[1] + s)], fill=xc, width=max(1, P(1.4)))

    # ---------- 大数值 ----------
    pct_txt = f"{round(percent):.0f}"
    f_big = _font("seguisb.ttf", P(34))
    baseline = P(oy + 71)
    d.text((P(ox + 21), baseline), pct_txt, font=f_big, fill=C_TEXT + (255,), anchor="ls")
    nw = d.textlength(pct_txt, font=f_big)
    d.text((P(ox + 21) + nw + P(2), baseline), "%", font=_font("segoeui.ttf", P(14)),
           fill=C_MUTED + (255,), anchor="ls")

    nits = (1000 + percent * 50) * 80 / 1000.0
    d.text((P(ox + W - 21), baseline), f"{nits:.0f} nits",
           font=_font("segoeui.ttf", P(12)), fill=C_MUTED + (235,), anchor="rs")

    # ---------- 滑轨 ----------
    t_l, t_r = P(ox + 21), P(ox + W - 21)
    t_cy, t_h = P(oy + 91), P(8)
    tr = max(1, t_h // 2)
    d.rounded_rectangle([t_l, t_cy - tr, t_r, t_cy + tr], tr, fill=C_TRACK)

    xp = t_l + (t_r - t_l) * max(0.0, min(100.0, percent)) / 100.0
    fw = int(xp) - t_l
    if fw > 1:
        tile = _hgrad((fw, t_h), C_ACCENT_B, C_ACCENT_A)
        tm = Image.new("L", (fw, t_h), 0)
        ImageDraw.Draw(tm).rounded_rectangle([0, 0, fw - 1, t_h - 1], tr, fill=255)
        ov.paste(tile, (t_l, t_cy - tr), tm)

    # ---------- 滑块 ----------
    growing = hover_slider or pressing
    rad = P(6.2 + (1.2 if growing else 0.0))
    for i in range(8, 0, -1):
        rr = rad * (1 + i * 0.17)
        d.ellipse([xp - rr, t_cy - rr, xp + rr, t_cy + rr],
                  fill=C_ACCENT_A + (int(17 * (1 - i / 9.0) ** 1.9),))
    d.ellipse([xp - rad, t_cy - rad, xp + rad, t_cy + rad], fill=(255, 255, 255, 255))

    # ---------- 脚注 ----------
    f_small = _font("msyh.ttc", P(9.5))
    label = name or "未检测到 HDR 显示器"
    if name and not hdr:
        label += "  ·  HDR 未开启"
    maxw = P(W - 42) - d.textlength("双击复位", font=f_small) - P(12)
    while label and d.textlength(label, font=f_small) > maxw:
        label = label[:-1]
    d.text((P(ox + 21), P(oy + H - 15)), label, font=f_small,
           fill=C_HINT + (255,), anchor="ls")
    d.text((P(ox + W - 21), P(oy + H - 15)), "双击复位", font=f_small,
           fill=(104, 112, 124, 210), anchor="rs")

    img = Image.alpha_composite(img, ov)
    return img.resize((round(TOTAL_W * scale), round(TOTAL_H * scale)), Image.BOX)


def premultiply(img):
    """ULW_ALPHA 要求预乘 alpha。"""
    a = img.getchannel("A")
    pm = ImageChops.multiply(img.convert("RGB"), Image.merge("RGB", (a, a, a)))
    return Image.merge("RGBA", (*pm.split(), a))


if __name__ == "__main__":
    import time
    for sc in (1.0, 1.5, 2.0):
        t0 = time.perf_counter()
        for _ in range(6):
            im = render(42, "MAG 321UPX18", True, scale=sc)
        print(f"scale {sc}: {(time.perf_counter()-t0)/6*1000:.1f} ms  {im.size}")
    for pct, tag in ((5, "dark"), (100, "full")):
        render(pct, "MAG 321UPX18", True, scale=2.0).save(f"render_{tag}.png")
