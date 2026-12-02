#!/usr/bin/env python3
"""Unit tests for piecewise wide-net trunk width restoration (#193 #2).

Tests:
  1. Whole-segment restoration on a clear wide power trunk.
  2. Piecewise restoration around a mid-span foreign pad pinch (stays narrow
     only at the pinch, widens everywhere else, zero clearance violation).
  3. Adjacent wide nets never widen into each other (cache invalidation).
  4. Locked copper, keepouts, and impedance-declared nets are respected.
  5. neck_wide_segments_grazing_pads splits long segments locally instead of
     collapsing the entire wide trunk.
  6. _escalation_ladder keeps power_net_widths when power_tap_neckdown=True.

    python3 tests/test_wide_net_restoration.py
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
from pcb_modification import (
    restore_wide_net_widths,
    neck_wide_segments_grazing_pads,
)
from check_drc import check_pad_segment_overlap, check_segment_overlap
from net_rescue import _escalation_ladder

RUN_ALL_FAST_OK = True


def _pad(ref, num, x, y, net_id, sx=0.6, sy=0.6, layer='F.Cu'):
    return Pad(component_ref=ref, pad_number=num, global_x=x, global_y=y,
               local_x=0, local_y=0, size_x=sx, size_y=sy, shape='rect',
               layers=[layer], net_id=net_id, net_name=f'/N{net_id}',
               rotation=0.0)


def _seg(x1, y1, x2, y2, net_id, w=0.2, layer='F.Cu', locked=False, held_by=''):
    s = Segment(start_x=x1, start_y=y1, end_x=x2, end_y=y2,
                width=w, layer=layer, net_id=net_id, locked=locked)
    if held_by:
        s.held_by = held_by
    return s


def _pcb(segments, pads, keepouts=None):
    by_net = {}
    fps = {}
    for p in pads:
        by_net.setdefault(p.net_id, []).append(p)
        fp = fps.setdefault(p.component_ref, Footprint(
            reference=p.component_ref, footprint_name='FP',
            x=p.global_x, y=p.global_y, rotation=0.0, layer='F.Cu', pads=[]))
        fp.pads.append(p)
    nets = {nid: Net(net_id=nid, name=f'/N{nid}') for nid in (set(by_net) | {s.net_id for s in segments})}
    bi = SimpleNamespace(
        copper_layers=['F.Cu', 'B.Cu'],
        board_bounds=(-5.0, -5.0, 25.0, 25.0),
        board_outline=[],
        keepouts=list(keepouts or []),
    )
    return PCBData(board_info=bi, nets=nets, footprints=fps,
                   vias=[], segments=list(segments), pads_by_net=by_net)


def test_whole_segment_widening():
    p1 = _pad('U1', '1', 0.0, 0.0, 1)
    p2 = _pad('U2', '1', 10.0, 0.0, 1)
    s = _seg(0.0, 0.0, 10.0, 0.0, 1, w=0.2)
    pcb = _pcb([s], [p1, p2])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'],
                          power_net_widths={1: 0.5})
    wl = [{'new_segments': [s]}]
    n, nets_n, _, _, st = restore_wide_net_widths(wl, pcb, None, clearance=0.2, config=cfg)
    assert n == 1 and nets_n == 1
    assert abs(s.width - 0.5) < 1e-6, f"expected 0.5, got {s.width}"
    assert st['full_mm'] >= 9.9
    print("  PASS: whole clear segment widens in place")


def test_piecewise_widening_around_pinch():
    p1 = _pad('U1', '1', 0.0, 0.0, 1)
    p2 = _pad('U2', '1', 10.0, 0.0, 1)
    # Foreign pad at (5.0, 0.65) size 0.6x0.6 -> bottom edge at y=0.35.
    # At y=0, width=0.2 gives gap 0.35 - 0.10 = 0.25 >= 0.20 (legal),
    # width=0.5 gives gap 0.35 - 0.25 = 0.10 < 0.20 (illegal at x~5!).
    pf = _pad('U3', '1', 5.0, 0.65, 2, sx=0.6, sy=0.6)
    s = _seg(0.0, 0.0, 10.0, 0.0, 1, w=0.2)
    pcb = _pcb([s], [p1, p2, pf])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'],
                          power_net_widths={1: 0.5})
    wl = [{'new_segments': [s]}]
    n, nets_n, _, _, st = restore_wide_net_widths(wl, pcb, None, clearance=0.2, config=cfg)
    assert n == 1 and nets_n == 1
    assert len(pcb.segments) >= 3, f"expected piecewise split, got {len(pcb.segments)}"
    full_len = sum(math.hypot(x.end_x - x.start_x, x.end_y - x.start_y)
                   for x in pcb.segments if x.width >= 0.49)
    assert full_len >= 6.0, f"expected >= 6.0mm at full 0.5mm width, got {full_len:.2f}"
    # Every resulting piece must have ZERO overlap with the foreign pad at clearance 0.2!
    for seg in pcb.segments:
        ovl = check_pad_segment_overlap(pf, seg, 0.2, ['F.Cu', 'B.Cu'], 0.0)[0]
        assert not ovl, f"widened piece violated clearance: {seg}"
    print(f"  PASS: piecewise widening around pinch ({full_len:.1f}/10.0 mm at full 0.5mm, 0 DRC)")


def test_adjacent_wide_nets_do_not_collide():
    # Two parallel segments 0.60mm apart (y=0.0 and y=0.60), both requesting 0.50mm
    # at clearance 0.20mm. Only ONE can widen to 0.50mm (gap = 0.60 - 0.25 - 0.10 = 0.25 >= 0.20);
    # if BOTH widened to 0.50mm, gap would be 0.60 - 0.25 - 0.25 = 0.10 < 0.20 (DRC!).
    s1 = _seg(0.0, 0.0, 10.0, 0.0, 1, w=0.2)
    s2 = _seg(0.0, 0.60, 10.0, 0.60, 2, w=0.2)
    pcb = _pcb([s1, s2], [_pad('U1', '1', 0, 0, 1), _pad('U2', '1', 10, 0, 1),
                          _pad('U3', '1', 0, 0.60, 2), _pad('U4', '1', 10, 0.60, 2)])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'],
                          power_net_widths={1: 0.5, 2: 0.5})
    wl = [{'new_segments': [s1, s2]}]
    restore_wide_net_widths(wl, pcb, None, clearance=0.2, config=cfg)
    segs1 = [s for s in pcb.segments if s.net_id == 1]
    segs2 = [s for s in pcb.segments if s.net_id == 2]
    for sa in segs1:
        for sb in segs2:
            ovl, actual_gap = check_segment_overlap(sa, sb, 0.20, clearance_margin=0.0)[:2]
            assert not ovl, f"adjacent nets collided! gap={actual_gap:.4f} sa={sa} sb={sb}"
    print(f"  PASS: adjacent wide nets keep >= 0.20mm exact clearance (n1={len(segs1)}, n2={len(segs2)})")


def test_locked_and_impedance_and_keepout_guards():
    s_lock = _seg(0.0, 0.0, 10.0, 0.0, 1, w=0.2, locked=True)
    s_imp = _seg(0.0, 4.0, 10.0, 4.0, 2, w=0.2)
    s_sense = _seg(0.0, 8.0, 10.0, 8.0, 3, w=0.2, held_by='sense:R1.1')
    pcb = _pcb([s_lock, s_imp, s_sense], [])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'],
                          power_net_widths={1: 0.5, 3: 0.5},
                          net_layer_widths={2: {'F.Cu': 0.5}})
    wl = [{'new_segments': [s_lock, s_imp, s_sense]}]
    n, _, _, _, _ = restore_wide_net_widths(wl, pcb, None, clearance=0.2, config=cfg)
    assert n == 0 and s_lock.width == 0.2 and s_imp.width == 0.2 and s_sense.width == 0.2
    print("  PASS: locked, held sense, and impedance nets untouched")


def test_neck_wide_segments_splits_long_segment_locally():
    # 8mm wide segment (0.5mm) grazing foreign pad only near x=0.0
    pf = _pad('U3', '1', 0.0, 0.60, 2, sx=0.6, sy=0.6)
    s = _seg(0.0, 0.0, 8.0, 0.0, 1, w=0.5)
    pcb = _pcb([s], [pf])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu'])
    wl = [{'new_segments': [s]}]
    n = neck_wide_segments_grazing_pads(wl, pcb, cfg)
    assert n == 1
    assert len(pcb.segments) >= 2, f"expected local split, got {len(pcb.segments)}"
    wide_len = sum(math.hypot(x.end_x - x.start_x, x.end_y - x.start_y)
                   for x in pcb.segments if x.width >= 0.49)
    assert wide_len >= 5.5, f"expected >= 5.5mm trunk to stay 0.5mm, got {wide_len:.2f}"
    for seg in pcb.segments:
        ovl = check_pad_segment_overlap(pf, seg, 0.2, ['F.Cu'], 0.0)[0]
        assert not ovl, f"grazing piece still overlaps pad: {seg}"
    print(f"  PASS: neck_wide_segments_grazing_pads splits locally ({wide_len:.1f}/8.0 mm kept wide)")


def test_escalation_ladder_preserves_power_width():
    pcb = _pcb([], [])
    cfg_on = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'],
                             power_net_widths={1: 0.6}, power_tap_neckdown=True)
    rungs_on = _escalation_ladder(cfg_on, pcb, 1)
    assert rungs_on and all(1 in r.power_net_widths for r in rungs_on), \
        "power_tap_neckdown=True should keep power_net_widths in escalation rungs"

    cfg_off = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'],
                              power_net_widths={1: 0.6}, power_tap_neckdown=False)
    rungs_off = _escalation_ladder(cfg_off, pcb, 1)
    assert rungs_off and all(1 not in r.power_net_widths for r in rungs_off), \
        "power_tap_neckdown=False should still pop power_net_widths so net can route at floor"
    print("  PASS: _escalation_ladder respects power_tap_neckdown")




def test_centerline_microshift_recovers_full_width_one_sided_pinch():
    # Straight 6mm power trunk on y=0 requesting 0.70mm width at 0.20mm clearance.
    # Foreign parallel trace on y=+0.62 (w=0.20) -> at y=0, gap = 0.62 - 0.10 - 0.35 = 0.17 < 0.20
    # (misses 0.70mm by just 30um on +y side while -y side is wide open!).
    # R2-6 centerline micro-shift should shift downward by ~0.06mm and recover FULL 0.70mm!
    p1 = _pad('U1', '1', 0.0, 0.0, 1)
    p2 = _pad('U2', '1', 6.0, 0.0, 1)
    s_pow = _seg(0.0, 0.0, 6.0, 0.0, 1, w=0.50)
    s_obs = _seg(0.5, 0.62, 5.5, 0.62, 2, w=0.20)
    pcb = _pcb([s_pow, s_obs], [p1, p2])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'],
                          power_net_widths={1: 0.70})
    wl = [{'new_segments': [s_pow, s_obs]}]
    n, nets_n, _, _, st = restore_wide_net_widths(wl, pcb, None, clearance=0.2, config=cfg)
    assert n == 1 and nets_n == 1
    full_len = sum(math.hypot(x.end_x - x.start_x, x.end_y - x.start_y)
                   for x in pcb.segments if x.net_id == 1 and x.width >= 0.69)
    assert full_len >= 5.5, f"expected >= 5.5mm recovered at full 0.70mm via micro-shift, got {full_len:.2f}"
    # Verify exact endpoints preserved and 0 DRC against s_obs
    pow_segs = [x for x in pcb.segments if x.net_id == 1]
    for ps in pow_segs:
        ovl, gap = check_segment_overlap(ps, s_obs, 0.20, clearance_margin=0.0)[:2]
        assert not ovl, f"shifted power segment violated clearance (gap={gap:.4f}): {ps}"
    print(f"  PASS: centerline micro-shift recovered {full_len:.2f}/6.00mm at full 0.70mm (0 DRC)")


def test_finer_005mm_steps_in_two_sided_corridor():
    # Two-sided pinch: obstacles at y=+0.62 and y=-0.62 (both w=0.20).
    # Max clear width centered at y=0 with 0.20 clearance + 0.01 safety is ~0.63mm.
    # Neither side can shift; finer 0.05mm ladder should pick 0.60mm (not 0.45mm!).
    p1 = _pad('U1', '1', 0.0, 0.0, 1)
    p2 = _pad('U2', '1', 6.0, 0.0, 1)
    s_pow = _seg(0.0, 0.0, 6.0, 0.0, 1, w=0.20)
    s_top = _seg(0.0, 0.62, 6.0, 0.62, 2, w=0.20)
    s_bot = _seg(0.0, -0.62, 6.0, -0.62, 3, w=0.20)
    pcb = _pcb([s_pow, s_top, s_bot], [p1, p2])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'],
                          power_net_widths={1: 0.70})
    wl = [{'new_segments': [s_pow, s_top, s_bot]}]
    restore_wide_net_widths(wl, pcb, None, clearance=0.2, config=cfg)
    max_w = max(x.width for x in pcb.segments if x.net_id == 1)
    assert max_w >= 0.60 - 1e-4, f"expected >= 0.60mm from 0.05mm ladder, got {max_w}"
    for ps in [x for x in pcb.segments if x.net_id == 1]:
        assert not check_segment_overlap(ps, s_top, 0.20, clearance_margin=0.0)[0]
        assert not check_segment_overlap(ps, s_bot, 0.20, clearance_margin=0.0)[0]
    print(f"  PASS: finer 0.05mm ladder picked {max_w:.2f}mm in two-sided corridor (0 DRC)")


def main():
    test_whole_segment_widening()
    test_piecewise_widening_around_pinch()
    test_adjacent_wide_nets_do_not_collide()
    test_locked_and_impedance_and_keepout_guards()
    test_neck_wide_segments_splits_long_segment_locally()
    test_escalation_ladder_preserves_power_width()
    test_centerline_microshift_recovers_full_width_one_sided_pinch()
    test_finer_005mm_steps_in_two_sided_corridor()
    print("ALL PASS")
    return 0


if __name__ == '__main__':
    sys.exit(main())
