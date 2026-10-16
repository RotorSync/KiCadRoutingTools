#!/usr/bin/env python3
"""Regression test: check_pads measures a custom pad on its real copper.

check_pads outlined every pad from size_x/size_y, which for a CUSTOM pad is a
box symmetric about the anchor. A solder jumper's interleaved teeth (KiCad's
StickHub demo, JP1: 0.150 mm apart, 0.150 mm overlap on the boxes) therefore
read as a short, so check_complete's pad_overlaps step could never pass on any
StickHub board.

Measured on this repo's own corpus: rp2350_fpga_eensy_prePlane U5 read FOUR
false pairs at 0.1500 mm on the boxes (U5.1<->U5.2, U5.3<->U5.4, U5.7<->U5.8,
U5.9<->U5.10) -- exactly the "U5 read 4 false pairs" upstream reports. All four
are gone once the pair is re-measured on the real copper.

The re-measure can only REMOVE a pair the outlines found, and never reports a
pair check_drc calls clear.

Checks:
  1. The custom-pad re-measure exists and is wired into _overlaps_in.
  2. rp2350_fpga_eensy_prePlane U5 no longer reports the 4 false pairs.
  3. The box-only path still reports them (the fixture is not vacuous).
  4. A genuine custom-pad overlap is still reported.
  5. Without board copper layers the box verdict stands (no crash).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.join(HERE, "..", "py_router")
sys.path.insert(0, PY)

import check_pads  # noqa: E402

BOARD = os.path.join(HERE, "..", "kicad_files",
                     "rp2350_fpga_eensy_prePlane.kicad_pcb")


def check_remeasure_wired():
    """The custom-pad re-measure must exist and be reachable."""
    assert hasattr(check_pads, "_custom_pair_depth"), \
        "the custom-pad exact re-measure is gone"
    assert hasattr(check_pads, "_is_custom"), "the custom-pad test is gone"
    src = open(os.path.join(PY, "check_pads.py"), encoding="utf-8").read()
    assert "_custom_pair_depth(a, b, routing_layers)" in src, \
        "the re-measure is not wired into _overlaps_in"
    print("  custom-pad re-measure present and wired")
    return True


def _u5_pairs(hits):
    return sorted((a.pad_number, b.pad_number) for a, b, _d in hits
                  if a.component_ref == "U5" and b.component_ref == "U5")


def check_false_pairs_gone():
    """The 4 false U5 pairs must be gone with the exact re-measure."""
    from kicad_parser import parse_kicad_pcb
    pcb = parse_kicad_pcb(BOARD)
    hits = check_pads.find_pad_overlaps(pcb)
    u5 = _u5_pairs(hits)
    assert not u5, f"U5 still reports false custom-pad pairs: {u5}"
    print("  U5 reports no false pairs (was 4)")
    return True


def check_box_path_still_reports():
    """The fixture must be non-vacuous: the BOX path still finds them."""
    from kicad_parser import parse_kicad_pcb
    pcb = parse_kicad_pcb(BOARD)
    fp = pcb.footprints.get("U5")
    assert fp is not None, "fixture board has no U5"
    # routing_layers=None -> the box verdict stands (the pre-fix behaviour).
    box = check_pads._overlaps_in(fp.pads, 0.05, None)
    assert len(box) == 4, (
        f"expected the 4 box-only false pairs, got {len(box)} -- the fixture "
        "no longer exercises the bug")
    print("  box-only path still reports the 4 pairs (fixture is real)")
    return True


def check_real_overlap_still_reported():
    """A genuine custom-pad overlap must still be reported.

    The parser keeps `pad.polygons` in ABSOLUTE board coordinates, so the
    copper is moved by translating the polygons, not global_x/global_y.
    """
    from kicad_parser import parse_kicad_pcb
    pcb = parse_kicad_pcb(BOARD)
    fp = pcb.footprints.get("U5")
    pads = [p for p in fp.pads if getattr(p, "polygons", None)]
    assert len(pads) >= 2, "fixture U5 has fewer than 2 custom pads"
    a, b = pads[0], pads[1]
    # Translate b's real copper onto a's: a genuine overlap.
    dx = a.global_x - b.global_x
    dy = a.global_y - b.global_y
    b.polygons = [[(x + dx, y + dy) for (x, y) in poly] for poly in b.polygons]
    b.global_x, b.global_y = a.global_x, a.global_y
    layers = list(pcb.board_info.copper_layers or [])
    depth = check_pads._custom_pair_depth(a, b, layers)
    assert depth is not None and depth > 0.05, (
        f"a genuine custom-pad overlap was not reported (depth={depth})")
    print(f"  a genuine custom-pad overlap is still reported (depth={depth:.3f})")
    return True


def check_no_layers_falls_back():
    """Without board copper layers the box verdict stands, no crash."""
    from kicad_parser import parse_kicad_pcb
    pcb = parse_kicad_pcb(BOARD)
    fp = pcb.footprints.get("U5")
    hits = check_pads._overlaps_in(fp.pads, 0.05, None)
    assert len(hits) == 4, "the no-layers fallback changed the box verdict"
    print("  no copper layers -> box verdict stands")
    return True


CHECKS = [
    ("the re-measure is wired", check_remeasure_wired),
    ("the 4 false U5 pairs are gone", check_false_pairs_gone),
    ("the box path still reports them", check_box_path_still_reports),
    ("a real overlap is still reported", check_real_overlap_still_reported),
    ("no layers falls back to the box", check_no_layers_falls_back),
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
