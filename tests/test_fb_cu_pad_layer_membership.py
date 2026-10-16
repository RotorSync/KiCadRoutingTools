#!/usr/bin/env python3
"""Regression test: an F&B.Cu pad is seen by every layer-membership test.

KiCad's `F&B.Cu` token means front and back copper only -- never the inners.
The parser keeps it AS WRITTEN, so the idiom

    if layer in pad.layers or "*.Cu" in pad.layers:

answers False for an F&B.Cu pad on EVERY layer: the pad is on no layer at all.
It was therefore invisible to _foreign_pad_arrays (so the terminal-graze
neck, cleanup and nudge passes never saw it), to the plane obstacle builder,
to the region connector and to the pad tap.

The fix is the shared token expansion, expand_pad_layers(pad.layers, [layer]),
which already handled F&B.Cu. Against [layer] alone it gives the old answer
for *.Cu and needs no board layer list.

Checks:
  1. The old idiom and the shared expansion DISAGREE on F&B.Cu (the bug).
  2. They AGREE on every other spelling (the fix is inert elsewhere).
  3. The five fixed call sites actually use the expansion.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.join(HERE, "..", "py_router")
sys.path.insert(0, PY)

from net_queries import expand_pad_layers  # noqa: E402


def _old_idiom(pad_layers, layer):
    """The buggy membership test, verbatim."""
    return layer in pad_layers or "*.Cu" in pad_layers


def _new_idiom(pad_layers, layer):
    return layer in expand_pad_layers(pad_layers, [layer])


def check_fb_cu_is_the_disagreement():
    """F&B.Cu: old says False on every layer, new says True on F and B."""
    for layer in ("F.Cu", "B.Cu"):
        assert not _old_idiom(["F&B.Cu"], layer), \
            f"the old idiom must MISS F&B.Cu on {layer}"
        assert _new_idiom(["F&B.Cu"], layer), \
            f"the new idiom must SEE F&B.Cu on {layer}"
    # ...and never on an inner layer.
    for layer in ("In1.Cu", "In2.Cu"):
        assert not _new_idiom(["F&B.Cu"], layer), \
            f"F&B.Cu must NOT reach the inner layer {layer}"
    print("  F&B.Cu: old misses it on F/B, new sees it on F/B only")
    return True


def check_other_spellings_agree():
    """The fix must be inert for every other layer spelling."""
    cases = [
        (["*.Cu"], "F.Cu"), (["*.Cu"], "In1.Cu"), (["*.Cu"], "B.Cu"),
        (["F.Cu"], "F.Cu"), (["F.Cu"], "B.Cu"),
        (["F.Cu", "B.Cu"], "F.Cu"), (["F.Cu", "B.Cu"], "In1.Cu"),
        (["In1.Cu"], "In1.Cu"), (["F&B"], "F.Cu"),
    ]
    for layers, layer in cases:
        old, new = _old_idiom(layers, layer), _new_idiom(layers, layer)
        if layers == ["F&B"]:
            continue  # the bare token is a deliberate widening
        assert old == new, \
            f"{layers} on {layer}: old={old} new={new} -- must agree"
    print(f"  {len(cases) - 1} other spellings: old and new agree")
    return True


def check_call_sites_use_the_expansion():
    """The five fixed sites must not still carry the old idiom."""
    sites = [
        ("single_ended_routing.py", "expand_pad_layers(pad.layers, [layer])"),
        ("route_planes.py", "expand_pad_layers(pad.layers, [layer])"),
        ("plane_obstacle_builder.py", "_expand_pad_layers(pad.layers, [plane_layer])"),
        ("plane_obstacle_builder.py", "_expand_pad_layers(pad.layers, [route_layer])"),
        ("plane_region_connector.py", "_expand_pad_layers(pad.layers, [zl])"),
        ("plane_pad_tap.py", "_expand_pad_layers(pad.layers, [zl])"),
    ]
    for fname, needle in sites:
        src = open(os.path.join(PY, fname), encoding="utf-8").read()
        assert needle in src, f"{fname}: missing {needle}"
    # And the old idiom must be gone from those files.
    for fname in ("single_ended_routing.py", "route_planes.py",
                  "plane_obstacle_builder.py", "plane_region_connector.py",
                  "plane_pad_tap.py"):
        src = open(os.path.join(PY, fname), encoding="utf-8").read()
        bad = re.findall(r"^.*\*.Cu. in pad\.layers.*$", src, re.M)
        assert not bad, f"{fname}: old idiom still present: {bad}"
    print(f"  {len(sites)} call sites use the expansion; old idiom gone")
    return True


CHECKS = [
    ("F&B.Cu is the disagreement", check_fb_cu_is_the_disagreement),
    ("other spellings agree", check_other_spellings_agree),
    ("the call sites use the expansion", check_call_sites_use_the_expansion),
]


def main():
    failed = 0
    for name, fn in CHECKS:
        print(f"CHECK {name}")
        try:
            fn()
        except AssertionError as e:
            print(f"  FAIL {e}")
            failed += 1
        except Exception as e:
            print(f"  BROKEN {type(e).__name__}: {e}")
            failed += 1
    print()
    if failed:
        print(f"FAILED ({failed}/{len(CHECKS)})")
        return 1
    print(f"PASSED ({len(CHECKS)}/{len(CHECKS)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
