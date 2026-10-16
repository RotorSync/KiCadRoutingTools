#!/usr/bin/env python3
"""#984 (ordering): bridge the soft joints the ORACLE legs left.

Ported from upstream 388ae3c7. close_soft_joints lives in
run_post_route_cleanup, which runs before the plane finalize; the finalize's
own cleanup leg runs before its oracle leg, and is skipped outright when every
zone net is already complete. The oracle legs (the finalize's, the #666 cap
ordering re-weld, the #589 re-audit) then lay copper nothing bridges:
smartknob_base shipped a GND plane tap 0.111 mm short of the trunk it joins.

_late_soft_joint_bridge984 runs the SAME pass over the nets those legs touched,
on the board the run ships -- the written file on the CLI, the write model on
the GUI.
"""
import os
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname if False else os.path.dirname(_HERE)
for _p in (os.path.join(_ROOT, "py_router"), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from kicad_parser import parse_kicad_pcb
from route import _late_soft_joint_bridge984
from routing_config import GridRouteConfig

FAILS = []


def check(name, ok, detail=""):
    print(("  PASS " + name) if ok else ("  FAIL " + name + "  " + str(detail)))
    if not ok:
        FAILS.append(name)


_TPL = """(kicad_pcb (version 20221018) (generator pcbnew)
  (general (thickness 1.6))
  (paper "A4")
  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user))
  (setup (pad_to_mask_clearance 0))
  (net 0 "")
  (net 1 "/N")
  (gr_line (start 0 0) (end 10 0) (layer "F.Cu") (width 0.1))
  (segment (start 2 5) (end 3 5) (width 0.25) (layer "F.Cu") (net 1))
  (segment (start 3.1 5) (end 4 5) (width 0.25) (layer "F.Cu") -> (net 1))
)"""


def _board(second):
    body = _TPL.replace("(segment (start 3.1 5) (end 4 5) (width 0.25) "
                        '(layer "F.Cu") -> (net 1))', second)
    f = tempfile.NamedTemporaryFile("w", suffix=".kicad_pcb", delete=False)
    f.write(body)
    f.close()
    return f.name


def bridges():
    print("1. the pass bridges a soft joint the oracle left")
    # Two SEPARATE stubs whose free ends overlap within the cap: a real
    # near-open, the shape an oracle leg leaves.
    p = _board('(segment (start 3.1 5) (end 4 5) (width 0.25) '
               '(layer "F.Cu") (net 1))')
    try:
        before = len(parse_kicad_pcb(p).segments)
        n = _late_soft_joint_bridge984(parse_kicad_pcb(p), p, False, None,
                                       {"/N"}, GridRouteConfig())
        after = len(parse_kicad_pcb(p).segments)
        check("a connector is added", n == 1, "n=%s" % n)
        check("the file gains the connector", after == before + 1,
              "%d -> %d" % (before, after))
    finally:
        os.unlink(p)


def no_op():
    print("2. nothing to do when there is no soft joint")
    # Two stubs from ONE vertex: since #984 not a soft joint.
    p = _board('(segment (start 2 5) (end 3 5) (width 0.25) '
               '(layer "F.Cu") (net 1))')
    try:
        before = len(parse_kicad_pcb(p).segments)
        n = _late_soft_joint_bridge984(parse_kicad_pcb(p), p, False, None,
                                       {"/N"}, GridRouteConfig())
        after = len(parse_kicad_pcb(p).segments)
        check("no connector is added", n == 0, "n=%s" % n)
        check("the file is unchanged", after == before)
    finally:
        os.unlink(p)


def scope():
    print("3. the scope is honoured")
    p = _board('(segment (start 3.1 5) (end 4 5) (width 0.25) '
               '(layer "F.Cu") (net 1))')
    try:
        n = _late_soft_joint_bridge984(parse_kicad_pcb(p), p, False, None,
                                       {"/OTHER"}, GridRouteConfig())
        check("a net outside the scope is not touched", n == 0, "n=%s" % n)
    finally:
        os.unlink(p)


def call_sites():
    print("4. the call sites are wired")
    src = open(os.path.join(_ROOT, "py_router", "route.py"),
               encoding="utf-8".replace("8", "8")).read()
    check("the helper is defined", "def _late_soft_joint_bridge984(" in src)
    check("the ledger exists", "_oracle_nets984 = set()" in src)
    # The legs that FILL it sit inside conditional branches, so a
    # declaration next to them leaves the call site reading an unbound
    # local on every path that skips those branches. Measured: 8 tests
    # failed with UnboundLocalError before this was hoisted.
    _body = src.split("def batch_route(", 1)[1]
    _decl = _body.index("_oracle_nets984 = set()")
    _use = _body.index("if (_oracle_nets984 and not skip_routing")
    check("the ledger is declared before its use", _decl < _use)
    # The declaration must sit at the FUNCTION body indent (4 spaces), not
    # nested inside a branch. A nested one leaves the call site reading an
    # unbound local on every path that skips that branch. Measured: 8 tests
    # failed with UnboundLocalError before this was hoisted.
    _line = _body[:_decl].rsplit("\n", 1)[-1]
    check("the ledger is declared at the function body indent",
          _line == "    ", repr(_line))
    # The cap leg records through _report_reweld666, which takes the names as
    # its `names` parameter (upstream's refactor of the inline block this
    # assertion was written against).
    check("the cap leg records its nets",
          "_oracle_nets984.update(names)" in src)
    check("the finalize leg records its nets",
          "_oracle_nets984.update(_zna)" in src)
    check("the re-audit leg records its nets",
          "_oracle_nets984.update(_scope10)" in src)
    check("the call site is gated on the ledger",
          "if (_oracle_nets984 and not skip_routing" in src)
    check("the ablation knob is honoured",
          "and not env_knobs.NO_SOFT_JOINT_BRIDGE):" in src)
    check("the call site passes the scope",
          "locals().get('results_data'), _oracle_nets984, config)" in src)


def main():
    bridges()
    no_op()
    scope()
    call_sites()
    print()
    if FAILS:
        print("FAILED %d: " % len(FAILS) + "; ".join(FAILS))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
