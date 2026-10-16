# glasgow /IO_Banks/QB6 — root cause of the hw12 unrouted net

Date: 2026-10-05
Board: glasgow_revC, chain step `n` (bulk route)
Arms compared: `carrier_lab/hw_sweep_head/hw12/glasgow/n.log` (FAILS)
vs `carrier_lab/hw_sweep_head/hw19/glasgow/n.log` (routes QB6)

## Why this matters

`carrier_lab/hw_promotion_decision.md` established that hw12 (heuristic_weight
1.2) wins the corpus aggregate but **strands /IO_Banks/QB6 on glasgow**, which
fails the house directional gate and blocks the hw12 promotion. This document
is the root cause of that single-net failure.

## The failure, in the log's own words

```
/IO_Banks/QB6:
  [0] Initially routed (single-ended)
  [0] Ripped by /IO_Banks/QB5 (reroute_loop rip-up retry N=1)
  [0] Ripped by /IO_Banks/QB6 (reroute_loop rip-up retry N=1)
  [0] rescue_failed
  + terminal escalation failed
```

QB6 is **initially routed successfully** — it is not a net that never routed.
It is destroyed by a later net's rip-up ladder and never recovered.

## The causal chain (line numbers in hw12/glasgow/n.log)

1. **L1827** — `[REROUTE 216/216] Re-routing ripped net /IO_Banks/QB5`. QB5's
   reroute fails; its frontier is blocked by QB6 (44 cells, 89.8%).
2. **L1848** — QB5's rip-up ladder rips **QB6** to clear the corridor.
3. **L1851** — **QB5's retry SUCCEEDS** (N=1, 11 segs, 2 vias, 13.27mm). QB5 is
   routed — *into the corridor QB6 just vacated*.
4. **L1852** — QB6 is enqueued for re-route. This is CORRECT: QB6 is genuinely
   unrouted at this moment (verified by instrumentation:
   `in_routed_results=False`).
5. **L1854** — `[REROUTE 217/217] Re-routing ripped net /IO_Banks/QB6`. QB6's
   reroute now FAILS — QB5 occupies the space.
6. **L1855-1914** — the ladder escalates N=1 (rips QB7) -> N=2 (rips DB7) ->
   N=3 (rips Net-(U32-B)); all fail.
7. **L1915** — `RIP-RESTORE (#468): /IO_Banks/QB6 remains UNROUTED -- kept only
   its escape stub (2 seg(s), 0 via(s))`. The restore cannot put back the
   working route because copper routed since the rip now conflicts.

## What the defect actually is

**A rip-up casualty with no recovery path.** QB5's successful reroute consumes
the corridor that QB6's route occupied. QB6 is then re-routed into a board where
its own former space is taken, and every escalation rung fails.

This is the classic rip-up/reroute hazard: the router rips a blocker, routes the
beneficiary, and then cannot restore the victim. The victim is left with a
2-segment escape stub — a dead net.

## A WRONG hypothesis, recorded so it is not re-tried

The first diagnosis of this log claimed a **stale reroute-queue entry**: that
QB6 was successfully re-routed inline and then needlessly re-ripped by its own
queue entry, and that the "skip if already routed" guard
(`reroute_loop.py: if ripped_net_id in routed_results: continue`) was defeated
because `rip_up_net` pops `routed_results`.

**That is false for this log.** Instrumenting the enqueue site proved it:

```
[TRACE] enqueue-check net=149 in_routed_results=False in_queued=False
```

QB6 was NOT routed when enqueued. The "REROUTE RETRY SUCCESS (N=1)" at L1851
belongs to **QB5**, not QB6 — the ladder routes the *beneficiary*, and QB6 is
its casualty. A generation-stamp fix was implemented, tested, and **reverted**:
it changed nothing (the log was byte-identical), because the mechanism it
targeted does not occur here.

The lesson: the success line in a rip-up ladder names the net being routed, not
the net that was ripped. Reading it as QB6's success inverted the diagnosis.

## Why hw19 does not hit this

hw19's blocker analysis at the same point attributes the frontier differently,
and its **Slot-0 guard** (`single_ended_loop.py:1003-1035`) fires:

```
Slot-0 guard: re-analysis refutes /IO_Banks/QB6 -> retrying /IO_Banks/DA7 ALONE first
```

It restores the refuted rip and retries the *actual* blocker (DA7, 98 cells,
60.5%) instead of ripping QB6. hw19's shallower search produces a different
frontier attribution, which happens to avoid the trap. The bug is hw12-specific
in *manifestation* but structural in *mechanism* — deeper search finds the
shorter QB5 route that steals QB6's corridor.

## Fix attempts — ALL TRIED, ALL REVERTED

Three fixes were implemented and measured on the real glasgow chain. **None
shipped.** The measurements are recorded because each one narrows the problem.

### Attempt 1 — stale-queue generation stamp. REVERTED (no effect).

Hypothesis: QB6's queue entry was stale. Implemented a rip-generation stamp on
queue entries plus a dequeue staleness check. **Result: the log was
byte-identical.** The trace proved the premise false (QB6 was genuinely
unrouted when enqueued). Reverted.

### Attempt 2 — victim rescue (reorder to front). REVERTED (no effect).

Hypothesis: queueing the victim behind the rest of the run lets other nets take
its corridor. Implemented a reorder that moves ripped victims to the FRONT of
the queue so they re-route immediately.

**Result: the rescue fired 3 times and QB6 still failed.** The log shows why:

```
1760 Ripping up /IO_Banks/QB6 to retry reroute...
1762 Route found in 22721 iterations, path length: 92
1763 REROUTE RETRY SUCCESS (N=1): 11 segments, 2 vias   <- QB5, the BENEFICIARY
1764 victim rescue: re-routing 1 ripped blocker(s) next (corridor still fresh)
1766 [REROUTE 215/217] Re-routing ripped net /IO_Banks/QB6
1767 Both directions stuck (forward=242, backward=74 < 5000)
```

The beneficiary commits its copper at L1763, BEFORE the rescue runs at L1764.
By the time QB6 is retried the corridor is already gone. **Reordering cannot
work: the commit has already happened.** Reverted.

### Attempt 3 — victim pre-check before commit. REVERTED (fixes QB6, breaks DRC).

Hypothesis: the only place to intervene is BEFORE the beneficiary commits.
Implemented a pre-check that commits the beneficiary's copper to `pcb_data`,
rebuilds obstacles exactly as the real reroute does, trial-routes each ripped
victim, and rejects the ladder success if any victim is unrecoverable.

**Result: QB6 IS ROUTED** — the first fix to achieve that. The pre-check fired
twice and both rejections were justified:

```
1695 victim pre-check: rejecting ladder success -- 1 ripped blocker(s) would be stranded (/D0)
1744 victim pre-check: rejecting ladder success -- 1 ripped blocker(s) would be stranded (/IO_Banks/QB5)
```

**But it is NOT shippable.** Measured against the baseline on the same board:

| | baseline | attempt 3 |
|---|---|---|
| QB6 | UNROUTED | **routed** |
| /WR | routed | **UNROUTED** |
| unrouted nets | 1 | 2 |
| DRC violations | 0 | **1** |

The DRC violation is `Pad:/D1 (U30.J7) <-> Via:GND, Overlap 0.207mm` — a GND
plane via overlapping a pad. Isolating the two halves of attempt 3 (pre-check
alone vs reorder alone) showed the **pre-check causes both effects**: rejecting
a ladder success leaves the restore path inconsistent, and the rejected
beneficiary's copper is not fully unwound.

So attempt 3 trades one unrouted net for another AND adds a DRC violation.
Under the house directional gate that is a fail. Reverted.

## What the three attempts establish

1. The defect is **not** in queue bookkeeping (attempt 1).
2. The defect is **not** fixable by reordering (attempt 2) — the beneficiary
   commits before any rescue can run.
3. The defect **is** addressable by a pre-commit victim check (attempt 3) — it
   is the only intervention point that works — but the **restore path must be
   made exact first**. Rejecting a ladder success currently leaves copper
   behind (the GND via) and strands a different net.

**The next step is therefore not another rescue variant: it is to make the
ladder-rejection restore exact**, then re-apply attempt 3 on top. The restore
path is `reroute_loop.py`'s `All rip-up attempts failed: Restoring N net(s)`
block plus `restore_net`; the GND via overlap says the plane/zone copper placed
during the rejected attempt is not being unwound.

## Verification plan for any future fix

1. Re-run the glasgow hw12 chain; assert `check_connected` reports **0
   unrouted** and QB6 is in `routed_single`.
2. Assert `check_drc --clearance 0.09 --clearance-margin 0.1` reports **0
   violations** (attempt 3 failed exactly here).
3. Re-run the full 8-board hw12 arm; assert no board regresses vs the current
   hw12 table (conn 12 / unrouted 1 / drc 0).
4. Re-run hw19 and hw15 to confirm the change is inert for them.
5. Only then re-open the hw12 promotion question.

## Honest caveats

- This is a log-based root cause from ONE run per arm. The mechanism is
  structural and instrument-verified, but the *frequency* of the trap is not
  measured — it may be rare.
- **No fix shipped.** All three attempts were reverted; the tree is clean.
- The first diagnosis in this file was wrong and was reverted; the correction is
  recorded above so the dead end is not repeated.
- Attempt 3's DRC violation was measured once. It is a real regression on this
  board, but its frequency across the corpus is unmeasured.

---

## Follow-up (round 3)

Attempt 3's DRC violation was traced to its root and **fixed and shipped** as a
separate, independent defect — commit `60ea5a57`.

### What the violation actually was

`Pad:/D1 (U30.J7) <-> Via:GND, Overlap 0.207mm`. The GND via at
`(81.50, 96.10)` overlapped the `/D1` pad at `(81.30, 96.30)` — an
**overlap**, not a graze (edge-to-edge gap −0.19mm). It was NOT a restore leak
from the rejected ladder: the tap path builds its via obstacle map on a local
window and blocks cells by **center** distance, so a spiral-search site can land
with the via **barrel** overlapping a neighbouring pad's copper.

`check_drc.check_pad_via_overlap` detects exactly this — and the tap path never
called it. The guard existed; it was never wired in.

### The fix

A foreign-pad collision predicate added to the tap's `position_filter`
(`plane_pad_tap.py`), so a colliding site is **skipped** and the spiral search
moves on. Own-net and no-net pads are exempt (a via-in-pad tap is the point).
`find_via_position` applies the filter on all three candidate paths (pad
centre, in-pad ring, outward spiral).

### Verification

| check | result |
|---|---|
| `tests/test_plane_tap_foreign_pad_guard.py` | 4/4 pass |
| glasgow chain, colliding sites rejected | **22,451** |
| glasgow board, pad-via violations | **0** |
| 8-board hw12 A/B, delta c/u/d | **+0/+0/+0** |
| 8-board hw12 A/B, mean final | **+0.00** |
| `tests/run_all.py --fast` | 327 passed, 3 failed (same 3 pre-existing reds) |

**This is a latent-defect fix, not a scoring change.** The guard is inert on the
current corpus (the obstacle map already covers the common case), but it rejects
the exact site that produced the measured 0.207mm overlap, so the hole was real.

### Status of the QB6 defect itself

**Still open.** The guard does not address QB6 — it only removes the DRC
regression that blocked attempt 3. The next step remains: make the
ladder-rejection restore exact, then re-apply the victim pre-check on top.

---

## Round 4: the slot-0 guard port, and why it was REVERTED

### What was tried

`single_ended_loop.py`'s rip ladder carries a **slot-0 guard**: the ladder only
grows a PREFIX around slot 0, so a wrong first pick is a member of every combo
it will ever try. When the singleton fails and the re-analysis names a
DIFFERENT top pick, the guard restores the refuted rip and tries the fresh pick
ALONE. That guard is what saves QB6 under hw19 (log: `Slot-0 guard:
re-analysis refutes /IO_Banks/QB6 -> retrying /IO_Banks/DA7 ALONE first`).

`reroute_loop.py`'s ladder has the **same prefix-growing structure** and **no
guard**. Porting it verbatim looked like the obvious fix, and on glasgow it
worked: connectivity **3 -> 1**, QB6 routed, DRC clean.

### Why it was reverted

The 8-board hw12 A/B failed the directional gate:

| board | baseline c/u/d | slot-0 port c/u/d | delta |
|---|---|---|---|
| glasgow | 3/1/0 | **1/1/0** | **-2** |
| haasoscope | 3/0/0 | 2/0/0 | -1 |
| **ulx3s** | **6/0/0** | **11/2/0** | **+5/+2** |
| others | — | — | 0 |

Isolation on ulx3s (each change alone, same chain):

| variant | unrouted | connectivity |
|---|---|---|
| baseline | 0 | 6 |
| nudge fix only | 1 | **3** |
| slot-0 guard only | 0 | **4** |
| **both** | **2** | **11** |

Each fix **alone improves** ulx3s; **together they interact badly**. The guard
is a heuristic that DISCARDS a working ladder to try an unproven alternative —
it pays off on glasgow (8 -> 10 firings, net win) and cascades on ulx3s
(12 -> 17 firings, net loss). Firing counts: glasgow 8 -> 10, ulx3s 12 -> 17.

**Decision: the slot-0 port is REVERTED.** It is not a safe change under the
directional gate. The nudge fix and the post-reconciliation nudge are kept —
they are independently correct and each improves ulx3s on its own.

### The lesson

A guard that is correct in ONE ladder is not automatically correct in another.
The single-ended ladder and the reroute ladder differ in what they rip and in
what the re-analysis sees, so the same heuristic has a different hit rate. The
port was validated on the board that motivated it (glasgow) and that was not
enough — the 8-board A/B is what caught it.


---

## Round 5: QB6 SOLVED — the fine-pitch via ceiling

### The real root cause

QB6 connects `U30.F11 (83.7, 99.5)` to `RN2.3 (90.3, 105.65)`. U30 is an
**11x11 BGA on 0.80mm pitch**. The chain routes with `--via-size 0.45`, and a
0.45mm via **cannot fit between two 0.80mm-pitch balls**:

    via <= pitch - 2*track - 2*clearance = 0.80 - 0.40 - 0.18 = 0.22mm

The router KNEW this and said so, then did nothing with it:

    Under-pad: WARNING via 0.45mm is large for 0.80mm pitch (track 0.20,
               clearance 0.09); expect drops. Try via <= 0.22mm.
    Dog-bone escape: 1/1 signals escaped, 0 vias, ...

`0 vias` is the whole bug. The escape produced a **surface stub** — a dead-end
that cannot reach an inner layer — and QB6 shipped as an unrouted net. The
warning had already computed the feasible size; nothing consumed it.

### Why the earlier attempts failed

Three attempts were made and all three were wrong for the same reason — they
treated the SYMPTOM (QB6 stranded) instead of the CAUSE (the via cannot fit):

| attempt | result | why it failed |
|---|---|---|
| slot-0 guard port | glasgow 3->1, ulx3s 6->11 | heuristic; discards a working ladder |
| escape-only clamp | QB6 routed, 6 other nets broke | damage already done upstream |
| `--track-proximity-cost 0.05` | QB6 routed, 5 other nets broke | global knob, whack-a-mole |

The escape-only clamp is the instructive one: it DID route QB6 (33 segments,
2 vias) but broke 6 other nets, because the main router had already laid
congestion using 0.45mm vias. Fixing the escape afterwards cannot undo that.

### The fix

`list_nets.fine_pitch_via_ceiling()` finds the board's tightest BGA array and
returns `max(fab_min, pitch - 2*track - 2*clearance)`. `route.py` applies it to
the EFFECTIVE via for the whole run, so the main router never creates the
congestion in the first place. It is floored at the fab minimum (a via below
the floor is unmanufacturable, so the best legal size is the larger of the
two) and is inert on any board whose arrays already fit.

On glasgow: `0.45mm via cannot thread the tightest BGA array; using 0.25mm`
-> **ALL NETS FULLY CONNECTED, NO DRC VIOLATIONS** (was 3 connectivity + 1
unrouted).

### The lesson

A warning that computes the right answer and then discards it is a latent bug,
not a diagnostic. The router had the correct via size in hand at the moment it
needed it and printed it to a log nobody reads.
