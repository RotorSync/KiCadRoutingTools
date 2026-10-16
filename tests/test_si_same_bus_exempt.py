#!/usr/bin/env python3
"""si_coupling must exempt same-bus pairs, but only real ones (#v1.4).

The metric already skipped same-interface pairs by NAME (a shared >=4-char
prefix, or a shared u<N> token). That misses the common case where one net is
named after its chip pin and the other after its function:

    Net-(U1A-DQ9_B)               pads U3.AA4, U1.Y11
    /fpga_adc/lvds_rx_top_clkin4_N pads IC1.G16, U3.G2

Both land on U3 (the FPGA) and are two lanes of one memory interface, but the
names share no token. Measured on haasoscope: all 10 flagged pairs were U3
DDR/LVDS lanes scored as cross-bus coupling.

The fix adds a shared-BUS-COMPONENT test: two nets are one interface when both
land on the same component with >= 32 pads. The threshold matters -- a shared
CONNECTOR or 2-pin passive must NOT exempt a genuine violation:

    /VCC_SENSE-ERROR*  pads R1.2, J1.15
    /CLK-D1            pads R10.2, J1.3

These share only J1 (25 pads, a connector) and are a real cross-bus pair and
must still count. An earlier cut of this fix used per-net pad counts and
exempted everything (every board scored ~100); the threshold is on the
COMPONENT's total pad count, from its footprint.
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


def _pairs(pcb):
    m = score.metric_si_coupling(pcb)
    return {(p["victim"], p["aggressor"]) for p in (m.get("top_offender_pairs")
                                                    or [])}


def test_same_chip_bus_is_exempt():
    """haasoscope's U3 DDR/LVDS lanes are one interface, not coupling."""
    pcb = _board("haasoscope")
    if pcb is None:
        print("SKIP  test_same_chip_bus_is_exempt (board absent)")
        return
    m = score.metric_si_coupling(pcb)
    assert m["n_exposed_pairs"] == 0, (
        "every haasoscope pair is a U3 bus lane; got %d" % m["n_exposed_pairs"])
    print("PASS  test_same_chip_bus_is_exempt")


def test_shared_connector_is_not_exempt():
    """sonde_u's VCC_SENSE vs CLK-D1 share only a connector -- still counts."""
    pcb = _board("sonde_u")
    if pcb is None:
        print("SKIP  test_shared_connector_is_not_exempt (board absent)")
        return
    m = score.metric_si_coupling(pcb)
    assert m["n_exposed_pairs"] >= 1, (
        "a genuine cross-bus pair must still count")
    got = {(p["victim"], p["aggressor"])
           for p in (m.get("top_offender_pairs") or [])}
    assert ("/VCC_SENSE-ERROR*", "/CLK-D1") in got, got
    print("PASS  test_shared_connector_is_not_exempt")


def test_signal_vs_power_still_counts():
    """watchy's DP vs VBUS is signal-vs-power and must survive."""
    pcb = _board("watchy")
    if pcb is None:
        print("SKIP  test_signal_vs_power_still_counts (board absent)")
        return
    m = score.metric_si_coupling(pcb)
    assert m["n_exposed_pairs"] >= 1, "DP vs VBUS must still count"
    got = {(p["victim"], p["aggressor"])
           for p in (m.get("top_offender_pairs") or [])}
    assert any("VBUS" in a for _v, a in got), got
    print("PASS  test_signal_vs_power_still_counts")


def test_threshold_is_on_the_component_not_the_net():
    """A big IC's net touches 1-2 pads; the threshold must use the footprint."""
    pcb = _board("haasoscope")
    if pcb is None:
        print("SKIP  test_threshold_is_on_the_component_not_the_net (absent)")
        return
    fp = pcb.footprints.get("U3")
    assert fp is not None, "fixture must have U3"
    assert len(fp.pads) >= 32, (
        "U3 must be a bus-sized component, got %d pads" % len(fp.pads))
    # And the net that lands on it touches only a couple of its pads.
    nid = [k for k, v in ((n.net_id, n.name) for n in pcb.nets.values())
           if v == "Net-(U1A-DQ9_B)"]
    assert nid, "fixture must have the U1A net"
    assert len(pcb.pads_by_net.get(nid[0], [])) < 32, (
        "the net itself touches few pads -- per-net counting would never fire")
    print("PASS  test_threshold_is_on_the_component_not_the_net")


if __name__ == "__main__":
    test_same_chip_bus_is_exempt()
    test_shared_connector_is_not_exempt()
    test_signal_vs_power_still_counts()
    test_threshold_is_on_the_component_not_the_net()
    print("ALL SI SAME-BUS TESTS PASSED")
