#!/usr/bin/env python3
"""#995 compare half: KiCad's <no net> items for a part's own copper are dropped.

Ported from upstream 5380d9a1. check_drc publishes a part's own net-less
copper against its own pad's net as an accepted `footprint-own-copper` row.
KiCad gives footprint graphic copper no net, so it raises the SAME contact as
`shorting_items` against `<no net>`. Without this dropper the comparator
called every one of them a check_drc false negative.

The distinction that matters: a DIFFERENT net on the same part's copper is a
REAL short, KiCad reports it in the same `<no net>` form, and it must stay
kicad_only.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (os.path.join(_ROOT, "tests", "stress"),
           os.path.join(_ROOT, "py_router"), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import kicad_drc_compare as K

FAILS = []


def check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + ("" if ok else "  " + str(detail)))
    if not ok:
        FAILS.append(name)


def owners():
    print("1. the graphic-owner regex")
    check("a Polygon of U2 is graphic copper",
          K._graphic_owners(["Polygon [<no net>] of U2 on F.Cu"]) == ("U2",))
    check("a net-less PAD is NOT graphic copper",
          K._graphic_owners(["Pad 3 [<no net>] of U2 on F.Cu"]) == ())
    check("a netted track names no owner",
          K._graphic_owners(["Track [/GND] on F.Cu"]) == ())
    check("several items collapse to a sorted tuple",
          K._graphic_owners(["Polygon [<no net>] of U2 on F.Cu",
                            "Polygon [<no net>] of AE1 on F.Cu"]) == ("AE1", "U2"))


def dropper():
    print("2. the dropper")
    cd_own = [{"owner": "U2", "nets": ["Net-(C1-Pad1)", "<no net>"],
               "accepted": "footprint-own-copper"}]
    kicad = [
        # the part's own copper against its own pad's net -> DROP
        {"type": "shorting_items",
         "nets": frozenset(["<no net>", "Net-(C1-Pad1)"]),
         "graphic_owners": ("U2",)},
        # a REAL short: a different net on the same part's copper -> KEEP
        {"type": "shorting_items", "nets": frozenset(["<no net>", "GND"]),
         "graphic_owners": ("U2",)},
        # a different part -> KEEP
        {"type": "shorting_items",
         "nets": frozenset(["<no net>", "Net-(C1-Pad1)"]),
         "graphic_owners": ("AE1",)},
    ]
    keep, dropped = K._drop_kicad_own_copper(kicad, cd_own)
    check("the own-pad contact is dropped", dropped == 1, "dropped=%d" % dropped)
    check("the real GND short is KEPT",
          any("GND" in k["nets"] for k in keep))
    check("the other part is KEPT",
          any(k["graphic_owners"] == ("AE1",) for k in keep))
    check("exactly two survive", len(keep) == 2, "kept=%d" % len(keep))


def no_accepted():
    print("3. with no accepted rows nothing is dropped")
    kicad = [{"type": "shorting_items",
              "nets": frozenset(["<no net>", "GND"]),
              "graphic_owners": ("U2",)}]
    keep, dropped = K._drop_kicad_own_copper(kicad, [])
    check("nothing dropped", dropped == 0)
    check("nothing lost", len(keep) == 1)


def call_site():
    print("4. the call site is wired")
    src = open(os.path.join(_ROOT, "tests", "stress", "kicad_drc_compare.py"),
               encoding="utf-8").read()
    check("the dropper is called", "_drop_kicad_own_copper(kicad, cd_own)" in src)
    check("the accepted rows are selected by type",
          'c.get("accepted") == "footprint-own-copper"' in src)
    check("the owner rides the item", 'item["owner"] = v["owner"]' in src)
    check("kicad items carry graphic_owners",
          '"graphic_owners": _graphic_owners(' in src)


def main():
    owners()
    dropper()
    no_accepted()
    call_site()
    print()
    if FAILS:
        print("FAILED %d: " % len(FAILS) + "; ".join(FAILS))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())