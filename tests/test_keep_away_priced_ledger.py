#!/usr/bin/env python3
"""The keep-away report must say whether a rule was ever PRICED (#1146).

`nets_in_band: 0` is ambiguous on its own: it means either "the router kept
clear" or "the band was never priced". Three separate bugs hid behind that
ambiguity in rounds 17-19 -- a rule naming nets the step does not route, a
free radius that exempted the whole band, and a layer-blind exemption. Each
one reported `nets_in_band: 0`, which reads as success.

`add_keepaway_source` now records what it priced on
`pcb_data._keep_away_priced`, and the report exposes `nets_priced` /
`nets_unpriced` / `unpriced`. This pins both halves.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "py_router"))

import keep_away
from kicad_parser import parse_kicad_pcb
from routing_config import GridRouteConfig


def _board():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = os.path.join(root, "carrier_lab", "esc_arm", "sonde_u",
                     "a.kicad_pcb")
    return parse_kicad_pcb(p) if os.path.exists(p) else None


def test_ledger_records_what_was_priced():
    """add_keepaway_source records the net ids it stamped a band for."""
    pcb = _board()
    if pcb is None:
        print("SKIP  test_ledger_records_what_was_priced (board absent)")
        return
    cfg = GridRouteConfig(keep_away=("/CLK-D1:/VCC_SENSE-ERROR*:1.0",))
    assert not getattr(pcb, "_keep_away_priced", None), "starts empty"
    out = keep_away.add_keepaway_source(None, cfg, pcb, 12)
    assert out and ("keepaway",) in out, "the band must be folded in"
    ledger = getattr(pcb, "_keep_away_priced", None)
    assert ledger, "the ledger must record the priced net"
    assert 12 in ledger, "net 12 was priced: %s" % (sorted(ledger),)
    assert ledger[12] > 0, "and with a non-zero row count"
    print("PASS  test_ledger_records_what_was_priced")


def test_report_names_unpriced_nets():
    """A rule whose nets were never priced is reported as such."""
    pcb = _board()
    if pcb is None:
        print("SKIP  test_report_names_unpriced_nets (board absent)")
        return
    cfg = GridRouteConfig(keep_away=("/CLK-D1:/VCC_SENSE-ERROR*:1.0",))
    # Price ONLY net 12, as the v step does (it routes just the victim).
    keep_away.add_keepaway_source(None, cfg, pcb, 12)
    rep = keep_away.keep_away_report(pcb, cfg)
    assert rep is not None, "a rule is set, so a report is produced"
    assert rep["nets_priced"] == 1, rep["nets_priced"]
    assert rep["nets_unpriced"] == 1, rep["nets_unpriced"]
    assert rep["unpriced"] == ["/CLK-D1"], rep["unpriced"]
    print("PASS  test_report_names_unpriced_nets")


def test_report_flags_a_rule_that_did_nothing():
    """No net priced at all -> nets_priced 0, every rule net unpriced."""
    pcb = _board()
    if pcb is None:
        print("SKIP  test_report_flags_a_rule_that_did_nothing (board absent)")
        return
    cfg = GridRouteConfig(keep_away=("/CLK-D1:/VCC_SENSE-ERROR*:1.0",))
    # Never call add_keepaway_source: the round-17 failure mode.
    rep = keep_away.keep_away_report(pcb, cfg)
    assert rep is not None
    assert rep["nets_priced"] == 0, rep["nets_priced"]
    assert rep["nets_unpriced"] == 2, rep["nets_unpriced"]
    assert sorted(rep["unpriced"]) == ["/CLK-D1", "/VCC_SENSE-ERROR*"], (
        rep["unpriced"])
    print("PASS  test_report_flags_a_rule_that_did_nothing")


def test_no_rule_means_no_report():
    """Without a rule there is nothing to report."""
    pcb = _board()
    if pcb is None:
        print("SKIP  test_no_rule_means_no_report (board absent)")
        return
    cfg = GridRouteConfig()
    assert keep_away.keep_away_report(pcb, cfg) is None
    print("PASS  test_no_rule_means_no_report")


if __name__ == "__main__":
    test_ledger_records_what_was_priced()
    test_report_names_unpriced_nets()
    test_report_flags_a_rule_that_did_nothing()
    test_no_rule_means_no_report()
    print("ALL KEEP-AWAY PRICED-LEDGER TESTS PASSED")
