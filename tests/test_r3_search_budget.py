#!/usr/bin/env python3
"""Unit tests for R3-4 search-budget hygiene (allow_dynamic_iterations & dynamic_iter_ceiling)."""
import os
import sys
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, 'py_router'), os.path.join(ROOT, 'py_tools')):
    if p not in sys.path:
        sys.path.insert(0, p)

from routing_config import GridRouteConfig
from single_ended_routing import _dynamic_iterations
from net_rescue import _rescue_rungs, _escalation_ladder
from kicad_parser import PCBData, Net

RUN_ALL_FAST_OK = True


def test_dynamic_iterations_respects_allow_and_ceiling():
    # Default: dynamic enabled with global ceiling
    c_def = GridRouteConfig(max_iterations=80_000)
    base, kw = _dynamic_iterations(c_def)
    assert base == 80_000 and 'max_iterations_ceiling' in kw and kw['max_iterations_ceiling'] >= 1_000_000

    # allow_dynamic_iterations=False: strictly disables dynamic extensions (no ceiling kwarg!)
    c_off = GridRouteConfig(max_iterations=80_000, allow_dynamic_iterations=False)
    base_off, kw_off = _dynamic_iterations(c_off)
    assert base_off == 80_000 and kw_off == {}, f"expected static cap, got base={base_off} kw={kw_off}"

    # dynamic_iter_ceiling: caps ceiling proportionally
    c_cap = GridRouteConfig(max_iterations=100_000, dynamic_iter_ceiling=250_000)
    base_c, kw_c = _dynamic_iterations(c_cap)
    assert base_c == 100_000 and kw_c.get('max_iterations_ceiling') == 250_000, kw_c

    # Ceiling <= base degenerates cleanly to static cap (no extension kwargs)
    c_tight = GridRouteConfig(max_iterations=100_000, dynamic_iter_ceiling=80_000)
    base_t, kw_t = _dynamic_iterations(c_tight)
    assert base_t == 100_000 and kw_t == {}, kw_t
    print("  PASS: _dynamic_iterations honors allow_dynamic_iterations & dynamic_iter_ceiling")


def test_rescue_and_escalation_rungs_are_bounded():
    bi = SimpleNamespace(copper_layers=['F.Cu', 'B.Cu'])
    pcb = PCBData(board_info=bi, nets={1: Net(1, '/N1')}, footprints={},
                  vias=[], segments=[], pads_by_net={1: []})
    cfg = GridRouteConfig(track_width=0.25, clearance=0.25, grid_step=0.1,
                          via_size=0.50, via_drill=0.25, layers=['F.Cu', 'B.Cu'])
    rungs = _rescue_rungs(cfg, 0.025, pcb, 1)
    assert rungs, "expected rescue rungs"
    for r in rungs:
        assert r.dynamic_iter_ceiling > 0 and r.dynamic_iter_ceiling <= 2_000_000, \
            f"expected bounded rescue dynamic_iter_ceiling, got {r.dynamic_iter_ceiling}"

    esc = _escalation_ladder(cfg, pcb, 1)
    assert esc, "expected escalation rungs"
    for r in esc:
        assert r.allow_dynamic_iterations is False, \
            f"expected allow_dynamic_iterations=False on escalation rung, got {r.allow_dynamic_iterations}"
    print("  PASS: _rescue_rungs and _escalation_ladder bound #529 dynamic extensions")


def main():
    test_dynamic_iterations_respects_allow_and_ceiling()
    test_rescue_and_escalation_rungs_are_bounded()
    print("ALL PASS")
    return 0


if __name__ == '__main__':
    sys.exit(main())
