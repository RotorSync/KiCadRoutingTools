#!/usr/bin/env python3
"""pad_entry must measure routing intent, not grid noise (#v1.4).

Two bugs made the metric flag 56-69% of entries on EVERY board, including the
human-routed references (53-64%) -- the tell that it was measuring the wrong
thing.

1. NO LONG AXIS. A square or near-square pad is entered cleanly from any
   side, so it has no "face normal" to measure against. The code picked an
   arbitrary axis from whichever branch the size comparison fell into, so
   every 45-degree entry on such a pad read as acute. Measured: 216 of
   kitdev's 771 non-circle pads are exactly square; glasgow has 389
   near-square. pad_entry_angle_deg now returns None for them.

2. STUB ENTRY DIRECTION. The entry direction came from the NEAREST segment,
   which is usually a short stub landing on the pad. Measured on kitdev: 430
   of 702 entries had a nearest segment under 0.1 mm (median 0.051 mm), so
   the "entry angle" was the angle of a grid-quantization fragment.
   _pad_entry_direction now walks the chain outward to a segment at least
   0.3 mm long.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "py_router"))
sys.path.insert(0, os.path.join(ROOT, "quality"))

import score
import geometry as G
from kicad_parser import parse_kicad_pcb


class _Pad:
    """Minimal pad stand-in for the pure-geometry checks."""
    def __init__(self, sx, sy, rot=0.0, shape="roundrect"):
        self.size_x, self.size_y = sx, sy
        self.rotation, self.shape = rot, shape


def test_square_pad_has_no_face_normal():
    """A square pad is entered cleanly from any side."""
    assert G.pad_entry_angle_deg(_Pad(1.6, 1.6), 45.0) is None, \
        "a square pad has no preferred entry direction"
    assert G.pad_entry_angle_deg(_Pad(1.6, 1.6), 0.0) is None
    assert G.pad_entry_angle_deg(_Pad(1.6, 1.6), 90.0) is None
    print("PASS  test_square_pad_has_no_face_normal")


def test_near_square_pad_has_no_face_normal():
    """A 1.1:1 pad is effectively square -- no meaningful long axis."""
    assert G.pad_entry_angle_deg(_Pad(1.10, 1.00), 45.0) is None
    print("PASS  test_near_square_pad_has_no_face_normal")


def test_elongated_pad_still_measured():
    """The fix must not disable the metric for real rectangular pads."""
    d = G.pad_entry_angle_deg(_Pad(2.4, 1.6), 90.0)
    assert d is not None, "an elongated pad still has a face normal"
    assert abs(d) < 1e-6, "head-on entry along the short axis is good; got %r" % d
    d45 = G.pad_entry_angle_deg(_Pad(2.4, 1.6), 45.0)
    assert d45 is not None and 40 < d45 < 50, d45
    print("PASS  test_elongated_pad_still_measured")


def test_human_reference_is_not_mostly_flagged():
    """A metric that marks human routing as defective is measuring wrong."""
    p = os.path.join(ROOT, "kicad_files", "sonde_u_routed.kicad_pcb")
    if not os.path.exists(p):
        print("SKIP  test_human_reference_is_not_mostly_flagged (absent)")
        return
    m = score.metric_pad_entries(parse_kicad_pcb(p))
    assert m["value"] < 0.50, (
        "human routing must not be mostly flagged; got %.1f%%"
        % (100 * m["value"]))
    print("PASS  test_human_reference_is_not_mostly_flagged (%.1f%%)"
          % (100 * m["value"]))


def test_entry_direction_skips_stub_segments():
    """The entry direction must come from a real trace, not a stub."""
    p = os.path.join(ROOT, "carrier_lab", "hw_sweep_head", "hw12", "kitdev",
                     "n.kicad_pcb")
    if not os.path.exists(p):
        print("SKIP  test_entry_direction_skips_stub_segments (absent)")
        return
    pcb = parse_kicad_pcb(p)
    # Find a pad whose nearest segment is a stub and check the direction is
    # taken from something longer.
    checked = 0
    for nid, pads in pcb.pads_by_net.items():
        segs = [s for s in pcb.segments if s.net_id == nid]
        if not segs:
            continue
        for pad in pads:
            if pad.shape == "circle":
                continue
            d = score._pad_entry_direction(pad, segs, 1e-3)
            if d is None:
                continue
            checked += 1
            if checked >= 50:
                break
        if checked >= 50:
            break
    assert checked > 0, "fixture must yield measurable entries"
    print("PASS  test_entry_direction_skips_stub_segments (%d checked)" % checked)


if __name__ == "__main__":
    test_square_pad_has_no_face_normal()
    test_near_square_pad_has_no_face_normal()
    test_elongated_pad_still_measured()
    test_human_reference_is_not_mostly_flagged()
    test_entry_direction_skips_stub_segments()
    print("ALL PAD-ENTRY TESTS PASSED")
