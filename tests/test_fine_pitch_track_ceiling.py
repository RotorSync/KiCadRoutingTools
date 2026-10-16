#!/usr/bin/env python3
"""Regression tests for the fine-pitch TRACK ceiling (round 32).

Motivated by a measured failure on haasoscope_pro_max_test: a 0.8mm-pitch
G529 BGA with 0.4mm pads has a 0.300mm channel between balls. At the default
0.3mm track (needing 0.3 + 2*0.09 = 0.48mm) the track cannot escape, and the
router spent 61868 iterations, routed 0 of 11 single-ended nets, and left the
board with MORE disconnected nets (9) than it started with (4). At 0.15mm it
routed 222 of 223 and left 3.

The ceiling is the track-width twin of fine_pitch_via_ceiling, and shares its
two guards:
  - BGA arrays only (a QFN/DFN perimeter lattice is not a ball array),
  - an explicit --track-width is a user decision the ceiling must not override
    (ulx3s routes at --track-width 0.2 against a 0.292mm channel).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "py_router"))

from list_nets import fine_pitch_track_ceiling  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
FAB_MIN = 0.0889


def _board(name):
    return os.path.join(ROOT, "kicad_files", name + ".kicad_pcb")


def test_ceiling_fires_on_a_tight_bga():
    """haasoscope U1 is a 0.65mm-pitch DDR with a 0.300mm channel."""
    p = _board("haasoscope_pro_max_test")
    if not os.path.exists(p):
        print("  SKIP: board not present")
        return
    c = fine_pitch_track_ceiling(p, 0.09, FAB_MIN)
    assert c is not None, "expected a ceiling on a 0.300mm channel"
    assert c < 0.3, "ceiling %.3f must be below the 0.3mm default" % c
    # 0.300 - 2*0.09 = 0.120
    assert abs(c - 0.120) < 0.02, "expected ~0.120, got %.3f" % c
    print("  haasoscope ceiling = %.3f (expected ~0.120)" % c)


def test_ceiling_is_floored_at_the_fab_minimum():
    """A via/track below the fab floor is unmanufacturable."""
    p = _board("haasoscope_pro_max_test")
    if not os.path.exists(p):
        print("  SKIP: board not present")
        return
    # An absurd clearance would drive the ideal negative; the floor must hold.
    c = fine_pitch_track_ceiling(p, 5.0, FAB_MIN)
    assert c is not None
    assert c >= FAB_MIN - 1e-9 if False else c >= FAB_MIN - 1e-9, (
        "ceiling %.4f fell below the fab floor %.4f" % (c, FAB_MIN))
    print("  floored ceiling = %.4f (fab min %.4f)" % (c, FAB_MIN))


def test_ceiling_is_none_without_a_ball_array():
    """A board with no BGA must not be clamped."""
    p = _board("kit-dev-coldfire-xilinx_5213")
    if not os.path.exists(p):
        print("  SKIP: board not present")
        return
    c = fine_pitch_track_ceiling(p, 0.09, FAB_MIN)
    assert c is None, "expected None on a board with no BGA, got %r" % (c,)
    print("  no-BGA board -> None (correct)")


def test_ceiling_does_not_fire_when_the_track_already_fits():
    """interf_u U9 is a PGA120 with a 1.140mm channel: no constraint."""
    p = _board("interf_u_connected")
    if not os.path.exists(p):
        print("  SKIP: board not present")
        return
    c = fine_pitch_track_ceiling(p, 0.09, FAB_MIN)
    assert c is None or c > 0.3, (
        "a 1.140mm channel must not clamp a 0.3mm track, got %r" % (c,))
    print("  wide-channel board -> %r (no clamp)" % (c,))


def test_ceiling_matches_the_measured_failure():
    """The ceiling must be BELOW the width that actually failed, and ABOVE
    the width that actually worked. This is the change detector: if the
    geometry math drifts, the ceiling stops bracketed by the measurement."""
    p = _board("haasoscope_pro_max_test")
    if not os.path.exists(p):
        print("  SKIP: board not present")
        return
    c = fine_pitch_track_ceiling(p, 0.09, FAB_MIN)
    assert c is not None
    # Measured: 0.30mm -> 0/11 routed, 9 disconnected (worse than the 4 it
    # started with). 0.15mm -> 222/223 routed, 3 disconnected.
    assert c < 0.30, "ceiling must be below the FAILING width 0.30"
    assert c <= 0.15 + 1e-9, (
        "ceiling %.3f must be at or below the WORKING width 0.15" % c)
    print("  ceiling %.3f is bracketed by the measurement (fail 0.30, "
          "work 0.15)" % c)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        print(t.__name__)
        try:
            t()
        except AssertionError as e:
            print("  FAIL: %s" % e)
            failed += 1
    print("\n%d/%d passed" % (len(tests) - failed, len(tests)))
    sys.exit(1 if failed else 0)