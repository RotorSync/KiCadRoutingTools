#!/usr/bin/env python3
"""#1157: two same-net pads are one terminal only where their copper meets.

Ported from upstream a1650dab. The connectivity graph joined two pads whose
edge gap was within the caller's endpoint tolerance (0.02 in
check_net_connectivity, 0.05 in the no-copper fast path, 0.06 in the oracle's
exact_clusters and weld-anchor grouping). Those are coincidence tolerances
(#320), asked a copper question: on a placed StickHub two +5V pads 15 um apart
read as ONE terminal, so the multipoint router never planned the link KiCad
reports open.

Real pads now join only where their copper meets (exact gap <= 1e-6). A
point-like terminal (an _EndpointStub) keeps the caller's tolerance, because
for a point the question really is coincidence.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (os.path.join(_ROOT, "py_router"), _HERE):
    if _p not in sys.path:
        sys.path if False else sys.path.insert(0, _p)

from check_connected import PAD_JOIN_EPS, _pad_is_point, _pads_join
from check_drc import pad_copper_gap
from kicad_parser import Pad

FAILS = []


def check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + ("" if ok else "  " + str(detail)))
    if not ok:
        FAILS.append(name)


def mk(x, y, sx, sy, shape="rect", rr=0.0, rot=0.0):
    return Pad("U1", "1", x, y, 0.0, 0.0, sx, sy, shape, ["F.Cu"], 1, "N",
               rotation=0.0, roundrect_rratio=rr, rect_rotation=rot)


def gap():
    print("1. pad_copper_gap is EXACT, not sampled")
    a = mk(0, 0, 1.0, 1.0)
    check("identical pads -> 0", pad_copper_gap(a, mk(0, 0, 1.0, 1.0)) == 0.0)
    check("overlapping -> 0", pad_copper_gap(a, mk(0.5, 0, 1.0, 1.0)) == 0.0)
    check("one wholly inside the other -> 0",
          pad_copper_gap(a, mk(0, 0, 0.2, 0.2)) == 0.0)
    check("1.5mm centres, 1.0 wide -> 0.5",
          abs(pad_copper_gap(a, mk(1.5, 0, 1.0, 1.0)) - 0.5) < 1e-9)
    # The StickHub case: 15 um is a REAL gap, not a join.
    check("15um apart -> 0.015",
          abs(pad_copper_gap(a, mk(1.015, 0, 1.0, 1.0)) - 0.015) < 1e-9)
    check("two circles r=0.5, 2mm apart -> 1.0",
          abs(pad_copper_gap(mk(0, 0, 1.0, 1.0, "circle"),
                             mk(2.0, 0, 1.0, 1.0, "circle")) - 1.0) < 1e-9)


def join():
    print("2. _pads_join asks the copper question")
    a = mk(0, 0, 1.0, 1.0)
    check("touching pads join", _pads_join(a, mk(1.0, 0, 1.0, 1.0), 0.05))
    check("overlapping pads join", _pads_join(a, mk(0.5, 0, 1.0, 1.0), 0.05))
    # The regression this port fixes: the old tolerance join said True here.
    check("pads 15um apart do NOT join",
          not _pads_join(a, mk(1.015, 0, 1.0, 1.0), 0.05))
    check("pads 0.5mm apart do NOT join",
          not _pads_join(a, mk(1.5, 0, 1.0, 1.0), 0.05))
    check("the join epsilon is 1e-6 (float epsilon, not a tolerance)",
          abs(PAD_JOIN_EPS - 1e-6) < 1e-15, PAD_JOIN_EPS)


def points():
    print("3. a point-like terminal keeps the caller's tolerance")
    check("a real pad is not a point", not _pad_is_point(mk(0, 0, 1.0, 1.0)))

    class Stub:
        shape = None
        size_x = 0
        size_y = 0

        def __init__(self, x, y):
            self.global_x = x
            self.global_y = y

    check("a shapeless terminal IS a point", _pad_is_point(Stub(0, 0)))
    check("a zero-size terminal IS a point", _pad_is_point(mk(0, 0, 1.0, 1.0)) is False)


def call_sites():
    print("4. every join site uses _pads_join")
    for mod in ("check_connected.py", "kicad_exact_fill.py", "kicad_oracle.py"):
        src = open(os.path.join(_ROOT, "py_router", mod), encoding="utf-8").read()
        # Strip the definition and its docstring mentions; a CALL is what matters.
        # _pads_join DELEGATES to _pads_copper_touch for point-like
        # terminals, so that one call is expected; any OTHER is a site the
        # port missed.
        calls = [ln for ln in src.splitlines()
                 if "_pads_copper_touch(" in ln and "def " not in ln
                 and not ln.strip().startswith("#")
                 and "return _pads_copper_touch(pi, pj, tolerance)" not in ln]
        check("%s has no bare _pads_copper_touch call" % mod, not calls, calls)
    src = open(os.path.join(_ROOT, "py_router", "check_connected.py"),
               encoding="utf-8").read()
    check("check_connected defines _pads_join", "def _pads_join(" in src)
    check("check_connected defines PAD_JOIN_EPS", "PAD_JOIN_EPS = 1e-6" in src)
    drc = open(os.path.join(_ROOT, "py_router", "check_drc.py"),
               encoding="utf-8").read()
    check("check_drc defines pad_copper_gap", "def pad_copper_gap(" in drc)
    check("check_drc defines _pad_copper_core", "def _pad_copper_core(" in drc)


def main():
    gap()
    join()
    points()
    call_sites()
    print()
    if FAILS:
        print("FAILED %d: " % len(FAILS) + "; ".join(FAILS))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
