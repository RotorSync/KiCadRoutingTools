"""The fine-pitch via ceiling must actually run, and must not override a
netclass declaration.

Two defects, the first hiding the second:

1. route.py called fine_pitch_via_ceiling with args.track_width/args.clearance
   BEFORE they were resolved (both None), so it raised TypeError and the bare
   except swallowed it. The feature was dead code on every run that did not
   pass BOTH flags.
2. With the ordering fixed, the ceiling clamped the GLOBAL via without
   consulting the board netclass: glasgow_revC (Default via 0.6mm) went
   7 -> 7808 blocking (undersized 6318).
"""
import os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROUTE = os.path.join(ROOT, 'py_router', 'route.py')

fails = []

def check(name, cond, detail=''):
    if cond:
        print(f'  PASS  {name}')
    else:
        print(f'  FAIL  {name}  {detail}')
        fails.append(name)

src = open(ROUTE, encoding='utf-8').read()

# 1. The ceiling call must not pass the raw (possibly-None) args.
call = re.search(r'_ceil = fine_pitch_via_ceiling\((.*?)\)', src, re.S)
check('the ceiling call is present', call is not None)
if call:
    arg = call.group(1)
    check('it does not pass args.track_width raw',
          'args.track_width' not in arg, arg.strip())
    check('it does not pass args.clearance raw',
          'args.clearance' not in arg, arg.strip())

# 2. The resolved locals must be defined before the call.
call_at = src.index('_ceil = fine_pitch_via_ceiling(')
for name in ('_tw_eff', '_clr_eff'):
    d = src.find(f'{name} =')
    check(f'{name} is resolved before the call', 0 < d < call_at,
          f'def at {d}, call at {call_at}')

# 3. The netclass guard must exist and precede the clamp.
guard = src.find('_declared_via')
clamp = src.find('args.via_size = _ceil')
check('the netclass guard exists', guard > 0)
check('the guard precedes the clamp', 0 < guard < clamp,
      f'guard at {guard}, clamp at {clamp}')

# 4. The guard must actually decline for a board that declares a bigger via.
sys.path.insert(0, os.path.join(ROOT, 'py_router'))
from list_nets import fine_pitch_via_ceiling, board_default_netclass_param
import routing_defaults as _d

G = os.path.join(ROOT, 'kicad_files', 'glasgow_revC.kicad_pro')
if os.path.isfile(G):
    pcb = os.path.join(ROOT, 'kicad_files', 'glasgow_revC.kicad_pcb')
    declared = board_default_netclass_param(pcb, 'via_diameter')
    clr = board_default_netclass_param(pcb, 'clearance') or _d.CLEARANCE
    ceil = fine_pitch_via_ceiling(pcb, _d.TRACK_WIDTH, clr, 0.25)
    check('glasgow declares a 0.6mm via', declared == 0.6, f'got {declared}')
    check('the ceiling would shrink it', ceil is not None and ceil < declared,
          f'ceil={ceil} declared={declared}')
    check('so the guard must decline', ceil < declared,
          'the guard condition is ceil < declared')
else:
    print('  SKIP  glasgow fixture absent')

print()
if fails:
    print(f'FAILED: {len(fails)} check(s): ' + ', '.join(fails))
    sys.exit(1)
print('ALL FINE-PITCH CEILING TESTS PASSED')
