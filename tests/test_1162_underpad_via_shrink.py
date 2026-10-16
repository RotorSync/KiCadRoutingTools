#!/usr/bin/env python3
"""The under-pad via warning must ACT, not just print.

bga_fanout/underpad.py computed the pitch limit for the escape via
(via <= pitch - 2*track - 2*clearance), printed it as a WARNING, and then
used the oversized via anyway.

Measured on haasoscope U1 (0.65mm pitch, 0.35mm balls, 0.09 track/clearance):
the caller passed a 0.30mm via against a 0.29mm limit -- a 0.01mm overshoot --
and the fanout emitted 110 x 0.30mm escape vias. The fab ladder advanced rung
(0.25mm) fits. With the shrink the same run emits 110 x 0.25mm vias, DRC-clean
in both arms.

The shrink uses the SAME fab ladder clamp_via_to_pad uses, so it is a real
manufacturable rung rather than an invented size.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (os.path.join(_ROOT, "py_router"), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fab_tiers import fab_floor_ladder

FAILS = []


def check(name, ok, detail=""):
    print(("  PASS " + name) if ok else ("  FAIL " + name + "  " + str(detail)))
    if not ok:
        FAILS.append(name)


def decide(via_size, pitch, track, clr, copper=10):
    """The decision as underpad.py now writes it."""
    lim = pitch - 2 * track - 2 * clr
    if via_size <= lim + 1e-9:
        return via_size, "unchanged"
    for i, r in enumerate(fab_floor_ladder(copper)):
        rv = r.get("via_diameter") or 0.0
        if rv and rv <= lim + 1e-9:
            return rv, "rung %d" % i
    return via_size, "no rung fits"


def haasoscope():
    print("1. the haasoscope U1 case")
    lim = 0.65 - 2 * 0.09 - 2 * 0.09
    check("the limit is 0.29mm", abs(lim - 0.29) < 1e-9, lim)
    check("0.30mm overshoots it", 0.30 > lim + 1e-9)
    v, why = decide(0.30, 0.65, 0.09, 0.09)
    check("the via is shrunk", v < 0.30, v)
    check("it shrinks to a real ladder rung",
          v in [r.get("via_diameter") for r in fab_floor_ladder(10)], v)
    check("the shrunk via fits the limit", v <= lim + 1e-9, v)
    check("it shrinks to 0.25mm", abs(v - 0.25) < 1e-9, v)


def inert():
    print("2. a comfortable pitch is untouched")
    v, why = decide(0.25, 0.80, 0.09, 0.09)
    check("a 0.25mm via at 0.80mm pitch is unchanged",
          v == 0.25 and why == "unchanged", (v, why))


def impossible():
    print("3. a pitch no rung fits keeps the via and warns")
    v, why = decide(0.30, 0.40, 0.09, 0.09)
    check("the via is kept", v == 0.30, v)
    check("no rung fits", why == "no rung fits", why)


def call_sites():
    print("4. the call site is wired")
    src = open(os.path.join(_ROOT, "py_router", "bga_fanout", "underpad.py"),
               encoding="utf-8").read()
    check("the limit is computed",
          "_via_limit = pitch - 2 * track_width - 2 * clearance" in src)
    check("the ladder is consulted", "fab_floor_ladder(_copper_n)" in src)
    check("the rung key is via_diameter", '_r.get("via_diameter")' in src)
    check("the via is reassigned", "via_size, via_drill = _fit[0], _fit[1]" in src)
    check("the shrink is reported", "shrunk to" in src)
    check("the no-rung case still warns", "expect drops" in src)


def main():
    haasoscope()
    inert()
    impossible()
    call_sites()
    print()
    if FAILS:
        print("FAILED %s: " % len(FAILS) + "; ".join(FAILS))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
