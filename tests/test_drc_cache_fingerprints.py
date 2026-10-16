#!/usr/bin/env python3
"""Regression test: the DRC geometry caches recompute on an in-place change.

Three caches in check_drc are keyed by id() of a mutable object. An id-keyed
cache is only correct if (a) the entry HOLDS the object, so a freed id reused
by a new object cannot serve the old value, and (b) the fingerprint covers
EVERY input of the computation.

All three were wrong in this tree (#5f98ef95):
  - _PAD_PERIMETER_CACHE: fingerprint was pad_number/centre/size only, so a
    pad turned about its own centre (rect_rotation), reshaped, given a new
    corner ratio or new polygons in place read its OLD outline. The entry did
    not hold the pad either.
  - _POLYS_EDGE_CACHE: fingerprint was vertex COUNTS only, so a polygon whose
    vertices moved while keeping the same count read its old edges.
  - _RINGS_EDGE_CACHE: fingerprint was counts plus the FIRST vertex only.

In-place pad changes do exist: bga_fanout frames turn their deep copy pads,
and movie_camera reassigns pad polygons.

Checks:
  1. A pad turned in place gets a NEW perimeter.
  2. A pad reshaped in place gets a NEW perimeter.
  3. A pad given new polygons in place gets a NEW perimeter.
  4. A polygon list whose vertices move gets NEW edge arrays.
  5. A ring list whose vertices move gets NEW edge arrays.
  6. An unchanged pad still HITS the cache (the fix must not disable it).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.join(HERE, "..", "py_router")
sys.path.insert(0, PY)

import check_drc  # noqa: E402
from kicad_parser import Pad  # noqa: E402


def _pad(**kw):
    """A minimal Pad with the fields the perimeter sampler reads."""
    base = dict(component_ref="U1", pad_number="1", global_x=10.0,
                global_y=10.0, local_x=0.0, local_y=0.0, size_x=1.0,
                size_y=1.0, shape="rect", layers=["F.Cu"], net_id=1,
                net_name="N")
    base.update(kw)
    p = Pad(**base)
    p.rect_rotation = kw.get("rect_rotation", 0.0)
    p.roundrect_rratio = kw.get("roundrect_rratio", 0.25)
    p.polygons = kw.get("polygons", None)
    return p


def _pts(pad):
    return check_drc._pad_perimeter_array(pad)[2]


def check_rotation_in_place():
    """A pad turned about its own centre must get a new perimeter."""
    p = _pad(shape="rect", size_x=2.0, size_y=0.6)
    before = list(_pts(p))
    p.rect_rotation = 30.0          # turned IN PLACE, same object
    after = list(_pts(p))
    assert before != after, (
        "a pad turned 0 -> 30 degrees in place was served its OLD perimeter")
    print("  rotation in place -> new perimeter")
    return True


def check_reshape_in_place():
    """A pad reshaped in place must get a new perimeter."""
    p = _pad(shape="rect", size_x=2.0, size_y=0.6)
    before = list(_pts(p))
    p.shape = "circle"              # reshaped IN PLACE
    after = list(_pts(p))
    assert before != after, (
        "a pad reshaped rect -> circle in place was served its OLD perimeter")
    print("  reshape in place -> new perimeter")
    return True


def check_polygons_in_place():
    """A pad given new polygons in place must get a new perimeter."""
    p = _pad(shape="custom",
             polygons=[[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]])
    before = list(_pts(p))
    p.polygons = [[(0.0, 0.0), (2.0, 0.0), (2.0, 2.0), (0.0, 2.0)]]
    after = list(_pts(p))
    assert before != after, (
        "a pad given new polygons in place was served its OLD perimeter")
    print("  new polygons in place -> new perimeter")
    return True


def check_polys_vertices_move():
    """A polygon list whose vertices move must get new edge arrays."""
    polys = [[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]]
    a = check_drc._polys_edge_arrays(polys)
    # Same vertex COUNT, different positions -- the old fingerprint missed it.
    polys[0][:] = [(0.0, 0.0), (5.0, 0.0), (5.0, 5.0), (0.0, 5.0)]
    b = check_drc._polys_edge_arrays(polys)
    assert not (a[0] == b[0]).all(), (
        "a polygon whose vertices moved (same count) was served OLD edges")
    print("  polygon vertices moved -> new edge arrays")
    return True


def check_rings_vertices_move():
    """A ring list whose vertices move must get new edge arrays."""
    rings = [[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]]
    a = check_drc._rings_edge_arrays(rings)
    rings[0][:] = [(0.0, 0.0), (7.0, 0.0), (7.0, 7.0), (0.0, 7.0)]
    b = check_drc._rings_edge_arrays(rings)
    assert not (a[0] == b[0]).all(), (
        "a ring whose vertices moved was served OLD edges")
    print("  ring vertices moved -> new edge arrays")
    return True


def check_unchanged_still_hits():
    """The fix must not disable the cache for an unchanged pad."""
    p = _pad(shape="rect", size_x=2.0, size_y=0.6)
    first = check_drc._pad_perimeter_array(p)
    second = check_drc._pad_perimeter_array(p)
    assert first is second, (
        "an unchanged pad missed the cache -- the fingerprint is too strict")
    print("  unchanged pad still hits the cache")
    return True


CHECKS = [
    ("rotation in place recomputes", check_rotation_in_place),
    ("reshape in place recomputes", check_reshape_in_place),
    ("new polygons in place recompute", check_polygons_in_place),
    ("polygon vertices moved recompute", check_polys_vertices_move),
    ("ring vertices moved recompute", check_rings_vertices_move),
    ("unchanged pad still hits", check_unchanged_still_hits),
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
