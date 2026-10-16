#!/usr/bin/env python3
"""#1161: the web test sees oval pads.

Ported from upstream 2682c7fe (the _pad_web_polygon half). _pad_web_polygon
eroded a pad's box by its half short axis, which left EVERY oval EMPTY:

    shp = box(...); shp = shp.buffer(-r).buffer(r)

For an oval, r IS the half short axis, so buffer(-r) collapses the box to
nothing and buffer(+r) grows a point back -- the pad's real shape is gone. So
terminal_web_neck_exact judged pin-header joints with the pad left out: a
phantom narrow-pad-joint at ecc83 P1.2, and a missed neck at an oval rim.

Rounded shapes are now built OUTWARD from their core: an oval is the segment
between its foci (a point when the axes are equal) grown by half its short
axis, and a roundrect is its box shrunk by the corner radius and grown back.
The roundrect radius is KiCad's -- rratio x the FULL short side, not the half
of it, as check_pads has it.
"""
import math
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (os.path.join(_ROOT, "py_router"), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from kicad_parser import Pad
from pcb_modification import _pad_web_polygon

FAILS = []


def check(name, ok, detail=""):
    print(("  PASS " + name) if ok else ("  FAIL " + name + "  " + str(detail)))
    if not ok:
        FAILS.append(name)


def mk(sx, sy, shape, rr=0.25, rot=0.0):
    return Pad("P1", "1", 0.0, 0.0, 0.0, 0.0, sx, sy, shape, ["F.Cu"], 1, "N",
               roundrect_rratio=rr, rect_rotation=rot)


def ovals():
    print("1. an oval is its real shape, not an empty polygon")
    for sx, sy in ((1.6, 1.6), (1.6, 0.8), (0.8, 1.6)):
        g = _pad_web_polygon(mk(sx, sy, "oval"))
        check("oval %.1fx%.1f is not empty" % (sx, sy), not g.is_empty,
              "area=%.6f" % g.area)
    # A 1.6x1.6 oval is a CIRCLE of r=0.8.
    g = _pad_web_polygon(mk(1.6, 1.6, "oval"))
    want = math.pi * 0.8 ** 1
    want = math.pi * 0.8 * 0.8
    check("a square oval has a circle's area", abs(g.area - want) / want < 0.01,
          "%.4f vs %.4f" % (g.area, want))
    # A 1.6x0.8 oval is a STADIUM: a 0.8x0.8 box plus two half-discs of r=0.4.
    g = _pad_web_polygon(mk(1.6, 0.8, "oval"))
    want = 0.8 * 0.8 + math.pi * 0.4 * 0.4
    check("an elongated oval has a stadium's area",
          abs(g.area - want) / want < 0.01, "%.4f vs %.4f" % (g.area, want))


def roundrects():
    print("2. a roundrect radius is KiCad's (rratio x the FULL short side)")
    # rratio 0.25 on a 1.6 short side -> r = 0.4, not 0.2.
    g = _pad_web_polygon(mk(1.6, 1.6, "roundrect", rr=0.25))
    want = 1.6 * 1.6 - (4 - math.pi) * 0.4 * 0.4
    check("rratio 0.25 gives r=0.4", abs(g.area - want) / want < 0.01,
          "%.4f vs %.4f" % (g.area, want))
    # rratio 0 falls back to 0.25 -- the  idiom: KiCad never writes
    # 0.0 for a roundrect, so 0 means "unset", not "square corners".
    g = _pad_web_polygon(mk(1.6, 1.6, "roundrect", rr=0.0))
    want = 1.6 * 1.6 - (4 - math.pi) * 0.4 * 0.4
    check("rratio 0 falls back to 0.25", abs(g.area - want) / want < 0.01,
          "%.4f vs %.4f" % (g.area, want))
    # A full-radius roundrect is a circle.
    g = _pad_web_polygon(mk(1.6, 1.6, "roundrect", rr=0.5))
    want = math.pi * 0.8 * 0.8
    check("rratio 0.5 is a circle", abs(g.rect if False else g.area - want) / want < 0.01,
          "%.4f vs %.4f" % (g.area, want))


def unchanged():
    print("3. the shapes that already worked are unchanged")
    g = _pad_web_polygon(mk(1.6, 1.6, "rect"))
    check("a rect is its box", abs(g.area - 2.56) < 1e-6, g.area)
    g = _pad_web_polygon(mk(1.6, 1.6, "circle"))
    want = math.pi * 0.8 * 0.8
    check("a circle is a disc", abs(g.area - want) / want < 0.01, g.area)
    check("an NPTH pad has no copper polygon",
          _pad_web_polygon(Pad("P1", "1", 0, 0, 0.0, 0.0, 1.6, 1.6, "circle",
                               ["F.Cu"], 1, "N", pad_type="np_thru_hole")) is None)
    check("a zero-size pad has no polygon",
          _pad_web_polygon(mk(0.0, 1.6, "rect")) is None)


def rotation():
    print("4. rotation is applied about the pad centre")
    g0 = _pad_web_polygon(mk(1.6, 0.8, "oval"))
    g90 = _pad_web_polygon(mk(1.6, 0.8, "oval", rot=90.0))
    check("a rotated oval keeps its area", abs(g0.area - g90.area) < 1e-6,
          "%.6f vs %.6f" % (g0.area, g90.area))
    check("a rotated oval is taller than wide",
          g90.bounds[3] - g90.bounds[1] > g90.bounds[2] - g90.bounds[0],
          g90.bounds)


def call_sites():
    print("5. the test file delegates instead of carrying a copy")
    src = open(os.path.join(_ROOT, "tests", "stress",
                            "classify_connection_width.py"),
               encoding="utf-8").read()
    check("it imports the router's model",
          "from pcb_modification import _pad_web_polygon" in src)
    check("it no longer erodes a box", "buffer(-r)" not in src)
    check("it no longer builds its own box",
          "box(pad.global_x - w" not in src)


def main():
    ovals()
    roundrects()
    unchanged()
    rotation()
    call_sites()
    print()
    if FAILS:
        print("FAILED %d: " % len(FAILS) + "; ".join(FAILS))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
