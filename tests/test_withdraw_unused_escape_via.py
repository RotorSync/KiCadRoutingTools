#!/usr/bin/env python3
"""Regression test: net_rescue withdraws an escape via that joins nothing.

The #666 bare-ball escape lays a dogbone via BEFORE the gap routes, so a
route can start from a via with every layer. When the route that closes the
net reaches the pad on the pad's own layer instead, the escape via joins
nothing across layers -- KiCad's via_dangling -- and no cleanup pass removes
it: the sweeps prune dead-end SEGMENTS and the vias those free, and a via in
its pad has no segment of its own.

Ported from upstream 319bbdb6.

Checks:
  1. A via whose net copper reaches it on ONE layer is withdrawn.
  2. A via that genuinely joins two layers is KEPT.
  3. A via whose removal would split the net is KEPT.
  4. bump_copper_epoch advances the epoch (the rescue map cache key).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.join(HERE, "..", "py_router")
sys.path.insert(0, PY)

from kicad_parser import PCBData, Pad, Segment, Via  # noqa: E402
from routing_config import GridRouteConfig  # noqa: E402
import net_rescue  # noqa: E402
from pcb_modification import bump_copper_epoch  # noqa: E402

LAYERS = ["F.Cu", "In1.Cu", "B.Cu"]


def _pad(net_id, x, y, layer="F.Cu"):
    return Pad(component_ref="U1", pad_number="1", global_x=x, global_y=y,
               local_x=0.0, local_y=0.0, size_x=0.5, size_y=0.5,
               shape="rect", layers=[layer], net_id=net_id, net_name="N")


def _seg(net_id, x1, y1, x2, y2, layer="F.Cu"):
    return Segment(start_x=x1, start_y=y1, end_x=x2, end_y=y2,
                   width=0.2, layer=layer, net_id=net_id)


def _via(net_id, x, y, layers=None):
    v = Via(x=x, y=y, size=0.45, drill=0.2, net_id=net_id,
            layers=list(layers or LAYERS))
    return v


def _board(net_id, pads, segs, vias):
    return PCBData(board_info=None, nets={}, footprints={},
                   vias=list(vias), segments=list(segs),
                   pads_by_net={net_id: list(pads)})


def _cfg():
    return GridRouteConfig(layers=list(LAYERS), track_width=0.2,
                           via_size=0.45, via_drill=0.2, clearance=0.09)


def check_dangling_via_is_withdrawn():
    """A via touched only on F.Cu joins nothing across layers."""
    nid = 1
    pads = [_pad(nid, 0.0, 0.0), _pad(nid, 5.0, 0.0)]
    # One F.Cu trace through the via; the net is already whole via the pads.
    segs = [_seg(nid, 0.0, 0.0, 2.0, 0.0), _seg(nid, 2.0, 0.0, 5.0, 0.0)]
    v = _via(nid, 2.0, 0.0)
    b = _board(nid, pads, segs, [v])
    res = [{"new_segments": [], "new_vias": [v]}]
    kept = net_rescue._withdraw_unused_escapes(b, nid, res, _cfg())
    assert v not in b.vias, "the dangling escape via must be withdrawn"
    assert not kept, f"the emptied result must be dropped, got {kept}"
    print("  dangling via (F.Cu only) withdrawn")
    return True


def check_used_via_is_kept():
    """A via joining F.Cu and B.Cu is doing its job."""
    nid = 1
    pads = [_pad(nid, 0.0, 0.0), _pad(nid, 5.0, 0.0)]
    segs = [_seg(nid, 0.0, 0.0, 2.0, 0.0, "F.Cu"),
            _seg(nid, 2.0, 0.0, 5.0, 0.0, "B.Cu")]
    v = _via(nid, 2.0, 0.0)
    b = _board(nid, pads, segs, [v])
    res = [{"new_segments": [], "new_vias": [v]}]
    kept = net_rescue._withdraw_unused_escapes(b, nid, res, _cfg())
    assert v in b.vias, "a via joining two layers must be kept"
    assert kept, "the result must be kept"
    print("  via joining F.Cu and B.Cu kept")
    return True


def check_splitting_via_is_kept():
    """Removing the via would split the net, so it stays."""
    nid = 1
    # The B.Cu half is reachable ONLY through the via.
    pads = [_pad(nid, 0.0, 0.0)]
    segs = [_seg(nid, 0.0, 0.0, 2.0, 0.0, "F.Cu"),
            _seg(nid, 2.0, 0.0, 5.0, 0.0, "B.Cu")]
    v = _via(nid, 2.0, 0.0)
    b = _board(nid, pads, segs, [v])
    res = [{"new_segments": [], "new_vias": [v]}]
    kept = net_rescue._withdraw_unused_escapes(b, nid, res, _cfg())
    assert v in b.vias, "a via whose removal splits the net must be kept"
    print("  splitting via kept")
    return True


def check_bump_copper_epoch():
    """The epoch advances, so stale rescue maps can never hit again."""
    b = PCBData(board_info=None, nets={}, footprints={}, vias=[],
                segments=[], pads_by_net={})
    before = getattr(b, "_copper_epoch", 0)
    bump_copper_epoch(b)
    after = getattr(b, "_copper_epoch", 0)
    assert after == before + 1, f"epoch must advance: {before} -> {after}"
    bump_copper_epoch(b)
    assert b._copper_epoch == before + 2
    print(f"  bump_copper_epoch advances {before} -> {before + 2}")
    return True


CHECKS = [
    ("a dangling escape via is withdrawn", check_dangling_via_is_withdrawn),
    ("a used via is kept", check_used_via_is_kept),
    ("a splitting via is kept", check_splitting_via_is_kept),
    ("bump_copper_epoch advances the epoch", check_bump_copper_epoch),
]


def main():
    failed = 0
    for name, fn in CHECKS:
        print(f"CHECK {name}")
        try:
            fn()
        except AssertionError as e:
            print(f"  FAIL {e}")
            failed += 1
        except Exception as e:
            import traceback
            print(f"  BROKEN {type(e).__name__}: {e}")
            traceback.print_exc()
            failed += 1
    print()
    if failed:
        print(f"FAILED ({failed}/{len(CHECKS)})")
        return 1
    print(f"PASSED ({len(CHECKS)}/{len(CHECKS)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
