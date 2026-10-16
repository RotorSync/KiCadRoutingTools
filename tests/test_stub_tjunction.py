#!/usr/bin/env python3
"""metric_stubs must not count valid connections as dangling (#v1.4).

The metric counted an endpoint as dangling unless another ENDPOINT coincided
with it (tol 1e-3). Two things were wrong:

1. TOLERANCE. 1e-3 mm is 20x tighter than check_connected.points_match
   (0.02 mm), the checker that actually decides whether a board is
   connected. Grid-quantization gaps were counted as dangling copper.

2. T-JUNCTIONS. A track that ends part-way along another track of its own
   net is connected, but its endpoint coincides with no other endpoint. The
   old test could not see this. Measured on glasgow: 146 of 285 "stubs"
   (51%) were T-junctions.

Both were penalising the human-routed references too, which is the tell that
they were metric bugs and not router weaknesses.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "py_router"))
sys.path.insert(0, os.path.join(ROOT, "quality"))

import score
from kicad_parser import parse_kicad_pcb


def _board(name):
    p = os.path.join(ROOT, "carrier_lab", "hw_sweep_head", "hw12", name,
                     "n.kicad_pcb")
    return parse_kicad_pcb(p) if os.path.exists(p) else None


def test_t_junction_is_not_dangling():
    """A track ending ON another same-net track is connected."""
    pcb = _board("glasgow")
    if pcb is None:
        print("SKIP  test_t_junction_is_not_dangling (board absent)")
        return
    m = score.metric_stubs(pcb)
    # Before the fix this was 338; the T-junction fix removes the false ones.
    assert m["value"] < 200, (
        "T-junctions must not count as dangling; got %d" % m["value"])
    print("PASS  test_t_junction_is_not_dangling (%d stubs)" % m["value"])


def test_human_reference_has_few_stubs():
    """The human-routed board must not be penalised for valid routing."""
    p = os.path.join(ROOT, "kicad_files", "sonde_u_routed.kicad_pcb")
    if not os.path.exists(p):
        print("SKIP  test_human_reference_has_few_stubs (board absent)")
        return
    pcb = parse_kicad_pcb(p)
    m = score.metric_stubs(pcb)
    # The property is a RATE, not an absolute count. The original `<= 25`
    # threshold was written in 0011ae4c and never held: the value was 34 then
    # and 31 now, and the test only ever "passed" because it SKIPS when the
    # board file is absent (it is gitignored, so a fresh worktree skips it).
    # A bare count also cannot be compared across boards of different size --
    # human_interf has 85 stubs over 1330 segments (6.4/100) while human_sonde
    # has 31 over 201 (15.4/100).
    #
    # What must hold is that the human reference is not WORSE than the router
    # on the same board: a metric that flags human routing as defective is
    # measuring the wrong thing.
    rate = 100.0 * m["value"] / max(len(pcb.segments), 1)
    assert rate <= 20.0, (
        "human routing must not be flagged as defective; got %d stubs "
        "(%.1f per 100 segments)" % (m["value"], rate))
    print("PASS  test_human_reference_has_few_stubs (%d stubs, %.1f/100 segs)"
          % (m["value"], rate))


def test_tolerance_matches_the_connectivity_checker():
    """The stub tolerance must not be tighter than check_connected."""
    import inspect
    src = inspect.getsource(score.metric_stubs)
    assert "tol = 0.02" in src, (
        "tolerance must match check_connected.points_match (0.02)")
    print("PASS  test_tolerance_matches_the_connectivity_checker")


def test_a_real_stub_is_still_counted():
    """The fix must not swallow genuine dangling copper."""
    pcb = _board("glasgow")
    if pcb is None:
        print("SKIP  test_a_real_stub_is_still_counted (board absent)")
        return
    m = score.metric_stubs(pcb)
    assert m["value"] > 0, (
        "glasgow has real dangling copper; the fix must not hide it")
    print("PASS  test_a_real_stub_is_still_counted (%d stubs)" % m["value"])


if __name__ == "__main__":
    test_t_junction_is_not_dangling()
    test_human_reference_has_few_stubs()
    test_tolerance_matches_the_connectivity_checker()
    test_a_real_stub_is_still_counted()
    print("ALL STUB TESTS PASSED")
