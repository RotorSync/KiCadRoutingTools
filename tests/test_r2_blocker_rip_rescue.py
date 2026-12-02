#!/usr/bin/env python3
"""Unit tests for R2-1 transactional blocker-rip rescue & unrouted-pad shadow guard."""
import os
import sys
from types import SimpleNamespace
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, 'py_router'), os.path.join(ROOT, 'py_tools')):
    if p not in sys.path:
        sys.path.insert(0, p)

from kicad_parser import Pad, Segment, Via, Net, PCBData, Footprint
from routing_config import GridRouteConfig
import net_rescue
from net_rescue import (
    rescue_with_blocker_rip,
    _unrouted_pad_shadow_rows,
)

RUN_ALL_FAST_OK = True


def _pad(ref, num, x, y, net_id, layer='F.Cu', sx=0.5, sy=0.5, drill=0.0):
    return Pad(
        component_ref=ref, pad_number=num, global_x=x, global_y=y,
        local_x=0.0, local_y=0.0, size_x=sx, size_y=sy, shape='rect',
        layers=[layer] if drill == 0.0 else ['F.Cu', 'B.Cu'],
        net_id=net_id, net_name=f'/N{net_id}',
        rotation=0.0, drill=drill,
        pad_type='smd' if drill == 0.0 else 'thru_hole',
    )


def _make_board_and_state():
    # Net 1 (stranded): pads at (0, 0) and (6, 0) on F.Cu
    # Net 2 (blocker): pads at (0, -2) and (0, 2) on F.Cu, currently routed straight
    # through (0, 0) on B.Cu right underneath Net 1's pad!
    p1a = _pad('U1', '1', 0.0, 0.0, 1)
    p1b = _pad('U2', '1', 6.0, 0.0, 1)
    p2a = _pad('R1', '1', 0.0, -2.0, 2)
    p2b = _pad('R2', '1', 0.0, 2.0, 2)
    fps = {
        'U1': Footprint('U1', 'FP', 0.0, 0.0, 0.0, 'F.Cu', [p1a]),
        'U2': Footprint('U2', 'FP', 6.0, 0.0, 0.0, 'F.Cu', [p1b]),
        'R1': Footprint('R1', 'FP', 0.0, -2.0, 0.0, 'F.Cu', [p2a]),
        'R2': Footprint('R2', 'FP', 0.0, 2.0, 0.0, 'F.Cu', [p2b]),
    }
    b_seg = Segment(0.0, -2.0, 0.0, 2.0, 0.20, 'B.Cu', 2)
    b_v1 = Via(0.0, -2.0, 0.45, 0.25, ['F.Cu', 'B.Cu'], 2)
    b_v2 = Via(0.0, 2.0, 0.45, 0.25, ['F.Cu', 'B.Cu'], 2)
    bi = SimpleNamespace(
        copper_layers=['F.Cu', 'B.Cu'],
        board_bounds=(-5.0, -5.0, 10.0, 5.0),
        board_outline=[], keepouts=[],
    )
    pcb = PCBData(
        board_info=bi,
        nets={1: Net(1, '/N1'), 2: Net(2, '/N2')},
        footprints=fps,
        vias=[b_v1, b_v2],
        segments=[b_seg],
        pads_by_net={1: [p1a, p1b], 2: [p2a, p2b]},
        zones=[],
    )
    cfg = GridRouteConfig(
        track_width=0.20, clearance=0.20, grid_step=0.1,
        via_size=0.45, via_drill=0.25, layers=['F.Cu', 'B.Cu'],
    )
    b_res = {
        'net_name': '/N2', 'net_id': 2,
        'new_segments': [b_seg], 'new_vias': [b_v1, b_v2],
        'iterations': 10,
    }
    state = SimpleNamespace(
        pcb_data=pcb,
        config=cfg,
        results=[b_res],
        routed_results={2: b_res},
        remaining_net_ids=[1],
        routed_net_ids=[2],
        working_obstacles=None,
        net_obstacles_cache=None,
    )
    return pcb, cfg, state


def test_noop_when_all_connected():
    pcb, cfg, state = _make_board_and_state()
    s1 = Segment(0.0, 0.0, 6.0, 0.0, 0.20, 'F.Cu', 1)
    pcb.segments.append(s1)
    r1 = {'net_name': '/N1', 'net_id': 1, 'new_segments': [s1], 'new_vias': []}
    state.results.append(r1)
    state.routed_results[1] = r1
    out = rescue_with_blocker_rip(state, [('/N1', 1), ('/N2', 2)])
    assert out is None, f"expected None when all nets connected, got {out}"
    print("  PASS: no-op when all nets are connected")


def test_transactional_commit_on_clean_recovery():
    pcb, cfg, state = _make_board_and_state()

    def fake_attempt(pcb_data, net_id, gap, config, net_clearances, **kw):
        if net_id == 1:
            s = Segment(0.0, 0.0, 6.0, 0.0, 0.20, 'F.Cu', 1)
            return {'net_id': 1, 'new_segments': [s], 'new_vias': [], 'iterations': 5}, cfg
        elif net_id == 2:
            s1 = Segment(0.0, -2.0, -2.0, -2.0, 0.20, 'B.Cu', 2)
            s2 = Segment(-2.0, -2.0, -2.0, 2.0, 0.20, 'B.Cu', 2)
            s3 = Segment(-2.0, 2.0, 0.0, 2.0, 0.20, 'B.Cu', 2)
            v1 = Via(0.0, -2.0, 0.45, 0.25, ['F.Cu', 'B.Cu'], 2)
            v2 = Via(0.0, 2.0, 0.45, 0.25, ['F.Cu', 'B.Cu'], 2)
            return {'net_id': 2, 'new_segments': [s1, s2, s3],
                    'new_vias': [v1, v2], 'iterations': 8}, cfg
        return None, None

    with patch.object(net_rescue, '_attempt_edge', side_effect=fake_attempt):
        out = rescue_with_blocker_rip(state, [('/N1', 1), ('/N2', 2)])

    assert out is not None and out['recovered'] == ['/N1'], f"expected /N1 recovered, got {out}"
    assert 1 in state.routed_results and 1 in state.routed_net_ids
    assert 1 not in state.remaining_net_ids
    assert net_rescue._net_component_info(pcb, 1)[0] == 1
    assert net_rescue._net_component_info(pcb, 2)[0] == 1
    assert len(state.routed_results[2]['new_segments']) == 3
    print("  PASS: transactional commit when stranded net & blocker reconnect cleanly")


def test_transactional_rollback_when_blocker_fails_or_drc_violated():
    # Case A: blocker cannot reconnect -> verbatim rollback
    pcb, cfg, state = _make_board_and_state()
    orig_segs = list(pcb.segments)
    orig_vias = list(pcb.vias)

    def fake_blocker_fails(pcb_data, net_id, gap, config, net_clearances, **kw):
        if net_id == 1:
            s = Segment(0.0, 0.0, 6.0, 0.0, 0.20, 'F.Cu', 1)
            return {'net_id': 1, 'new_segments': [s], 'new_vias': [], 'iterations': 5}, cfg
        return None, None

    with patch.object(net_rescue, '_attempt_edge', side_effect=fake_blocker_fails):
        out = rescue_with_blocker_rip(state, [('/N1', 1), ('/N2', 2)])
    assert out is not None and out['recovered'] == [] and out['unrecovered'] == ['/N1']
    assert pcb.segments == orig_segs and pcb.vias == orig_vias
    assert 1 not in state.routed_results

    # Case B: blocker reconnects BY CROSSING net 1 on F.Cu (hard DRC short!) -> verbatim rollback
    pcb2, cfg2, state2 = _make_board_and_state()
    orig_segs2 = list(pcb2.segments)
    orig_vias2 = list(pcb2.vias)

    def fake_drc_short(pcb_data, net_id, gap, config, net_clearances, **kw):
        if net_id == 1:
            s = Segment(0.0, 0.0, 6.0, 0.0, 0.20, 'F.Cu', 1)
            return {'net_id': 1, 'new_segments': [s], 'new_vias': [], 'iterations': 5}, cfg2
        elif net_id == 2:
            s1 = Segment(0.0, -2.0, 1.0, -2.0, 0.20, 'F.Cu', 2)
            s2 = Segment(1.0, -2.0, 1.0, 2.0, 0.20, 'F.Cu', 2)
            s3 = Segment(1.0, 2.0, 0.0, 2.0, 0.20, 'F.Cu', 2)
            return {'net_id': 2, 'new_segments': [s1, s2, s3], 'new_vias': [], 'iterations': 5}, cfg2
        return None, None

    with patch.object(net_rescue, '_attempt_edge', side_effect=fake_drc_short):
        out2 = rescue_with_blocker_rip(state2, [('/N1', 1), ('/N2', 2)])
    assert out2 is not None and out2['recovered'] == [] and out2['unrecovered'] == ['/N1'], out2
    assert pcb2.segments == orig_segs2 and pcb2.vias == orig_vias2
    assert 1 not in state2.routed_results
    print("  PASS: strict transactional rollback on blocker failure and DRC short")


def test_unrouted_pad_shadow_rows():
    pcb, cfg, _state = _make_board_and_state()
    rows = _unrouted_pad_shadow_rows(
        cfg, pcb, net_id=2, pending_pad_nets={1, 2},
        window_bounds=(-2.0, -2.0, 2.0, 2.0),
    )
    assert rows is not None and len(rows) > 0, "expected shadow rows under pending net 1 SMD pad"
    assert set(rows[:, 0].tolist()) == {1}, f"expected shadow only on non-pad layer 1, got {set(rows[:, 0].tolist())}"
    assert int(rows[0, 3]) > 0
    print("  PASS: unrouted-pad shadow guard stamps soft cost on non-pad layers only")


def main():
    test_noop_when_all_connected()
    test_transactional_commit_on_clean_recovery()
    test_transactional_rollback_when_blocker_fails_or_drc_violated()
    test_unrouted_pad_shadow_rows()
    print("ALL PASS")
    return 0


if __name__ == '__main__':
    sys.exit(main())
