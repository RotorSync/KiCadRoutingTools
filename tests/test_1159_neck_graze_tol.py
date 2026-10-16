#!/usr/bin/env python3
"""#1159: a terminal exactly at its clearance is not a graze.

Ported from upstream fe9e50da. `_neck_terminal_grazes` put its 1e-4 margin in
the TRIGGER, so a terminal whose edge gap EQUALLED the class clearance necked
to 0.3998 under --escalation fab and was refused as an OVERLAP at a 0.5 mm gap
under --escalation off. The trigger now asks whether the edge gap is below the
rule by more than 1 nm (the writer's resolution); the margin stays on the neck
TARGET.

The second half is the message: a graze that only a narrower terminal could
clear is a CLEARANCE VIOLATION, not a short. Calling a 0.5 mm gap an overlap
sends the reader looking for copper that is not there.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (os.path.join(_ROOT, "py_router"), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from single_ended_routing import NECK_GRAZE_TOL, _hard_terminal_why

FAILS = []


def check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + ("" if ok else "  " + str(detail)))
    if not ok:
        FAILS.append(name)


def trigger():
    print("1. the trigger asks whether the gap is BELOW the rule")
    own_l, width = 0.2, 0.3

    def necks(d):
        return (own_l - (d - width / 2.0)) > NECK_GRAZE_TOL

    # d = 0.35 -> edge gap 0.35 - 0.15 = 0.20 == own_l: EXACTLY at the rule.
    check("a terminal EXACTLY at the rule does not neck", not necks(0.35),
          "short_by=%.6f" % (own_l - (0.35 - width / 2.0)))
    # 0.1 nm inside the rule: below the writer resolution, so still AT the rule.
    check("a terminal 0.1nm inside the rule does not neck", not necks(0.3499999))
    # 1 nm inside: exactly the tolerance, and the test is strict (>), so it necks.
    check("a terminal 1nm inside the rule DOES neck", necks(0.349999))
    check("a terminal 100nm inside the rule DOES neck", necks(0.3499))
    check("a terminal 10um inside the rule DOES neck", necks(0.34))
    check("a terminal well inside the rule DOES neck", necks(0.30))
    check("the tolerance is 1 nm (the writer's resolution)",
          abs(NECK_GRAZE_TOL - 1e-6) < 1e-12, NECK_GRAZE_TOL)


def messages():
    print("2. the refusal names a graze, not a short")

    class S:
        layer = "F.Cu"

    why, ships = _hard_terminal_why((S(), 0.05, None))
    check("a physical overlap is called a short", ships)
    check("its message says OVERLAP", "OVERLAP" in why, why)

    why, ships = _hard_terminal_why((S(), 0.30, 0.05))
    check("a clearance graze is NOT called a short", ships != "a short", ships)
    check("it is called a clearance violation", ships == "a clearance violation")
    check("its message does NOT say OVERLAP", "OVERLAP" not in why, why)
    check("it reports the shortfall in um", "50.0um" in why, why)


def call_sites():
    print("3. the call sites are wired")
    src = open(os.path.join(_ROOT, "py_router", "single_ended_routing.py"),
               encoding="utf-8").read()
    check("the trigger uses short_by", "short_by = own_l - (d - s.width / 2.0)" in src)
    check("the trigger compares against the tolerance",
          "if short_by > NECK_GRAZE_TOL:" in src)
    check("the margin stays on the neck TARGET",
          "allowed_half = d - own_l - 1e-4" in src)
    check("the overlap entry carries None", "hard.append((s, d_raw, None))" in src)
    # The graze entry is gated on may_narrow() (#1160). This tree HAS the
    # escalation policy (the rebase brought in fab_tiers.may_narrow), so the
    # gate is real code now -- what must hold is that the append sits INSIDE
    # the `if not may_narrow():` guard, never that it is absent.
    check("the graze entry is gated on may_narrow(), not unconditional",
          "if not may_narrow():" in src
          and "hard.append((s, d_raw, short_by))" in src
          and src.index("if not may_narrow():")
          < src.index("hard.append((s, d_raw, short_by))"))
    # FOUR refusal sites: #157, Phase 1, the MST tap, and the helper def.
    check("every refusal message uses the helper",
          src.count("_hard_terminal_why(") == 4, src.count("_hard_terminal_why("))
    # The tap site was MISSED on the first pass and only the hard board found
    # it (ValueError: too many values to unpack). Pin the ABSENCE of the old
    # form at every site, not just the two that were obvious.
    import re as _re
    stale = _re.findall(r"_hs, _hd = _hard", src)
    check("no refusal still unpacks the old 2-tuple", not stale, stale)


def main():
    trigger()
    messages()
    call_sites()
    print()
    if FAILS:
        print("FAILED %d: " % len(FAILS) + "; ".join(FAILS))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
