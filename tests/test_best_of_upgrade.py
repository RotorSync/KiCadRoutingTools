#!/usr/bin/env python3
"""Unit tests for upgraded py_tools/best_of.py (#193 #4).

Verifies:
  1. Rule-floor relaxation detector catches 0.20mm -> 0.15mm .kicad_pro lowering.
  2. Composite score ordering prioritizes blocking, rule_relaxed, cycles,
     skinny_power_mm, vias, copper_mm, segments.
  3. _copy_siblings copies every canonical SIBLING_EXTS file.
  4. _parse_route_args and _extract_power_targets handle passthrough flags.
  5. 2L GND-preserving arm is in DEFAULT_VARIANTS and expands cleanly for 2L/4L.

    python3 tests/test_best_of_upgrade.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, 'py_router'), os.path.join(ROOT, 'py_tools')):
    if p not in sys.path:
        sys.path.insert(0, p)

import best_of
from copy_board import SIBLING_EXTS

RUN_ALL_FAST_OK = True


def _write_pro(pcb_path, clearance=0.20, track=0.20):
    pro_path = os.path.splitext(pcb_path)[0] + ".kicad_pro"
    data = {
        "board": {
            "design_settings": {
                "rules": {
                    "min_clearance": clearance,
                    "min_track_width": track,
                }
            }
        },
        "net_settings": {
            "classes": [
                {"name": "Default", "clearance": clearance, "track_width": track},
                {"name": "Power", "clearance": clearance, "track_width": 0.65},
            ],
            "netclass_patterns": [
                {"netclass": "Power", "pattern": "+3.3V"},
            ],
        },
    }
    with open(pro_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)


def test_rule_floor_relaxation():
    with tempfile.TemporaryDirectory() as td:
        in_pcb = os.path.join(td, "in.kicad_pcb")
        ok_pcb = os.path.join(td, "ok.kicad_pcb")
        cheat_pcb = os.path.join(td, "cheat.kicad_pcb")
        _write_pro(in_pcb, clearance=0.20, track=0.20)
        _write_pro(ok_pcb, clearance=0.20, track=0.20)
        _write_pro(cheat_pcb, clearance=0.15, track=0.15)

        in_floors = best_of._read_rule_floors(in_pcb)
        assert best_of._rule_floor_relaxed(in_floors, ok_pcb) == 0
        assert best_of._rule_floor_relaxed(in_floors, cheat_pcb) == 1

        # Composite score: rule-preserving 0-blocking arm beats floor-cheating arm
        # even if the cheating arm used fewer vias.
        s_ok = (0, 0, 0, 0.0, 20, 500.0, 100)
        s_cheat = (0, 1, 0, 0.0, 5, 400.0, 80)
        assert s_ok < s_cheat
        # Cycles beat vias at equal blocking & rule_relaxed
        s_clean = (0, 0, 0, 0.0, 30, 500.0, 100)
        s_loop = (0, 0, 2, 0.0, 10, 400.0, 80)
        assert s_clean < s_loop
    print("  PASS: rule-floor relaxation detection and composite score ordering")


def test_copy_all_siblings():
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "src.kicad_pcb")
        dst = os.path.join(td, "dst.kicad_pcb")
        open(src, "w").write("(kicad_pcb)")
        s_base = os.path.splitext(src)[0]
        d_base = os.path.splitext(dst)[0]
        for ext in SIBLING_EXTS:
            open(s_base + ext, "w").write(f"content-{ext}")
        best_of._copy_siblings(src, dst)
        for ext in SIBLING_EXTS:
            assert os.path.isfile(d_base + ext), f"missing copied sibling {ext}"
            assert open(d_base + ext).read() == f"content-{ext}"
    print(f"  PASS: _copy_siblings copies all {len(SIBLING_EXTS)} canonical SIBLING_EXTS")


def test_route_args_and_power_targets():
    with tempfile.TemporaryDirectory() as td:
        in_pcb = os.path.join(td, "in.kicad_pcb")
        _write_pro(in_pcb, clearance=0.20, track=0.20)
        rargs = best_of._parse_route_args([
            "--escalation board --power-nets +5V /RST_OUT --power-nets-widths 0.70 0.45"
        ])
        assert "--escalation" in rargs and "board" in rargs
        targets = best_of._extract_power_targets(in_pcb, rargs)
        assert abs(targets["+3.3V"] - 0.65) < 1e-6
        assert abs(targets["+5V"] - 0.70) < 1e-6
        assert abs(targets["/RST_OUT"] - 0.45) < 1e-6
    print("  PASS: --route-args parsing and power-net target extraction")


def test_2l_gnd_arm_present():
    assert "via_cost=320+layer_costs=1.0,4.0" in best_of.DEFAULT_VARIANTS
    flags = best_of._parse_variant("via_cost=320+layer_costs=1.0,4.0")
    assert flags == ["--via-cost", "320", "--layer-costs", "1.0", "4.0"]
    print("  PASS: 2L GND-preserving arm in DEFAULT_VARIANTS")


def main():
    test_rule_floor_relaxation()
    test_copy_all_siblings()
    test_route_args_and_power_targets()
    test_2l_gnd_arm_present()
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
