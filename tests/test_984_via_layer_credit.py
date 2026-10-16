#!/usr/bin/env python3
"""#984 (via credit): a blind via anchors no end on a layer it does not span.

Ported from upstream 388ae3c7. check_weird's dangle scan credited EVERY
same-net via with anchoring an end on ANY layer. A blind F.Cu/In1.Cu via
therefore anchored a B.Cu end, which is how a dangling via hides from the scan.

The soft-joint finding used to MASK this: two stubs out of one vertex read as a
soft joint, so the dangle check deferred to that more specific category and
never reached the via credit. #984 stopped calling those a soft joint, which
exposed the layer-blind credit underneath.

The filter must be PER LAYER, not "spans any copper layer": a blind via spans
SOME layer, so a one-shot filter keeps it in the list for every layer and the
B.Cu credit survives.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (os.path.join(_ROOT, "py_router"), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from connectivity import via_copper_layers
from kicad_parser import Via

FAILS = []


def check(name, ok, detail=""):
    print(("  PASS " + name) if ok else ("  FAIL " + name + "  " + str(detail)))
    if not ok:
        FAILS.append(name)


COPPER = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]


def mk(x, y, layers):
    return Via(x, y, 0.45, 0.2, list(layers), 1, "u")


def credit(vias, layer):
    """The filter as check_weird now writes it."""
    return [v for v in vias
            if layer in via_copper_layers(v, COPPER or None)]


def blind():
    print("1. a blind via anchors only the layers it spans")
    v = mk(0, 0, ["F.Cu", "In1.Cu"])
    check("F.Cu is credited", len(credit([v], "F.Cu")) == 1)
    check("In1.Cu is credited", len(credit([v], "In1.Cu")) == 1)
    check("In2.Cu is NOT credited", len(credit([v], "In2.Cu")) == 0)
    check("B.Cu is NOT credited", len(credit([v], "B.Cu")) == 0)


def through():
    print("2. a through via anchors every copper layer")
    v = mk(0, 0, ["F.Cu", "B.Cu"])
    for L in COPPER:
        check("%s is credited" % L, len(credit([v], L)) == 1)


def one_shot_is_wrong():
    print("3. the one-shot filter is NOT equivalent")
    v = mk(0, 0, ["F.Cu", "In1.Cu"])
    # "spans ANY copper layer" -- the form this port replaced.
    one_shot = [x for x in [v] if via_copper_layers(x, COPPER)]
    check("the one-shot filter keeps the blind via", len(one_shot) == 1)
    check("...so it would credit it on B.Cu too",
          len(one_shot) == 1 and len(credit([v], "B.Cu")) == 0)


def call_sites():
    print("4. the call sites are wired")
    src = open(os.path.join(_ROOT, "py_router", "check_weird.py"),
               encoding="utf-8").read()
    check("via_copper_layers is imported", "via_copper_layers)" in src)
    check("the per-layer memo exists", "def via_pts_on(layer):" in src)
    check("the memo filters on THIS layer",
          "if layer in via_copper_layers(v, copper_layers or None)]" in src)
    check("_point_anchored uses the memo",
          "via_pts_on(s.layer), pad_pts," in src)
    check("the mid-body scan uses the memo",
          "for vx, vy, vsize in via_pts_on(s.layer):" in src)
    check("no bare via_pts list survives",
          "for vx, vy, vsize in via_pts:" not in src)


def main():
    blind()
    through()
    one_shot_is_wrong()
    call_sites()
    print()
    if FAILS:
        print("FAILED %d: " % len(FAILS) + "; ".join(FAILS))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
