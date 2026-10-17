"""The scan window must reach the largest pad half-extent.

flat_hierarchy: VCC_PIC (net 6, class Wide 0.4mm) was re-bent to sit 0.575mm
from the EDGE of a 1.6mm VCC pad (net 4, also Wide). The foreign-pad kernel
windows pads by their bbox, so a window of `clearance + w/2` = 0.45mm never
examined the pad -- it reported 'no foreign pad' and the re-bend shipped a
0.075mm overlap. The window must reach the pad's own half-extent.
"""
import os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'py_router'))

from kicad_parser import parse_kicad_pcb
from single_ended_routing import (_scan_window, _seg_foreign_pad_dist,
                                  _board_pad_extent_max)

BOARD = os.path.join(ROOT, 'kicad_files', 'flat_hierarchy.kicad_pcb')

fails = []

def check(name, cond, detail=''):
    if cond:
        print(f'  PASS  {name}')
    else:
        print(f'  FAIL  {name}  {detail}')
        fails.append(name)

if not os.path.isfile(BOARD):
    print('SKIP: flat_hierarchy.kicad_pcb absent')
    sys.exit(0)

d = parse_kicad_pcb(BOARD)
NC = {4: 0.4, 5: 0.4, 6: 0.4, 9: 0.4}

# The board's largest pad half-extent is 0.8mm (a 1.6mm pad).
ext = _board_pad_extent_max(d)
check('the board reports a pad half-extent', ext >= 0.8 - 1e-9, f'got {ext}')

# The window must cover clearance + w/2 + that extent.
win = _scan_window(d, 0.2 + 0.25, net_clearances=NC)
check('the window reaches past the pad half-extent',
      win >= 0.45 + ext - 1e-9, f'window={win} need>={0.45 + ext}')

# The exact geometry that shipped the violation: net 6, F.Cu, 0.5mm wide,
# (143.4,102.0)->(143.4,103.6), 0.575mm from a 1.6mm VCC pad's edge.
pd = _seg_foreign_pad_dist(d, 6, 143.4, 102.0, 143.4, 103.6, 'F.Cu',
                           base_clearance=0.2, net_clearances=NC, window=win)
check('the kernel now SEES the foreign pad', pd < 1e8, f'pd={pd}')
check('and reports the true edge distance',
      abs(pd - 0.375) < 0.01, f'pd={pd} expected ~0.375')
check('so the re-bend is refused (0.375 < 0.45)', pd < 0.45, f'pd={pd}')

# The old window must still miss it -- this is the regression being pinned.
old_win = 0.2 + 0.25
pd_old = _seg_foreign_pad_dist(d, 6, 143.4, 102.0, 143.4, 103.6, 'F.Cu',
                               base_clearance=0.2, net_clearances=NC,
                               window=old_win)
check('the OLD window missed it (the defect)', pd_old > 1e8, f'pd={pd_old}')

print()
if fails:
    print(f'FAILED: {len(fails)} check(s): ' + ', '.join(fails))
    sys.exit(1)
print('ALL SCAN-WINDOW TESTS PASSED')
