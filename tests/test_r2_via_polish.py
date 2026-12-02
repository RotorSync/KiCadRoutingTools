#!/usr/bin/env python3
"""Unit tests for R2-3 post-route high-via net rip-and-polish."""
import os
import sys
from types import SimpleNamespace
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, 'py_router'), os.path.join(ROOT, 'py_tools')):
    if p not in sys.path:
        sys.path.insert(0, p)

from kicad_parser import Pad, Segment, Via, Net, PCBData, Footprint, Zone
from routing_config import GridRouteConfig
import net_rescue
from net_rescue import polish_high_via_nets

RUN_ALL_FAST_OK = True


def _pad(ref, num, x, y, net_id, layer='F.Cu'):
    return Pad(
        component_ref=ref, pad_number=num, global_x=x, global_y=y,
        local_x=0.0, local_y=0.0, size_x=0.6, size_y=0.6, shape='rect',
        layers=[layer], net_id=net_id, net_name=f'/N{net_id}',
        rotation=0.0, drill=0.0, pad_type='smd',
    )


def _make_state(with_bcu_zone=True, with_foreign_blocker=False):
    p1 = _pad('U1', '1', 0.0, 0.0, 1)
    p2 = _pad('U2', '1', 6.0, 0.0, 1)
    fps = {
        'U1': Footprint('U1', 'FP', 0.0, 0.0, 0.0, 'F.Cu', [p1]),
        'U2': Footprint('U2', 'FP', 6.0, 0.0, 0.0, 'F.Cu', [p2]),
    }
    # Current route: 2 vias hopping to B.Cu from (1,0) to (5,0)
    s1 = Segment(0.0, 0.0, 1.0, 0.0, 0.2, 'F.Cu', 1)
    s2 = Segment(1.0, 0.0, 5.0, 0.0, 0.2, 'B.Cu', 1)
    s3 = Segment(5.0, 0.0, 6.0, 0.0, 0.2, 'F.Cu', 1)
    v1 = Via(1.0, 0.0, 0.45, 0.25, ['F.Cu', 'B.Cu'], 1)
    v2 = Via(5.0, 0.0, 0.45, 0.25, ['F.Cu', 'B.Cu'], 1)
    segs = [s1, s2, s3]
    if with_foreign_blocker:
        # Foreign F.Cu trace crossing (3, -2) to (3, 2)
        segs.append(Segment(3.0, -2.0, 3.0, 2.0, 0.2, 'F.Cu', 2))
    zones = []
    if with_bcu_zone:
        zones.append(Zone(net_id=99, net_name='GND', layer='B.Cu',
                          polygon=[(-5, -5), (10, -5), (10, 5), (-5, 5)]))
    bi = SimpleNamespace(
        copper_layers=['F.Cu', 'B.Cu'],
        board_bounds=(-5.0, -5.0, 10.0, 5.0),
        board_outline=[], keepouts=[],
    )
    pcb = PCBData(
        board_info=bi,
        nets={1: Net(1, '/N1'), 2: Net(2, '/N2'), 99: Net(99, 'GND')},
        footprints=fps,
        vias=[v1, v2],
        segments=segs,
        pads_by_net={1: [p1, p2]},
        zones=zones,
    )
    cfg = GridRouteConfig(
        track_width=0.20, clearance=0.20, grid_step=0.1,
        via_size=0.45, via_drill=0.25, layers=['F.Cu', 'B.Cu'],
    )
    res1 = {'net_name': '/N1', 'net_id': 1, 'new_segments': [s1, s2, s3],
            'new_vias': [v1, v2], 'iterations': 20}
    state = SimpleNamespace(
        pcb_data=pcb,
        config=cfg,
        results=[res1],
        routed_results={1: res1},
        routed_net_ids=[1],
        all_unrouted_net_ids=set(),
        track_proximity_cache={},
        layer_map={'F.Cu': 0, 'B.Cu': 1},
        working_obstacles=object(),
        net_obstacles_cache={1: object()},
        ripped_route_layer_costs=None,
        ripped_route_via_positions=None,
    )
    return pcb, cfg, state


def test_accepts_clean_via_reduction():
    pcb, cfg, state = _make_state(with_bcu_zone=True)

    def fake_route(pcb_data, net_id, pcfg, obs, **kw):
        assert pcfg.via_cost >= 350, f"expected elevated via_cost, got {pcfg.via_cost}"
        assert pcfg.direction_preference_cost <= 50
        assert (pcfg.layer_costs[1] < 0 or pcfg.layer_costs[1] >= 2.5), f"expected B.Cu forbidden or >= 2.5, got {pcfg.layer_costs}"
        s = Segment(0.0, 0.0, 6.0, 0.0, 0.2, 'F.Cu', 1)
        return {'net_id': 1, 'new_segments': [s], 'new_vias': [], 'iterations': 5}

    with patch('routing_context.prepare_obstacles_inplace', return_value=([], [])), \
         patch('routing_context.restore_obstacles_inplace'), \
         patch('obstacle_cache.refresh_net_obstacles'), \
         patch('single_ended_routing.route_net_with_obstacles', side_effect=fake_route):
        out = polish_high_via_nets(state, [('/N1', 1)])

    assert out is not None and out['improved'] == 1 and out['vias_saved'] == 2, out
    assert len(pcb.vias) == 0 and len(state.routed_results[1]['new_vias']) == 0
    assert len(state.routed_results[1]['new_segments']) == 1
    print("  PASS: accepts clean 2 -> 0 via polish and respects 2L B.Cu plane cost")


def test_rejects_drc_short_and_2l_bcu_slicing():
    # Case A: new route crosses foreign F.Cu trace -> rollback verbatim
    pcb, cfg, state = _make_state(with_bcu_zone=True, with_foreign_blocker=True)
    orig_segs = list(pcb.segments)
    orig_vias = list(pcb.vias)

    def fake_short(pcb_data, net_id, pcfg, obs, **kw):
        s = Segment(0.0, 0.0, 6.0, 0.0, 0.2, 'F.Cu', 1)
        return {'net_id': 1, 'new_segments': [s], 'new_vias': [], 'iterations': 5}

    with patch('routing_context.prepare_obstacles_inplace', return_value=([], [])), \
         patch('routing_context.restore_obstacles_inplace'), \
         patch('obstacle_cache.refresh_net_obstacles'), \
         patch('single_ended_routing.route_net_with_obstacles', side_effect=fake_short):
        out = polish_high_via_nets(state, [('/N1', 1)])

    assert out is not None and out['improved'] == 0, out
    assert pcb.segments == orig_segs and pcb.vias == orig_vias

    # Case B: saves 1 via by slicing MORE B.Cu on a 2L ground-plane board -> rejected!
    pcb2, cfg2, state2 = _make_state(with_bcu_zone=True, with_foreign_blocker=False)
    orig_segs2 = list(pcb2.segments)
    orig_vias2 = list(pcb2.vias)

    def fake_slice_bcu(pcb_data, net_id, pcfg, obs, **kw):
        s1 = Segment(0.0, 0.0, 0.5, 0.0, 0.2, 'F.Cu', 1)
        s2 = Segment(0.5, 0.0, 6.0, 0.0, 0.2, 'B.Cu', 1)  # 5.5mm > 4.0mm old B.Cu!
        v1 = Via(0.5, 0.0, 0.45, 0.25, ['F.Cu', 'B.Cu'], 1)
        return {'net_id': 1, 'new_segments': [s1, s2], 'new_vias': [v1], 'iterations': 5}

    with patch('routing_context.prepare_obstacles_inplace', return_value=([], [])), \
         patch('routing_context.restore_obstacles_inplace'), \
         patch('obstacle_cache.refresh_net_obstacles'), \
         patch('single_ended_routing.route_net_with_obstacles', side_effect=fake_slice_bcu):
        out2 = polish_high_via_nets(state2, [('/N1', 1)])

    assert out2 is not None and out2['improved'] == 0, out2
    assert pcb2.segments == orig_segs2 and pcb2.vias == orig_vias2
    print("  PASS: rejects DRC shorts and 2L B.Cu ground-plane slicing verbatim")


def test_skips_protected_and_locked_nets():
    pcb, cfg, state = _make_state(with_bcu_zone=False)
    cfg.net_layer_widths = {1: {'F.Cu': 0.25}}
    out = polish_high_via_nets(state, [('/N1', 1)])
    assert out is None, f"expected impedance net skipped, got {out}"

    cfg.net_layer_widths = {}
    pcb.segments[0].locked = True
    out2 = polish_high_via_nets(state, [('/N1', 1)])
    assert out2 is None, f"expected locked net skipped, got {out2}"
    print("  PASS: skips impedance-protected and locked nets")




def test_respects_asymmetric_layer_costs_without_pour_zone():
    # Board with NO pour zones, but asymmetric layer_costs=[1.0, 3.0] (e.g. swbox_r3/splitflap)
    pcb, cfg, state = _make_state(with_bcu_zone=False, with_foreign_blocker=False)
    cfg.layer_costs = [1.0, 3.0]
    orig_segs = list(pcb.segments)
    orig_vias = list(pcb.vias)

    def fake_slice_bcu(pcb_data, net_id, pcfg, obs, **kw):
        # Reject Phase 1 F.Cu-only
        if pcfg.layer_costs[1] < 0:
            return {'failed': True}
        # Phase 2 tries to save 1 via by slicing MORE B.Cu (5.5mm > 4.0mm)
        s1 = Segment(0.0, 0.0, 0.5, 0.0, 0.2, 'F.Cu', 1)
        s2 = Segment(0.5, 0.0, 6.0, 0.0, 0.2, 'B.Cu', 1)
        v1 = Via(0.5, 0.0, 0.45, 0.25, ['F.Cu', 'B.Cu'], 1)
        return {'net_id': 1, 'new_segments': [s1, s2], 'new_vias': [v1], 'iterations': 5}

    with patch('routing_context.prepare_obstacles_inplace', return_value=([], [])), \
         patch('routing_context.restore_obstacles_inplace'), \
         patch('obstacle_cache.refresh_net_obstacles'), \
         patch('single_ended_routing.route_net_with_obstacles', side_effect=fake_slice_bcu):
        out = polish_high_via_nets(state, [('/N1', 1)])

    assert out is not None and out['improved'] == 0, out
    assert pcb.segments == orig_segs and pcb.vias == orig_vias
    print("  PASS: respects asymmetric layer_costs=[1.0, 3.0] even without pour zones")


def main():
    test_accepts_clean_via_reduction()
    test_rejects_drc_short_and_2l_bcu_slicing()
    test_skips_protected_and_locked_nets()
    test_respects_asymmetric_layer_costs_without_pour_zone()
    print("ALL PASS")
    return 0


if __name__ == '__main__':
    sys.exit(main())
