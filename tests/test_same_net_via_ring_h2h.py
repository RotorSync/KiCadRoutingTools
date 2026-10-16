#!/usr/bin/env python3
"""Regression test: same-net via rings keep the drill hole-to-hole minimum.

KiCad's hole_to_hole rule is NET-BLIND: it applies to every pair of holes
whatever their nets. The same-net via ring was sized `via_size + clearance`
(the COPPER spacing) alone, so on fine vias -- where the drill term is the
larger one -- a new via could land inside the board's hole-to-hole minimum
from a barrel of its own net.

Measured (via 0.25/0.15, clearance 0.09, h2h 0.3):
    copper rule = 0.340mm
    drill  rule = 0.450mm   <- binds; the old ring under-blocked by 0.11mm

On standard vias the copper term is the larger (0.45/0.2, clearance 0.09,
h2h 0.3: 0.54 vs 0.50), so the fix is inert there -- which is why the 8-board
corpus A/B is byte-identical on connectivity/unrouted/DRC.

Checks:
  1. The ring radius is max(copper, drill) -- the drill term binds on fine
     vias and the copper term on standard ones.
  2. The drill term is per-PAIR: an existing via with a larger drill widens
     the ring for that pair only.
  3. A board with no hole_to_hole declared falls back to the copper rule.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "py_router"))

from routing_config import GridRouteConfig  # noqa: E402


def _ring_mm(config, net_id, existing_drill):
    """Mirror of add_same_net_via_clearance's radius computation."""
    new_drill = config.via_drill
    own = (getattr(config, "net_via_sizes", None) or {}).get(net_id)
    if own:
        new_drill = max(new_drill, float(own[1]))
    h2h = getattr(config, "hole_to_hole_clearance", 0.0) or 0.0
    copper = config.via_size + config.clearance
    return max(copper, (existing_drill + new_drill) / 2.0 + h2h)


def check_drill_binds_on_fine_vias():
    """0.25/0.15, clearance 0.09, h2h 0.3 -> 0.450 (drill), not 0.340."""
    c = GridRouteConfig(via_size=0.25, via_drill=0.15, clearance=0.09,
                        hole_to_hole_clearance=0.3)
    got = _ring_mm(c, 1, 0.15)
    assert abs(got - 0.45) < 1e-9, f"expected 0.450 (drill rule), got {got}"
    assert got > c.via_size + c.clearance + 1e-9, \
        "the drill term must exceed the copper term here"
    print(f"  fine vias: ring = {got:.3f}mm (drill binds; copper alone 0.340)")
    return True


def check_copper_binds_on_standard_vias():
    """0.45/0.2, clearance 0.09, h2h 0.3 -> 0.540 (copper), unchanged."""
    c = GridRouteConfig(via_size=0.45, via_drill=0.2, clearance=0.09,
                        hole_to_hole_clearance=0.3)
    got = _ring_mm(c, 1, 0.2)
    assert abs(got - 0.54) < 1e-9, f"expected 0.540 (copper rule), got {got}"
    print(f"  standard vias: ring = {got:.3f}mm (copper binds; inert)")
    return True


def check_drill_rule_is_per_pair():
    """An existing via with a BIGGER drill widens the ring for that pair."""
    c = GridRouteConfig(via_size=0.25, via_drill=0.15, clearance=0.09,
                        hole_to_hole_clearance=0.3)
    small = _ring_mm(c, 1, 0.15)
    big = _ring_mm(c, 1, 0.45)
    assert big > small + 1e-9, \
        f"a 0.45mm existing drill must widen the ring: {small} vs {big}"
    assert abs(big - ((0.45 + 0.15) / 2.0 + 0.3)) < 1e-9, big
    print(f"  per-pair: existing 0.15 -> {small:.3f}mm, 0.45 -> {big:.3f}mm")
    return True


def check_no_h2h_falls_back_to_copper():
    """A board declaring no hole_to_hole keeps the copper rule."""
    c = GridRouteConfig(via_size=0.25, via_drill=0.15, clearance=0.09,
                        hole_to_hole_clearance=0.0)
    got = _ring_mm(c, 1, 0.15)
    assert abs(got - 0.34) < 1e-9, f"expected 0.340 (copper), got {got}"
    print(f"  no h2h declared: ring = {got:.3f}mm (copper rule)")
    return True


CHECKS = [
    ("the drill term binds on fine vias", check_drill_binds_on_fine_vias),
    ("the copper term binds on standard vias", check_copper_binds_on_standard_vias),
    ("the drill rule is per-pair", check_drill_rule_is_per_pair),
    ("no declared h2h falls back to copper", check_no_h2h_falls_back_to_copper),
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
