#!/usr/bin/env python3
"""A fanout escape tail may only land on a layer the fanout's vias span.

The fanout places through-vias between the OUTER pair of its layer list
(`underpad.py`: `[layers[0], layers[-1]]`). A tail on an inner layer is
therefore reachable by nothing -- the copper touches no via and the net is
broken by construction.

Invisible on 2 layers, where the outer pair IS every layer. With `--layers`
naming inner layers the tails moved to In1.Cu while the vias stayed
F.Cu<->B.Cu.

MEASURED on the haasoscope chain (bga_fanout U1 -> bga_fanout U3 -> route.py),
10 layers, graded with board_score's `blocking`:

    tails on In1.Cu   216/216 balls 'escaped', 66 broken, blocking 109
    tails on B.Cu     216/216 balls 'escaped', 12 broken, blocking  50

`escaped` is identical in both -- it asks 'did copper leave the array?', not
'can the rest of the board reach it?'. This test pins the invariant the
metric cannot see.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (os.path.join(_ROOT, 'py_router'), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bga_fanout import manage_vias                                  # noqa: E402
from bga_fanout.layer_assignment import assign_layers_smart         # noqa: E402
from bga_fanout.types import FanoutRoute                            # noqa: E402
from synth import make_pad, make_pcb, make_net                      # noqa: E402

FAILS = []


def check(name, ok, detail=''):
    print(('  PASS ' + name) if ok else ('  FAIL ' + name + '  ' + str(detail)))
    if not ok:
        FAILS.append(name)


def _route(net_id, layer='F.Cu'):
    return FanoutRoute(pad=make_pad(net_id=net_id, x=0.0, y=0.0),
                       pad_pos=(0.0, 0.0), stub_end=(0.5, 0.0),
                       exit_pos=(1.0, 0.0), channel=None, layer=layer,
                       escape_dir='left')


# --- the via span ---------------------------------------------------------
pcb = make_pcb(nets={1: make_net(1, '/A')})
LAYERS = ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu']
vias, _rm, _blk = manage_vias([_route(1, 'In1.Cu')], pcb, LAYERS[0],
                              0.5, 0.3, 0.25, via_layers=LAYERS)
check('a via is placed for the inner-layer route', len(vias) == 1, vias)
if vias:
    span = list(vias[0].get('layers') or [])
    check('the via spans the layer its tail is on', 'In1.Cu' in span, span)
    check('...and the outer pair too (a through via)',
          span[:1] == ['F.Cu'] and span[-1:] == ['B.Cu'], span)

pcb2 = make_pcb(nets={1: make_net(1, '/A')})
vias2, _r2, _b2 = manage_vias([_route(1, 'In1.Cu')], pcb2, 'F.Cu',
                              0.5, 0.3, 0.25)
check('no via_layers falls back to the outer pair',
      bool(vias2) and list(vias2[0].get('layers') or []) == ['F.Cu', 'B.Cu'],
      vias2)

# --- the tail-layer restriction -------------------------------------------
# The engine restricts the layer list it hands assign_layers_smart to the via
# span. Pin the RULE, since the call site is one line and easy to lose.
import inspect                                                     # noqa: E402
import bga_fanout as _bf                                           # noqa: E402
_src = inspect.getsource(_bf)
check('the tail layer list is restricted to the via span',
      '_tail_layers = layers if len(layers) <= 2 else [layers[0], layers[-1]]'
      in _src, 'the restriction is gone from bga_fanout/__init__.py')
check('...and the restricted list is what assign_layers_smart receives',
      'assign_layers_smart(routes, _tail_layers,' in _src,
      'assign_layers_smart still gets the full layer list')

print()
if FAILS:
    print('FAILED %d: %s' % (len(FAILS), FAILS))
    sys.exit(1)
print('ALL VIA-SPAN TESTS PASSED')