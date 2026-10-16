#!/usr/bin/env python3
"""A ripped net's reroute never pays its own ghost (#46e63481).

The ripped-route ghost RESERVES a ripped net's former corridor for its
reroute. But no builder excluded the net being routed, so the victim's own
reroute was charged for going back into the corridor reserved for it --
pushed OFF it, the opposite of the reservation.

Rows:
  * the net being routed does not pay its own ghost
  * every OTHER net still does (the reservation is not weakened)
  * own_net_ids and routed_net_ids compose
  * the feature being off still returns {}
  * the call sites pass the net(s) being routed

    python3 tests/test_ripped_ghost_own_net.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'py_router'))

from routing_context import filter_ripped_ghosts  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    if not cond:
        FAILS.append(name)
    print(("  PASS " if cond else "  FAIL ") + name + (f"  {detail}" if detail else ""))


class _Cfg:
    ripped_route_avoidance_cost = 1.0


class _Off:
    ripped_route_avoidance_cost = 0.0


GHOST = {372: {"F.Cu": 5}, 6: {"F.Cu": 3}}


def test_own_net_is_excluded():
    got = filter_ripped_ghosts(GHOST, _Cfg(), None, (372,))
    check("the net being routed does not pay its own ghost",
          got == {6: {"F.Cu": 3}}, got)


def test_other_nets_still_pay():
    got = filter_ripped_ghosts(GHOST, _Cfg(), None, (372,))
    check("every other net still pays (the reservation holds)",
          6 in got, got)
    check("without own_net_ids the ghost is unchanged (the old bug)",
          filter_ripped_ghosts(GHOST, _Cfg(), None, ()) == GHOST)


def test_composes_with_routed():
    got = filter_ripped_ghosts(GHOST, _Cfg(), (6,), (372,))
    check("own_net_ids and routed_net_ids compose", got == {}, got)


def test_off_returns_empty():
    check("the feature being off still returns {}",
          filter_ripped_ghosts(GHOST, _Off(), None, (372,)) == {})


def test_call_sites_pass_the_net():
    """The helper accepting own_net_ids is not the fix -- the CALL SITES
    must pass it. A test that only exercises the helper cannot see a
    builder that forgot."""
    src = open(os.path.join(ROOT, 'py_router', 'routing_context.py'),
               encoding='utf-8').read()
    # Join continuation lines first: a call that wraps is still ONE call, and
    # a line-based scan reads a wrapped site as a site that forgot the net.
    joined = src.replace('\n', ' ')
    calls = [c for c in joined.split('filter_ripped_ghosts(')[1:]
             if not c.lstrip().startswith('ghost_dict')]
    # The count is a FLOOR, not an equality: upstream added a fourth builder
    # (build_incremental_obstacles) with the same two call sites, and a
    # hard-coded 6 would fail the day a fifth arrives -- while proving
    # nothing about the sites it did not name. What must hold is that EVERY
    # site passes the net(s) being routed, and that the builders are all
    # still covered.
    check("every call site passes the net(s) being routed",
          len(calls) >= 6 and all('(net_id,)' in c or '(p_net_id, n_net_id)' in c
                                  for c in calls),
          f"{len(calls)} call sites")


TESTS = [test_own_net_is_excluded, test_other_nets_still_pay,
         test_composes_with_routed, test_off_returns_empty,
         test_call_sites_pass_the_net]


if __name__ == '__main__':
    for t in TESTS:
        t()
    print("ALL PASS" if not FAILS else f"{len(FAILS)} FAILED")
    sys.exit(1 if FAILS else 0)