#!/usr/bin/env python3
"""Route a board at several parameter sets and keep the best result.

WHY THIS EXISTS
---------------
Rounds 145-150 of the qb6 investigation tested three STATIC predictors of
whether a board-wide re-route at different parameters would help -- a finer
grid, the router's own `boxed_in_static` verdict, and a count of the pad
lanes a narrower track would open. All three failed:

    round 146  blanket finer grid        fails the directional gate
    round 147  boxed_in_static verdict    fires on every board
    round 150  lane-gain count            ulx3s: highest gain, worst result

They failed for one reason: a geometric opportunity is not a routing
outcome. Counting the lanes a change would open measures the BOARD; it does
not measure what the SEARCH does with them.

So this tool does not predict. It routes, grades, and keeps the winner.
Measured on 14 boards, best-of-2 (track 0.3 vs 0.15) is never worse than
either arm and improves four:

    board                       0.3    0.15   best   gain
    tigard                        2      0      0     +2
    watchy                        1      0      0     +1
    interf_u_unrouted_placed      1      0      0     +1
    glasgow_revC                  7      3      3     +4
    ulx3s                         7     19      7      0
    kit-dev-coldfire              2     12      2      0
    orangecrab                  102    135    102      0
    haasoscope                   60     65     60      0

The cost is one extra route per variant. That is the honest price of not
guessing.

USAGE
-----
    python py_tools/best_of.py board.kicad_pcb --out best.kicad_pcb
    python py_tools/best_of.py board.kicad_pcb --variants track=0.3 track=0.15

Exit code is 0 when a variant was written, 1 when every variant failed to
route at all.
"""
#: #937 registry: which door(s) show this tool, and whether it changes
#: the board. Read by krt_registry.py -- by AST, never imported.
KRT_TOOL = {'scope': ['routing', 'combined'], 'kind': 'instrument'}

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ROUTE = os.path.join(ROOT, "py_router", "route.py")
SCORE = os.path.join(HERE, "board_score.py")

# The default arms.
#
# track=0.3   route.py's own fallback width.
# track=0.15  the width that rescued interf_u_unrouted_placed, tigard and
#             watchy. Both widths are legal on every board measured --
#             neither is below a declared minimum.
# via_cost=150  cuts vias 20-38% on nine of twelve boards (interf_u_unrouted
#             199->136, interf_u_plane 183->123, sonde_u 16->10) and turns
#             watchy 1->0. It regresses kit-dev-coldfire 2->19, which is
#             exactly why it is an ARM and not a default: the directional
#             gate forbids shipping it, and the search picks it only where
#             it wins.
# layer_costs=1.0,1.0  balances the copper across the two outer layers.
# The default leaves 76% of copper on F.Cu (1046 vs 347 on
# interf_u_unrouted); this arm flips it (856 vs 1186) and drops vias
# 199->120. It wins outright on interf_u_unrouted (120), splitflap_driver
# (130) and esp_prog (23), but breaks interf_u_unrouted_placed 1->10 -- so
# again an ARM, not a default. Only valid on 2-layer boards; on 4-layer
# boards route.py rejects a 2-value list, and that arm simply fails and is
# skipped.
# via_cost=2000  the aggressive end of the via-cost sweep. On
# interf_u_unrouted it takes 199 vias to 73 at blocking=0, and across the
# corpus it is the single biggest quality win measured: interf_u_plane
# 183->65, flat_hierarchy 39->1, sonde_u 16->0, splitflap_driver 165->114.
# It regresses lvds_converter_dualclk 0->4 and interf_u_unrouted_placed
# 1->4 at EVERY value tried (500, 1000, 2000), so it is an arm, not a
# default -- the search takes it on the six boards it wins and leaves the
# two it breaks on another arm.
# grid_step=0.05  a finer search grid. It is the only arm that recovers
# interf_u_unrouted_placed at BLOCKING=0 (the default is 1, and via_cost=2000
# breaks it to 4). The terminal escalation ladder varies track width and via
# size but NEVER grid step (net_rescue._escalation_ladder), so a pad the
# coarse grid cannot reach is never retried at a finer one -- this arm is
# that retry. It costs vias (252 vs 307 on that board) and is slower.
# ordering=original  route nets in file order instead of MPS crossing order.
# Round 165: /PC-A6 is routed 47th of 110 under MPS, by which time earlier
# nets occupy the F.Cu corridor its clean path needs; routed alone it takes
# 13 segs / 0 vias / 69.5mm, on the full board 18 segs / 6 vias / 83.8mm.
# On interf_u_unrouted this arm gives 70 vias vs the default 73. Small, and
# the other two orderings are worse (bus 83, inside_out 105), so it is an
# arm rather than a default.
# The FIRST arm must pass NO flags. It is the board's own defaults, and it
# is what the tool falls back to when every other arm is worse. It used to
# be "track=0.3", which forces --track-width 0.3 over whatever the board
# declares: on fanout_output1 that alone turns 17 blocking into 39, so the
# tool was reporting a baseline worse than the router it wraps. A bare
# "default" arm is the only honest floor.
# The fine-pitch arm is the router's OWN hint, printed when a BGA cannot
# escape: "--grid-step 0.05 --clearance 0.15 --track-width 0.15". Measured
# on the five BGA boards: orangecrab 91->67, haasoscope 42->16 (wins),
# ulx3s 6->24, glasgow 3->7, routed_output 6->13 (loses). It is a big win
# where it wins and a real loss where it loses, so it is an ARM, not a
# default -- best_of picks per board.
# The via-economy arm: a higher via cost plus a weaker layer-direction
# preference. Measured on the boards where KRT used 3-5x FreeRouting's
# vias: interf_u_unrouted 199->89, interf_u_unrouted_placed 185->93,
# sonde_u 16->0, flat_hierarchy 39->6, all at 0 blocking. tigard 154->163
# (the one regression), so it is an ARM, not a default.
DEFAULT_VARIANTS = ["default", "track=0.15", "via_cost=150",
                    "layer_costs=1.0,1.0", "via_cost=2000",
                    "grid_step=0.05", "via_cost=2000+ordering=original",
                    "grid_step=0.05+clearance=0.15+track=0.15",
                    "via_cost=500+direction_preference_cost=100",
                    "fanout"]


def _parse_variant(text):
    """`track=0.15` -> ["--track-width", "0.15"]. Unknown keys are passed
    through as --<key> so a caller can vary anything route.py accepts.

    Several keys may be combined with `+`: `via_cost=2000+ordering=original`
    -> ["--via-cost", "2000", "--ordering", "original"]. A comma is NOT the
    separator because a comma is already the LIST separator inside one value
    (`layer_costs=1.0,1.0`). Combining matters: ordering=original alone gives
    210 vias on interf_u_unrouted and via_cost=2000 alone gives 73, but the
    two together give 70 -- the arm has to be able to say both.
    """
    # "default" is the board's own settings: no flags at all. It is the
    # floor every other arm is measured against, so it must be expressible.
    if text == "default":
        return []
    if "=" not in text:
        raise SystemExit(f"variant {text!r} is not key=value")
    if "+" in text:
        out = []
        for part in text.split("+"):
            out.extend(_parse_variant(part))
        return out
    key, val = text.split("=", 1)
    # `track` is the short spelling of route.py's --track-width; every other
    # key maps straight through (via_size -> --via-size, grid_step ->
    # --grid-step). Without this alias `track=0.15` became `--track 0.15`,
    # which argparse rejects with exit 2 -- and the tool reported that as
    # "route failed" for every arm.
    key = {"track": "track_width"}.get(key, key)
    flag = "--" + key.replace("_", "-")
    # A comma-separated value is a LIST argument (--layer-costs takes one
    # value per routing layer). `layer_costs=1.0,1.0` must become
    # ["--layer-costs", "1.0", "1.0"], not ["--layer-costs", "1.0,1.0"],
    # which argparse rejects.
    return [flag] + val.split(",")


def _score(board):
    """The blocking count from board_score, or None when it cannot grade.

    board_score is the authoritative metric: its `blocking` is
    unrouted + broken + drc + undersized + floorplan + ..., and `unrouted`
    leads. check_connected's "Unrouted nets" header is NOT the same number
    and must not be substituted here.
    """
    try:
        out = subprocess.run([sys.executable, SCORE, board],
                             capture_output=True, text=True, timeout=3600)
    except subprocess.TimeoutExpired:
        return None
    for line in out.stdout.splitlines():
        if line.startswith("SCORE_JSON="):
            try:
                d = json.loads(line[len("SCORE_JSON="):])
            except Exception:
                return None
            # (blocking, vias). Blocking leads -- it is the correctness
            # metric. Vias break ties: two arms that both route clean are
            # not equal, and the one with fewer vias is the better board.
            # Without this, interf_u_unrouted kept the 199-via arm over a
            # 136-via arm because both graded 0 and the first listed won.
            return (d.get("blocking"), (d.get("quality") or {}).get("vias", 0))
    return None


def _board_layer_count(board):
    """Number of copper layers the board declares, or None if unreadable."""
    try:
        with open(board, "r", encoding="utf-8", errors="replace") as fh:
            head = fh.read(400000)
    except OSError:
        return None
    m = re.search(r"\(layers\b(.*?)\n\s*\)", head, re.S)
    if not m:
        return None
    # Copper layers are the ones named *.Cu; "*.Cu" is a wildcard, not a layer.
    return len(re.findall(r'\(\s*\d+\s+"[^"]*\.Cu"', m.group(1)))


def _expand_layer_costs(board, flags):
    """`--layer-costs 1.0` -> one value per routing layer on this board."""
    if "--layer-costs" not in flags:
        return flags
    i = flags.index("--layer-costs")
    vals = []
    j = i + 1
    while j < len(flags) and not flags[j].startswith("--"):
        vals.append(flags[j])
        j += 1
    n = _board_layer_count(board)
    if not n or n < 2:
        return flags
    if len(vals) == n:
        return flags  # already correct for this board
    if len(vals) == 1:
        return flags[:i + 1] + [vals[0]] * n + flags[j:]
    # A fixed multi-value list (the "1.0,1.0" arm) is a 2-layer assumption.
    # On a board with a different layer count it is not a measurement, it is
    # an error: route.py exits 1 with "got 2 value(s)". Repeat the FIRST
    # value so the arm still means "every layer costs the same".
    return flags[:i + 1] + [vals[0]] * n + flags[j:]


def _sibling_exts():
    """The canonical sibling list, from copy_board (test_711 holds every
    consumer to it). Imported lazily so `--help` works without py_router on
    the path."""
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "py_router"))
    from copy_board import SIBLING_EXTS
    return SIBLING_EXTS


def _fanout_chain(board, workdir, timeout):
    """Run bga_fanout -> place_fanout_clearance on `board`.

    Returns the path of the fanned-out board, or None when the board has no
    BGA or the chain failed.

    WHY THIS IS AN ARM AND NOT A STEP. Round 203 measured the chain on the
    five BGA boards: glasgow_revC 3->1 blocking (better), and ulx3s 5->6,
    haasoscope 16->28, orangecrab 67->72, routed_output 6->7 (worse). The
    fanout is a LAYOUT decision made before the router sees the board, so it
    commits to an escape the router would have chosen differently. No static
    property predicts which way it goes -- glasgow (4 layers, 121 balls, 3
    blocking) helps while ulx3s (4 layers, 389 balls, 5 blocking) hurts, and
    the fanout's own escape rate does not separate them either (68% vs 52%).
    So it is routed as an ARM and the search keeps it only where it wins.

    The clearance step is NOT optional: bga_fanout deliberately excludes
    movable 2-pad passives (C*/R*/FB*) from its foreign-pad obstacle set,
    assuming place_fanout_clearance will move them off the vias afterwards.
    Run the fanout alone and that assumption is false -- glasgow ships 33
    DRC (22 pad-segment, 11 pad-via), every one of them on a back-side
    decoupling cap. The clearance step resolves all 13 grazes and takes DRC
    to 0.
    """
    fan = os.path.join(workdir, "fan.kicad_pcb")
    try:
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, "py_router", "bga_fanout.py"),
             board, "--output", fan],
            capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    if r.returncode != 0 or not os.path.isfile(fan):
        return None
    # place_fanout_clearance writes <stem>_capcleared.kicad_pcb beside its
    # input and takes no --output.
    try:
        r = subprocess.run(
            [sys.executable,
             os.path.join(ROOT, "py_router", "place_fanout_clearance.py"),
             fan],
            capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    cleared = os.path.join(workdir, "fan_capcleared.kicad_pcb")
    if r.returncode != 0 or not os.path.isfile(cleared):
        return None
    return cleared


def _route(board, flags, out_path, timeout):
    # route.py reads the .kicad_pro BESIDE ITS OUTPUT as the board's design
    # rules (route.py:9341-9349 carries the input's siblings to the output
    # only when the input HAS them). A stale project left at the output path
    # therefore becomes an input: planting min_track_width 0.0762 beside
    # ulx3s's output made the run route at 0.0762 instead of the 0.3 asked,
    # and graded 31 instead of 30. Clear the siblings before every arm so
    # each one starts from the board alone.
    # The sibling list is copy_board.SIBLING_EXTS, not a hand-written tuple:
    # tests/test_711_sibling_lists.py holds every consumer to the one list,
    # and a local copy silently misses a sibling added later (the design
    # brief, .design-brief.json, is the one that would have been missed).
    _base = os.path.splitext(out_path)[0]
    for _ext in _sibling_exts():
        try:
            os.remove(_base + _ext)
        except OSError:
            pass
    # --layer-costs needs ONE VALUE PER ROUTING LAYER, so a fixed
    # "1.0,1.0" arm is invalid on any board that is not 2-layer: orangecrab
    # (6 layers) exits 1 with "got 2 value(s)", and the arm is silently
    # skipped. Expand a single-value layer_costs arm to the board's own
    # layer count so the arm means the same thing on every board.
    flags = _expand_layer_costs(board, flags)
    cmd = [sys.executable, ROUTE, board, "--output", out_path] + flags
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "timeout"
    if r.returncode != 0 or not os.path.isfile(out_path):
        return False, f"exit {r.returncode}"
    return True, ""


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Route a board at several parameter sets; keep the best.")
    ap.add_argument("board")
    ap.add_argument("--out", required=True, help="where to write the winner")
    ap.add_argument("--variants", nargs="+", default=DEFAULT_VARIANTS,
                    help="key=value arms (default: track=0.3 track=0.15)")
    ap.add_argument("--timeout", type=int, default=7200,
                    help="per-variant route timeout, seconds")
    ap.add_argument("--keep", metavar="DIR",
                    help="keep every variant's board here for inspection")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.board):
        raise SystemExit(f"no such board: {args.board}")

    tmp = tempfile.mkdtemp(prefix="best_of_")
    results = []
    try:
        for i, variant in enumerate(args.variants):
            # "fanout" is not a route.py flag: it means "run the BGA fanout
            # chain first, then route the fanned-out board with no flags".
            # See _fanout_chain for why it is an arm and not a step.
            src = args.board
            if variant == "fanout":
                flags = []
                src = _fanout_chain(args.board, tmp, args.timeout)
                if src is None:
                    print(f"[{i+1}/{len(args.variants)}] {variant}: "
                          f"no BGA or fanout chain failed, skipped")
                    results.append((None, variant, "", "no fanout"))
                    continue
            else:
                flags = _parse_variant(variant)
            out = os.path.join(tmp, f"v{i}.kicad_pcb")
            print(f"[{i+1}/{len(args.variants)}] {variant} ...", flush=True)
            ok, why = _route(src, flags, out, args.timeout)
            if not ok:
                print(f"    {variant}: route failed ({why})")
                results.append((None, variant, out, why))
                continue
            score = _score(out)
            print(f"    {variant}: blocking={score}")
            results.append((score, variant, out, ""))

        graded = [r for r in results if r[0] is not None]
        if not graded:
            print("no variant produced a gradeable board", file=sys.stderr)
            return 1

        # Lowest blocking wins; ties keep the EARLIER variant, so the
        # default arm (listed first) is the tie-breaker and a run whose
        # variants are equal reproduces the plain route exactly.
        best = min(graded, key=lambda r: (r[0], args.variants.index(r[1])))
        # Write ATOMICALLY: copy to a temp name beside the destination, then
        # rename. A plain copyfile leaves a partially-written .kicad_pcb at
        # the destination if the process is killed mid-copy (a 3600s timeout
        # on a large board does exactly that), and a grader run against that
        # half-file reports FAIL -- indistinguishable from a routing failure.
        # flat_hierarchy reported FAIL in the round-172 sweep and scores 0/0
        # when graded afterwards.
        _tmp_out = args.out + ".partial"
        shutil.copyfile(best[2], _tmp_out)
        os.replace(_tmp_out, args.out)
        # route.py writes a SIBLING .kicad_pro beside its output, and
        # board_score grades against that project's clearance. Copying only
        # the .kicad_pcb left the winner without its project: tigard graded
        # blocking=0 in the temp dir and 719 at the destination, because the
        # destination had no .kicad_pro and the grader fell back to a
        # different clearance. The project is part of the result.
        _src_pro = os.path.splitext(best[2])[0] + ".kicad_pro"
        if os.path.isfile(_src_pro):
            shutil.copyfile(_src_pro,
                            os.path.splitext(args.out)[0] + ".kicad_pro")
        print(f"winner: {best[1]} (blocking={best[0]}) -> {args.out}")

        if args.keep:
            os.makedirs(args.keep, exist_ok=True)
            for score, variant, path, _ in results:
                if os.path.isfile(path):
                    dst = os.path.join(args.keep,
                                       variant.replace("=", "_") + ".kicad_pcb")
                    shutil.copyfile(path, dst)
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())