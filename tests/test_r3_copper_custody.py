#!/usr/bin/env python3
"""Unit tests for R3-2 silent copper-drop custody fixes:
  1. simplify_micro_arcs emits a dedicated writable cleanup result for modified
     input segments even when `results` is empty or contains only `is_existing_route`.
  2. restore_wide_net_widths emits a dedicated writable cleanup result for widened
     input segments even when `results` is empty or contains only `is_existing_route`.
  3. _fold_into_result always emits an `extends` entry when `prev.get('is_existing_route')`
     is True, even if `prev` is already present in `state.results`.
"""
import math
import os
import sys
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, 'py_router'), os.path.join(ROOT, 'py_tools')):
    if p not in sys.path:
        sys.path.insert(0, p)

from kicad_parser import Pad, Segment, Net, PCBData, Footprint
from routing_config import GridRouteConfig
from pcb_modification import simplify_micro_arcs, restore_wide_net_widths
from net_rescue import _fold_into_result

RUN_ALL_FAST_OK = True


def _pad(ref, num, x, y, net_id):
    return Pad(
        component_ref=ref, pad_number=num, global_x=x, global_y=y,
        local_x=0.0, local_y=0.0, size_x=0.6, size_y=0.6, shape='rect',
        layers=['F.Cu'], net_id=net_id, net_name=f'/N{net_id}',
        rotation=0.0, drill=0.0, pad_type='smd',
    )


def _pcb(segs, pads):
    by_net = {}
    fps = {}
    for p in pads:
        by_net.setdefault(p.net_id, []).append(p)
        fp = fps.setdefault(p.component_ref, Footprint(
            p.component_ref, 'FP', p.global_x, p.global_y, 0.0, 'F.Cu', []))
        fp.pads.append(p)
    nets = {nid: Net(nid, f'/N{nid}') for nid in (set(by_net) | {s.net_id for s in segs})}
    bi = SimpleNamespace(
        copper_layers=['F.Cu', 'B.Cu'],
        board_bounds=(-5.0, -5.0, 20.0, 20.0),
        board_outline=[], keepouts=[],
    )
    return PCBData(board_info=bi, nets=nets, footprints=fps,
                   vias=[], segments=list(segs), pads_by_net=by_net, zones=[])


def test_simplify_micro_arcs_input_copper_custody():
    pts = [(1.0 + 0.025 * k, 0.015 * math.sin(math.pi * k / 8.0)) for k in range(9)]
    segs = [Segment(0.0, 0.0, pts[0][0], pts[0][1], 0.2, 'F.Cu', 1)]
    for k in range(8):
        segs.append(Segment(pts[k][0], pts[k][1], pts[k + 1][0], pts[k + 1][1], 0.2, 'F.Cu', 1))
    segs.append(Segment(pts[-1][0], pts[-1][1], 3.0, 0.0, 0.2, 'F.Cu', 1))
    pcb = _pcb(segs, [_pad('U1', '1', 0.0, 0.0, 1), _pad('U2', '1', 3.0, 0.0, 1)])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'])

    # results holds ONLY an is_existing_route entry (writer skips it!)
    existing = {'net_id': 1, 'new_segments': list(segs), 'new_vias': [], 'is_existing_route': True}
    results = [existing]
    rem, nets_m, orig_rm, added = simplify_micro_arcs(
        results, pcb, None, clearance=0.2, keep_input_copper=False, config=cfg)

    assert rem > 0 and nets_m == 1
    assert len(orig_rm) >= 2, "expected replaced input segments in orig_to_remove"
    assert len(added) >= 1, "expected replacement segments in added_all"
    writable = [r for r in results if not r.get('is_existing_route')]
    assert len(writable) == 1, f"expected dedicated writable cleanup entry, got {results}"
    assert set(id(s) for s in writable[0]['new_segments']) == set(id(s) for s in added)
    print("  PASS: simplify_micro_arcs emits dedicated writable entry for input copper")


def test_restore_wide_net_widths_input_copper_custody():
    s = Segment(0.0, 0.0, 8.0, 0.0, 0.2, 'F.Cu', 1)
    pcb = _pcb([s], [_pad('U1', '1', 0.0, 0.0, 1), _pad('U2', '1', 8.0, 0.0, 1)])
    cfg = GridRouteConfig(track_width=0.2, clearance=0.2, layers=['F.Cu', 'B.Cu'],
                          power_net_widths={1: 0.6})

    # Empty writable results list (e.g. cleanup pass on board with only pre-existing copper)
    results = []
    n, nets_n, orig_rm, added, st = restore_wide_net_widths(
        results, pcb, None, clearance=0.2, keep_input_copper=False, config=cfg)

    assert n == 1 and nets_n == 1
    assert orig_rm == [s], f"expected original input seg in orig_to_remove, got {orig_rm}"
    assert len(added) == 1 and abs(added[0].width - 0.6) < 1e-6
    writable = [r for r in results if not r.get('is_existing_route')]
    assert len(writable) == 1 and writable[0]['new_segments'] == added
    print("  PASS: restore_wide_net_widths emits dedicated writable entry for widened input copper")


def test_fold_into_result_emits_extends_for_existing_in_results():
    prev = {'net_id': 7, 'new_segments': [], 'new_vias': [], 'is_existing_route': True}
    state = SimpleNamespace(results=[prev])
    s_new = Segment(0.0, 0.0, 2.0, 0.0, 0.2, 'F.Cu', 7)
    merged = {'net_name': '/D0', 'net_id': 7, 'new_segments': [s_new], 'new_vias': [], 'iterations': 12}

    _fold_into_result(state, prev, merged)
    ext = [r for r in state.results if r.get('extends') is prev]
    assert len(ext) == 1, f"expected extends entry even when prev is in state.results, got {state.results}"
    assert ext[0]['new_segments'] == [s_new]
    assert not ext[0].get('is_existing_route')
    print("  PASS: _fold_into_result always emits writable extends entry for is_existing_route")


def main():
    test_simplify_micro_arcs_input_copper_custody()
    test_restore_wide_net_widths_input_copper_custody()
    test_fold_into_result_emits_extends_for_existing_in_results()
    print("ALL PASS")
    return 0


if __name__ == '__main__':
    sys.exit(main())
