#!/usr/bin/env python3
"""Regression test: a diff-pair member with disconnected pads is not protected.

A diff pair protects COUPLED copper a later step cannot redo -- but a member
whose pads are still disconnected is BROKEN, and protecting it froze it broken.
Upstream run 38: /U1D- stayed open from the diff step to the final board while
route.py named it as the blocker in every failing box (#1107).

protection_map now lifts diff-pair protection from a member whose pads are
disconnected on the board being routed, and says so once per net; once
connected it is protected again.

Checks:
  1. A disconnected diff-pair member is reported by disconnected_pair_members.
  2. A CONNECTED diff-pair member is not reported (protection stays).
  3. A net with fewer than two pads is connected by definition.
  4. A non-diff-pair protection reason is never lifted.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.join(HERE, "..", "py_router")
sys.path.insert(0, PY)

from kicad_parser import Net, PCBData, Pad, Segment  # noqa: E402
from protected_nets import disconnected_pair_members  # noqa: E402


def _pad(net_id, x, y):
    return Pad(component_ref="U1", pad_number=str(int(x)), global_x=x,
               global_y=y, local_x=0.0, local_y=0.0, size_x=0.5, size_y=0.5,
               shape="rect", layers=["F.Cu"], net_id=net_id, net_name="N")


def _board(nid, name, pads, segs):
    return PCBData(board_info=None,
                   nets={nid: Net(net_id=nid, name=name, pads=list(pads))},
                   footprints={}, vias=[], segments=list(segs),
                   pads_by_net={nid: list(pads)})


def check_disconnected_member_is_reported():
    """Two pads, no copper between them -> disconnected -> lifted."""
    pads = [_pad(1, 0.0, 0.0), _pad(1, 5.0, 0.0)]
    b = _board(1, "/U1D-", pads, [])
    got = disconnected_pair_members(b, {"/U1D-": "diff-pair"})
    assert got == ["/U1D-"], f"expected the broken member, got {got}"
    print("  disconnected member reported")
    return True


def check_connected_member_is_not_reported():
    """Copper joining the pads -> connected -> protection stays."""
    pads = [_pad(1, 0.0, 0.0), _pad(1, 5.0, 0.0)]
    segs = [Segment(start_x=0.0, start_y=0.0, end_x=5.0, end_y=0.0,
                    width=0.2, layer="F.Cu", net_id=1)]
    b = _board(1, "/U1D-", pads, segs)
    got = disconnected_pair_members(b, {"/U1D-": "diff-pair"})
    assert got == [], f"a connected member must stay protected, got {got}"
    print("  connected member not reported")
    return True


def check_single_pad_net_is_connected():
    """Fewer than two pads is connected by definition."""
    pads = [_pad(1, 0.0, 0.0)]
    b = _board(1, "/U1D-", pads, [])
    got = disconnected_pair_members(b, {"/U1D-": "diff-pair"})
    assert got == [], f"a one-pad net is connected by definition, got {got}"
    print("  one-pad net not reported")
    return True


def check_other_reasons_are_never_lifted():
    """Only diff-pair is lifted; user and locked are untouched."""
    pads = [_pad(1, 0.0, 0.0), _pad(1, 5.0, 0.0)]
    b = _board(1, "/U1D-", pads, [])
    for why in ("user", "locked", "length-matched"):
        got = disconnected_pair_members(b, {"/U1D-": why})
        assert got == [], f"{why} must never be lifted, got {got}"
    print("  user / locked / length-matched never lifted")
    return True


CHECKS = [
    ("a disconnected member is reported", check_disconnected_member_is_reported),
    ("a connected member is not reported", check_connected_member_is_not_reported),
    ("a one-pad net is connected", check_single_pad_net_is_connected),
    ("other reasons are never lifted", check_other_reasons_are_never_lifted),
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
