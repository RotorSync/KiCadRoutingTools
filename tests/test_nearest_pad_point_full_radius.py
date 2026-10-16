#!/usr/bin/env python3
"""_nearest_pad_point must agree with check_drc for FULL-RADIUS pads.

The nudge (pcb_modification.nudge_grazing_via) decides whether a via grazes a
foreign pad by asking _nearest_pad_point for the gap. That function's docstring
claims it uses "the SAME rounded-rect model as check_drc's
point_to_pad_distance" -- but for an oval/circle pad (where the corner radius
equals the SHORT half-extent) the inner-rect clamp collapsed that axis to the
pad CENTERLINE, so the reported gap was too large by up to half the short axis.

Measured on glasgow_revC: an oval GND pad U1.41 (1.0 x 0.28, cr = 0.14) with a
0.28mm via at (73.60, 92.40). The true edge-to-edge distance is 0.21mm (the
pad's bottom edge is at y = 92.61), which is 0.02mm INSIDE the 0.09 clearance --
a real DRC violation. The old code reported 0.35mm (the pad centerline), i.e.
"clear", so the nudge never moved the via and the graze shipped.

This pins the agreement, so the two models cannot drift apart again.
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'py_router'))

from check_drc import point_to_pad_distance
from pcb_modification import _nearest_pad_point

FAILURES = []


def check(cond, what):
    if cond:
        print(f'  ok   {what}')
    else:
        print(f'  FAIL {what}')
        FAILURES.append(what)


class Pad:
    """Minimal stand-in carrying the fields both functions read."""

    def __init__(self, x, y, sx, sy, shape, net_id=1, rot=0.0):
        self.global_x, self.global_y = x, y
        self.size_x, self.size_y = sx, sy
        self.shape = shape
        self.net_id = net_id
        self.rect_rotation = rot
        self.pad_type = 'smd'
        self.layers = ['F.Cu']
        self.roundrect_rratio = 0.25
        self.polygons = None
        self.local_clearance = 0.0


def agree(pad, px, py, label):
    """Both models must report the same gap OUTSIDE the pad."""
    _, mine = _nearest_pad_point(px, py, pad)
    drc = point_to_pad_distance(px, py, pad)
    if drc == 0.0:
        return  # inside the copper: check_drc's 0 is the definition, not a gap
    check(abs(mine - drc) < 1e-6,
          f'{label}: gap {mine:.4f} == check_drc {drc:.4f}')


def t_oval_glasgow_geometry():
    """The measured glasgow case: an oval pad's flat edge, not its centerline."""
    print('t_oval_glasgow_geometry:')
    pad = Pad(73.85, 92.75, 1.0, 0.28, 'oval')
    _, gap = _nearest_pad_point(73.60, 92.40, pad)
    check(abs(gap - 0.21) < 1e-6,
          f'oval 1.0x0.28, via 0.35mm below centre -> gap {gap:.4f} (want 0.21)')
    # The regression: the old code returned the pad CENTERLINE (0.35).
    check(abs(gap - 0.35) > 1e-6,
          'and NOT the 0.35 centerline distance the old clamp produced')
    # ...which is what makes it a violation at a 0.09 clearance.
    check(gap - 0.14 < 0.09,
          f'via edge gap {gap - 0.14:.4f} is inside the 0.09 clearance')


def t_agrees_with_check_drc():
    """Cross-check every shape at points outside the copper."""
    print('t_agrees_with_check_drc:')
    shapes = [('oval', 1.0, 0.28), ('oval', 0.6, 1.4), ('circle', 0.8, 0.8),
              ('rect', 1.0, 0.5), ('roundrect', 1.2, 0.9),
              ('oval', 2.0, 0.4), ('circle', 1.5, 1.5)]
    probes = [(0.0, 0.5), (0.0, -0.5), (0.5, 0.0), (-0.5, 0.0),
              (0.3, 0.3), (-0.4, 0.2), (0.0, 0.9), (0.9, 0.0), (0.15, -0.25)]
    n = 0
    for shape, sx, sy in shapes:
        pad = Pad(10.0, 20.0, sx, sy, shape)
        for dx, dy in probes:
            agree(pad, 10.0 + dx, 20.0 + dy, f'{shape} {sx}x{sy} @({dx},{dy})')
            n += 1
    check(n > 0, f'cross-checked {n} shape/probe pairs')


def t_rotated_pad():
    """A rotated oval must still agree (the frame round-trip is shared)."""
    print('t_rotated_pad:')
    pad = Pad(10.0, 20.0, 1.0, 0.28, 'oval', rot=37.0)
    for dx, dy in ((0.0, 0.5), (0.4, 0.0), (0.25, -0.3), (-0.5, 0.2)):
        agree(pad, 10.0 + dx, 20.0 + dy, f'rot37 @({dx},{dy})')


def main():
    t_oval_glasgow_geometry()
    t_agrees_with_check_drc()
    t_rotated_pad()
    print()
    if FAILURES:
        print(f'{len(FAILURES)} check(s) FAILED')
        return 1
    print('all checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
