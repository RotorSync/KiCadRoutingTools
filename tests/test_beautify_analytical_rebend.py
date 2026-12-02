#!/usr/bin/env python3
"""Unit tests for analytical octolinear pad-entry re-bend in beautify.py (#193 #5a).

Verifies:
  1. Off-grid pad coordinates (e.g. 1.237, 2.419) that the old 0.05mm grid
     missed now get an exact analytical octolinear F->B->E bend perpendicular
     to the pad edge.
  2. Resulting F->B leg is strictly octolinear and B->E enters along face_normal.
  3. Foreign pad/segment and keepout clearance constraints are honored.
  4. Locked and readonly segments are never modified.

    python3 tests/test_beautify_analytical_rebend.py
"""
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, 'py_router'), os.path.join(ROOT, 'py_tools')):
    if p not in sys.path:
        sys.path.insert(0, p)

from types import SimpleNamespace
from kicad_parser import Pad, Segment, Net, PCBData, Footprint
from routing_config import GridRouteConfig
from beautify import beautify_pad_entry, _pad_entry_info, _angle_between

RUN_ALL_FAST_OK = True


def _pad(ref, num, x, y, net_id, sx=0.6, sy=1.4, rot=0.0):
    return Pad(component_ref=ref, pad_number=num, global_x=x, global_y=y,
               local_x=0, local_y=0, size_x=sx, size_y=sy, shape='rect',
               layers=['F.Cu'], net_id=net_id, net_name=f'/N{net_id}',
               rotation=rot)


def _pcb(segments, pads, keepouts=None):
    by_net = {}
    fps = {}
    for p in pads:
        by_net.setdefault(p.net_id, []).append(p)
        fp = fps.setdefault(p.component_ref, Footprint(
            reference=p.component_ref, footprint_name='FP',
            x=p.global_x, y=p.global_y, rotation=0.0, layer='F.Cu', pads=[]))
        fp.pads.append(p)
    nets = {nid: Net(net_id=nid, name=f'/N{nid}') for nid in by_net}
    bi = SimpleNamespace(
        copper_layers=['F.Cu', 'B.Cu'],
        board_bounds=(-10.0, -10.0, 30.0, 30.0),
        board_outline=[],
        keepouts=list(keepouts or []),
    )
    return PCBData(board_info=bi, nets=nets, footprints=fps,
                   vias=[], segments=list(segments), pads_by_net=by_net)


def test_offgrid_pad_gets_exact_octolinear_rebend():
    # Tall pad (sx=0.6, sy=1.4 -> long_axis=90 deg, face_normal=0 deg horizontal)
    # at completely off-grid coordinates (1.237, 2.419).
    # Incoming segment enters diagonally from (2.113, 3.295) at 45 deg (> 30 deg off normal).
    pad = _pad('U1', '1', 1.237, 2.419, 1, sx=0.6, sy=1.4, rot=0.0)
    seg = Segment(start_x=2.113, start_y=3.295, end_x=1.237, end_y=2.419,
                  width=0.2, layer='F.Cu', net_id=1)
    pcb = _pcb([seg], [pad])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'])

    rem, add = beautify_pad_entry(pcb, config=cfg)
    assert len(rem) == 1 and len(add) == 2, f"expected analytical rebend, got rem={len(rem)} add={len(add)}"
    seg1, seg2 = add
    # seg1 = F -> B must be octolinear
    dx1 = seg1.end_x - seg1.start_x
    dy1 = seg1.end_y - seg1.start_y
    assert abs(dx1) < 1e-4 or abs(dy1) < 1e-4 or abs(abs(dx1) - abs(dy1)) < 1e-4, \
        f"F->B not octolinear: dx={dx1} dy={dy1}"
    # seg2 = B -> E must enter along face_normal (0 deg = horizontal)
    _, fn = _pad_entry_info(pad)
    ang2 = math.degrees(math.atan2(seg2.end_y - seg2.start_y, seg2.end_x - seg2.start_x)) % 180.0
    assert _angle_between(ang2, fn) < 1.0, f"B->E angle {ang2} != face_normal {fn}"
    # Endpoints F and E preserved
    assert math.hypot(seg1.start_x - 2.113, seg1.start_y - 3.295) < 1e-6
    assert math.hypot(seg2.end_x - 1.237, seg2.end_y - 2.419) < 1e-6
    assert math.hypot(seg1.end_x - seg2.start_x, seg1.end_y - seg2.start_y) < 1e-6
    print("  PASS: off-grid pad gets exact analytical octolinear re-bend")


def test_keepout_and_locked_guards():
    pad = _pad('U1', '1', 1.237, 2.419, 1, sx=0.6, sy=1.4, rot=0.0)
    seg = Segment(start_x=2.113, start_y=3.295, end_x=1.237, end_y=2.419,
                  width=0.2, layer='F.Cu', net_id=1)
    # Keepout covering the bend region around (2.113, 2.419)
    ko = [{
        'tracks_allowed': False,
        'layers': {'F.Cu'},
        'polygon': [(1.5, 1.8), (3.0, 1.8), (3.0, 3.0), (1.5, 3.0)],
        'holes': [],
    }]
    pcb = _pcb([seg], [pad], keepouts=ko)
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'])
    rem, add = beautify_pad_entry(pcb, config=cfg)
    assert len(rem) == 0 and len(add) == 0, "keepout should block rebend"

    # Locked segment must never be re-bent
    seg_locked = Segment(start_x=2.113, start_y=3.295, end_x=1.237, end_y=2.419,
                         width=0.2, layer='F.Cu', net_id=1, locked=True)
    pcb2 = _pcb([seg_locked], [pad])
    rem2, add2 = beautify_pad_entry(pcb2, config=cfg)
    assert len(rem2) == 0 and len(add2) == 0, "locked segment should not be re-bent"

    # readonly_seg_ids must never be re-bent
    seg_ro = Segment(start_x=2.113, start_y=3.295, end_x=1.237, end_y=2.419,
                     width=0.2, layer='F.Cu', net_id=1)
    pcb3 = _pcb([seg_ro], [pad])
    rem3, add3 = beautify_pad_entry(pcb3, config=cfg, readonly_seg_ids={id(seg_ro)})
    assert len(rem3) == 0 and len(add3) == 0, "readonly segment should not be re-bent"
    print("  PASS: keepout, locked, and readonly guards hold")


def test_same_net_crossing_guard():
    """Pad-entry re-bend must never touch or cross another segment of the same
    net away from endpoints F/E (which would create a closed loop)."""
    pad = _pad('U1', '1', 1.237, 2.419, 1, sx=0.6, sy=1.4, rot=0.0)
    seg = Segment(start_x=2.113, start_y=3.295, end_x=1.237, end_y=2.419,
                  width=0.2, layer='F.Cu', net_id=1)
    # Same-net segment running horizontally right across both possible bend points
    # B=(2.113, 2.419) and B'=(1.237, 2.419) area: vertical same-net segment at x=1.8
    # crossing the candidate bend region (and also at x=0.8 on the opposite side).
    other1 = Segment(start_x=1.8, start_y=1.0, end_x=1.8, end_y=4.0,
                     width=0.2, layer='F.Cu', net_id=1)
    other2 = Segment(start_x=0.8, start_y=1.0, end_x=0.8, end_y=4.0,
                     width=0.2, layer='F.Cu', net_id=1)
    pcb = _pcb([seg, other1, other2], [pad])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'])
    rem, add = beautify_pad_entry(pcb, config=cfg)
    assert len(rem) == 0 and len(add) == 0, \
        f"same-net crossing should block rebend, got rem={len(rem)} add={len(add)}"
    print("  PASS: same-net crossing guard prevents loop creation")


def test_axial_entry_and_wrong_layer_untouched():
    """Clean straight entry along a rectangular pad's major axis (e.g. exiting
    out the narrow end of an IC pin) must NOT be turned into a 2-segment dogleg,
    and a segment on the wrong layer passing under the pad must not be grabbed."""
    pad = _pad('U1', '1', 1.237, 2.419, 1, sx=0.6, sy=1.4, rot=0.0)
    # Straight vertical entry along long_axis (90 deg)
    seg_axial = Segment(start_x=1.237, start_y=4.5, end_x=1.237, end_y=2.419,
                        width=0.2, layer='F.Cu', net_id=1)
    pcb = _pcb([seg_axial], [pad])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'])
    rem, add = beautify_pad_entry(pcb, config=cfg)
    assert len(rem) == 0 and len(add) == 0, f"axial entry should stay straight, got {len(add)}"

    # Diagonal segment on B.Cu under an F.Cu-only SMD pad must not be touched
    seg_bcu = Segment(start_x=2.113, start_y=3.295, end_x=1.237, end_y=2.419,
                      width=0.2, layer='B.Cu', net_id=1)
    pcb2 = _pcb([seg_bcu], [pad])
    rem2, add2 = beautify_pad_entry(pcb2, config=cfg)
    assert len(rem2) == 0 and len(add2) == 0, "wrong-layer segment must not be grabbed"
    print("  PASS: clean axial entry and wrong-layer segment untouched")


def test_cross_class_own_net_clearance():
    """R2-2 regression guard: a Wide net (0.40mm clearance) tested against a
    Default net (0.20mm) via must be graded at 0.40mm, not 0.20mm."""
    from kicad_parser import Via
    from beautify import _seg_clears
    from beautify_jog import _seg_clears_prefiltered
    p1 = _pad('U1', '1', 0.0, 0.0, 1, sx=0.6, sy=0.6)
    p2 = _pad('U2', '1', 10.0, 10.0, 2, sx=0.6, sy=0.6)
    # Foreign Default-class via (net 2, size=0.8 -> r=0.4) at (5.0, 0.85)
    # Candidate Wide-class seg (net 1, w=0.2 -> hw=0.1) along y=0 has edge gap:
    #   0.85 - 0.4 - 0.1 = 0.35mm (> 0.20mm Default, < 0.40mm Wide!)
    v_foreign = Via(x=5.0, y=0.85, size=0.8, drill=0.4, layers=['F.Cu', 'B.Cu'], net_id=2)
    pcb = _pcb([], [p1, p2])
    pcb.vias = [v_foreign]
    nc = {1: 0.40, 2: 0.20}
    assert not _seg_clears(pcb, 1, 0.0, 0.0, 10.0, 0.0, 'F.Cu', 0.2, 0.20, net_clearances=nc), \
        "_seg_clears must reject Wide-net 0.35mm gap against Default via"
    assert not _seg_clears_prefiltered(pcb, 1, 0.0, 0.0, 10.0, 0.0, 'F.Cu', 0.2, 0.20, net_clearances=nc), \
        "_seg_clears_prefiltered must reject Wide-net 0.35mm gap against Default via"
    # Moving the via to y=0.95 gives 0.45mm gap -> both must accept
    v_foreign.y = 0.95
    assert _seg_clears(pcb, 1, 0.0, 0.0, 10.0, 0.0, 'F.Cu', 0.2, 0.20, net_clearances=nc)
    assert _seg_clears_prefiltered(pcb, 1, 0.0, 0.0, 10.0, 0.0, 'F.Cu', 0.2, 0.20, net_clearances=nc)
    print("  PASS: cross-class moving-net clearance enforced across beautify kernels")


def main():
    test_offgrid_pad_gets_exact_octolinear_rebend()
    test_keepout_and_locked_guards()
    test_same_net_crossing_guard()
    test_axial_entry_and_wrong_layer_untouched()
    test_cross_class_own_net_clearance()
    print("ALL PASS")
    return 0


if __name__ == '__main__':
    sys.exit(main())
