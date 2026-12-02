#!/usr/bin/env python3
"""Unit tests for cycle pruning and StrictRemovalModel fixes.

Verifies all five fixes:
  1. StrictRemovalModel preserves baseline (strict_comps, strict_disc) on
     physically-connected nets with an off-center via-in-pad instead of
     aborting cleanup for the entire net.
  2. prune_redundant_cycles frees redundant droppable vias when breaking a
     loop, while refusing to orphan locked/non-droppable vias.
  3. prune_redundant_cycles splits a segment A--T--B at an interior T-junction
     when A--T closes a loop while T--B is load-bearing.
  4. prune_redundant_cycles detects loops closing through two points on one
     SMD pad (and uses pad_is_plated_through, not bare pad.drill > 0).
  5. prune_redundant_cycles and collapse_strict_redundant use pour_zones() so
     teardrop zones do not suppress cleanup on signal nets.

    python3 tests/test_cycle_prune_fixes.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, 'py_router'), os.path.join(ROOT, 'py_tools')):
    if p not in sys.path:
        sys.path.insert(0, p)

from types import SimpleNamespace
from kicad_parser import Pad, Via, Segment, Net, PCBData, Zone
from pcb_modification import (
    StrictRemovalModel,
    collapse_strict_redundant,
    prune_redundant_cycles,
)
from check_connected import check_net_connectivity
from check_cycles import net_cyclomatic

RUN_ALL_FAST_OK = True


def _pad(ref, x, y, net_id=7, sx=0.8, sy=0.8, layers=None, drill=0.0,
         pad_type='smd'):
    return Pad(component_ref=ref, pad_number='1', global_x=x, global_y=y,
               local_x=0, local_y=0, size_x=sx, size_y=sy, shape='rect',
               layers=list(layers or ['F.Cu']), net_id=net_id,
               net_name=f'/N{net_id}', rotation=0.0, drill=drill,
               pad_type=pad_type)


def _seg(x1, y1, x2, y2, net_id=7, layer='F.Cu', w=0.2, locked=False):
    return Segment(start_x=x1, start_y=y1, end_x=x2, end_y=y2,
                   width=w, layer=layer, net_id=net_id, locked=locked)


def _pcb(segments, vias, pads, zones=None):
    by_net = {}
    for p in pads:
        by_net.setdefault(p.net_id, []).append(p)
    return PCBData(
        board_info=SimpleNamespace(copper_layers=['F.Cu', 'B.Cu']),
        nets={7: Net(net_id=7, name='/N7')},
        footprints={},
        vias=list(vias),
        segments=list(segments),
        pads_by_net=by_net,
        zones=list(zones or []),
    )


def test_strict_model_offcenter_via_in_pad():
    # Pad U1 at (0,0) 1.6x1.6 has an off-center via-in-pad at (0.5, 0) --
    # physically connected to U1, but outside strict via_in_pad_margin=0.02.
    # Elsewhere on the net there is a redundant parallel detour.
    p1 = _pad('U1', 0.0, 0.0, sx=1.6, sy=1.6)
    p2 = _pad('U2', 10.0, 0.0, sx=0.8, sy=0.8)
    v_in_pad = Via(x=0.5, y=0.0, size=0.6, drill=0.3, layers=['F.Cu', 'B.Cu'], net_id=7)
    live = _seg(0.5, 0.0, 10.0, 0.0)
    det1 = _seg(0.5, 0.0, 5.0, 3.0)
    det2 = _seg(5.0, 3.0, 10.0, 0.0)
    pcb = _pcb([live, det1, det2], [v_in_pad], [p1, p2])

    m = StrictRemovalModel(7, pcb.segments, pcb.vias, [p1, p2], ['F.Cu', 'B.Cu'])
    assert m.valid, "StrictRemovalModel should stay valid on physically-connected off-center via-in-pad"

    n, _ = collapse_strict_redundant([], pcb, None)
    assert n == 2, f"expected 2 detour segments removed, got {n}"
    assert live in pcb.segments and det1 not in pcb.segments and det2 not in pcb.segments
    r = check_net_connectivity(7, pcb.segments, pcb.vias, [p1, p2], [])
    assert r['connected'], f"net disconnected after strict collapse: {r}"
    print("  PASS: StrictRemovalModel cleans loop on net with off-center via-in-pad")


def test_cycle_prune_frees_droppable_via():
    # Direct F.Cu path (0,0)->(10,0), plus a redundant loop through a via at (5,3)
    # going F.Cu -> B.Cu -> F.Cu (v2 at (10,0) shared with pad).
    p1 = _pad('U1', 0.0, 0.0)
    p2 = _pad('U2', 10.0, 0.0)
    v_loop = Via(x=5.0, y=3.0, size=0.6, drill=0.3, layers=['F.Cu', 'B.Cu'], net_id=7)
    v_end = Via(x=10.0, y=0.0, size=0.6, drill=0.3, layers=['F.Cu', 'B.Cu'], net_id=7)
    direct = _seg(0.0, 0.0, 10.0, 0.0, layer='F.Cu')
    leg1 = _seg(0.0, 0.0, 5.0, 3.0, layer='F.Cu')
    leg2 = _seg(5.0, 3.0, 10.0, 0.0, layer='B.Cu')
    pcb = _pcb([direct, leg1, leg2], [v_loop, v_end], [p1, p2])
    wl = [{'new_segments': [direct, leg1, leg2], 'new_vias': [v_loop, v_end]}]

    # First pass removes one loop leg; freeing v_loop should be allowed if both
    # legs are gone, or removing the longer leg should not be blocked by via support.
    n_rem, _, _ = prune_redundant_cycles(wl, pcb, None)
    assert n_rem >= 1, f"expected redundant via-loop segment removed, got {n_rem}"
    cyc, _, _, _ = net_cyclomatic(pcb.segments, pcb.vias, [p1, p2])
    assert cyc == 0, f"expected 0 cycles left, got {cyc}"
    r = check_net_connectivity(7, pcb.segments, pcb.vias, [p1, p2], [])
    assert r['connected'], f"net disconnected: {r}"
    print("  PASS: prune_redundant_cycles breaks loop through droppable via")


def test_cycle_prune_splits_at_mid_segment_tjunction():
    # Segment s_long runs (0,0) -> (10,0) with an interior T-junction at T=(5,0).
    # A shorter/alternate path (0,0)->(2,2)->(5,0) closes a loop on (0,0)--(5,0),
    # while (5,0)--(10,0) is load-bearing to reach U2 at (10,0).
    p1 = _pad('U1', 0.0, 0.0)
    p2 = _pad('U2', 10.0, 0.0)
    s_long = _seg(0.0, 0.0, 10.0, 0.0)  # length 10 (longest, gets dropped first on loop half)
    # Two short legs forming (0,0)->(2.5,0.5)->(5,0), each shorter than 5.0
    s_alt1 = _seg(0.0, 0.0, 2.5, 0.5)
    s_alt2 = _seg(2.5, 0.5, 5.0, 0.0)
    pcb = _pcb([s_long, s_alt1, s_alt2], [], [p1, p2])
    wl = [{'new_segments': [s_long, s_alt1, s_alt2], 'new_vias': []}]

    cyc0, _, _, _ = net_cyclomatic(pcb.segments, [], [p1, p2])
    assert cyc0 == 1, f"precondition: expected 1 cycle, got {cyc0}"

    n_rem, _, _ = prune_redundant_cycles(wl, pcb, None)
    assert n_rem >= 1, f"expected mid-segment T-junction loop split/pruned, got {n_rem}"
    cyc1, _, _, _ = net_cyclomatic(pcb.segments, [], [p1, p2])
    assert cyc1 == 0, f"expected 0 cycles after split prune, got {cyc1}"
    r = check_net_connectivity(7, pcb.segments, [], [p1, p2], [])
    assert r['connected'], f"net disconnected after split prune: {r}"
    print("  PASS: prune_redundant_cycles splits segment at interior T-junction")


def test_cycle_prune_smd_pad_loop():
    # Two traces connect U1(0,0) to two distinct points on wide SMD pad U2(10,0, 4x2mm).
    p1 = _pad('U1', 0.0, 0.0, sx=0.8, sy=0.8)
    p2 = _pad('U2', 10.0, 0.0, sx=4.0, sy=2.0)
    s1 = _seg(0.0, 0.0, 8.5, 0.0)   # lands on left side of U2
    s2 = _seg(0.0, 0.0, 11.5, 0.5)  # lands on right side of U2 (longer -> redundant)
    pcb = _pcb([s1, s2], [], [p1, p2])
    wl = [{'new_segments': [s1, s2], 'new_vias': []}]

    n_rem, _, _ = prune_redundant_cycles(wl, pcb, None)
    assert n_rem == 1, f"expected SMD-pad loop broken (1 removed), got {n_rem}"
    assert len(pcb.segments) == 1
    r = check_net_connectivity(7, pcb.segments, [], [p1, p2], [])
    assert r['connected'], f"net disconnected after SMD-pad loop prune: {r}"
    print("  PASS: prune_redundant_cycles breaks loop closing across SMD pad")


def test_teardrop_zone_does_not_suppress_cleanup():
    # A teardrop zone (not a pour zone) on net 7 must NOT suppress cycle pruning
    # or strict collapse.
    p1 = _pad('U1', 0.0, 0.0)
    p2 = _pad('U2', 10.0, 0.0)
    s1 = _seg(0.0, 0.0, 10.0, 0.0)
    s2 = _seg(0.0, 0.0, 5.0, 3.0)
    s3 = _seg(5.0, 3.0, 10.0, 0.0)
    td_zone = Zone(net_id=7, net_name='/N7', layer='F.Cu',
                   polygon=[(0, 0), (1, 0), (1, 1), (0, 1)],
                   teardrop=True)
    pcb = _pcb([s1, s2, s3], [], [p1, p2], zones=[td_zone])
    wl = [{'new_segments': [s1, s2, s3], 'new_vias': []}]

    n_rem, _, _ = prune_redundant_cycles(wl, pcb, None)
    assert n_rem >= 1, f"teardrop zone should not suppress cycle prune (got {n_rem})"
    cyc1, _, _, _ = net_cyclomatic(pcb.segments, [], [p1, p2])
    assert cyc1 == 0, f"expected 0 cycles, got {cyc1}"
    print("  PASS: teardrop zone does not suppress cycle pruning")


def main():
    test_strict_model_offcenter_via_in_pad()
    test_cycle_prune_frees_droppable_via()
    test_cycle_prune_splits_at_mid_segment_tjunction()
    test_cycle_prune_smd_pad_loop()
    test_teardrop_zone_does_not_suppress_cleanup()
    print("ALL PASS")
    return 0


if __name__ == '__main__':
    sys.exit(main())
