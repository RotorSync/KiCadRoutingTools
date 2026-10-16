#!/usr/bin/env python3
"""Regression test: _free_on_pad_cells survives an _EndpointStub terminal.

An _EndpointStub is the lightweight stand-in for a Pad at a stub free-end
position (a mid-trace tap point). Its __slots__ has no `shape` slot and its
size is zero.

_free_on_pad_cells read `pad.shape` up front, so a stub raised
AttributeError. That matters more than a crash: the callers catch broadly, so
the exception SKIPS the whole pass rather than failing loudly. Upstream
shipped 4 segments different from base on watchy because route.py
reconciliation swallowed exactly this (#1031).

A stub has no copper of its own, so it must yield no cells -- return [] before
touching shape.

Checks:
  1. A stub returns [] instead of raising AttributeError.
  2. A real pad still yields cells (the guard is not over-broad).
  3. A zero-size pad returns [] (the pre-existing size guard still holds).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.join(HERE, "..", "py_router")
sys.path.insert(0, PY)

from connectivity import _EndpointStub  # noqa: E402
from kicad_parser import Pad  # noqa: E402
from routing_config import GridCoord, GridRouteConfig  # noqa: E402
from single_ended_routing import _free_on_pad_cells  # noqa: E402


class _FreeObstacles:
    """Every cell free."""

    def is_blocked(self, *a):
        return False


def _cfg():
    return GridRouteConfig(layers=["F.Cu", "B.Cu"], track_width=0.2)


def _coord():
    return GridCoord(_cfg().grid_step)


def check_stub_returns_empty():
    """The bug: a stub raised AttributeError instead of returning []."""
    stub = _EndpointStub(1.0, 2.0, "F.Cu", net_id=5)
    assert not hasattr(stub, "shape"), "the stub must have no shape slot"
    got = _free_on_pad_cells(stub, 0, _cfg(), _FreeObstacles(), _coord())
    assert got == [], f"a stub must yield no cells, got {got}"
    print("  stub -> [] (no AttributeError)")
    return True


def check_real_pad_still_yields_cells():
    """The guard must not be over-broad: a real pad still seeds."""
    pad = Pad(component_ref="U1", pad_number="1", global_x=0.0, global_y=0.0,
              local_x=0.0, local_y=0.0, size_x=2.0, size_y=2.0,
              shape="rect", layers=["F.Cu"], net_id=1, net_name="N")
    got = _free_on_pad_cells(pad, 0, _cfg(), _FreeObstacles(), _coord())
    assert got, "a 2x2mm rect pad must yield free cells"
    print(f"  real pad -> {len(got)} cells")
    return True


def check_zero_size_pad_returns_empty():
    """The pre-existing size guard still holds."""
    pad = Pad(component_ref="U1", pad_number="1", global_x=0.0, global_y=0.0,
              local_x=0.0, local_y=0.0, size_x=0.0, size_y=0.0,
              shape="rect", layers=["F.Cu"], net_id=1, net_name="N")
    got = _free_on_pad_cells(pad, 0, _cfg(), _FreeObstacles(), _coord())
    assert got == [], f"a zero-size pad must yield no cells, got {got}"
    print("  zero-size pad -> []")
    return True


CHECKS = [
    ("a stub returns [] instead of raising", check_stub_returns_empty),
    ("a real pad still yields cells", check_real_pad_still_yields_cells),
    ("a zero-size pad returns []", check_zero_size_pad_returns_empty),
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
            print(f"  BROKEN {type(e).__name__}: {e}")
            failed += 1
    print()
    if failed:
        print(f"FAILED ({failed}/{len(CHECKS)})")
        return 1
    print(f"PASSED ({len(CHECKS)}/{len(CHECKS)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
