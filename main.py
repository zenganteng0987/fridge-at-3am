#!/usr/bin/env python3
"""The Fridge at 3 A.M. — deterministic stdlib-only PNG renderer.

Draws one 1024x1024 image: three pickles taking a hot-tub soak in their
own jar under the fridge bulb while the rest of the shelf sleeps.
No third-party libraries, no network, no randomness beyond a fixed seed.
"""
import math
import os
import struct
import sys
import zlib

W = H = 1024
SS = 2  # supersampling factor, box-downscaled for anti-aliasing


def mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    def __init__(self):
        self.w, self.h = W * SS, H * SS
        self.buf = bytearray(self.w * self.h * 3)

    def span(self, y, x0, x1, color, alpha=255):
        """Fill one supersampled scanline span (coords already scaled)."""
        if y < 0 or y >= self.h:
            return
        x0 = max(0, x0)
        x1 = min(self.w - 1, x1)
        if x1 < x0:
            return
        base = (y * self.w + x0) * 3
        n = x1 - x0 + 1
        if alpha >= 255:
            self.buf[base:base + n * 3] = bytes(color) * n
        else:
            inv = 255 - alpha
            buf = self.buf
            r, g, b = color
            for i in range(base, base + n * 3, 3):
                buf[i] = (r * alpha + buf[i] * inv) // 255
                buf[i + 1] = (g * alpha + buf[i + 1] * inv) // 255
                buf[i + 2] = (b * alpha + buf[i + 2] * inv) // 255

    def rect(self, x, y, w, h, color, alpha=255):
        for yy in range(round(y * SS), round((y + h) * SS)):
            self.span(yy, round(x * SS), round((x + w) * SS) - 1, color, alpha)

    def rrect(self, x, y, w, h, rad, color, alpha=255):
        rad = min(rad, w / 2, h / 2)
        for yy in range(round(y * SS), round((y + h) * SS)):
            cy = (yy + 0.5) / SS
            if cy < y + rad:
                dy = (y + rad) - cy
            elif cy > y + h - rad:
                dy = cy - (y + h - rad)
            else:
                dy = 0.0
            inset = rad - math.sqrt(max(0.0, rad * rad - dy * dy)) if dy else 0.0
            self.span(yy, round((x + inset) * SS),
                      round((x + w - inset) * SS) - 1, color, alpha)

    def ellipse(self, cx, cy, rx, ry, color, alpha=255):
        for yy in range(round((cy - ry) * SS), round((cy + ry) * SS)):
            t = ((yy + 0.5) / SS - cy) / ry
            if abs(t) >= 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            self.span(yy, round((cx - dx) * SS), round((cx + dx) * SS) - 1,
                      color, alpha)

    def circle(self, cx, cy, r, color, alpha=255):
        self.ellipse(cx, cy, r, r, color, alpha)

    def ring(self, cx, cy, r, width, color, alpha=255, ry=None):
        ry = r if ry is None else ry
        steps = max(24, int(2 * math.pi * max(r, ry) / max(2.0, width * 0.4)))
        for i in range(steps + 1):
            a = 2 * math.pi * i / steps
            self.circle(cx + r * math.cos(a), cy + ry * math.sin(a),
                        width / 2, color, alpha)

    def poly(self, pts, color, alpha=255):
        ys = [p[1] for p in pts]
        for yy in range(round(min(ys) * SS), round(max(ys) * SS)):
            cy = (yy + 0.5) / SS
            xs = []
            for i in range(len(pts)):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % len(pts)]
                if (y1 <= cy < y2) or (y2 <= cy < y1):
                    xs.append(x1 + (cy - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.span(yy, round(xs[i] * SS), round(xs[i + 1] * SS) - 1,
                          color, alpha)

    def line(self, x1, y1, x2, y2, width, color, alpha=255):
        dist = math.hypot(x2 - x1, y2 - y1)
        # translucent strokes need denser stamps or they bead like pearls
        step = width * (0.16 if alpha < 255 else 0.35)
        steps = max(1, int(dist / max(1.5, step)))
        for i in range(steps + 1):
            t = i / steps
            self.circle(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t,
                        width / 2, color, alpha)

    def arc(self, cx, cy, r, a0, a1, width, color, alpha=255, ry=None):
        ry = r if ry is None else ry
        steps = max(8, int(abs(a1 - a0) * max(r, ry) / max(2.0, width * 0.4)))
        prev = None
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            pt = (cx + r * math.cos(a), cy + ry * math.sin(a))
            if prev:
                self.line(prev[0], prev[1], pt[0], pt[1], width, color, alpha)
            prev = pt

    def gradient(self, top, bottom):
        for yy in range(self.h):
            self.span(yy, 0, self.w - 1, mix(top, bottom, yy / self.h))

    def downscale(self):
        out = bytearray(W * H * 3)
        src, sw = self.buf, self.w
        for y in range(H):
            r0 = (2 * y) * sw * 3
            r1 = (2 * y + 1) * sw * 3
            o = y * W * 3
            for x in range(W):
                i0 = r0 + 6 * x
                i1 = r1 + 6 * x
                j = o + 3 * x
                out[j] = (src[i0] + src[i0 + 3] + src[i1] + src[i1 + 3]) >> 2
                out[j + 1] = (src[i0 + 1] + src[i0 + 4] + src[i1 + 1] + src[i1 + 4]) >> 2
                out[j + 2] = (src[i0 + 2] + src[i0 + 5] + src[i1 + 2] + src[i1 + 5]) >> 2
        return bytes(out)


def write_png(path, rgb):
    raw = bytearray()
    stride = W * 3
    for y in range(H):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


class Rng:
    """Tiny deterministic LCG so every run is byte-identical."""
    def __init__(self, seed=300):
        self.s = seed

    def next(self, lo, hi):
        self.s = (1103515245 * self.s + 12345) % (1 << 31)
        return lo + (self.s / (1 << 31)) * (hi - lo)


# palette
INK = (16, 28, 40)
WALL_TOP = (13, 34, 56)
WALL_BOT = (7, 20, 36)
FRAME = (150, 178, 196)
SHELF = (96, 140, 164)
BULB = (255, 224, 150)
CREAM = (252, 244, 222)


def fridge(c):
    """Dark fridge interior, bulb glow, shelves, a clock reading 3:00."""
    c.gradient((4, 10, 20), (2, 6, 14))
    c.rrect(30, 26, 964, 972, 46, FRAME)
    c.rrect(58, 54, 908, 916, 34, WALL_BOT)
    for yy in range(54, 970):  # wall gradient inside the frame
        c.rect(58, yy, 908, 1, mix(WALL_TOP, WALL_BOT, (yy - 54) / 916))
    # side-wall shading for depth
    c.poly([(58, 54), (150, 130), (150, 900), (58, 970)], (10, 26, 44))
    c.poly([(966, 54), (874, 130), (874, 900), (966, 970)], (10, 26, 44))
    # bulb glow + light cone
    for r, a in ((300, 10), (220, 14), (150, 20), (92, 28)):
        c.ellipse(512, 150, r, r * 0.82, (255, 205, 120), a)
    c.poly([(452, 120), (572, 120), (830, 800), (194, 800)],
           (255, 214, 140), 15)
    c.rect(486, 54, 52, 34, (70, 92, 110))          # socket
    c.circle(512, 122, 44, BULB)
    c.circle(512, 122, 44, (255, 240, 190), 120)
    c.circle(498, 108, 13, (255, 252, 238))
    # upper shelf with dim sleeping jars
    c.rect(120, 306, 784, 16, SHELF)
    c.rect(120, 306, 784, 5, (150, 196, 218))
    rng = Rng(7)
    for x, w, h, col in ((168, 74, 104, (122, 44, 52)), (262, 58, 82, (52, 96, 66)),
                         (700, 62, 92, (146, 96, 34))):
        c.rrect(x, 306 - h, w, h, 14, mix(col, WALL_BOT, 0.35))
        c.rrect(x + 6, 306 - h - 16, w - 12, 20, 6, (60, 78, 94))
        c.rrect(x + 10, 306 - h + 14, 12, h - 34, 6, (220, 240, 250), 60)
    for _ in range(26):  # faint stars of condensation on the back wall
        c.circle(rng.next(110, 914), rng.next(90, 290), rng.next(1.5, 3.5),
                 (190, 220, 240), 70)
    # clock: 3:00 sharp
    c.circle(838, 176, 66, (36, 54, 72))
    c.circle(838, 176, 57, CREAM)
    for i in range(12):
        a = i * math.pi / 6
        c.line(838 + 46 * math.cos(a), 176 + 46 * math.sin(a),
               838 + 52 * math.cos(a), 176 + 52 * math.sin(a), 5, INK)
    c.line(838, 176, 838, 134, 9, INK)              # minute hand up
    c.line(838, 176, 876, 176, 11, (198, 52, 52))   # hour hand on 3
    c.circle(838, 176, 8, INK)
    # main shelf
    c.rect(96, 800, 832, 20, SHELF)
    c.rect(96, 800, 832, 6, (164, 208, 228))
    c.rect(96, 820, 832, 10, (52, 84, 106))
    c.ellipse(512, 806, 300, 20, (0, 0, 0), 90)     # pool of shadow


def zzz(c, x, y, s, color=(170, 205, 235)):
    c.line(x, y, x + s, y, s * 0.22, color, 220)
    c.line(x + s, y, x, y + s, s * 0.22, color, 220)
    c.line(x, y + s, x + s, y + s, s * 0.22, color, 220)


def sleepers(c):
    """Eggs in a carton with a sleep mask (left); nodding milk (right)."""
    # egg carton, clear of the jar so the sleep mask reads
    for i, x in enumerate((118, 174, 230)):
        c.ellipse(x, 742, 32, 44, (246, 236, 214))
        c.ellipse(x - 10, 722, 11, 16, (255, 252, 242))
    c.poly([(72, 756), (276, 756), (260, 806), (88, 806)], (168, 128, 92))
    c.poly([(72, 756), (276, 756), (270, 776), (78, 776)], (196, 154, 112))
    for x in (118, 174, 230):  # carton cups
        c.arc(x, 758, 28, 0.15 * math.pi, 0.85 * math.pi, 7, (140, 104, 70))
    # sleep mask across the middle egg
    c.rrect(138, 716, 74, 30, 15, (52, 64, 140))
    c.line(138, 724, 96, 712, 7, (52, 64, 140))
    c.line(212, 724, 254, 712, 7, (52, 64, 140))
    c.circle(162, 731, 4, (250, 220, 120))
    c.circle(188, 731, 4, (250, 220, 120))
    zzz(c, 196, 628, 30)
    zzz(c, 232, 592, 20)
    # milk bottle, head nodding, clear of the jar on the right
    c.poly([(800, 806), (800, 660), (824, 612), (824, 580), (876, 580),
            (876, 612), (900, 660), (900, 806)], (238, 244, 248))
    c.poly([(800, 806), (800, 660), (824, 612), (824, 580), (844, 580),
            (844, 806)], (206, 222, 234))
    c.rrect(818, 548, 64, 36, 8, (198, 52, 52))
    c.rrect(814, 690, 72, 74, 10, (96, 156, 214))   # blank label
    c.circle(850, 727, 17, CREAM)
    c.arc(828, 650, 13, 0.1 * math.pi, 0.9 * math.pi, 6, INK)   # closed eye
    c.arc(872, 650, 13, 0.1 * math.pi, 0.9 * math.pi, 6, INK)
    c.ellipse(850, 676, 8, 11, (120, 90, 90))       # little snore mouth
    zzz(c, 788, 470, 30)
    zzz(c, 826, 432, 20)


def pickle(c, cx, top, tilt, face):
    """One pickle: capsule body, bumps, face. top = head centre y."""
    bot_x = cx + tilt
    c.line(cx, top + 40, bot_x, top + 300, 124, (24, 74, 34))       # outline
    c.line(cx, top + 40, bot_x, top + 300, 108, (74, 158, 56))      # body
    c.line(cx - 22, top + 60, bot_x - 22, top + 280, 44, (104, 190, 78))
    rng = Rng(int(cx))
    for _ in range(16):  # bumps
        t = rng.next(0.05, 0.95)
        bx = cx + (bot_x - cx) * t + rng.next(-38, 38)
        by = top + 40 + 260 * t
        c.circle(bx, by, rng.next(4, 8), (52, 128, 44))
    if face == "slices":  # cucumber slices over the eyes, spa style
        for ex in (cx - 27, cx + 27):
            c.circle(ex, top + 34, 24, (38, 110, 48))
            c.circle(ex, top + 34, 19, (206, 240, 176))
            for dx, dy in ((-7, -5), (7, -5), (0, 7)):
                c.ellipse(ex + dx, top + 34 + dy, 3.5, 5, (150, 200, 120))
        c.arc(cx, top + 62, 20, 0.15 * math.pi, 0.85 * math.pi, 7, (20, 60, 28))
    elif face == "bliss":
        c.arc(cx - 27, top + 40, 15, 1.1 * math.pi, 1.9 * math.pi, 7, (20, 60, 28))
        c.arc(cx + 27, top + 40, 15, 1.1 * math.pi, 1.9 * math.pi, 7, (20, 60, 28))
        c.ellipse(cx, top + 76, 13, 16, (24, 70, 32))   # ahh, open mouth
        c.ellipse(cx, top + 84, 8, 7, (232, 120, 130))
    c.circle(cx - 42, top + 66, 11, (240, 150, 140), 170)  # cheeks
    c.circle(cx + 42, top + 66, 11, (240, 150, 140), 170)


def scene_hot_tub(c):
    fridge(c)
    sleepers(c)
    # short faint steam wisps curling sideways off the foam
    for x, ph in ((438, 0.4), (586, 2.6)):
        pts = [(x + 30 * math.sin(ph + t * 4.2), 408 - t * 104)
               for t in (i / 24 for i in range(25))]
        for a, b in zip(pts, pts[1:]):
            c.line(a[0], a[1], b[0], b[1], 15, (215, 238, 248), 40)
        for a, b in zip(pts, pts[1:]):
            c.line(a[0], a[1], b[0], b[1], 6, (230, 246, 252), 66)
    # jar: back glass + brine
    c.rrect(258, 408, 508, 396, 56, (28, 84, 92))
    c.rrect(272, 422, 480, 368, 46, (44, 128, 118))
    for yy in range(470, 790):  # brine gradient
        c.rect(272, yy, 480, 1, mix((74, 168, 138), (30, 104, 104),
                                    (yy - 470) / 320))
    c.ellipse(512, 452, 240, 42, (128, 214, 178))   # brine surface
    c.arc(512, 446, 246, 1.05 * math.pi, 1.95 * math.pi, 15,
          (150, 210, 210), 255, ry=44)               # back rim, behind heads
    # the three bathers
    pickle(c, 392, 330, -26, "slices")
    pickle(c, 632, 330, 26, "slices")
    pickle(c, 512, 292, 0, "bliss")
    # arms draped over the rim
    c.line(330, 470, 262, 512, 30, (24, 74, 34))
    c.line(330, 470, 262, 512, 20, (74, 158, 56))
    c.line(694, 470, 762, 512, 30, (24, 74, 34))
    c.line(694, 470, 762, 512, 20, (74, 158, 56))
    # foam + bubbles on the surface
    rng = Rng(42)
    for _ in range(46):
        x = rng.next(300, 724)
        y = 452 + rng.next(-26, 26) * (1 - abs(x - 512) / 300)
        c.circle(x, y, rng.next(7, 19), (238, 252, 246), 235)
    for _ in range(60):  # bubbles rising in the brine
        x, y = rng.next(300, 724), rng.next(500, 770)
        r = rng.next(4, 13)
        c.ring(x, y, r, 3.5, (220, 250, 240), 150)
        c.circle(x - r * 0.35, y - r * 0.35, r * 0.28, (255, 255, 255), 170)
    # front glass sheen over the lower jar
    c.rrect(272, 500, 480, 290, 46, (190, 235, 235), 34)
    c.rrect(300, 500, 54, 262, 27, (235, 252, 252), 80)
    c.rrect(660, 520, 30, 190, 15, (235, 252, 252), 55)
    for _ in range(22):  # condensation
        c.circle(rng.next(300, 724), rng.next(520, 760), rng.next(2.5, 5),
                 (240, 252, 252), 150)
    # front rim only, so it never cuts across the bathers' faces
    c.arc(512, 446, 246, 0.04 * math.pi, 0.96 * math.pi, 15,
          (205, 242, 240), 255, ry=44)
    # rubber duck riding the foam on the left: bath, instantly
    c.ellipse(318, 452, 46, 30, (250, 204, 52))
    c.poly([(282, 438), (252, 414), (288, 462)], (250, 204, 52))  # tail
    c.circle(348, 414, 27, (252, 214, 64))
    c.ellipse(376, 422, 17, 10, (244, 140, 40))      # beak
    c.circle(354, 406, 5, INK)
    c.arc(316, 452, 26, 0.1 * math.pi, 0.9 * math.pi, 6, (214, 164, 32))
    # towel draped over the right rim, hanging in soft folds
    c.poly([(682, 424), (764, 442), (752, 584), (726, 600), (706, 578),
            (688, 604), (668, 560), (664, 470)], (250, 246, 236))
    c.poly([(682, 424), (764, 442), (760, 492), (668, 478)], (238, 228, 208))
    c.line(700, 492, 694, 580, 6, (214, 202, 182))
    c.line(730, 496, 728, 584, 6, (214, 202, 182))
    c.line(684, 536, 748, 529, 11, (84, 160, 200))
    c.line(688, 564, 746, 557, 11, (84, 160, 200))
    # blank label with a tiny pickle heart
    c.ellipse(512, 668, 92, 62, (250, 244, 224))
    c.ellipse(512, 668, 92, 62, (250, 244, 224))
    c.ring(512, 668, 92, 5, (190, 160, 110), 255, ry=62)
    c.line(512, 636, 512, 700, 34, (74, 158, 56))
    c.circle(504, 656, 4, (38, 110, 48))
    c.circle(520, 676, 4, (38, 110, 48))


def scene_treadmill(c):
    fridge(c)
    # motion lines
    for y, x0 in ((430, 150), (500, 120), (570, 160)):
        c.line(x0, y, x0 + 120, y, 12, (170, 210, 240), 160)
    # treadmill
    c.poly([(250, 792), (790, 792), (840, 852), (300, 852)], (40, 52, 68))
    c.poly([(292, 788), (748, 788), (786, 836), (330, 836)], (24, 32, 44))
    for i in range(7):  # belt stripes rushing backwards
        x = 340 + i * 62
        c.line(x, 792, x + 26, 832, 9, (110, 140, 168))
    c.line(742, 792, 742, 470, 30, (40, 52, 68))     # upright
    c.line(742, 470, 640, 470, 26, (40, 52, 68))     # handle
    c.rrect(700, 396, 150, 86, 16, (52, 68, 88))     # console
    c.circle(775, 439, 30, CREAM)                    # speed dial
    c.line(775, 439, 796, 418, 7, (198, 52, 52))
    c.circle(775, 439, 6, INK)
    # pizza slice, crust up, point down, running hard
    c.poly([(330, 330), (650, 330), (492, 690)], (246, 190, 84))   # cheese
    c.poly([(330, 330), (650, 330), (492, 690)], (246, 190, 84))
    c.line(330, 330, 492, 690, 10, (214, 150, 60))
    c.line(650, 330, 492, 690, 10, (214, 150, 60))
    for x, y in ((430, 420), (560, 430), (492, 540)):  # pepperoni
        c.circle(x, y, 34, (178, 52, 48))
        c.circle(x, y, 27, (204, 72, 62))
    for x, y in ((492, 380), (420, 510), (566, 520)):  # basil
        c.ellipse(x, y, 17, 11, (62, 140, 70))
    c.ellipse(330, 330, 176, 58, (222, 156, 84))     # crust (left half base)
    c.ellipse(490, 322, 196, 62, (232, 170, 96))
    c.ellipse(490, 306, 196, 52, (244, 192, 118))
    c.rrect(306, 300, 368, 34, 17, (198, 52, 52))    # headband
    c.line(674, 308, 724, 356, 16, (198, 52, 52))
    c.line(674, 322, 716, 386, 16, (170, 40, 40))
    # determined face
    c.line(448, 396, 478, 410, 9, INK)
    c.line(532, 396, 502, 410, 9, INK)
    c.circle(466, 426, 9, INK)
    c.circle(514, 426, 9, INK)
    c.rrect(466, 462, 48, 20, 9, (120, 60, 40))      # gritted teeth
    c.line(490, 462, 490, 482, 5, (240, 240, 230))
    for x, y in ((380, 380), (606, 370), (640, 450)):  # sweat
        c.poly([(x, y - 22), (x - 13, y + 12), (x + 13, y + 12)], (140, 210, 250))
        c.circle(x, y + 10, 13, (140, 210, 250))
    # pumping arms + running legs with sneakers
    c.line(392, 520, 306, 586, 30, (232, 170, 96))
    c.circle(300, 592, 21, (246, 190, 84))
    c.line(592, 520, 676, 462, 30, (232, 170, 96))
    c.circle(684, 456, 21, (246, 190, 84))
    c.line(492, 688, 420, 742, 30, (232, 170, 96))
    c.line(420, 742, 452, 800, 28, (232, 170, 96))
    c.ellipse(470, 806, 40, 19, (240, 240, 244))
    c.rect(432, 812, 78, 10, (198, 52, 52))
    c.line(492, 688, 584, 724, 30, (232, 170, 96))
    c.line(584, 724, 560, 786, 28, (232, 170, 96))
    c.ellipse(578, 792, 40, 19, (240, 240, 244))
    c.rect(540, 798, 78, 10, (198, 52, 52))
    # broccoli coach with stopwatch
    c.line(880, 800, 880, 690, 44, (150, 196, 120))
    for x, y, r in ((880, 640, 62), (826, 668, 44), (934, 668, 44), (880, 596, 46)):
        c.circle(x, y, r, (52, 138, 66))
    c.circle(862, 646, 8, INK)
    c.circle(898, 646, 8, INK)
    c.arc(880, 662, 16, 0.15 * math.pi, 0.85 * math.pi, 6, INK)
    c.line(896, 720, 946, 756, 20, (150, 196, 120))
    c.circle(954, 772, 30, (220, 228, 236))
    c.circle(954, 772, 23, CREAM)
    c.line(954, 772, 954, 754, 5, (198, 52, 52))
    # exhausted tomato, towel on head
    c.circle(196, 736, 64, (206, 62, 52))
    c.ellipse(196, 682, 52, 22, (250, 246, 236))
    c.arc(172, 740, 13, 0.1 * math.pi, 0.9 * math.pi, 6, INK)
    c.arc(220, 740, 13, 0.1 * math.pi, 0.9 * math.pi, 6, INK)
    c.ellipse(196, 768, 10, 13, (120, 40, 36))


def render(variant="a"):
    c = Canvas()
    if variant == "b":
        scene_treadmill(c)
    else:
        scene_hot_tub(c)
    return c.downscale()


def main(argv):
    variant = "b" if "--variant-b" in argv else "a"
    args = [a for a in argv[1:] if not a.startswith("--")]
    rgb = render(variant)
    if args:
        write_png(args[0], rgb)
        return 0
    try:
        os.makedirs("/output", exist_ok=True)
        write_png("/output/entry.png", rgb)
    except OSError:
        write_png("entry.png", rgb)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
