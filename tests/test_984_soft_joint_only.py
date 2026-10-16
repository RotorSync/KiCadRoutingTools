#!/usr/bin/env python3
"""#984: two ends whose segments already meet are not a soft joint.

Ported from upstream 388ae3c7 (the detector half). check_drc's soft joint is
defined as a dangling end that reaches the rest of the net ONLY by
cap-overlapping another. The detectors stated that "ONLY" and never tested it,
so two stubs fanning out of ONE vertex whose free ends happen to overlap -- an
oracle strap re-tracing a region join from the join's own vertex, sonde_xilinx
GND -- read as a near-open when nothing hangs on the overlap.

strict_joint_roots joins segments only where they EXACTLY meet: a shared vertex
on one layer, or a vertex on the centre of a same-net via spanning that layer
with copper, or of a pad carrying copper there. Cap overlap is deliberately NOT
a joint.
"""
import os
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (os.path.join(_ROOT, "py_router"), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from check_drc import run_drc
from connectivity import strict_joint_roots
from kicad_parser import Segment

FAILS = []


def check(name, ok, detail=""):
    print(("  PASS " + name) if ok else ("  FAIL " + name + "  " + str(detail)))
    if not ok:
        FAILS.append(name)


def seg(x1, y1, x2, y2, layer="F.Cu", net=1):
    return Segment(x1, y1, x2, y2, 0.25, layer, net, "u")


def roots():
    print("1. strict_joint_roots joins only EXACT meetings")
    a, b = seg(0, 0, 1.0, 0.0), seg(0, 0, 1.0, 0.2)
    r = strict_joint_roots([a, b])
    check("a shared vertex IS a joint", r[id(a)] == r[id(b)])
    c, d = seg(0, 0, 1.0, 0.0), seg(1.1, 0.0, 2.0, 0.0)
    r2 = strict_joint_roots([c, d])
    check("cap overlap is NOT a joint", r2[id(c)] != r2[id(d)])
    e, f = seg(0, 0, 1.0, 0.0, "F.Cu"), seg(0, 0, 1.0, 1.0, "B.Cu")
    r3 = strict_joint_roots([e, f])
    check("a shared vertex on another layer is NOT a joint",
          r3[id(e)] != r3[id(f)])
    check("every segment gets a root", len(r) == 2 and len(r3) == 2)


_TPL = """(kicad_pcb (version 20221018) (generator pcbnew)
  (general (thickness 1.6))
  (paper "A4")
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
  (setup (pad_to_mask_clearance 0))
  (net 0 "")
  (net 1 "/N")
  (gr_line (start 0 0) (end 10 0) (layer "Edge.Cuts") (width 0.1))
  (gr_line (start 10 0) (end 10 10) (layer "Edge.Cuts) (width 0.1))
  (gr_line (start 10 10) (end 0 10) (layer "Edge.Cuts") (width 0.1))
  (gr_line (start 0 10) (end 0 0) (layer "Edge.Cuts") (width 0.1))
  (segment (start {x1} {y1}) (end {x2} {y2}) (width 0.25) (layer "F.Cu") (net 1))
  (segment (start {x3} {y3}) (end {x4} {y4}) (width 0.25) (layer "F.Cu") (net 1))
)"""


def _soft_joints(s1, s2):
    body = _TPL.format(x1=s1[0], y1=s1[1], x2=s1[2], y2=s1[3],
                       x3=s2[0], y3=s2[1], x4=s2[2], y4=s2[3])
    f = tempfile.NamedTemporaryFile("w", suffix=".kicad_pcb", delete=False)
    f.write(body)
    f.close()
    try:
        v = run_drc(f.name, clearance=0.2, quiet=True)
    finally:
        os.unlink(f.name)
    return [x for x in v if x["type"] == "segment-endpoint-gap"]


def detector():
    print("2. the detector applies the ONLY test")
    # Two stubs from ONE vertex; their free ends overlap within the cap.
    n = len(_soft_joints((5, 5, 6, 5), (5, 5, 6, 5.2)))
    check("stubs from one vertex are NOT a soft joint", n == 0, "found %d" % n)
    # Two SEPARATE stubs whose free ends overlap: a real near-open.
    n = len(_soft_joints((2, 5, 3, 5), (3.1, 5, 4, 5)))
    check("separate stubs with overlapping ends ARE a soft joint", n == 1,
          "found %d" % n)


def weird_mirror():
    print("2b. check_weird mirrors the ONLY test")
    from check_weird import _check_soft_joints
    def seg(x1, y1, x2, y2):
        return Segment(x1, y1, x2, y2, 0.25, "F.Cu", 1, "u")
    f = []
    _check_soft_joints(1, "/N", [seg(5, 5, 6, 5), seg(5, 5, 6, 5.2)], [], [], f,
                       copper_layers=["F.Cu", "B.Cu"])
    n = len([x for x in f if x.get("category") == "soft-joint"])
    check("check_weird: stubs from one vertex are NOT a soft joint", n == 0,
          "found %d" % n)
    f2 = []
    _check_soft_joints(1, "/N", [seg(2, 5, 3, 5), seg(3.1, 5, 4, 5)], [], [], f2,
                       copper_layers=["F.Cu", "B.Cu"])
    n2 = len([x for x in f2 if x.get("category") == "soft-joint"])
    check("check_weird: separate stubs ARE a soft joint", n2 == 1,
          "found %d" % n2)


def call_sites():
    print("3. the call sites are wired")
    src = open(os.path.join(_ROOT, "py_router", "check_drc.py"),
               encoding="utf-8").read()
    check("check_drc imports strict_joint_roots",
          "strict_joint_roots," in src)
    check("the ONLY test gates the trigger",
          "and not _joined_elsewhere(net_id, oi, oj):" in src)
    check("the roots are keyed by id()", "r.get(id(oa)) == r.get(id(ob))" in src)
    check("the dangle entry carries its segment",
          "getattr(s, 'graphic', False), s))" in src)
    conn = open(os.path.join(_ROOT, "py_router", "connectivity.py"),
                encoding="utf-8").read()
    check("connectivity defines strict_joint_roots",
          "def strict_joint_roots(" in conn)
    cw = open(os.path.join(_ROOT, "py_router", "check_weird.py"),
              encoding="utf-8").read()
    check("check_weird mirrors the ONLY test",
          "and not joined_elsewhere(oi, oj):" in cw)
    check("check_weird keys the roots by id()",
          "roots[0].get(id(oa)) == roots[0].get(id(ob))" in cw)


def main():
    roots()
    detector()
    weird_mirror()
    call_sites()
    print()
    if FAILS:
        print("FAILED %d: " % len(FAILS) + "; ".join(FAILS))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
