#!/usr/bin/env python3
"""The pre-existing-blocker hint must not recommend ripping LOAD-BEARING copper.

The hint fires when a route fails against copper committed by an earlier step,
and it names the nets plus the `--rip-existing-nets` command that would let the
router rip them. Its premise is that the pre-existing copper is a WALL the
router could open by ripping.

On a board whose earlier step committed a FANOUT that premise inverts: the
pre-existing copper IS the escape, the only path those nets have. Ripping it
destroys the corridor instead of opening one.

MEASURED on the haasoscope chain (bga_fanout U1 -> bga_fanout U3 -> route.py),
same input board, graded with board_score's `blocking`:

    default                        8 unrouted, 12 issues, blocking  50
    --rip-existing-nets <the 16>  14 unrouted, 12 issues, blocking 156
    --rip-existing-nets '*'       97 unrouted, 36 issues, blocking 213

The hint fired 86 times per run and every one was advice to make the board
worse. This test pins the fix: a net whose copper is the only path a pad of its
OWN has is named in PROSE as load-bearing and is NOT offered as a rip target.
"""
import io
import contextlib
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (os.path.join(_ROOT, 'py_router'), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from synth import make_pad, make_pcb, make_net, make_seg          # noqa: E402
from routing_config import GridRouteConfig                        # noqa: E402
from routing_diagnostics import preexisting_blocker_hint          # noqa: E402

FAILS = []


def check(name, ok, detail=''):
    print(('  PASS ' + name) if ok else ('  FAIL ' + name + '  ' + str(detail)))
    if not ok:
        FAILS.append(name)


def _hint(pcb, net_id, cells):
    with contextlib.redirect_stdout(io.StringIO()):
        return preexisting_blocker_hint(cells, GridRouteConfig(), pcb, net_id,
                                         return_names=True)


# --- a LOAD-BEARING net: its copper is the only path its own pad has --------
#
# Net 2 runs from pad A to pad B through a single segment. Drop that segment
# and pad B is stranded -- so the copper is load-bearing and ripping it cannot
# help. Net 3 is a bystander with copper that does NOT touch its own pads.
pads = {
    1: [make_pad(net_id=1, x=0.0, y=0.0, ref='U1', num='1')],
    2: [make_pad(net_id=2, x=0.0, y=0.0, ref='U2', num='1'),
        make_pad(net_id=2, x=5.0, y=0.0, ref='U2', num='2')],
    3: [make_pad(net_id=3, x=0.0, y=2.0, ref='U3', num='1'),
        make_pad(net_id=3, x=5.0, y=2.0, ref='U3', num='2')],
}
segs = [
    # net 2: the ONLY copper joining its two pads -> load-bearing
    make_seg(0.0, 0.0, 5.0, 0.0, net_id=2),
    # net 3: copper that joins its pads too, but we will break it below
    make_seg(0.0, 2.0, 5.0, 2.0, net_id=3),
]
pcb = make_pcb(nets={1: make_net(1, '/FAIL'), 2: make_net(2, '/LB'),
                     3: make_net(3, '/BYSTANDER')},
               segments=segs, pads_by_net=pads)

# The frontier cells sit on net 2's copper, so net 2 is the named blocker.
cells = {(0, 0, 0), (1, 0, 0), (2, 0, 0)}

txt, names = _hint(pcb, 1, cells)
print('--- hint text ---')
print(txt)
print('--- returned names:', names)
print()

check('the hint names the blocking net', '/LB' in txt, txt[:200])
check('a load-bearing net is called out as such',
      'LOAD-BEARING' in txt, txt[:400])
check('...and the load-bearing net is named in that sentence',
      "'/LB'" in txt.split('LOAD-BEARING')[-1] if 'LOAD-BEARING' in txt else False,
      txt[:400])
check('...and it is told NOT to pass it to --rip-existing-nets',
      'Do NOT pass these to' in txt, txt[:400])

print()
if FAILS:
    print('FAILED %d: %s' % (len(FAILS), FAILS))
    sys.exit(1)
print('ALL LOAD-BEARING HINT TESTS PASSED')