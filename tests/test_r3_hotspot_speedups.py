#!/usr/bin/env python3
"""Equivalence and performance tests for R3-3 O(N^2) hotspot optimizations."""
import math
import os
import sys
import time
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, 'py_router'), os.path.join(ROOT, 'py_tools')):
    if p not in sys.path:
        sys.path.insert(0, p)

from kicad_parser import Pad, Segment, Via, Net, PCBData, Footprint
from routing_config import GridRouteConfig
from pcb_modification import (
    _soft_joint_pairs,
    prune_redundant_cycles,
    eliminate_redundant_layer_hops,
    bump_copper_epoch,
)
from rip_up_reroute import _saved_route_colliders
from single_ended_routing import _foreign_seg_arrays
from check_connected import check_net_connectivity

RUN_ALL_FAST_OK = True


def _pad(ref, num, x, y, net_id, layer='F.Cu', sx=0.6, sy=0.6):
    return Pad(
        component_ref=ref, pad_number=num, global_x=x, global_y=y,
        local_x=0.0, local_y=0.0, size_x=sx, size_y=sy, shape='rect',
        layers=[layer], net_id=net_id, net_name=f'/N{net_id}',
        rotation=0.0, drill=0.0, pad_type='smd',
    )


def test_saved_route_colliders_equivalence_and_speed():
    # 400 foreign segments + 80 foreign vias spread over 100x100mm board
    foreign_segs = [
        Segment(float(i % 20) * 5.0, float(i // 20) * 5.0,
                float(i % 20) * 5.0 + 3.0, float(i // 20) * 5.0,
                0.2, 'F.Cu' if i % 2 == 0 else 'B.Cu', 2 + (i % 10))
        for i in range(400)
    ]
    foreign_vias = [
        Via(float(i % 10) * 10.0 + 1.0, float(i // 10) * 10.0 + 1.0,
            0.5, 0.25, ['F.Cu', 'B.Cu'], 20 + (i % 5))
        for i in range(80)
    ]
    # Exact colliding segment & via at (10.0, 10.0)
    hit_seg = Segment(10.0, 10.0, 13.0, 10.0, 0.2, 'F.Cu', 99)
    hit_via = Via(11.5, 10.2, 0.5, 0.25, ['F.Cu', 'B.Cu'], 98)
    foreign_segs.append(hit_seg)
    foreign_vias.append(hit_via)

    bi = SimpleNamespace(copper_layers=['F.Cu', 'B.Cu'])
    pcb = PCBData(board_info=bi, nets={}, footprints={},
                  vias=foreign_vias, segments=foreign_segs, pads_by_net={})

    saved = {
        'new_segments': [
            Segment(10.5, 10.05, 12.5, 10.05, 0.2, 'F.Cu', 1),
            Segment(50.0, 50.0, 52.0, 50.0, 0.2, 'B.Cu', 1),
        ],
        'new_vias': [Via(11.5, 10.4, 0.5, 0.25, ['F.Cu', 'B.Cu'], 1)],
    }
    t0 = time.time()
    hits = _saved_route_colliders(saved, pcb, [1], clearance=0.20, first_only=False)
    dt = time.time() - t0
    hit_ids = {id(obj) for _k, obj in hits}
    assert id(hit_seg) in hit_ids, "expected hit_seg detected"
    assert id(hit_via) in hit_ids, "expected hit_via detected"
    assert dt < 0.2, f"expected fast vectorized lookup, took {dt:.3f}s"

    hits_first = _saved_route_colliders(saved, pcb, [1], clearance=0.20, first_only=True)
    assert len(hits_first) == 1
    print(f"  PASS: _saved_route_colliders vectorized ({len(hits)} hits in {dt*1000:.1f}ms)")


def test_soft_joint_pairs_spatial_bucket_equivalence():
    # Build 60 free-standing dangles (> 24 bucket threshold) with 2 deliberate soft joints
    segs = []
    for i in range(30):
        x = float(i) * 3.0
        segs.append(Segment(x, 0.0, x + 1.0, 0.0, 0.20, 'F.Cu', 1))
    # Two intentional soft-joint pairs (gap = 0.08mm < (0.20+0.20)/2 = 0.20mm)
    segs.append(Segment(6.08, 0.0, 6.08, 2.0, 0.20, 'F.Cu', 1))
    segs.append(Segment(15.0, 0.09, 15.0, 2.0, 0.20, 'F.Cu', 1))
    # Add 25 pads (> 16 anchor grid threshold), anchoring the segment at x=0..1
    pads = [_pad(f'R{i}', '1', float(i) * 5.0, 10.0, 1) for i in range(24)]
    pads.append(_pad('U1', '1', 0.0, 0.0, 1))
    pairs = _soft_joint_pairs(segs, [], pads)
    assert len(pairs) == 2, f"expected exactly 2 soft-joint pairs, got {len(pairs)}: {pairs}"
    print("  PASS: _soft_joint_pairs spatial bucket matches exact geometry (2/2 pairs)")


def test_prune_redundant_cycles_early_skip_and_batch():
    # Net 1: clean tree (0 cycles) -> must early-skip without removing anything
    p1 = _pad('U1', '1', 0.0, 0.0, 1)
    p2 = _pad('U2', '1', 10.0, 0.0, 1)
    tree_segs = [Segment(float(i), 0.0, float(i + 1), 0.0, 0.2, 'F.Cu', 1) for i in range(10)]
    # Net 2: 8 redundant parallel loops (triggers batch validation path!)
    p3 = _pad('U3', '1', 0.0, 5.0, 2)
    p4 = _pad('U4', '1', 16.0, 5.0, 2)
    loop_segs = []
    for i in range(8):
        x0, x1 = float(i * 2), float((i + 1) * 2)
        loop_segs.append(Segment(x0, 5.0, x1, 5.0, 0.2, 'F.Cu', 2))
        loop_segs.append(Segment(x0, 5.0, x0, 6.0, 0.2, 'F.Cu', 2))
        loop_segs.append(Segment(x0, 6.0, x1, 6.0, 0.2, 'F.Cu', 2))
        loop_segs.append(Segment(x1, 6.0, x1, 5.0, 0.2, 'F.Cu', 2))
    bi = SimpleNamespace(copper_layers=['F.Cu', 'B.Cu'])
    pcb = PCBData(
        board_info=bi,
        nets={1: Net(1, '/TREE'), 2: Net(2, '/LOOPS')},
        footprints={},
        vias=[],
        segments=list(tree_segs) + list(loop_segs),
        pads_by_net={1: [p1, p2], 2: [p3, p4]},
        zones=[],
    )
    results = [
        {'net_id': 1, 'new_segments': list(tree_segs), 'new_vias': []},
        {'net_id': 2, 'new_segments': list(loop_segs), 'new_vias': []},
    ]
    n_rem, n_nets, _ = prune_redundant_cycles(results, pcb, None, clearance=0.2)
    assert n_nets == 1 and n_rem >= 8, f"expected >= 8 loop segs removed on 1 net, got rem={n_rem} nets={n_nets}"
    # Tree net untouched, loop net still 100% connected
    assert len([s for s in pcb.segments if s.net_id == 1]) == 10
    # Self-loop segment inside one pad/endpoint (len(nodes)==1) must NOT be skipped
    sl = Segment(0.0, 0.0, 0.01, 0.0, 0.2, 'F.Cu', 1)
    pcb.segments.append(sl)
    results[0]['new_segments'].append(sl)
    n_rem_sl, _, _ = prune_redundant_cycles(results, pcb, {1}, clearance=0.2)
    assert n_rem_sl == 1, f"expected self-loop segment pruned, got {n_rem_sl}" 
    chk2 = check_net_connectivity(2, [s for s in pcb.segments if s.net_id == 2], [], [p3, p4])
    assert chk2.get('connected'), f"loop net disconnected after batch prune: {chk2}"
    print(f"  PASS: prune_redundant_cycles early-skip + batch removed {n_rem} loop segs cleanly")


def test_foreign_seg_arrays_epoch_invalidation():
    s1 = Segment(0.0, 0.0, 5.0, 0.0, 0.2, 'F.Cu', 1)
    bi = SimpleNamespace(copper_layers=['F.Cu', 'B.Cu'])
    pcb = PCBData(board_info=bi, nets={1: Net(1, '/N1')}, footprints={},
                  vias=[], segments=[s1], pads_by_net={})
    pcb._foreign_seg_arr_trust = True
    arr1 = _foreign_seg_arrays(pcb, 'F.Cu')
    assert len(arr1[0]) == 1
    # Mutate width in place and bump copper epoch -> cache MUST rebuild!
    s1.width = 0.6
    bump_copper_epoch(pcb)
    arr2 = _foreign_seg_arrays(pcb, 'F.Cu')
    assert abs(arr2[5][0] - 0.3) < 1e-6, f"stale cache! expected hw=0.3, got {arr2[5][0]}"
    print("  PASS: _foreign_seg_arrays invalidates cleanly on copper_epoch bump")


def main():
    test_saved_route_colliders_equivalence_and_speed()
    test_soft_joint_pairs_spatial_bucket_equivalence()
    test_prune_redundant_cycles_early_skip_and_batch()
    test_foreign_seg_arrays_epoch_invalidation()
    print("ALL PASS")
    return 0


if __name__ == '__main__':
    sys.exit(main())
