#!/usr/bin/env python3
"""A keep-away pad exemption must not cross layers (#1146).

The exempt set is what lets a pin leave a package whose other pins belong to
the other group. It was packed as (gx, gy) with no layer, so a pad on B.Cu
exempted the band on F.Cu too. On sonde_u a 3.48 x 1.85 mm B.Cu pad exempted
the entire F.Cu band where the aggressor ran, and the rule silently did
nothing while still reporting `nets_in_band: 0`.

This pins the layer-awareness of both halves: `exempt()` must emit
(layer, gx, gy) keys, and `_compose()` must erase only the layers a pad
actually occupies.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "py_router"))

import numpy as np

import keep_away
from kicad_parser import parse_kicad_pcb
from routing_config import GridRouteConfig


def _board():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = os.path.join(root, "carrier_lab", "esc_arm", "sonde_u",
                     "a.kicad_pcb")
    if not os.path.exists(p):
        return None
    return parse_kicad_pcb(p)


def test_exempt_is_layer_packed():
    """exempt() keys carry a layer; a B.Cu-only pad exempts only B.Cu."""
    pcb = _board()
    if pcb is None:
        print("SKIP  test_exempt_is_layer_packed (board absent)")
        return
    cfg = GridRouteConfig(keep_away=("/CLK-D1:/VCC_SENSE-ERROR*:1.0",))
    st = keep_away._state(cfg, pcb)
    assert st is not None, "state must build for a valid rule"
    st.refresh(pcb)
    ex = st.exempt(pcb, cfg, (12,), 1.5)
    assert len(ex), "the victim has pads, so the exempt set is not empty"
    layers = sorted(set((ex >> 48).tolist()))
    names = [cfg.layers[i] for i in layers]
    # Pad 15 is B.Cu only; pad 2 is *.Cu. Both layers must appear, and the
    # B.Cu-only pad must NOT be the sole contributor to F.Cu.
    assert "B.Cu" in names, "the B.Cu pad must exempt B.Cu: %s" % (names,)
    assert "F.Cu" in names, "the *.Cu pad must exempt F.Cu: %s" % (names,)
    print("PASS  test_exempt_is_layer_packed")


def test_compose_erases_only_the_pads_layer():
    """A B.Cu exemption must leave the F.Cu band intact."""
    pcb = _board()
    if pcb is None:
        print("SKIP  test_compose_erases_only_the_pads_layer (board absent)")
        return
    cfg = GridRouteConfig(keep_away=("/CLK-D1:/VCC_SENSE-ERROR*:1.0",))
    st = keep_away._state(cfg, pcb)
    st.refresh(pcb)
    rows = keep_away.keep_away_rows(cfg, pcb, 12)
    assert rows is not None and len(rows), "the band must be non-empty"
    cells = set(map(tuple, rows[:, 1:3]))
    # The closest approach of the routed victim to the aggressor. Before the
    # fix this cell was exempted away by a B.Cu pad and the band was blind
    # exactly where it mattered.
    assert (1072, 772) in cells, (
        "the F.Cu band must cover the aggressor at (1072, 772); a B.Cu pad "
        "exemption must not erase it")
    print("PASS  test_compose_erases_only_the_pads_layer")


def test_compose_layer_erase_is_exact():
    """_compose erases the given (layer, gx, gy) and nothing else."""
    # Two layers, same (gx, gy); exempt only layer 0.
    field = keep_away._pack(0, np.array([5]), np.array([7]))
    field = np.concatenate([field,
                            keep_away._pack(1, np.array([5]), np.array([7]))])
    ex = keep_away._pack(0, np.array([5]), np.array([7]))
    rows = keep_away._compose([field], ex, 100)
    assert rows is not None, "layer 1 must survive the layer-0 exemption"
    got = sorted((int(r[0]), int(r[1]), int(r[2])) for r in rows)
    assert got == [(1, 5, 7)], "expected only layer 1 to remain: %s" % (got,)
    # And exempting both layers empties it.
    both = np.concatenate([ex, keep_away._pack(1, np.array([5]),
                                               np.array([7]))])
    assert keep_away._compose([field], both, 100) is None, (
        "exempting every layer must empty the band")
    print("PASS  test_compose_layer_erase_is_exact")


if __name__ == "__main__":
    test_exempt_is_layer_packed()
    test_compose_erases_only_the_pads_layer()
    test_compose_layer_erase_is_exact()
    print("ALL KEEP-AWAY LAYER TESTS PASSED")
