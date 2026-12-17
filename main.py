#!/usr/bin/env python3
"""Deny Everything: The Cat on the Keyboard.

Draws one bold cartoon frame with a tiny pure-stdlib rasterizer:
a cat sprawled on an oversized keyboard, one paw still planted on
a glowing red key, the other paw raised in a "wasn't me" denial,
while the monitor behind it glows with the gibberish it typed --
already stamped SENT.

Everything is deterministic: same bytes on every run.  The scene is
rendered at twice the final size and box-downsampled, which gives
clean anti-aliased edges without any third-party imaging library.
"""

import math
import os
import struct
import sys
import zlib

W = 1024
H = 1024
SS = 2  # supersampling factor

# ---------------------------------------------------------------- palette
INK = (24, 22, 44)          # near-black indigo outline
WALL_TOP = (38, 52, 96)
WALL_BOT = (16, 24, 52)
SPOT = (255, 214, 130)      # warm spotlight
DESK = (52, 36, 78)
ORANGE = (245, 145, 45)
ORANGE_D = (214, 104, 28)
ORANGE_L = (255, 183, 92)
CREAM = (255, 240, 214)
PINK = (255, 130, 160)
PINK_D = (232, 84, 124)
WHITE = (255, 255, 255)
SCREEN = (168, 236, 255)
SCREEN_D = (92, 196, 240)
FRAME = (30, 32, 48)
KEY = (246, 240, 226)
KEY_TEAL = (64, 196, 196)
KEY_YEL = (255, 205, 66)
KEY_RED = (244, 63, 84)
PURPLE = (86, 62, 140)
PURPLE_D = (58, 40, 102)
YELLOW = (255, 214, 64)
BLUE_DROP = (110, 205, 255)
RED = (220, 38, 62)
GREEN = (70, 200, 120)


# ------------------------------------------------------------------ canvas
class Canvas:
    """RGB raster with scanline shape fills, in design coordinates."""

    def __init__(self, w, h, ss):
        self.w = w * ss
        self.h = h * ss
        self.ss = ss
        self.px = bytearray(self.w * self.h * 3)

    def _span(self, y, x0, x1, color):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, x0)
        x1 = min(self.w - 1, x1)
        if x1 < x0:
            return
        row = y * self.w * 3
        seg = bytes(color) * (x1 - x0 + 1)
        self.px[row + x0 * 3: row + (x1 + 1) * 3] = seg

    def rect(self, x, y, w, h, color):
        s = self.ss
        x0, x1 = int(round(x * s)), int(round((x + w) * s)) - 1
        for yy in range(int(round(y * s)), int(round((y + h) * s))):
            self._span(yy, x0, x1, color)

    def ellipse(self, cx, cy, rx, ry, color):
        s = self.ss
        cx, cy, rx, ry = cx * s, cy * s, rx * s, ry * s
        y0 = int(math.floor(cy - ry))
        y1 = int(math.ceil(cy + ry))
        for y in range(y0, y1 + 1):
            t = (y + 0.5 - cy) / ry
            if abs(t) >= 1.0:
                continue
            dx = rx * math.sqrt(1.0 - t * t)
            self._span(y, int(math.ceil(cx - dx)), int(math.floor(cx + dx)),
                       color)

    def circle(self, cx, cy, r, color):
        self.ellipse(cx, cy, r, r, color)

    def poly(self, pts, color):
        s = self.ss
        pts = [(x * s, y * s) for x, y in pts]
        ys = [p[1] for p in pts]
        y0 = int(math.floor(min(ys)))
        y1 = int(math.ceil(max(ys)))
        n = len(pts)
        for y in range(y0, y1 + 1):
            yc = y + 0.5
            nodes = []
            for i in range(n):
                x1, y1e = pts[i]
                x2, y2e = pts[(i + 1) % n]
                if (y1e <= yc < y2e) or (y2e <= yc < y1e):
                    nodes.append(x1 + (yc - y1e) * (x2 - x1) / (y2e - y1e))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self._span(y, int(math.ceil(nodes[i])),
                           int(math.floor(nodes[i + 1])), color)

    def line(self, x1, y1, x2, y2, width, color):
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(1, int(dist / max(1.0, width * 0.22)))
        for i in range(steps + 1):
            t = i / steps
            self.circle(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t,
                        width / 2.0, color)

    def polyline(self, pts, width, color):
        for i in range(len(pts) - 1):
            self.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1],
                      width, color)

    def rrect(self, x, y, w, h, r, color):
        self.rect(x + r, y, w - 2 * r, h, color)
        self.rect(x, y + r, w, h - 2 * r, color)
        for cx, cy in ((x + r, y + r), (x + w - r, y + r),
                       (x + r, y + h - r), (x + w - r, y + h - r)):
            self.circle(cx, cy, r, color)

    def outlined_ellipse(self, cx, cy, rx, ry, fill, ow=7):
        self.ellipse(cx, cy, rx + ow, ry + ow, INK)
        self.ellipse(cx, cy, rx, ry, fill)

    def outlined_rrect(self, x, y, w, h, r, fill, ow=7):
        self.rrect(x - ow, y - ow, w + 2 * ow, h + 2 * ow, r + ow, INK)
        self.rrect(x, y, w, h, r, fill)

    def outlined_poly(self, pts, fill, ow=7):
        self.poly(pts, fill)
        ring = pts + [pts[0]]
        self.polyline(ring, ow * 1.6, INK)

    def star(self, cx, cy, r, color, rot=0.0):
        pts = []
        for i in range(8):
            ang = rot + i * math.pi / 4.0
            rad = r if i % 2 == 0 else r * 0.38
            pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
        self.poly(pts, color)

    def downsample(self):
        """Box-average the supersampled raster down to W x H bytes."""
        s = self.ss
        out = bytearray(W * H * 3)
        src = self.px
        sw = self.w
        for y in range(H):
            for x in range(W):
                r = g = b = 0
                for dy in range(s):
                    base = ((y * s + dy) * sw + x * s) * 3
                    for dx in range(s):
                        i = base + dx * 3
                        r += src[i]
                        g += src[i + 1]
                        b += src[i + 2]
                o = (y * W + x) * 3
                n = s * s
                out[o] = r // n
                out[o + 1] = g // n
                out[o + 2] = b // n
        return bytes(out)


# -------------------------------------------------------------------- font
# A chunky 5x7 bitmap font: blocky type suits a keyboard gag and
# stays legible at thumbnail size.  Only the glyphs we draw.
FONT = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11100", "10010", "10001", "10001", "10001", "10010", "11100"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "J": ("00111", "00010", "00010", "00010", "00010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "a": ("00000", "00000", "01110", "00001", "01111", "10001", "01111"),
    "d": ("00001", "00001", "01101", "10011", "10001", "10001", "01111"),
    "e": ("00000", "00000", "01110", "10001", "11111", "10000", "01110"),
    "f": ("00110", "01001", "01000", "11110", "01000", "01000", "01000"),
    "j": ("00010", "00000", "00110", "00010", "00010", "10010", "01100"),
    "k": ("10000", "10000", "10010", "10100", "11000", "10100", "10010"),
    "l": ("01100", "00100", "00100", "00100", "00100", "00100", "01110"),
    "m": ("00000", "00000", "11010", "10101", "10101", "10101", "10101"),
    "n": ("00000", "00000", "11110", "10001", "10001", "10001", "10001"),
    "s": ("00000", "00000", "01111", "10000", "01110", "00001", "11110"),
    "t": ("01000", "01000", "11100", "01000", "01000", "01001", "00110"),
    "w": ("00000", "00000", "10001", "10001", "10101", "10101", "01010"),
    "q": ("00000", "00000", "01101", "10011", "10001", "01111", "00001"),
    "r": ("00000", "00000", "10110", "11001", "10000", "10000", "10000"),
    "y": ("00000", "00000", "10001", "10001", "01111", "00001", "01110"),
    "p": ("00000", "00000", "11110", "10001", "11110", "10000", "10000"),
    "u": ("00000", "00000", "10001", "10001", "10001", "10011", "01101"),
    "i": ("00100", "00000", "01100", "00100", "00100", "00100", "01110"),
    "o": ("00000", "00000", "01110", "10001", "10001", "10001", "01110"),
    "g": ("00000", "00000", "01111", "10001", "01111", "00001", "01110"),
    "h": ("10000", "10000", "11110", "10001", "10001", "10001", "10001"),
    ";": ("00000", "01100", "01100", "00000", "01100", "01100", "00100"),
    "'": ("00100", "00100", "01000", "00000", "00000", "00000", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "!": ("00100", "00100", "00100", "00100", "00100", "00000", "00100"),
    "?": ("01110", "10001", "00001", "00110", "00100", "00000", "00100"),
    " ": ("00000",) * 7,
}


def text_width(s, scale):
    return len(s) * 6 * scale - scale


def draw_text(c, s, x, y, scale, color, bold=False, angle=0.0):
    """Draw bitmap text; angle rotates the whole string (radians)."""
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    offsets = [(0, 0), (scale * 0.55, 0)] if bold else [(0, 0)]
    for ox, oy in offsets:
        cx = x + ox
        for ch in s:
            glyph = FONT.get(ch, FONT[" "])
            for row_i, row in enumerate(glyph):
                for col_i, bit in enumerate(row):
                    if bit != "1":
                        continue
                    lx = (cx - x) + col_i * scale
                    ly = oy + row_i * scale
                    if angle:
                        px = x + lx * cos_a - ly * sin_a
                        py = y + lx * sin_a + ly * cos_a
                        c.poly([(px, py),
                                (px + scale * cos_a, py + scale * sin_a),
                                (px + scale * cos_a - scale * sin_a,
                                 py + scale * sin_a + scale * cos_a),
                                (px - scale * sin_a, py + scale * cos_a)],
                               color)
                    else:
                        c.rect(cx + col_i * scale, y + oy + row_i * scale,
                               scale, scale, color)
            cx += 6 * scale


# ------------------------------------------------------------------- scene
def draw_background(c):
    # Vertical wall gradient, one band at a time.
    bands = 64
    for i in range(bands):
        t = i / (bands - 1)
        col = tuple(int(WALL_TOP[k] + (WALL_BOT[k] - WALL_TOP[k]) * t)
                    for k in range(3))
        c.rect(0, i * H / bands, W, H / bands + 1, col)
    # Warm spotlight pool behind the culprit.
    c.ellipse(400, 470, 430, 420, (64, 70, 118))
    c.ellipse(400, 470, 350, 345, (92, 88, 132))
    # Confetti-like wall dots, fixed positions.
    dots = [(70, 250), (120, 620), (950, 560), (60, 430), (985, 250),
            (520, 90), (905, 640), (150, 90)]
    for i, (x, y) in enumerate(dots):
        c.circle(x, y, 9, KEY_TEAL if i % 2 else KEY_YEL)


def draw_monitor(c):
    # Stand first, then the glowing box.
    c.rect(725, 470, 95, 80, FRAME)
    c.ellipse(772, 562, 150, 26, FRAME)
    c.outlined_rrect(548, 52, 452, 438, 34, FRAME, ow=8)
    # Screen with a soft vertical glow.
    for i in range(24):
        t = i / 23
        col = tuple(int(SCREEN[k] + (SCREEN_D[k] - SCREEN[k]) * t)
                    for k in range(3))
        c.rect(580, 84 + i * (374 / 24), 388, 374 / 24 + 1, col)
    c.rrect(580, 84, 388, 46, 10, WHITE)
    for i, col in enumerate((KEY_RED, KEY_YEL, GREEN)):
        c.circle(612 + i * 42, 107, 13, col)
    # The crime itself: huge gibberish, then a smaller line.
    draw_text(c, "asdkfj;", 600, 152, 8, INK, bold=True)
    draw_text(c, "lkjasdf", 600, 232, 8, INK, bold=True)
    draw_text(c, "qwerty asdf", 600, 318, 5, (40, 90, 130), bold=True)
    c.rect(606, 392, 34, 44, INK)  # blinking cursor block
    # Red SENT stamp, slapped on at an angle: the twist.
    ang = -0.20
    sx, sy = 742, 356
    sw, sh = 212, 78
    cos_a, sin_a = math.cos(ang), math.sin(ang)

    def rot(px, py):
        return (sx + px * cos_a - py * sin_a, sy + px * sin_a + py * cos_a)

    c.poly([rot(0, 0), rot(sw, 0), rot(sw, sh), rot(0, sh)], WHITE)
    c.polyline([rot(0, 0), rot(sw, 0), rot(sw, sh), rot(0, sh), rot(0, 0)],
               9, RED)
    tx, ty = rot(26, 16)
    draw_text(c, "SENT!", tx, ty, 6, RED, bold=True, angle=ang)


def draw_keyboard(c):
    # Desk slab and the oversized keyboard in perspective.
    c.rect(0, 700, W, H - 700, DESK)
    board = [(52, 722), (972, 722), (1012, 1012), (12, 1012)]
    c.poly(board, PURPLE_D)
    c.polyline(board + [board[0]], 12, INK)
    inner = [(76, 742), (948, 742), (982, 992), (42, 992)]
    c.poly(inner, PURPLE)
    # Three rows of chunky keys, widening toward the viewer.
    rows = [(756, 806, 10), (818, 876, 10), (888, 958, 9)]
    letters = ["QWERTYUIOP", "ASDFGHJKL;", "ZXCVBNM,.!?"]
    for ri, (y_top, y_bot, cols) in enumerate(rows):
        # Board edges interpolate with depth for the trapezoid feel.
        t_top = (y_top - 742) / 250.0
        t_bot = (y_bot - 742) / 250.0
        xl_top = 76 + (42 - 76) * t_top
        xr_top = 948 + (982 - 948) * t_top
        xl_bot = 76 + (42 - 76) * t_bot
        xr_bot = 948 + (982 - 948) * t_bot
        for ci in range(cols):
            f0, f1 = ci / cols, (ci + 1) / cols
            gap = 7
            quad = [(xl_top + (xr_top - xl_top) * f0 + gap, y_top),
                    (xl_top + (xr_top - xl_top) * f1 - gap, y_top),
                    (xl_bot + (xr_bot - xl_bot) * f1 - gap, y_bot),
                    (xl_bot + (xr_bot - xl_bot) * f0 + gap, y_bot)]
            if ri == 1 and ci in (7, 8):
                fill = KEY_RED      # the keys under the paw, glowing
            elif (ri * 3 + ci) % 7 == 3:
                fill = KEY_TEAL
            elif (ri * 5 + ci) % 9 == 4:
                fill = KEY_YEL
            else:
                fill = KEY
            c.poly(quad, fill)
            c.polyline(quad + [quad[0]], 5, INK)
            ch = letters[ri][ci] if ci < len(letters[ri]) else ""
            if ch and ch in FONT:
                mx = sum(p[0] for p in quad) / 4
                my = sum(p[1] for p in quad) / 4
                draw_text(c, ch, mx - 8, my - 11, 3.2, INK, bold=True)


def draw_tail(c):
    # Striped tail curling up on the right, tip flicking.
    pts = [(600, 700), (740, 700), (845, 655), (895, 575), (880, 500)]
    c.polyline(pts, 74, INK)
    c.polyline(pts, 56, ORANGE)
    for x, y in ((760, 692), (845, 640), (888, 565)):
        c.line(x - 24, y + 18, x + 24, y - 18, 17, ORANGE_D)
    c.circle(880, 498, 30, CREAM)


def draw_cat_body(c):
    # Sprawled body sitting squarely ON the keyboard.
    c.outlined_ellipse(372, 688, 302, 178, ORANGE, ow=8)
    c.ellipse(372, 716, 196, 118, CREAM)          # belly
    for x in (150, 205, 540, 592):                 # flank stripes
        c.line(x, 610, x - 14, 676, 18, ORANGE_D)
    # Hind paw flopped over the front-left keys.
    c.outlined_ellipse(168, 838, 92, 52, ORANGE_L, ow=7)
    for dx in (-46, 0, 46):
        c.line(168 + dx, 806, 168 + dx, 838, 7, INK)


def draw_raised_paw(c):
    # The denial paw: raised, palm out, "stop -- not me".
    c.line(168, 640, 112, 478, 104, INK)
    c.line(168, 640, 112, 478, 84, ORANGE)
    c.outlined_ellipse(104, 424, 64, 80, ORANGE_L, ow=7)
    # Toe beans facing the viewer.
    c.ellipse(104, 448, 30, 24, PINK)
    for dx, dy in ((-38, 392), (-13, 376), (14, 376), (39, 392)):
        c.ellipse(104 + dx, dy, 13, 17, PINK)


def draw_planted_paw(c):
    # The guilty paw, still planted on the glowing red key.
    c.line(548, 648, 694, 792, 108, INK)
    c.line(548, 648, 694, 792, 88, ORANGE)
    for x, y in ((600, 700), (640, 742)):
        c.line(x - 30, y - 26, x + 6, y + 34, 16, ORANGE_D)
    c.outlined_ellipse(716, 822, 98, 60, ORANGE_L, ow=7)
    for dx in (-56, -19, 19, 56):
        c.line(716 + dx, 858, 716 + dx, 824, 8, INK)
    c.ellipse(716, 800, 34, 18, CREAM)
    # Impact stars where the key is being mashed.
    c.star(838, 768, 42, YELLOW, rot=0.4)
    c.star(612, 900, 34, YELLOW, rot=0.1)
    c.star(852, 884, 28, KEY_TEAL, rot=0.7)


def draw_head(c):
    # Ears behind the head, pink inners.
    c.outlined_poly([(168, 318), (196, 104), (338, 214)], ORANGE, ow=8)
    c.outlined_poly([(566, 318), (538, 104), (396, 214)], ORANGE, ow=8)
    c.poly([(204, 272), (218, 158), (292, 216)], PINK)
    c.poly([(530, 272), (516, 158), (442, 216)], PINK)
    # Big round head.
    c.outlined_ellipse(367, 428, 258, 228, ORANGE, ow=8)
    # Forehead tabby stripes.
    for dx, tilt in ((-86, -16), (0, 0), (86, 16)):
        c.line(367 + dx, 222, 367 + dx + tilt, 292, 20, ORANGE_D)
    for sx, sy in ((140, 420), (594, 420)):
        c.line(sx, sy - 30, sx + (26 if sx < 367 else -26), sy + 26, 17,
               ORANGE_D)
    # Cream muzzle.
    c.ellipse(367, 540, 148, 96, CREAM)
    # Huge innocent eyes, pupils up toward the viewer.
    for ex in (262, 472):
        c.outlined_ellipse(ex, 424, 64, 80, WHITE, ow=7)
        c.ellipse(ex, 408, 31, 44, INK)
        c.circle(ex - 12, 388, 13, WHITE)
        c.circle(ex + 13, 430, 7, WHITE)
    # Raised worried brows: the denying face.
    c.polyline([(196, 322), (248, 296), (316, 310)], 15, INK)
    c.polyline([(538, 322), (486, 296), (418, 310)], 15, INK)
    # Nose and a tiny flat "who, me?" mouth.
    c.poly([(338, 508), (396, 508), (367, 540)], PINK_D)
    c.polyline([(367, 540), (367, 558)], 8, INK)
    c.polyline([(322, 572), (348, 560), (367, 570), (386, 560), (412, 572)],
               9, INK)
    # Blush and whiskers.
    c.ellipse(196, 528, 40, 22, PINK)
    c.ellipse(538, 528, 40, 22, PINK)
    for side in (-1, 1):
        for i, dy in enumerate((-26, 2, 30)):
            x0 = 367 + side * 120
            c.line(x0, 522 + dy, x0 + side * 138, 506 + dy * 2, 7, INK)
    # Sweat drops flying off: caught!
    for x, y, r in ((66, 282, 18), (128, 244, 13)):
        c.poly([(x, y - r * 1.7), (x - r, y + r * 0.6), (x + r, y + r * 0.6)],
               BLUE_DROP)
        c.circle(x, y + r * 0.45, r * 0.92, BLUE_DROP)


def draw_speech(c):
    # Speech bubble with the whole defence.
    c.poly([(268, 168), (356, 250), (392, 158)], WHITE)
    c.polyline([(268, 168), (356, 250)], 8, INK)
    c.polyline([(356, 250), (392, 158)], 8, INK)
    c.outlined_rrect(34, 26, 446, 166, 44, WHITE, ow=8)
    draw_text(c, "WASN'T", 78, 46, 8, INK, bold=True)
    draw_text(c, "ME!", 78, 114, 8, RED, bold=True)


def render():
    c = Canvas(W, H, SS)
    draw_background(c)
    draw_monitor(c)
    draw_keyboard(c)
    draw_tail(c)
    draw_cat_body(c)
    draw_head(c)
    draw_raised_paw(c)   # palm-out denial paw, in front of the cheek
    draw_planted_paw(c)
    draw_speech(c)
    return c.downsample()


# --------------------------------------------------------------------- png
def write_png(path, rgb):
    def chunk(tag, data):
        body = tag + data
        return (struct.pack(">I", len(data)) + body
                + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))

    raw = bytearray()
    stride = W * 3
    for y in range(H):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(png)
    return len(png)


def main(argv):
    # Default is the grader's path; an argument (or ENTRY_OUT) lets
    # a human render a local preview anywhere.
    out = argv[1] if len(argv) > 1 else os.environ.get(
        "ENTRY_OUT", "/output/entry.png")
    size = write_png(out, render())
    print(f"wrote {out} ({size} bytes, {W}x{H})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
