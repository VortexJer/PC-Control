"""How Claude's (or Codex's) pointer, typing bar, notice and outline LOOK. Drawing only: where they go and when they show is cursor.py.

Every shape is drawn as a supersampled mask (K x), reduced to 1x, and all colour work (gradients, glow, shadow, compositing) happens at 1x, so a
drawing costs a few milliseconds and is rendered ONCE per (size, colour, state): cursor.py caches the bytes. `pal` = (fill, edge) as chosen by
cursor.palette_for for the background under the drawing; the gradient, glow and text colour are derived from it, so colour AND edge adapt together.
"""
import numpy as np
from functools import lru_cache
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

K = 3
_FONTS = {"b": "seguisb.ttf", "r": "segoeui.ttf"}


@lru_cache(maxsize=48)
def font(size, weight="b"):
    try:
        return ImageFont.truetype(_FONTS[weight], int(round(size)))
    except Exception:
        return ImageFont.load_default(size=int(round(size)))


_meas = ImageDraw.Draw(Image.new("L", (1, 1)))


def tlen(text, f):
    return _meas.textlength(text, font=f)


def _mask(W, H, fn):
    im = Image.new("L", (W * K, H * K), 0); fn(ImageDraw.Draw(im)); return im.resize((W, H), Image.BOX)


@lru_cache(maxsize=64)
def _grad(W, H, top, bot):
    t = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    a = np.array(top, np.float32)[None, None, :]; b = np.array(bot, np.float32)[None, None, :]
    return np.broadcast_to(a + (b - a) * t, (H, W, 3)).astype(np.uint8)


def _paint(cv, mask, color=None, grad=None, opacity=1.0):
    W, H = cv.size
    lay = Image.fromarray(_grad(W, H, grad[0], grad[1]), "RGB").convert("RGBA") if grad is not None else Image.new("RGBA", (W, H), tuple(color[:3]) + (255,))
    lay.putalpha(mask if opacity >= 1 else mask.point(lambda v: int(v * opacity)))
    cv.alpha_composite(lay)


def _blur(m, r): return m.filter(ImageFilter.GaussianBlur(r))
def _cap(m, k): return m.point(lambda v: int(v * k))
def _shift(m, dx, dy):
    o = Image.new("L", m.size, 0); o.paste(m, (int(dx), int(dy))); return o


def colours(pal):
    """(fill, edge) -> gradient ends, glow and the ink that reads on the fill."""
    fill, edge = pal
    mix = lambda c, t, k: tuple(int(c[i] + (t[i] - c[i]) * k) for i in range(3))
    top, bot = mix(fill, (255, 255, 255), .20), mix(fill, (0, 0, 0), .14)
    lum = .2126 * fill[0] + .7152 * fill[1] + .0722 * fill[2]
    return {"top": top, "bot": bot, "edge": edge, "glow": fill, "ink": (20, 20, 24) if lum > 120 else (255, 255, 255)}


# ---------------------------------------------------------------- pointer: a closed dart, tip = hotspot
DART = [(0, 0), (17.5, 6.9), (10.6, 10.6), (6.9, 17.5)]
DART_SCALE, DART_ROUND = 0.74, 1.3     # 20 % smaller than the first approved size (0.92)


def pointer(W, H, hx, hy, s, pal, ring=0):
    """RGBA W x H with the tip at (hx, hy). ring = 0 or 1..12: the click (the expanding ring, and the pointer darkens a little and recovers)."""
    a = colours(pal); ps = DART_SCALE * s; rr = round(DART_ROUND * ps * K); lw = round(0.85 * s * K)
    pts = [((hx + x * ps) * K, (hy + y * ps) * K) for x, y in DART]
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 0)); press = 0.0
    if ring:
        p = ring / 12.0; r = (4 + p * 21) * s * 0.8; press = 1.0 if p < .35 else max(0.0, 1 - (p - .35) / .45)
        rg = _mask(W, H, lambda d: d.ellipse([(hx - r) * K, (hy - r) * K, (hx + r) * K, (hy + r) * K], outline=255, width=max(2, round(2.2 * s * K))))
        _paint(cv, rg, grad=(a["top"], a["bot"]), opacity=.95 * (1 - p) ** 1.25)
        rw = _mask(W, H, lambda d: d.ellipse([(hx - r - 1.4 * s) * K, (hy - r - 1.4 * s) * K, (hx + r + 1.4 * s) * K, (hy + r + 1.4 * s) * K], outline=255, width=max(1, round(s * K))))
        _paint(cv, rw, a["edge"], opacity=.55 * (1 - p))

    def rounded(d, r):                                   # a round join at EVERY vertex (a closed line only rounds the inner ones: the first vertex,
        d.polygon(pts, fill=255); d.line(pts + [pts[0]], fill=255, width=max(1, 2 * r))   # the tip, was left cut open)
        for x, y in pts: d.ellipse([x - r, y - r, x + r, y + r], fill=255)
    def body_d(d): rounded(d, rr)
    def key_d(d): rounded(d, rr + lw)
    body, key = _mask(W, H, body_d), _mask(W, H, key_d)
    _paint(cv, _shift(_blur(_cap(key, .5), 2.2 * s), 0, int(1.6 * s)), (0, 0, 0))
    dk = lambda c: tuple(int(v * (1 - .26 * press)) for v in c)
    _paint(cv, key, a["edge"]); _paint(cv, body, grad=(dk(a["top"]), dk(a["bot"])))
    return cv


# ---------------------------------------------------------------- typing bar: a soft capsule as tall as the line
def caret(W, H, cx, cy, h, s, pal):
    a = colours(pal); bw = max(2.6, min(6.0, h * 0.085 + 1.0)) * s; g = 0.8 * s; top = cy - h / 2
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bar = _mask(W, H, lambda d: d.rounded_rectangle([(cx - bw / 2) * K, top * K, (cx + bw / 2) * K, (top + h) * K], radius=bw * K / 2, fill=255))
    key = _mask(W, H, lambda d: d.rounded_rectangle([(cx - bw / 2 - g) * K, (top - g) * K, (cx + bw / 2 + g) * K, (top + h + g) * K], radius=(bw / 2 + g) * K, fill=255))
    _paint(cv, _blur(_cap(key, .6), 5 * s), a["glow"]); _paint(cv, _shift(_blur(_cap(key, .35), 2 * s), 0, int(1.2 * s)), (0, 0, 0))
    _paint(cv, key, a["edge"], opacity=.92); _paint(cv, bar, grad=(a["top"], a["bot"]))
    return cv


# ---------------------------------------------------------------- notice: [CHIP] title / muted detail, translucent, no icon
def note(chip, title, detail, s, pal, max_w=440, detail_lines=4):
    a = colours(pal); ft, fd, fc = font(14.5 * s, "b"), font(14.5 * s, "r"), font(10.5 * s, "b"); lim = max_w * s
    cw = int(tlen(chip, fc) + 16 * s); chh = int(17 * s); pad = int(14 * s); mar = int(36 * s); gap = int(10 * s); lh = int(fd.size * 1.4)

    def fit(t, f, room):
        if tlen(t, f) <= room: return t
        lo, hi = 1, len(t)
        while lo < hi:
            m = (lo + hi + 1) // 2
            if tlen(t[:m].rstrip() + "\u2026", f) <= room: lo = m
            else: hi = m - 1
        return t[:lo].rstrip() + "\u2026"

    def wrap(t, f, room, maxlines):
        lines, cur = [], ""
        for wd in t.split():
            while tlen(wd, f) > room:                                           # a word longer than the line: cut it
                k = max(1, int(len(wd) * room / tlen(wd, f)))
                if cur: lines.append(cur); cur = ""
                lines.append(wd[:k]); wd = wd[k:]
            trial = (cur + " " + wd).strip()
            if tlen(trial, f) <= room: cur = trial
            else: lines.append(cur); cur = wd
        lines.append(cur)
        lines = [l for l in lines if l]
        if len(lines) > maxlines: lines = lines[:maxlines - 1] + [fit(" ".join(lines[maxlines - 1:]), f, room)]
        return lines
    tt = fit(title, ft, lim - cw - gap)
    dl = wrap(detail, fd, lim, detail_lines) if detail else []
    w = int(max(cw + gap + tlen(tt, ft), max([tlen(l, fd) for l in dl] or [0])) + 2 * pad)
    h = int(pad * 2 + chh + (len(dl) * lh + int(4 * s) if dl else 0)); W, H = w + 2 * mar, h + 2 * mar; R = 14 * s
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    card = _mask(W, H, lambda d: d.rounded_rectangle([mar * K, mar * K, (mar + w) * K, (mar + h) * K], radius=R * K, fill=255))
    _paint(cv, _shift(_blur(_cap(card, .45), 9 * s), 0, int(6 * s)), (0, 0, 0))
    _paint(cv, _cap(card, .70), grad=((40, 41, 49), (22, 23, 29)))
    ring = _mask(W, H, lambda d: d.rounded_rectangle([mar * K, mar * K, (mar + w) * K, (mar + h) * K], radius=R * K, outline=255, width=max(1, round(0.8 * s * K))))
    _paint(cv, ring, (255, 255, 255), opacity=.12)
    x0, y0 = mar + pad, mar + pad
    cp = _mask(W, H, lambda d: d.rounded_rectangle([x0 * K, y0 * K, (x0 + cw) * K, (y0 + chh) * K], radius=chh * K / 2, fill=255)); _paint(cv, cp, grad=(a["top"], a["bot"]))
    t1 = Image.new("L", (W, H), 0); ImageDraw.Draw(t1).text((x0 + cw / 2, y0 + chh / 2 + .5), chip, fill=255, font=fc, anchor="mm"); _paint(cv, t1, a["ink"])
    t2 = Image.new("L", (W, H), 0); ImageDraw.Draw(t2).text((x0 + cw + gap, y0 + chh / 2), tt, fill=255, font=ft, anchor="lm"); _paint(cv, t2, (250, 250, 252))
    if dl:
        t3 = Image.new("L", (W, H), 0); d3 = ImageDraw.Draw(t3)
        for i, l in enumerate(dl): d3.text((x0, y0 + chh + int(6 * s) + i * lh), l, fill=255, font=fd)
        _paint(cv, t3, (176, 178, 190))
    return cv


# ---------------------------------------------------------------- outline: tinted fill + thin ring + glow outside, optional docked label
def mark(w, h, label, s, pal, above=False):
    """Returns (RGBA, ox, oy): ox, oy = where the element's top-left corner sits inside the drawing."""
    a = colours(pal); s *= 0.8; f = font(15 * s)       # the outline and its label: 20 % smaller than first approved
    pad, m, th = 7 * s, 26 * s, int(28 * s)
    tw = int(tlen(label, f) + 22 * s) if label else 0
    W = int(max(w + 2 * (pad + m), tw + 2 * m)); H = int(h + 2 * (pad + m) + th)
    ox, oy = (W - w) / 2, m + pad + (th if above else 0)          # the label goes BELOW the element (above only with no room below)
    box = [ox - pad, oy - pad, ox + w + pad, oy + h + pad]
    rad = min((h + 2 * pad) / 2, 16 * s)
    if max(w, h) <= 40 * s and .75 <= w / max(h, 1) <= 1.33: rad = (box[2] - box[0]) / 2

    def rr(inset=0, grow=0):
        return lambda d: d.rounded_rectangle([(box[0] + inset - grow) * K, (box[1] + inset - grow) * K, (box[2] - inset + grow) * K, (box[3] - inset + grow) * K],
                                             radius=max(1, rad - inset + grow) * K, fill=255)
    shape = _mask(W, H, rr()); inner = _mask(W, H, rr(2.2 * s)); outer = _mask(W, H, rr(0, 0.9 * s))
    ringm, halo = ImageChops.subtract(shape, inner), ImageChops.subtract(outer, shape)
    cv = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    _paint(cv, ImageChops.subtract(_blur(_cap(outer, .5), 7 * s), outer), a["glow"])
    _paint(cv, _cap(inner, .10), a["glow"]); _paint(cv, halo, a["edge"], opacity=.92); _paint(cv, ringm, grad=(a["top"], a["bot"]))
    if label:
        tx0 = box[0] + 12 * s
        if above: ty1 = box[1] + 1.2 * s; ty0 = ty1 - th; tab = [ty0, ty1 + 6 * s]
        else: ty0 = box[3] - 1.2 * s; ty1 = ty0 + th; tab = [ty0 - 6 * s, ty1]
        # docked on the outline's edge: the part that would cross into the element is cut away
        tg = _mask(W, H, lambda d: d.rounded_rectangle([tx0 * K, tab[0] * K, (tx0 + tw) * K, tab[1] * K], radius=th * K / 2.2, fill=255))
        cut = _mask(W, H, lambda d: d.rectangle([0, ((box[1] + 1.2 * s) if above else 0) * K, W * K, (H if above else box[3] - 1.2 * s) * K], fill=255))
        _paint(cv, ImageChops.subtract(tg, cut), grad=(a["top"], a["bot"]))
        t = Image.new("L", (W, H), 0); ImageDraw.Draw(t).text((tx0 + 11 * s, (ty0 + ty1) / 2 - .5 * s), label, fill=255, font=f, anchor="lm"); _paint(cv, t, a["ink"])
    br = 8 * s; bx, by = box[2] - 4 * s, box[1] + 4 * s                       # the x chip: a click inside the outline dismisses it
    cw_ = _mask(W, H, lambda d: d.ellipse([(bx - br - .9 * s) * K, (by - br - .9 * s) * K, (bx + br + .9 * s) * K, (by + br + .9 * s) * K], fill=255)); _paint(cv, cw_, a["edge"])
    cb = _mask(W, H, lambda d: d.ellipse([(bx - br) * K, (by - br) * K, (bx + br) * K, (by + br) * K], fill=255)); _paint(cv, cb, (24, 24, 28))
    q = br * .36; wd = max(2, round(1.9 * s * K))
    xm = _mask(W, H, lambda d: (d.line([(bx - q) * K, (by - q) * K, (bx + q) * K, (by + q) * K], fill=255, width=wd), d.line([(bx - q) * K, (by + q) * K, (bx + q) * K, (by - q) * K], fill=255, width=wd)))
    _paint(cv, xm, (255, 255, 255))
    return cv, int(ox), int(oy)
