#!/usr/bin/env python3
"""A board with no copper must not score 100 (#v1.4).

Every metric in quality/score.py is a count of defects, so a board with no
copper has none to count and scores 100.0 on all of them. That is not a good
board, it is an unmeasured one -- and it reads as the best possible result.

Measured (round 16): a staged UNROUTED input.kicad_pcb (0 segments, 0 vias)
returned final_score 100.0 with every sub-score 100.0, and grading a corpus of
unrouted boards against routed ones reported the unrouted ones as perfect.

score_board now sets `vacuous` and returns final_score None for such a board,
so no consumer can average it in as a real 100. The raw metrics are still
returned.
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "py_router"))
sys.path.insert(0, os.path.join(ROOT, "quality"))

import score
from kicad_parser import parse_kicad_pcb


def _unrouted():
    p = os.path.join(ROOT, "carrier_lab", "si_corpus_ab", "sonde_u",
                     "input.kicad_pcb")
    return p if os.path.exists(p) else None


def _routed():
    p = os.path.join(ROOT, "kicad_files", "sonde_u_routed.kicad_pcb")
    return p if os.path.exists(p) else None


def test_empty_board_is_vacuous():
    """0 segments -> vacuous, final_score None, raw metrics still present."""
    p = _unrouted()
    if p is None:
        print("SKIP  test_empty_board_is_vacuous (board absent)")
        return
    pcb = parse_kicad_pcb(p)
    assert not pcb.segments and not pcb.vias, "fixture must be unrouted"
    r = score.score_board(pcb)
    assert r["vacuous"] is True, "an empty board is vacuous"
    assert r["final_score"] is None, (
        "an empty board must not report a score, got %r" % (r["final_score"],))
    # The raw metrics are still there for a caller that wants them.
    assert r["metrics"], "raw metrics must still be returned"
    assert r["sub_scores"], "sub-scores must still be returned"
    print("PASS  test_empty_board_is_vacuous")


def test_routed_board_is_not_vacuous():
    """A real routed board keeps its score."""
    p = _routed()
    if p is None:
        print("SKIP  test_routed_board_is_not_vacuous (board absent)")
        return
    pcb = parse_kicad_pcb(p)
    assert pcb.segments, "fixture must be routed"
    r = score.score_board(pcb)
    assert r["vacuous"] is False, "a routed board is not vacuous"
    assert isinstance(r["final_score"], float), (
        "a routed board keeps a numeric score, got %r" % (r["final_score"],))
    assert 0.0 <= r["final_score"] <= 100.0, r["final_score"]
    print("PASS  test_routed_board_is_not_vacuous")


def test_json_carries_the_flag():
    """The CLI JSON says vacuous and nulls the score."""
    p = _unrouted()
    if p is None:
        print("SKIP  test_json_carries_the_flag (board absent)")
        return
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "s.json")
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, "quality", "score.py"), p,
             "--json", out],
            capture_output=True, text=True, cwd=ROOT)
        assert r.returncode == 0, (r.stdout + r.stderr)[-800:]
        d = json.load(open(out))
    assert d["vacuous"] is True, d.get("vacuous")
    assert d["final_score"] is None, d["final_score"]
    print("PASS  test_json_carries_the_flag")


if __name__ == "__main__":
    test_empty_board_is_vacuous()
    test_routed_board_is_not_vacuous()
    test_json_carries_the_flag()
    print("ALL VACUOUS-SCORE TESTS PASSED")
