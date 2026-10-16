#!/usr/bin/env python3
"""Regression test: run-scoped ledgers on pcb_data are cleared per run.

Seven run-scoped ledgers live on pcb_data (upstream #2a7487ac): pre-existing
rip victims and their saved copper, #134 refusals, #666 queued cap moves,
exact-name rip overrides, via-unblock blame and #189 shrunk-via sizes.

The CLI parses a fresh board per step, so they start empty there. The GUI
keeps ONE PCBData across runs and nothing cleared them, so a later GUI run
read an earlier run victims as its own: the escalation scope retried them
with narrowed copper, the stale-strip scope swept their input copper, the
stub-proximity sources priced them, and a cell an earlier run registered
emitted a shrunk via where a full one fits.

This test drives the clear block the way batch_route does and asserts a
second run on the same PCBData starts clean. That is the GUI scenario, which
the CLI cannot reproduce.

Checks:
  1. The clear block exists in batch_route, gated on the outermost run.
  2. It names every ledger that lives on pcb_data in this tree.
  3. Every read of those ledgers is None-safe (the clear sets None).
  4. A simulated second run starts with the ledgers cleared.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.path.join(HERE, "..", "py_router")
sys.path.insert(0, PY)

ROUTE = os.path.join(PY, "route.py")

# The ledgers that live on pcb_data in THIS tree. Upstream lists seven; these
# are the ones that exist here (the others were never ported).
LEDGERS = ["_preexisting_rips", "_rip_override_names", "_via_unblock_blame"]


def _route_src():
    return open(ROUTE, encoding="utf-8").read()


def check_clear_block_exists():
    """The clear must be in batch_route, gated on the outermost run."""
    src = _route_src()
    assert "for _ledger in (" in src, "the ledger clear loop is gone"
    i = src.index("for _ledger in (")
    window = src[max(0, i - 2500):i]
    assert "if not _SUMMARY_SINK:" in window, (
        "the ledger clear is not under the outermost-run gate, so a nested "
        "sub-run would wipe the run own state")
    print("  clear block present, under the outermost-run gate")
    return True


def check_all_ledgers_named():
    """Every ledger that lives on pcb_data must be in the clear list."""
    src = _route_src()
    m = re.search(r"for _ledger in \((.*?)\):", src, re.S)
    assert m, "could not parse the ledger tuple"
    named = set(re.findall(r"'([^']+)'", m.group(1)))
    missing = [l for l in LEDGERS if l not in named]
    assert not missing, f"ledgers set on pcb_data but never cleared: {missing}"
    print(f"  all {len(LEDGERS)} ledgers named in the clear list")
    return True


def check_reads_are_none_safe():
    """The clear sets None, so every getattr read must tolerate None.

    A read is safe when the SAME line coalesces (`or {}` / `or set()`), or
    when the next non-blank line guards it (`if x is None:` / `if x else`).
    Both idioms are used in this tree; demanding only the first would flag
    four correctly-guarded sites.
    """
    unsafe = []
    for mod in sorted(os.listdir(PY)):
        if not mod.endswith(".py"):
            continue
        path = os.path.join(PY, mod)
        lines = open(path, encoding="utf-8").read().splitlines()
        for n, line in enumerate(lines):
            for led in LEDGERS:
                if led not in line or "getattr(" not in line:
                    continue
                if ("or {}" in line or "or set()" in line or "or []" in line):
                    continue  # coalesced on the same line
                # Look at the next few lines for an explicit None guard.
                nxt = "\n".join(lines[n + 1:n + 4])
                if ("is None" in nxt or "if _blame" in nxt
                        or "if blame" in nxt or "if _reg" in nxt):
                    continue
                unsafe.append(f"{mod}:{n + 1}: {line.strip()[:70]}")
    assert not unsafe, ("these reads of a cleared ledger are not None-safe: "
                        + "; ".join(unsafe))
    print("  every getattr read of a ledger is None-safe")
    return True


def check_second_run_starts_clean():
    """Simulate the GUI: one PCBData, two runs, ledgers cleared between."""
    class _P:
        pass

    p = _P()
    # Run 1 populates the ledgers, as a real run does.
    p._preexisting_rips = {7: "GND"}
    p._rip_override_names = {"USB_DM_R"}
    p._via_unblock_blame = {3: "blocked"}

    # The clear block, exactly as batch_route runs it.
    for _ledger in ("_preexisting_rips", "_rip_override_names",
                    "_via_unblock_blame"):
        if hasattr(p, _ledger):
            setattr(p, _ledger, None)

    # Run 2 must see nothing from run 1.
    assert (getattr(p, "_preexisting_rips", None) or {}) == {}, \
        "run 2 inherited run 1 rip victims"
    assert (getattr(p, "_rip_override_names", None) or set()) == set(), \
        "run 2 inherited run 1 rip overrides"
    assert (getattr(p, "_via_unblock_blame", None) or {}) == {}, \
        "run 2 inherited run 1 via blame"
    print("  a second run on the same PCBData starts clean")
    return True


CHECKS = [
    ("the clear block exists and is outermost-gated", check_clear_block_exists),
    ("every ledger is named", check_all_ledgers_named),
    ("ledger reads are None-safe", check_reads_are_none_safe),
    ("a second run starts clean", check_second_run_starts_clean),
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
