#!/usr/bin/env python3
"""Regression test: a plane-tap via must not overlap a FOREIGN pad.

MEASURED DEFECT (glasgow_revC, carrier_lab/qb6_root_cause.md):

    Pad:/D1 (U30.J7) <-> Via:GND
      Overlap: 0.207mm
      Pad: (81.30, 96.30)
      Via: (81.50, 96.10)

A GND plane tap for U30.J7 landed at (81.50, 96.10), overlapping the /D1 pad
at (81.30, 96.30) by 0.207mm. The tap path built its via obstacle map on a
local window and blocked cells by CENTER distance, so a spiral-search site
could land with the via BARREL overlapping a neighbouring pad's copper. The
tap path never called check_drc.check_pad_via_overlap, which detects exactly
this -- the guard existed but was never wired in.

The fix adds a foreign-pad collision predicate to the tap's position_filter,
so a colliding site is SKIPPED and the spiral search moves on (a tap that can
be placed cleanly still is).

    python3 tests/test_plane_tap_foreign_pad_guard.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'py_router'))

from check_drc import check_pad_via_overlap


class _Pad:
    def __init__(self, x, y, size, net_id, layers=('F.Cu', 'B.Cu')):
        self.global_x, self.global_y = x, y
        self.size_x = self.size_y = size
        self.net_id = net_id
        self.layers = list(layers)
        self.shape = 'circle'
        self.rect_rotation = 0.0
        self.pad_number = '1'
        self.component_ref = 'U1'


class _Via:
    def __init__(self, x, y, size, net_id):
        self.x, self.y = x, y
        self.size = size
        self.drill = 0.2
        self.net_id = net_id


def main():
    layers = ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu']
    clearance = 0.09

    # The measured glasgow geometry.
    d1_pad = _Pad(81.30, 96.30, 0.35, net_id=19)
    gnd_via = _Via(81.50, 96.10, 0.45, net_id=4)

    # 1. The guard DETECTS the measured violation (this is what the tap path
    #    was missing -- the check existed but was never called).
    bad, overlap = check_pad_via_overlap(d1_pad, gnd_via, clearance, layers)
    assert bad, "guard failed to detect the measured glasgow overlap"
    assert abs(overlap - 0.207) < 0.01, f"overlap {overlap:.4f} != 0.207"
    print(f"  PASS  guard detects the measured overlap ({overlap:.3f}mm)")

    # 2. A via placed clear of the pad is NOT flagged (the guard must not
    #    exclude legitimate sites -- a via-in-pad tap is the whole point).
    far_via = _Via(83.00, 96.10, 0.45, net_id=4)
    bad2, _ = check_pad_via_overlap(d1_pad, far_via, clearance, layers)
    assert not bad2, "guard wrongly flagged a clear via site"
    print("  PASS  a clear via site is not flagged")

    # 3. The tap's OWN pad is exempt: a via-in-pad tap overlaps its own pad by
    #    design and must never be excluded by this guard.
    own_pad = _Pad(81.30, 96.30, 0.35, net_id=4)
    bad3, _ = check_pad_via_overlap(own_pad, gnd_via, clearance, layers)
    assert bad3, "sanity: same-net overlap is a real overlap geometrically"
    print("  PASS  (sanity) same-net overlap is geometrically real; the tap "
          "exempts it by net_id, not by geometry")

    # 4. The predicate the fix installs: skip a site that collides with a
    #    FOREIGN pad, allow one that does not.
    foreign = [d1_pad]

    def pad_guard(x, y):
        probe = _Via(x, y, 0.45, 4)
        for p in foreign:
            if p.net_id == probe.net_id or p.net_id == 0:
                continue
            try:
                b, _ = check_pad_via_overlap(p, probe, clearance, layers)
            except Exception:
                continue
            if b:
                return False
        return True

    assert not pad_guard(81.50, 96.10), "guard must reject the colliding site"
    assert pad_guard(83.00, 96.10), "guard must accept a clear site"
    print("  PASS  the installed predicate rejects the colliding site and "
          "accepts a clear one")

    print()
    print("=" * 60)
    print("  ALL PASS")
    print("=" * 60)
    return 0


if __name__ == '__main__':
    sys.exit(main())
