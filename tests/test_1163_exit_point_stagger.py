#!/usr/bin/env python3
"""Escapes that share an exit point must be staggered by layer (round 68).

`calculate_exit_point` is a pure function of (channel, direction, grid): it
returns `(grid.min_x - margin, channel.position)` for EVERY left-escaping route
on a channel. So two escapes sharing a channel and direction get the IDENTICAL
exit point even after `assign_layers_smart` has put them on different layers.

That is legal copper -- different layers, no DRC conflict -- but it SEALS the
exit cell: a via there would short the two nets. Measured on haasoscope U3:
CK_t_A (F.Cu) and CKE0_A (B.Cu) both exited at (186.100, 103.000), and the main
router then reported `backward stuck (40 < 5000)` at cell (1861, 1030) =
(186.100, 103.000) -- it could not leave the cell.

`_stagger_exit_points` moves each layer one grid step further along the channel
so the exits separate. It is inert when no two routes share an exit.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_ROOT = os.path.dirname(_HERE)
for _p in (os.path.join(_ROOT, "py_router"), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bga_fanout.layer_assignment import _stagger_exit_points
from bga_fanout.types import BGAGrid, Channel, FanoutRoute

FAILS = []


def check(name, ok, detail=""):
    print(("  PASS " + name) if ok else ("  FAIL " + name + "  " + str(detail)))
    if not ok:
        FAILS.append(name)


class _Pad:
    def __init__(self, x, y, net_name="n"):
        self.global_x = x
        self.global_y = y
        self.net_name = net_name
        self.net_id = 1


def _route(x, y, layer, exit_x, exit_y, stub_x, stub_y, ch, edge=False):
    r = FanoutRoute(
        pad=_Pad(x, y),
        pad_pos=(x, y, ),
        stub_end=(stub_x, stub_y),
        exit_pos=(exit_x, exit_y),
        channel=ch,
        escape_dir="left",
        is_edge=edge,
        layer=layer,
    )
    return r


def _ch():
    return Channel(orientation="horizontal", position=103.0, index=0)


def shared_exit_is_split():
    print("1. two layers sharing one exit are separated")
    ch = _ch()
    a = _route(186.6, 103.0, "F.Cu", 186.1, 103.0, 186.6, 103.0, ch)
    b = _route(188.2, 103.0, "B.Cu", 186.1, 103.0, 186.175, 103.0, ch)
    _stagger_exit_points([a, b], ["F.Cu", "B.Cu"], 0.1)
    check("the two exits are no longer identical", a.exit_pos != b.exit_pos,
          (a.exit_pos, b.exit_pos))
    check("the first layer keeps the original exit", a.exit_pos == (186.1, 103.0),
          a.exit_pos)
    check("the second layer moved one step", b.exit_pos == (186.0, 103.0),
          b.exit_pos)
    check("the stagger moved OUTWARD (away from the array)",
          b.exit_pos[0] < a.exit_pos[0], (a.exit_pos, b.exit_pos))


def distinct_exits_untouched():
    print("2. routes with distinct exits are untouched")
    ch = _ch()
    a = _route(186.6, 103.0, "F.Cu", 186.1, 103.0, 186.6, 103.0, ch)
    b = _route(188.2, 104.0, "B.Cu", 186.1, 104.0, 186.175, 104.0, ch)
    before = (a.exit_pos, b.exit_pos)
    _stagger_exit_points([a, b], ["F.Cu", "B.Cu"], 0.1)
    check("both exits unchanged", (a.exit_pos, b.exit_pos) == before,
          (a.exit_pos, b.exit_pos))


def same_layer_untouched():
    print("3. same-layer routes are left alone (a real conflict, not this one)")
    ch = _ch()
    a = _route(186.6, 103.0, "F.Cu", 186.1, 103.0, 186.6, 103.0, ch)
    b = _route(188.2, 103.0, "F.Cu", 186.1, 103.0, 186.175, 103.0, ch)
    before = (a.exit_pos, b.exit_pos)
    _stagger_exit_points([a, b], ["F.Cu", "B.Cu"], 0.1)
    check("both exits unchanged", (a.exit_pos, b.exit_pos) == before,
          (a.exit_pos, b.exit_pos))


def edge_routes_untouched():
    print("4. edge routes are skipped")
    ch = _ch()
    a = _route(186.6, 103.0, "F.Cu", 186.1, 103.0, 186.1, 103.0, ch, edge=True)
    b = _route(188.2, 103.0, "B.Cu", 186.1, 103.0, 186.175, 103.0, ch)
    before = (a.exit_pos, b.exit_pos)
    _stagger_exit_points([a, b], ["F.Cu", "B.Cu"], 0.1)
    check("the edge route is unchanged", a.exit_pos == before[0], a.exit_pos)


def zero_step_is_inert():
    print("5. a zero grid step is inert")
    ch = _ch()
    a = _route(186.6, 103.0, "F.Cu", 186.1, 103.0, 186.6, 103.0, ch)
    b = _route(188.2, 103.0, "B.Cu", 186.1, 103.0, 186.175, 103.0, ch)
    before = (a.exit_pos, b.exit_pos)
    _stagger_exit_points([a, b], ["F.Cu", "B.Cu"], 0.0)
    check("both exits unchanged", (a.exit_pos, b.exit_pos) == before,
          (a.exit_pos, b.exit_pos))


def vertical_channel():
    print("6. a vertical channel staggers in y")
    ch = Channel(orientation="vertical", position=100.0, index=0)
    a = _route(100.0, 186.6, "F.Cu", 100.0, 186.1, 100.0, 186.6, ch)
    b = _route(100.0, 188.2, "B.Cu", 100.0, 186.1, 100.0, 186.175, ch)
    _stagger_exit_points([a, b], ["F.Cu", "B.Cu"], 0.1)
    check("the exits differ in y", a.exit_pos[1] != b.exit_pos[1],
          (a.exit_pos, b.exit_pos))
    check("x is untouched", a.exit_pos[0] == b.exit_pos[0] == 100.0,
          (a.exit_pos, b.exit_pos))


def main():
    shared_exit_is_split()
    distinct_exits_untouched()
    same_layer_untouched()
    edge_routes_untouched()
    zero_step_is_inert()
    vertical_channel()
    print()
    if FAILS:
        print("FAILED %s: " % len(FAILS) + "; ".join(FAILS))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
