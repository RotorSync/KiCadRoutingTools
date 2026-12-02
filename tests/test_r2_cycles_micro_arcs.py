#!/usr/bin/env python3
"""Unit tests for R2-5: check_cycles.py fixes & exact-clearance-gated simplify_micro_arcs()."""
import math
import os
import sys
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, 'py_router'), os.path.join(ROOT, 'py_tools')):
    if p not in sys.path:
        sys.path.insert(0, p)

from kicad_parser import Pad, Segment, Via, Net, PCBData, Footprint
from routing_config import GridRouteConfig
from check_cycles import net_cyclomatic
from pcb_modification import simplify_micro_arcs
from check_drc import check_pad_segment_overlap, check_via_segment_overlap

RUN_ALL_FAST_OK = True


def _seg(x1, y1, x2, y2, net_id=1, w=0.2, layer='F.Cu', locked=False, graphic=False):
    s = Segment(start_x=x1, start_y=y1, end_x=x2, end_y=y2,
                width=w, layer=layer, net_id=net_id, locked=locked)
    if graphic:
        s.graphic = True
    return s


def _pad(ref, num, x, y, net_id, sx=0.6, sy=0.6, layer='F.Cu'):
    return Pad(
        component_ref=ref, pad_number=num, global_x=x, global_y=y,
        local_x=0.0, local_y=0.0, size_x=sx, size_y=sy, shape='rect',
        layers=[layer], net_id=net_id, net_name=f'/N{net_id}',
        rotation=0.0, drill=0.0, pad_type='smd',
    )


def _pcb(segs, vias=None, pads=None):
    vias = list(vias or [])
    pads = list(pads or [])
    by_net = {}
    fps = {}
    for p in pads:
        by_net.setdefault(p.net_id, []).append(p)
        fp = fps.setdefault(p.component_ref, Footprint(
            p.component_ref, 'FP', p.global_x, p.global_y, 0.0, 'F.Cu', []))
        fp.pads.append(p)
    nets = {nid: Net(nid, f'/N{nid}') for nid in (set(by_net) | {s.net_id for s in segs} | {v.net_id for v in vias}) if nid != 0}
    bi = SimpleNamespace(
        copper_layers=['F.Cu', 'B.Cu'],
        board_bounds=(-5.0, -5.0, 15.0, 15.0),
        board_outline=[], keepouts=[],
    )
    return PCBData(board_info=bi, nets=nets, footprints=fps,
                   vias=vias, segments=list(segs), pads_by_net=by_net, zones=[])


def test_check_cycles_no_phantom_micro_self_loops():
    # A linear chain containing 15 um micro-segments (< TOL=0.02mm), including
    # a 15 um transition segment sandwiched between two long segments (the exact
    # tigard /USB_DN topology). Must report 0 loops!
    segs = [
        _seg(0.0, 0.0, 1.0, 0.0, 1),
        _seg(1.0, 0.0, 1.015, 0.002, 1),      # 15.1 um micro-bridge!
        _seg(1.015, 0.002, 1.200, 0.150, 1),
        _seg(1.200, 0.150, 1.216, 0.155, 1),  # 16.8 um micro-step!
        _seg(1.216, 0.155, 1.232, 0.160, 1),  # 16.8 um micro-step!
        _seg(1.232, 0.160, 2.0, 0.160, 1),
    ]
    cyc, comps, E, V = net_cyclomatic(segs, [], [])
    assert cyc == 0 and comps == 1, f"expected 0 loops & 1 comp, got cyc={cyc} comps={comps} E={E} V={V}"

    # Real closed triangle loop MUST still report 1 loop!
    loop_segs = [
        _seg(0.0, 0.0, 2.0, 0.0, 1),
        _seg(2.0, 0.0, 1.0, 2.0, 1),
        _seg(1.0, 2.0, 0.0, 0.0, 1),
    ]
    cyc2, comps2, _, _ = net_cyclomatic(loop_segs, [], [])
    assert cyc2 == 1 and comps2 == 1, f"expected 1 real loop, got cyc={cyc2}"
    print("  PASS: check_cycles eliminates micro-segment phantom self-loops while preserving real loops")


def test_simplify_micro_arcs_free_space_collapse():
    # 10 tiny 25 um arc segments between (1.0, 0.0) and (1.25, 0.0) in free space
    pts = [(1.0 + 0.025 * k, 0.02 * math.sin(math.pi * k / 10.0)) for k in range(11)]
    segs = [_seg(0.0, 0.0, pts[0][0], pts[0][1], 1)]
    for k in range(10):
        segs.append(_seg(pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1], 1))
    segs.append(_seg(pts[-1][0], pts[-1][1], 3.0, 0.0, 1))
    p1 = _pad('U1', '1', 0.0, 0.0, 1)
    p2 = _pad('U2', '1', 3.0, 0.0, 1)
    pcb = _pcb(segs, pads=[p1, p2])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'])
    wl = [{'new_segments': list(segs)}]

    rem, nets_m, _, _ = simplify_micro_arcs(wl, pcb, None, clearance=0.2, config=cfg)
    assert rem >= 9 and nets_m == 1, f"expected >= 9 micro-segs removed, got rem={rem} nets={nets_m}"
    assert len(pcb.segments) <= 3, f"expected <= 3 segments left, got {len(pcb.segments)}"
    assert len(wl[0]['new_segments']) == len(pcb.segments)
    print(f"  PASS: simplify_micro_arcs collapsed 10-seg micro-arc ({len(segs)} -> {len(pcb.segments)} segs)")


def test_simplify_micro_arcs_respects_obstacle_clearance():
    # Micro-arc curving tightly around a foreign via at (2.0, -0.50) (size 0.5 -> r=0.25).
    # Required center dist to segment = 0.25 + 0.10 + 0.20 = 0.55 mm.
    # Straight chord from (1.4, 0.0) to (2.6, 0.0) passes at dist 0.50 < 0.55 -> ILLEGAL!
    # The micro-arc bows up to y=+0.15 (dist 0.65 >= 0.55) so it must stay clear of the via!
    fv = Via(2.0, -0.50, 0.50, 0.25, ['F.Cu', 'B.Cu'], 2)
    pts = []
    for k in range(13):
        ang = math.pi - math.pi * k / 12.0  # pi -> 0
        x = 2.0 + 0.62 * math.cos(ang)
        y = -0.50 + 0.62 * math.sin(ang)
        pts.append((x, y))
    segs = [_seg(0.0, pts[0][1], pts[0][0], pts[0][1], 1)]
    for k in range(12):
        segs.append(_seg(pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1], 1))
    segs.append(_seg(pts[-1][0], pts[-1][1], 4.0, pts[-1][1], 1))
    p1 = _pad('U1', '1', 0.0, pts[0][1], 1)
    p2 = _pad('U2', '1', 4.0, pts[-1][1], 1)
    pcb = _pcb(segs, vias=[fv], pads=[p1, p2])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'])
    wl = [{'new_segments': list(segs)}]

    rem, nets_m, _, _ = simplify_micro_arcs(wl, pcb, None, clearance=0.2, config=cfg, max_seg_mm=0.20)
    assert rem > 0, "expected partial chord simplification around via"
    # Every resulting segment must strictly clear the foreign via at 0.20mm!
    for s in pcb.segments:
        ovl, dist = check_via_segment_overlap(fv, s, 0.20, clearance_margin=0.0)
        assert not ovl, f"chord violated via clearance (dist={dist:.4f}): {s}"
    print(f"  PASS: simplify_micro_arcs simplified around foreign via ({len(segs)} -> {len(pcb.segments)} segs, 0 DRC)")


def test_simplify_micro_arcs_respects_locked_and_impedance():
    pts = [(1.0 + 0.025 * k, 0.01 * (k % 2)) for k in range(6)]
    segs_lock = [_seg(pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1], 1, locked=True) for k in range(5)]
    segs_imp = [_seg(pts[k][0], pts[k][1] + 2.0, pts[k + 1][0], pts[k + 1][1] + 2.0, 2) for k in range(5)]
    pcb = _pcb(segs_lock + segs_imp)
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'],
                          net_layer_widths={2: {'F.Cu': 0.2}})
    rem, nets_m, _, _ = simplify_micro_arcs([], pcb, None, clearance=0.2, config=cfg)
    assert rem == 0 and nets_m == 0, f"expected locked & impedance nets untouched, got rem={rem}"
    print("  PASS: simplify_micro_arcs respects locked & impedance-protected nets")


def main():
    test_check_cycles_no_phantom_micro_self_loops()
    test_simplify_micro_arcs_free_space_collapse()
    test_simplify_micro_arcs_respects_obstacle_clearance()
    test_simplify_micro_arcs_respects_locked_and_impedance()
    print("ALL PASS")
    return 0


if __name__ == '__main__':
    sys.exit(main())
