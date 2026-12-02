#!/usr/bin/env python3
"""Unit tests for R2-4 rescue speedup & narrowing ledger dedupe."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, 'py_router'), os.path.join(ROOT, 'py_tools')):
    if p not in sys.path:
        sys.path.insert(0, p)

from types import SimpleNamespace
from kicad_parser import Pad, Segment, Net, PCBData, Footprint
from routing_config import GridRouteConfig
from net_rescue import _static_pad_escape_clearance_bound, _rescue_rungs
import fab_tiers

RUN_ALL_FAST_OK = True


def _pad(ref, num, x, y, net_id, sx=0.20, sy=0.90):
    return Pad(component_ref=ref, pad_number=num, global_x=x, global_y=y,
               local_x=0, local_y=0, size_x=sx, size_y=sy, shape='rect',
               layers=['F.Cu'], net_id=net_id, net_name=f'/N{net_id}',
               rotation=0.0, drill=0.0, pad_type='smd')


def test_impossible_rung_pruned_on_fine_pitch_pin():
    # 0.40mm pitch QFN row: net 1 pin at x=0 flanked by foreign pins at x=-0.4, +0.4
    p_left = _pad('U1', '1', -0.4, 0.0, 2)
    p_mid = _pad('U1', '2', 0.0, 0.0, 1)
    p_right = _pad('U1', '3', 0.4, 0.0, 3)
    p_far = _pad('R1', '1', 10.0, 0.0, 1, sx=0.8, sy=0.8)
    fp1 = Footprint('U1', 'QFN-32', 0.0, 0.0, 0.0, 'F.Cu', [p_left, p_mid, p_right])
    fp2 = Footprint('R1', 'R_0603', 10.0, 0.0, 0.0, 'F.Cu', [p_far])
    bi = SimpleNamespace(copper_layers=['F.Cu', 'B.Cu'],
                         board_bounds=(-5, -5, 15, 15),
                         board_outline=[], keepouts=[])
    pcb = PCBData(
        board_info=bi,
        nets={1: Net(1, '/N1'), 2: Net(2, '/N2'), 3: Net(3, '/N3')},
        footprints={'U1': fp1, 'R1': fp2},
        vias=[], segments=[],
        pads_by_net={1: [p_mid, p_far], 2: [p_left], 3: [p_right]},
    )
    # At track_w=0.30, edge-to-edge gap from (0, +/-0.45) to x=+/-0.30 is 0.30mm,
    # minus w/2=0.15 -> bound=0.15mm! So clearance=0.25mm must be pruned.
    bnd = _static_pad_escape_clearance_bound(pcb, 1, 0.30, 0.50, ['F.Cu', 'B.Cu'])
    assert bnd is not None and bnd < 0.16, f"expected tight bound < 0.16, got {bnd}"
    cfg = GridRouteConfig(track_width=0.30, clearance=0.25, grid_step=0.1,
                          via_size=0.50, via_drill=0.25,
                          layers=['F.Cu', 'B.Cu'])
    rungs = _rescue_rungs(cfg, 0.025, pcb, 1)
    assert len(rungs) >= 1, "must keep at least the tightest feasible rungs"
    assert all(r.clearance < 0.24 for r in rungs), \
        f"expected impossible 0.25mm rung pruned, got {[r.clearance for r in rungs]}"

    # Once p_mid has a same-net stub touching it, it's no longer bare -> no pruning
    pcb.segments.append(Segment(0.0, 0.0, 0.0, 2.0, 0.15, 'F.Cu', 1))
    bnd2 = _static_pad_escape_clearance_bound(pcb, 1, 0.30, 0.50, ['F.Cu', 'B.Cu'])
    assert bnd2 is None, f"expected None once pad has copper, got {bnd2}"
    print("  PASS: impossible rescue rungs pruned on flanked fine-pitch pins")


def test_escalation_summary_coalesces_narrowing_rows():
    fab_tiers.reset_ledger()
    for _ in range(50):
        fab_tiers.note_narrowing(7, 'clearance', 0.25, 0.10, 'net rescue', count=1)
    fab_tiers.note_narrowing(7, 'track_width', 0.30, 0.127, 'net rescue', count=2)
    s = fab_tiers.escalation_summary()
    assert len(s['narrowed']) == 2, f"expected 2 coalesced rows, got {len(s['narrowed'])}"
    assert s['count'] == 52, f"expected total count 52, got {s['count']}"
    by_k = {r['kind']: r['count'] for r in s['narrowed']}
    assert by_k == {'clearance': 50, 'track_width': 2}, by_k
    fab_tiers.reset_ledger()
    print("  PASS: escalation_summary coalesces repeated narrowing rows")


def main():
    test_impossible_rung_pruned_on_fine_pitch_pin()
    test_escalation_summary_coalesces_narrowing_rows()
    print("ALL PASS")
    return 0


if __name__ == '__main__':
    sys.exit(main())
