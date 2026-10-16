#!/usr/bin/env python3
"""A plane net is not an escape candidate.

Escape channels are the scarce resource on a dense array (#122), and a net
with a plane needs none: the plane-drop pass taps it with a via per ball.
`underpad.is_plane` has always known this and skips plane nets; the
escape-priority machinery (issue #129) did not, so a plane net's balls
entered it as 'extra balls' and were reported as 'left for the router'.

MEASURED on the haasoscope chain, U3 (87 GND balls, plane_min_pads=6):

    before  'Escape priority: 86 extra ball(s) ... GND ball B3, ...'
            -- after the plane-drop pass had already given GND 33 gap vias
               and 54 in-pad vias
    after   the priority block does not run at all (the single pass escapes
            every non-plane ball), escaped/failed unchanged at 201/15

The point is not the ball count -- it is that the two passes disagreed about
what a plane net is. This test pins them to the same rule.
"""
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (os.path.join(_ROOT, 'py_router'), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import inspect                                                      # noqa: E402
import bga_fanout as _bf                                            # noqa: E402

FAILS = []


def check(name, ok, detail=''):
    print(('  PASS ' + name) if ok else ('  FAIL ' + name + '  ' + str(detail)))
    if not ok:
        FAILS.append(name)


_src = inspect.getsource(_bf)

# The extras loop must skip plane nets.
check('the escape-priority extras loop skips plane nets',
      'if _p.net_name in _plane_nets:' in _src,
      'the plane-net skip is gone from the extras loop')

# ...and the plane set must be built from the SAME rule is_plane uses, or the
# two drift and this bug comes back wearing a different hat.
check('the plane set is built from a pad-count threshold',
      '_fp_net_counts = Counter(p.net_name for p in footprint.pads' in _src,
      'the pad-count leg is gone')
check('...and from the zone-net leg',
      '_zone_net_names = {pcb_data.nets[z.net_id].name' in _src,
      'the zone leg is gone')
check('...with the same threshold underpad.is_plane uses',
      '_plane_min_pads = 6' in _src,
      'the threshold drifted from underpad.plane_min_pads')

# The threshold must actually match underpad's default, not merely exist.
from bga_fanout import underpad                                     # noqa: E402
_up = re.search(r'plane_min_pads: int = (\d+)',
                inspect.getsource(underpad))
check('the threshold equals underpad.plane_min_pads',
      _up is not None and _up.group(1) == '6',
      _up.group(1) if _up else 'not found')

print()
if FAILS:
    print('FAILED %d: %s' % (len(FAILS), FAILS))
    sys.exit(1)
print('ALL PLANE-EXCLUSION TESTS PASSED')