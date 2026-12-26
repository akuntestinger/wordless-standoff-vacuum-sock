#!/usr/bin/env python3
"""Wordless Standoff: a round robot vacuum in a cowboy hat faces down one
stubborn sock on a living-room carpet, western-duel style. No words anywhere.

Pure Python standard library: the scene is rasterised procedurally at 2x
supersampling, box-downscaled to 1024x1024, and written as a PNG with a
hand-rolled encoder (zlib + struct).
"""

import math
import os
import struct
import sys
import zlib

SS = 2                 # supersampling factor
W = H = 1024 * SS      # internal canvas; output is 1024x1024
FB = bytearray(W * H * 3)


def S(v):
    """Scale a design-space (1024) coordinate to the supersampled canvas."""
    return v * SS


# --------------------------------------------------------------------------
# Raster helpers (all coordinates in 1024 design space)
# --------------------------------------------------------------------------

def _blend_span(y, x0, x1, color, alpha):
    """Fill pixels [x0, x1] on canvas row y with color at alpha 0..255."""
    if y < 0 or y >= H:
        return
    x0 = max(0, x0)
    x1 = min(W - 1, x1)
    if x1 < x0:
        return
    r, g, b = color
    base = y * W * 3
    if alpha >= 255:
        FB[base + x0 * 3: base + (x1 + 1) * 3] = bytes((r, g, b)) * (x1 - x0 + 1)
    else:
        ia = 255 - alpha
        for x in range(x0, x1 + 1):
            i = base + x * 3
            FB[i] = (r * alpha + FB[i] * ia) // 255
            FB[i + 1] = (g * alpha + FB[i + 1] * ia) // 255
            FB[i + 2] = (b * alpha + FB[i + 2] * ia) // 255


def rect(x0, y0, x1, y1, color, alpha=255):
    for y in range(int(S(y0)), int(S(y1)) + 1):
        _blend_span(y, int(S(x0)), int(S(x1)), color, alpha)


def vgrad(x0, y0, x1, y1, top, bottom):
    """Vertical gradient rectangle."""
    ya, yb = int(S(y0)), int(S(y1))
    span = max(1, yb - ya)
    for y in range(ya, yb + 1):
        t = (y - ya) / span
        c = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        _blend_span(y, int(S(x0)), int(S(x1)), c, 255)


def ellipse(cx, cy, rx, ry, color, alpha=255, angle=0.0):
    """Filled ellipse, optionally rotated by angle (radians)."""
    cx, cy, rx, ry = S(cx), S(cy), S(rx), S(ry)
    if angle == 0.0:
        for y in range(int(cy - ry), int(cy + ry) + 1):
            t = (y - cy) / ry
            if abs(t) > 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            _blend_span(y, int(cx - dx), int(cx + dx), color, alpha)
        return
    ca, sa = math.cos(angle), math.sin(angle)
    ext = math.sqrt((rx * ca) ** 2 + (ry * sa) ** 2)
    exty = math.sqrt((rx * sa) ** 2 + (ry * ca) ** 2)
    for y in range(int(cy - exty), int(cy + exty) + 1):
        # solve the rotated-ellipse quadratic for this row's x-interval
        dy = y - cy
        # point (dx, dy); u = dx*ca + dy*sa, v = -dx*sa + dy*ca
        # (u/rx)^2 + (v/ry)^2 = 1  ->  A dx^2 + B dx + C = 0
        A = (ca / rx) ** 2 + (sa / ry) ** 2
        B = 2 * dy * sa * ca * (1 / rx ** 2 - 1 / ry ** 2)
        C = (dy * sa / rx) ** 2 + (dy * ca / ry) ** 2 - 1
        disc = B * B - 4 * A * C
        if disc < 0:
            continue
        root = math.sqrt(disc)
        _blend_span(y, int(cx + (-B - root) / (2 * A)),
                    int(cx + (-B + root) / (2 * A)), color, alpha)


def circle(cx, cy, r, color, alpha=255):
    ellipse(cx, cy, r, r, color, alpha)


def ring(cx, cy, rx, ry, width, color, alpha=255, angle=0.0,
         a0=0.0, a1=2 * math.pi):
    """Ellipse outline (full or arc a0..a1) drawn as stamped discs."""
    steps = max(24, int(max(rx, ry) * abs(a1 - a0) * 1.6))
    ca, sa = math.cos(angle), math.sin(angle)
    for i in range(steps + 1):
        t = a0 + (a1 - a0) * i / steps
        ex, ey = rx * math.cos(t), ry * math.sin(t)
        circle(cx + ex * ca - ey * sa, cy + ex * sa + ey * ca,
               width / 2, color, alpha)


def polygon(points, color, alpha=255):
    """Scanline-filled polygon."""
    pts = [(S(x), S(y)) for x, y in points]
    ys = [p[1] for p in pts]
    n = len(pts)
    for y in range(int(min(ys)), int(max(ys)) + 1):
        xs = []
        for i in range(n):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            if (y1 <= y < y2) or (y2 <= y < y1):
                xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            _blend_span(y, int(xs[i]), int(xs[i + 1]), color, alpha)


def line(x1, y1, x2, y2, width, color, alpha=255):
    """Thick line with round caps (stamped discs along the segment)."""
    dist = math.hypot(x2 - x1, y2 - y1)
    steps = max(2, int(dist / max(1.0, width * 0.35)))
    for i in range(steps + 1):
        t = i / steps
        circle(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, width / 2, color, alpha)


def taper_line(x1, y1, x2, y2, w1, w2, color, alpha=255):
    """Line tapering from width w1 to w2 (bristles, threads)."""
    dist = math.hypot(x2 - x1, y2 - y1)
    steps = max(2, int(dist / 2.0))
    for i in range(steps + 1):
        t = i / steps
        circle(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t,
               (w1 + (w2 - w1) * t) / 2, color, alpha)


def curve(points, width, color, alpha=255):
    """Smooth stroke through points (Catmull-Rom), round caps."""
    pts = [points[0]] + list(points) + [points[-1]]
    for i in range(len(pts) - 3):
        p0, p1, p2, p3 = pts[i:i + 4]
        steps = 24
        prev = None
        for j in range(steps + 1):
            t = j / steps
            t2, t3 = t * t, t * t * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t
                       + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                       + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t
                       + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                       + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            if prev is not None:
                line(prev[0], prev[1], x, y, width, color, alpha)
            prev = (x, y)


def rounded_rect(x0, y0, x1, y1, r, color, alpha=255):
    rect(x0 + r, y0, x1 - r, y1, color, alpha)
    rect(x0, y0 + r, x1, y1 - r, color, alpha)
    for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r),
                   (x0 + r, y1 - r), (x1 - r, y1 - r)):
        circle(cx, cy, r, color, alpha)


# --------------------------------------------------------------------------
# Palette
# --------------------------------------------------------------------------
INK = (38, 30, 26)          # warm near-black outline
WALL_TOP = (246, 226, 190)
WALL_BOT = (232, 196, 148)
WOOD = (146, 102, 66)
WOOD_D = (122, 82, 50)
CARPET = (147, 57, 44)      # rust
CARPET_D = (122, 44, 34)
CARPET_L = (168, 74, 54)
TEAL = (38, 92, 96)
CREAM = (240, 224, 192)
SUN = (255, 224, 138)
GRAPHITE = (40, 45, 54)
GRAPHITE_L = (66, 75, 90)
GRAPHITE_D = (24, 27, 34)
AMBER = (255, 176, 66)
BRISTLE = (250, 205, 84)
HAT = (128, 84, 48)
HAT_D = (102, 64, 34)
SOCK = (246, 238, 220)
SOCK_SH = (216, 200, 170)
RED = (196, 48, 42)
DUST = (206, 188, 158)


# --------------------------------------------------------------------------
# Scene
# --------------------------------------------------------------------------

def draw_room():
    vgrad(0, 0, 1024, 345, WALL_TOP, WALL_BOT)
    # high-noon window between the rivals, sun blazing through it
    for r, a in ((170, 34), (136, 44)):
        circle(512, 172, r, SUN, a)
    rounded_rect(402, 52, 622, 292, 14, HAT_D)            # frame
    vgrad(416, 66, 608, 278, (255, 240, 196), (255, 214, 140))
    circle(548, 138, 68, SUN, 90)
    circle(548, 138, 46, (255, 198, 66))                  # the sun itself
    circle(548, 138, 34, (255, 226, 130))
    line(512, 66, 512, 278, 10, HAT_D)                    # mullions
    line(416, 196, 608, 196, 10, HAT_D)
    polygon([(416, 66), (462, 66), (448, 278), (416, 278)], TEAL)   # curtains
    polygon([(608, 66), (562, 66), (576, 278), (608, 278)], TEAL)
    rect(388, 288, 636, 304, HAT_D)                       # sill
    # light shaft spilling onto the carpet arena
    polygon([(448, 270), (576, 270), (700, 790), (330, 790)], SUN, 30)
    # sofa hint, upper left (one living-room cue)
    rounded_rect(-30, 210, 196, 332, 34, (52, 104, 108))
    rounded_rect(-30, 210, 196, 272, 34, (64, 122, 126))
    line(52, 222, 52, 322, 5, (40, 84, 88))               # cushion seam
    rounded_rect(118, 246, 212, 340, 30, (44, 92, 96))    # armrest
    rect(150, 332, 168, 368, HAT_D)                       # wooden leg
    # baseboard + wooden floor strip
    rect(0, 322, 1024, 348, (196, 158, 110))
    rect(0, 322, 1024, 330, (220, 186, 138))
    vgrad(0, 348, 1024, 1024, WOOD, WOOD_D)
    for i in range(7):                                    # floorboards
        y = 400 + i * 92
        line(0, y, 1024, y, 3, (104, 68, 40), 110)


def draw_carpet():
    # trapezoid rug, slight perspective
    polygon([(96, 372), (928, 372), (1006, 1006), (18, 1006)], CARPET_D)
    polygon([(112, 388), (912, 388), (986, 988), (38, 988)], CARPET)
    polygon([(150, 424), (874, 424), (938, 950), (86, 950)], CARPET_L)
    polygon([(166, 440), (858, 440), (918, 932), (106, 932)], CARPET)
    # border diamonds along the near edge
    for i in range(9):
        cx = 150 + i * 91
        cy = 966
        polygon([(cx, cy - 17), (cx + 24, cy), (cx, cy + 17), (cx - 24, cy)],
                TEAL)
        polygon([(cx, cy - 8), (cx + 11, cy), (cx, cy + 8), (cx - 11, cy)],
                CREAM)
    for i in range(11):                                   # far border ticks
        cx = 190 + i * 64
        polygon([(cx, 404), (cx + 13, 414), (cx, 424), (cx - 13, 414)], TEAL)
    # woven texture: short strokes, denser near the bottom
    seed = 7
    for i in range(420):
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        x = 90 + seed % 844
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        y = 452 + seed % 470
        c = CARPET_L if i % 2 else CARPET_D
        line(x, y, x + 9, y + 2, 3, c, 90)
    # warm spotlight pool in the arena centre
    ellipse(512, 748, 400, 130, SUN, 17)


def draw_shadows():
    # long shadows raking away from the window, outward + toward viewer
    polygon([(170, 720), (440, 720), (380, 824), (96, 820)], (60, 26, 20), 42)
    polygon([(676, 720), (846, 720), (946, 822), (756, 826)], (60, 26, 20), 42)
    ellipse(278, 738, 216, 40, (52, 22, 18), 150)
    ellipse(764, 738, 130, 34, (52, 22, 18), 150)


def draw_vacuum():
    cx, base = 278, 732
    # dust kicked up behind (left), low
    for dx, dy, r, a in ((-196, -14, 30, 90), (-228, -30, 22, 70),
                         (-168, -38, 18, 80), (-248, -8, 15, 60)):
        circle(cx + dx, base + dy, r, DUST, a)
    # rear side brush, just peeking out from under the body
    for ang in (2.95, 3.2):
        taper_line(cx - 168, base - 10,
                   cx - 168 + 34 * math.cos(ang), base - 10 + 22 * math.sin(ang),
                   9, 4, BRISTLE)
    # wheels
    for wx in (cx - 104, cx + 108):
        circle(wx, base - 8, 27, INK)
        circle(wx, base - 8, 13, GRAPHITE_L)
        circle(wx, base - 8, 5, AMBER)
    # body: wide flat disc stack (round robot, 3/4 from above) -- flat enough
    # to read as a robot vacuum, not a tank or a UFO dome
    ellipse(cx, base - 54, 200, 70, INK)                  # outline shell
    ellipse(cx, base - 58, 192, 64, GRAPHITE)
    ellipse(cx, base - 34, 192, 46, GRAPHITE_D)           # lower skirt
    ellipse(cx, base - 58, 192, 64, GRAPHITE)             # re-lay top shell
    ellipse(cx - 8, base - 92, 156, 44, GRAPHITE_L)       # top plate
    ellipse(cx - 28, base - 102, 110, 28, (86, 98, 116))  # sheen
    ring(cx - 8, base - 92, 156, 44, 5, (18, 20, 26), 160)
    # front bumper facing the sock (right), lighter with sensor dots
    ring(cx, base - 54, 194, 66, 17, (96, 106, 122), 255, 0,
         -0.62, 0.72)
    for t in (-0.42, -0.14, 0.14, 0.42):
        circle(cx + 194 * math.cos(t), base - 54 + 66 * math.sin(t),
               6, AMBER)
    # buttons + status light on the top plate
    circle(cx - 100, base - 104, 13, GRAPHITE_D)
    ring(cx - 100, base - 104, 13, 13, 4, TEAL)
    circle(cx - 54, base - 114, 8, AMBER)
    circle(cx + 98, base - 98, 10, GRAPHITE_D)
    # sensor turret
    tx, ty = cx + 42, base - 134
    rounded_rect(tx - 56, ty - 34, tx + 56, ty + 26, 20, INK)
    rounded_rect(tx - 50, ty - 30, tx + 50, ty + 22, 17, GRAPHITE_L)
    ellipse(tx, ty - 30, 50, 15, (104, 116, 134))
    # turret eye: one narrowed lens glaring right + angry shutter brow
    ellipse(tx + 26, ty - 2, 19, 13, (16, 18, 24))
    circle(tx + 31, ty - 5, 5, AMBER)
    line(tx + 2, ty - 24, tx + 48, ty - 12, 9, INK)
    # second narrowed eye on the body front
    ellipse(cx + 140, base - 84, 15, 9, (16, 18, 24))
    circle(cx + 144, base - 86, 4, AMBER)
    line(cx + 118, base - 102, cx + 160, base - 92, 8, INK)
    # cowboy hat, tipped low over the turret
    hx, hy = tx - 6, ty - 52
    ellipse(hx, hy + 16, 108, 25, HAT_D, 255, -0.10)      # brim underside
    ellipse(hx, hy + 10, 108, 25, HAT, 255, -0.10)        # brim
    polygon([(hx - 52, hy + 8), (hx - 40, hy - 44), (hx - 12, hy - 58),
             (hx + 26, hy - 54), (hx + 46, hy - 30), (hx + 52, hy + 6)],
            HAT)
    polygon([(hx - 52, hy + 8), (hx - 48, hy - 12), (hx + 50, hy - 16),
             (hx + 52, hy + 6)], RED)                     # hat band
    curve([(hx - 38, hy - 46), (hx - 6, hy - 34), (hx + 28, hy - 48)],
          7, HAT_D)                                       # crown crease
    # THE DRAW: front side brush fanned like a gunslinger's hand,
    # hovering at its side, ready. Big enough to read at thumbnail size.
    hub = (cx + 174, base - 20)
    for ang, ln in ((-0.72, 62), (-0.28, 74), (0.18, 76), (0.66, 66)):
        ex = hub[0] + ln * math.cos(ang)
        ey = hub[1] + ln * 0.72 * math.sin(ang)
        taper_line(hub[0], hub[1], ex, ey, 15, 5, INK)
        taper_line(hub[0], hub[1], ex, ey, 10, 3, BRISTLE)
        circle(ex, ey, 6, (255, 240, 200))
    circle(hub[0], hub[1], 17, INK)
    circle(hub[0], hub[1], 12, AMBER)
    # a few dust motes hanging in the tension
    for dx, dy, r in ((210, -60, 5), (238, -96, 4), (196, -128, 3)):
        circle(cx + dx, base + dy, r, DUST, 170)


def draw_sock():
    # One stubborn sock, leaning INTO the vacuum. L-shape: cuff tube on top,
    # heel bulge, foot planted with toe pointing at its rival.
    # silhouette pass (ink), then cream pass slightly smaller
    for grow, col in ((9, INK), (0, SOCK)):
        line(740, 484, 782, 664, 112 + grow * 2, col)     # leg tube, leaning in
        circle(804, 662, 52 + grow, col)                  # heel bulge
        line(790, 688, 704, 694, 76 + grow * 2, col)      # foot, planted flat
        circle(696, 694, 38 + grow, col)                   # toe aimed at rival
    # shading down the back of the leg + under the foot
    curve([(792, 502), (816, 590), (828, 664)], 24, SOCK_SH, 200)
    curve([(706, 722), (772, 724), (828, 706)], 15, SOCK_SH, 200)
    # ribbing
    for i in range(5):
        x = 706 + i * 21
        curve([(x, 518), (x + 13, 596), (x + 22, 664)], 4, SOCK_SH, 170)
    # wrinkle creases at the ankle bend
    curve([(722, 646), (760, 660), (798, 654)], 5, SOCK_SH)
    curve([(730, 670), (764, 680), (798, 676)], 5, SOCK_SH)
    # cuff: opening + two red stripes (the sock signature)
    ellipse(736, 460, 58, 21, INK, 255, -0.16)
    ellipse(736, 458, 58, 21, SOCK, 255, -0.16)
    ellipse(736, 457, 46, 14, (96, 80, 62), 255, -0.16)
    line(682, 494, 794, 478, 15, RED)
    line(690, 524, 802, 508, 15, RED)
    # face: minimal, defiant. Two dot eyes, brows slanted down toward rival.
    circle(714, 568, 7, INK)
    circle(750, 562, 7, INK)
    line(692, 544, 724, 558, 8, INK)                      # brow diving left
    line(774, 538, 746, 550, 8, INK)
    line(718, 598, 748, 594, 6, INK)                      # flat grim mouth
    # loose thread escaping the cuff, curling like a fuse
    curve([(794, 484), (832, 466), (842, 432), (820, 416), (802, 428)],
          5, RED)
    circle(802, 428, 6, RED)
    # darned patch on the heel (stubborn = has survived things)
    rounded_rect(786, 626, 832, 668, 10, TEAL)
    for i in range(4):                                    # stitch dashes
        line(792 + i * 11, 632, 798 + i * 11, 632, 3, CREAM)
        line(792 + i * 11, 662, 798 + i * 11, 662, 3, CREAM)


def draw_tumbleweed():
    # a ball of dust and hair, drifting through the no-man's-land
    cx, cy, r = 584, 706, 31
    ellipse(cx + 6, cy + 30, 40, 11, (52, 22, 18), 130)
    circle(cx, cy, r, (168, 150, 124))
    seed = 31
    for i in range(46):
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        a = seed % 628 / 100.0
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        rr = 8 + seed % 26
        x1 = cx + rr * math.cos(a)
        y1 = cy + rr * math.sin(a) * 0.92
        a2 = a + 1.1
        x2 = cx + rr * math.cos(a2)
        y2 = cy + rr * math.sin(a2) * 0.92
        col = (122, 104, 80) if i % 2 else (196, 178, 146)
        curve([(x1, y1), ((x1 + x2) / 2, (y1 + y2) / 2 - 7), (x2, y2)],
              3.5, col)
    for dy, ln in ((-16, 44), (2, 58), (18, 40)):         # motion wisps
        line(cx - r - 12 - ln, cy + dy, cx - r - 12, cy + dy, 4, DUST, 170)


def draw_vignette():
    # whisper of corner darkening only -- never a tunnel
    for i in range(10):
        a = int(30 * (1 - i / 10))
        ring(512, 512, 736 - i * 7, 736 - i * 7, 8, (46, 26, 20), a)


def render():
    draw_room()
    draw_carpet()
    draw_shadows()
    draw_vacuum()
    draw_sock()
    draw_tumbleweed()
    draw_vignette()


# --------------------------------------------------------------------------
# Downscale + PNG output
# --------------------------------------------------------------------------

def downscale():
    """Box-downscale the 2x canvas to 1024x1024 RGB rows."""
    out = bytearray(1024 * 1024 * 3)
    stride = W * 3
    for y in range(1024):
        r0 = (2 * y) * stride
        r1 = r0 + stride
        o = y * 1024 * 3
        for x in range(1024):
            i0 = r0 + 6 * x
            i1 = r1 + 6 * x
            j = o + 3 * x
            out[j] = (FB[i0] + FB[i0 + 3] + FB[i1] + FB[i1 + 3]) >> 2
            out[j + 1] = (FB[i0 + 1] + FB[i0 + 4] + FB[i1 + 1] + FB[i1 + 4]) >> 2
            out[j + 2] = (FB[i0 + 2] + FB[i0 + 5] + FB[i1 + 2] + FB[i1 + 5]) >> 2
    return out


def write_png(path, rgb, size=1024):
    raw = bytearray()
    row = size * 3
    for y in range(size):
        raw.append(0)
        raw += rgb[y * row:(y + 1) * row]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)


def main(argv):
    if len(argv) > 1:
        out_path = argv[1]
    else:
        os.makedirs("/output", exist_ok=True)
        out_path = "/output/entry.png"
    render()
    write_png(out_path, downscale())
    os.chmod(out_path, 0o644)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
