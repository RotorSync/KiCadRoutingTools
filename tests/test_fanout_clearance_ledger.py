#!/usr/bin/env python3
"""The escape rung's CLEARANCE descent must reach the run ledger.

Measured on the haasoscope chain (round 133): bga_fanout U1 escaped at
0.09mm against a 0.25mm request. The run ledger held 1904 via_diameter
notes and ZERO clearance notes, so the .kicad_pro writeback recorded the
NOMINAL 0.25mm while the board carried copper that only clears at 0.09.
Graded at its own declaration the board showed 2014 pad-segment
violations; recording the descent drops that to 0 with identical copper.

Two ledgers exist and the writeback reads only one:
  clearance_ledger.record()      -> _min_clearance -> effective()/get_min()
  fab_tiers.note_narrowing()     -> _LEDGER['narrowed'] (disclosure only)
Recording in the disclosure ledger alone is the bug this pins.
"""
import os, sys, json, subprocess, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'py_router'))

PY = sys.executable

checks = []


def check(name, ok, detail=''):
    checks.append((name, ok, detail))
    print(('PASS' if ok else 'FAIL') + f'  {name}' + (f'  [{detail}]' if detail else ''))


# 1. The two ledgers are genuinely separate -- the premise of the fix.
import clearance_ledger as cl
import fab_tiers as ft

cl.reset()
check('clearance_ledger starts empty', cl.get_min() is None)

cl.record(0.09)
check('record() sets the running minimum', cl.get_min() == 0.09,
      f'get_min={cl.get_min()}')
check('effective() honours it', cl.effective(0.25) == 0.09,
      f'effective={cl.effective(0.25)}')

cl.reset()
ft.note_narrowing(1, 'clearance', 0.25, 0.09, 'test')
check('note_narrowing does NOT move the writeback ledger',
      cl.get_min() is None,
      f'get_min={cl.get_min()} (this is why the fix needs record())')


# 2. The fix is present at the call site that applies the rung.
src = open(os.path.join(ROOT, 'py_router', 'bga_fanout', '__init__.py')).read()
check('the shrink rescue records the clearance descent',
      '_clr.record(cl)' in src)
check('it is guarded on an actual descent',
      'if cl < cl0 - 1e-9:' in src)


# 3. End to end: a fine-pitch BGA whose escape must descend writes the
#    descended clearance into its .kicad_pro.
board = os.path.join(ROOT, 'kicad_files', 'glasgow_revC.kicad_pcb')
if not os.path.isfile(board):
    check('glasgow_revC fixture present', False, 'fixture missing')
else:
    tmp = tempfile.mkdtemp(prefix='clrledger_')
    out = os.path.join(tmp, 'out.kicad_pcb')
    r = subprocess.run([PY, os.path.join(ROOT, 'py_router', 'bga_fanout.py'),
                        board, '--component', 'U30', '--grid-step', '0.05',
                        '--output', out], cwd=ROOT, capture_output=True, text=True)
    pro = os.path.splitext(out)[0] + '.kicad_pro'
    declared = None
    if os.path.isfile(pro):
        try:
            d = json.load(open(pro))
            for c in d['net_settings']['classes']:
                if c['name'] == 'Default':
                    declared = c.get('clearance')
        except Exception:
            pass
    check('fanout wrote a .kicad_pro', declared is not None, f'declared={declared}')
    # glasgow_revC declares 0.2mm and its escape descends to 0.09.
    check('the declared clearance is the DESCENDED one, not the nominal',
          declared is not None and declared < 0.2 - 1e-9,
          f'declared={declared} (nominal 0.2)')


failed = [c for c in checks if not c[1]]
print()
print(f'{len(checks) - len(failed)}/{len(checks)} checks passed')
sys.exit(1 if failed else 0)
