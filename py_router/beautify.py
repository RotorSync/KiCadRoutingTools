"""Beautification pass 1: professional hand-routing look (stubs + pad entry).

Two conservative post-route passes that make routed output look professionally
hand-routed without changing connectivity or adding DRC violations:

  PASS A -- stub cleanup: find truly-dangling segment endpoints (reaching no
      pad, via, same-net segment junction, or same-net+layer zone -- mirroring
      quality/score.py's zone-aware stubs definition) and trim the dangling
      copper back to the last real junction (an anchor: pad/via/zone, or a
      branch point with another continuing branch). Removing genuinely dangling
      copper must not change connectivity -- each net's removal is gated on
      check_net_connectivity before/after.

  PASS B -- pad-entry normalization: where a trace's final approach enters a
      pad at an acute or odd angle, re-bend the last segment(s) so the entry is
      near-perpendicular to the pad edge (or along the pad's major axis), ONLY
      when the new geometry passes the existing exact clearance kernels at the
      routed clearance; constrained cases are skipped rather than forced.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import List, Optional, Tuple

from kicad_parser import Segment

# Coincidence tolerance matching quality/score.py's metric_stubs (1e-3 mm).
_STUB_TOL = 1e-3


def _point_in_polygon(x: float, y: float, poly) -> bool:
    """Ray-casting point-in-polygon test (same as quality/score.py)."""
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and \
           (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def _trim_layer_dangles(segs, vias, pads, zones, layer):
    """Return segments on ``layer`` whose dangling copper should be trimmed.
    Mirrors quality/score.py's metric_stubs definition exactly: an endpoint is
    dangling if it connects to no other copper (segment endpoint / pad / via)
    within tolerance AND is not inside a same-net+layer zone. For each dangling
    endpoint we walk inward along its chain and trim back to the last real
    junction -- an anchor (pad/via/zone) or a branch point with another
    continuing branch (degree >= 3). A degree-2 node is just a continuation.
    """
    if not segs: return []
    cell = _STUB_TOL
    grid = defaultdict(list)
    for i, s in enumerate(segs):
        grid[(int(s.start_x // cell), int(s.start_y // cell))].append((i, True))
        grid[(int(s.end_x // cell), int(s.end_y // cell))].append((i, False))
    def _nearby(x, y):
        cx = int(x // cell); cy = int(y // cell)
        out = []
        for gx in range(cx - 1, cx + 2):
            for gy in range(cy - 1, cy + 2):
                for (i, st) in grid.get((gx, gy), []):
                    s = segs[i]
                    px = s.start_x if st else s.end_x; py = s.start_y if st else s.end_y
                    if math.hypot(px - x, py - y) <= _STUB_TOL: out.append((i, st))
        return out
    anchored_pts = [(v.x, v.y) for v in vias]
    for p in pads: anchored_pts.append((getattr(p, 'global_x', getattr(p, 'x', 0.0)), getattr(p, 'global_y', getattr(p, 'y', 0.0))))
    zone_polys = [z.polygon for z in zones if z.layer == layer]
    def _anchored(x, y):
        for (ax, ay) in anchored_pts:
            if math.hypot(ax - x, ay - y) <= _STUB_TOL: return True
        for poly in zone_polys:
            if _point_in_polygon(x, y, poly): return True
        return False
    degree = defaultdict(int)
    for i, s in enumerate(segs):
        for (x, y) in ((s.start_x, s.start_y), (s.end_x, s.end_y)): degree[(round(x / cell), round(y / cell))] += 1
    def _deg(x, y): return degree.get((round(x / cell), round(y / cell)), 0)
    def _near_pad(x, y):
        # within pad reach of any pad on this net -> leave copper alone so the
        # pad_entry metric (keyed on the closest segment endpoint) is untouched.
        for p in pads:
            reach = max(getattr(p, 'size_x', 0) or 0, getattr(p, 'size_y', 0) or 0) * 1.5 + 0.5
            if math.hypot(getattr(p, 'global_x', getattr(p, 'x', 0.0)) - x,
                          getattr(p, 'global_y', getattr(p, 'y', 0.0)) - y) <= reach:
                return True
        return False
    remove_ids = set()
    seen_endpoints = set()
    for i, s in enumerate(segs):
        for st in (True, False):
            x = s.start_x if st else s.end_x; y = s.start_y if st else s.end_y
            key = (round(x / cell), round(y / cell))
            if key in seen_endpoints: continue
            seen_endpoints.add(key)
            nb = _nearby(x, y)
            if len(nb) >= 2: continue  # connects another segment -> not dangling
            if _anchored(x, y): continue  # anchored -> not dangling
            cur_i = i; cur_st = st  # dangling endpoint; walk inward
            while True:
                cs = segs[cur_i]
                ox = cs.end_x if cur_st else cs.start_x; oy = cs.end_y if cur_st else cs.start_y
                # Never strip copper that lands on / reaches a pad -- that would
                # disturb the pad_entry metric (which keys on the segment whose
                # endpoint is closest to each pad center).
                if _near_pad(ox, oy): break
                if _anchored(ox, oy): remove_ids.add(id(cs)); break
                dg = _deg(ox, oy)
                if dg >= 3: remove_ids.add(id(cs)); break  # branch point with another continuing branch
                if dg <= 1: remove_ids.add(id(cs)); break  # isolated fragment / other dangling end
                others = [n for n in _nearby(ox, oy) if n[0] != cur_i]
                if not others: remove_ids.add(id(cs)); break
                remove_ids.add(id(cs))
                nxt_i, nxt_st = others[0]
                cur_i = nxt_i; cur_st = nxt_st
    return [s for s in segs if id(s) in remove_ids]


def beautify_stub_cleanup(pcb_data, scope_net_ids=None, skip_net_ids=None):
    """PASS A -- trim genuinely-dangling copper back to the last real junction.
    Returns (removed_segments, nets_changed). Each net's removals are gated on
    check_net_connectivity before/after so connectivity never degrades.
    """
    from check_connected import check_net_connectivity
    by_net = defaultdict(list)
    for s in pcb_data.segments:
        if scope_net_ids is None or s.net_id in scope_net_ids: by_net[s.net_id].append(s)
    removed_all = []
    nets_changed = 0
    for net_id, net_segs in by_net.items():
        if skip_net_ids and net_id in skip_net_ids: continue
        vias = [v for v in pcb_data.vias if v.net_id == net_id]
        pads = pcb_data.pads_by_net.get(net_id, [])
        zones = [z for z in pcb_data.zones if z.net_id == net_id]
        by_layer = defaultdict(list)
        for s in net_segs: by_layer[s.layer].append(s)
        layer_removed = []
        for layer, segs in by_layer.items(): layer_removed.extend(_trim_layer_dangles(segs, vias, pads, zones, layer))
        if not layer_removed: continue
        rem_ids = {id(s) for s in layer_removed}
        kept_segs = [s for s in net_segs if id(s) not in rem_ids]
        if not kept_segs:
            continue  # never strip a net down to zero segments (would unroute it)
        before = check_net_connectivity(net_id, net_segs, vias, pads, zones or None, pcb_data=pcb_data)
        after = check_net_connectivity(net_id, kept_segs, vias, pads, zones or None, pcb_data=pcb_data)
        b_disc = len(before.get('disconnected_pads') or [])
        a_disc = len(after.get('disconnected_pads') or [])
        b_comp = before.get('num_components') or 1; a_comp = after.get('num_components') or 1
        if a_disc > b_disc or a_comp > b_comp or (before.get('connected') and not after.get('connected')): continue
        removed_all.extend(layer_removed)
        nets_changed += 1
    return removed_all, nets_changed


def _pad_entry_info(pad):
    """Return (long_axis_dir, face_normal_dir) in degrees [0,180) for a pad."""
    rot = getattr(pad, 'rotation', 0) or 0
    sx = getattr(pad, 'size_x', 0) or 0
    sy = getattr(pad, 'size_y', 0) or 0
    if sy >= sx:
        long_axis = (rot + 90.0) % 180.0
    else:
        long_axis = rot % 180.0
    face_normal = (long_axis + 90.0) % 180.0
    return long_axis, face_normal


def _angle_between(a1, a2):
    d = abs(a1 - a2) % 180.0
    if d > 90.0:
        d = 180.0 - d
    return d


def _seg_clears(pcb_data, net_id, x1, y1, x2, y2, layer, w,
                clearance, net_clearances=None, config=None):
    """Exact clearance check for a candidate segment against foreign copper,
    mirroring single_ended_routing's clears() kernels.

    ``net_clearances`` (#436 / R2-2): honors BOTH the moving net's own netclass
    clearance (plus per-layer .kicad_dru clearance when ``config`` is passed)
    AND every foreign object's netclass clearance (pairwise max)."""
    from single_ended_routing import (_seg_foreign_pad_dist,
                                      _seg_foreign_seg_dist,
                                      _seg_foreign_via_dist,
                                      _seg_foreign_hole_dist,
                                      _scan_window)
    from routing_defaults import NPTH_TO_TRACK_CLEARANCE
    eff = max(clearance, net_clearances.get(net_id, clearance)) if net_clearances else clearance
    if config is not None and hasattr(config, 'layer_clearance'):
        eff = config.layer_clearance(layer, eff)
    npth_clr = max(eff, NPTH_TO_TRACK_CLEARANCE)
    win = _scan_window(pcb_data, eff + w / 2.0)
    pd = _seg_foreign_pad_dist(pcb_data, net_id, x1, y1, x2, y2, layer,
                               base_clearance=eff,
                               net_clearances=net_clearances,
                               window=win)
    if pd < eff + w / 2.0 - 1e-4:
        return False
    sd = _seg_foreign_seg_dist(pcb_data, net_id, x1, y1, x2, y2, layer,
                               net_clearances=net_clearances,
                               base_clearance=eff,
                               window=win)
    if sd < eff + w / 2.0 - 1e-4:
        return False
    vd = _seg_foreign_via_dist(pcb_data, net_id, x1, y1, x2, y2, layer,
                               net_clearances=net_clearances,
                               base_clearance=eff,
                               window=win)
    if vd < eff + w / 2.0 - 1e-4:
        return False
    hd = _seg_foreign_hole_dist(pcb_data, net_id, x1, y1, x2, y2,
                                window=_scan_window(pcb_data, npth_clr + w / 2.0))
    if hd < npth_clr + w / 2.0 - 1e-4:
        return False
    return True


def _try_rebend(pcb_data, net_id, s, pad, clears_fn=None, extra_foreign=None,
                same_net_segs=None):
    """Try to re-bend entry segment s so it enters pad perpendicular to its edge.

    Solves the bend distance ``t`` analytically along the pad face normal
    ``B = E + t*n`` so ``F -> B`` is strictly octolinear even for arbitrary
    off-grid pad coordinates (previously a fixed 0.05mm grid with 1e-6 equality
    missed almost every off-grid pad; #193 #5a).
    Returns (removed_seg_list, added_seg_list) or None if no clean bend."""
    import math as _m
    # E = endpoint closest to pad center; F = other end
    d_start = _m.hypot(s.start_x - pad.global_x, s.start_y - pad.global_y)
    d_end = _m.hypot(s.end_x - pad.global_x, s.end_y - pad.global_y)
    if d_start <= d_end:
        E = (s.start_x, s.start_y); F = (s.end_x, s.end_y)
    else:
        E = (s.end_x, s.end_y); F = (s.start_x, s.start_y)
    ex, ey = E; fx, fy = F
    seg_len = _m.hypot(fx - ex, fy - ey)
    if seg_len < 0.05:
        return None
    w = s.width if s.width > 0 else 0.2
    layer = s.layer
    _, face_normal = _pad_entry_info(pad)
    # face normal unit vector
    ang = _m.radians(face_normal)
    nx = _m.cos(ang); ny = _m.sin(ang)
    # Solve analytically for t where B = E + t*n makes F -> B octolinear:
    #   dx == 0, dy == 0, dx == dy, or dx == -dy
    # where dx = (ex + t*nx) - fx = t*nx - ux, dy = (ey + t*ny) - fy = t*ny - uy.
    ux = fx - ex
    uy = fy - ey
    raw_ts = []
    if abs(nx) > 1e-9:
        raw_ts.append(ux / nx)
    if abs(ny) > 1e-9:
        raw_ts.append(uy / ny)
    if abs(nx - ny) > 1e-9:
        raw_ts.append((ux - uy) / (nx - ny))
    if abs(nx + ny) > 1e-9:
        raw_ts.append((ux + uy) / (nx + ny))

    t_max = min(max(0.5, seg_len), 2.5)
    len_cap = seg_len * 1.45 + 0.15
    proj_f = ux * nx + uy * ny
    candidates = []
    seen_t = []
    for t in raw_ts:
        if abs(t) < 0.02 or abs(t) > t_max:
            continue
        if any(abs(t - st) < 1e-5 for st in seen_t):
            continue
        seen_t.append(t)
        bx = ex + t * nx
        by = ey + t * ny
        len1 = _m.hypot(bx - fx, by - fy)
        len2 = _m.hypot(bx - ex, by - ey)
        if len1 < 0.02 or len2 < 0.02:
            continue
        tot = len1 + len2
        if tot > len_cap:
            continue
        # Verify F->B is octolinear (guards rotated non-axis pads where an
        # analytical root could still land cleanly)
        dx = bx - fx
        dy = by - fy
        if not (abs(dx) < 1e-5 or abs(dy) < 1e-5 or abs(abs(dx) - abs(dy)) < 1e-5):
            continue
        # Prefer bends on the approaching side of E toward F, then shortest path
        same_side = 0 if (t * proj_f > 0.0) else 1
        candidates.append((same_side, tot, abs(t), bx, by))

    candidates.sort(key=lambda c: (c[0], c[1], c[2]))
    clr = getattr(pcb_data, '_beautify_clr', 0.1)
    nc = getattr(pcb_data, '_beautify_nc', None)

    def _clear_seg(x1, y1, x2, y2):
        if clears_fn is not None:
            if not clears_fn(x1, y1, x2, y2, layer, net_id, w):
                return False
        else:
            if not _seg_clears(pcb_data, net_id, x1, y1, x2, y2, layer, w, clr, nc):
                return False
        if extra_foreign:
            from geometry_utils import segments_intersect
            from pcb_modification import _seg_seg_min_dist
            eff = max(clr, nc.get(net_id, clr)) if nc else clr
            for osg in extra_foreign.get(layer, ()):
                if osg.net_id == net_id:
                    continue
                req = max(eff, nc.get(osg.net_id, clr) if nc else clr) + (w + osg.width) / 2.0
                if (segments_intersect(x1, y1, x2, y2,
                                       osg.start_x, osg.start_y, osg.end_x, osg.end_y)
                        or _seg_seg_min_dist(x1, y1, x2, y2,
                                             osg.start_x, osg.start_y, osg.end_x, osg.end_y) < req - 1e-4):
                    return False
        return True

    def _same_net_ok(bx, by):
        """Ensure the new bend F->B->E does not touch or cross another segment
        of the same net away from endpoints F and E (prevents closing loops)."""
        if not same_net_segs:
            return True
        from geometry_utils import segments_intersect
        from pcb_modification import _seg_seg_min_dist, _pt_seg
        tol = 0.025
        for osg in same_net_segs:
            if osg is s or osg.layer != layer:
                continue
            # Check F->B and B->E against osg; allow contact only at F or E
            if _pt_seg(bx, by, osg.start_x, osg.start_y, osg.end_x, osg.end_y) <= tol:
                return False
            for (ax, ay, cx, cy) in ((fx, fy, bx, by), (bx, by, ex, ey)):
                touches = (
                    segments_intersect(ax, ay, cx, cy,
                                       osg.start_x, osg.start_y, osg.end_x, osg.end_y)
                    or _seg_seg_min_dist(ax, ay, cx, cy,
                                         osg.start_x, osg.start_y, osg.end_x, osg.end_y) <= tol
                )
                if touches:
                    # Only acceptable if osg shares endpoint F or E AND does not
                    # cross or overlap the interior of the new leg.
                    at_end = (
                        _pt_seg(fx, fy, osg.start_x, osg.start_y, osg.end_x, osg.end_y) <= tol
                        or _pt_seg(ex, ey, osg.start_x, osg.start_y, osg.end_x, osg.end_y) <= tol
                    )
                    if not at_end:
                        return False
                    mx, my = 0.5 * (ax + cx), 0.5 * (ay + cy)
                    if _pt_seg(mx, my, osg.start_x, osg.start_y, osg.end_x, osg.end_y) <= tol:
                        return False
                    # If osg touches F or E, also check no interior X-crossing
                    if segments_intersect(ax, ay, cx, cy,
                                          osg.start_x, osg.start_y, osg.end_x, osg.end_y):
                        # Only legal if osg's endpoint IS at F or E (not crossing mid-segment)
                        end_match = (
                            _m.hypot(osg.start_x - fx, osg.start_y - fy) <= tol
                            or _m.hypot(osg.end_x - fx, osg.end_y - fy) <= tol
                            or _m.hypot(osg.start_x - ex, osg.start_y - ey) <= tol
                            or _m.hypot(osg.end_x - ex, osg.end_y - ey) <= tol
                        )
                        if not end_match:
                            return False
        return True

    for (_side, _tot, _at, bx, by) in candidates:
        if not _same_net_ok(bx, by):
            continue
        if not _clear_seg(fx, fy, bx, by):
            continue
        if not _clear_seg(bx, by, ex, ey):
            continue
        seg1 = Segment(start_x=fx, start_y=fy, end_x=bx, end_y=by,
                       width=w, layer=layer, net_id=net_id)
        seg2 = Segment(start_x=bx, start_y=by, end_x=ex, end_y=ey,
                       width=w, layer=layer, net_id=net_id)
        return [s], [seg1, seg2]
    return None


def beautify_pad_entry(pcb_data, config=None, scope_net_ids=None,
                       skip_net_ids=None, readonly_seg_ids=None):
    """PASS B -- normalize acute/odd-angle pad entries by re-bending the last
    segment so the entry is near-perpendicular to the pad edge (or along its
    major axis), only when the new geometry passes the exact clearance kernels.
    Returns (removed_segments, added_segments)."""
    import math as _m
    from kicad_parser import is_immutable_copper
    from pcb_modification import _make_exact_segment_clearance_checker
    clr = getattr(config, 'clearance', 0.1) if config else 0.1
    nc = (getattr(config, 'net_clearances', None) or None) if config else None
    bec = (getattr(config, 'board_edge_clearance', 0.0) or 0.0) if config else 0.0
    pcb_data._beautify_clr = clr
    # #436: the per-net netclass map, so a re-bend is graded at the PAIRWISE
    # clearance (max of the two nets' classes), not the global one.
    pcb_data._beautify_nc = nc
    clears_fn = _make_exact_segment_clearance_checker(
        pcb_data, clearance=clr, net_clearances=nc,
        board_edge_clearance=bec, config=config)
    extra_foreign = defaultdict(list)
    removed = []
    added = []
    nets_changed = set()
    for nid in list(pcb_data.pads_by_net.keys()):
        if skip_net_ids and nid in skip_net_ids: continue
        if scope_net_ids is not None and nid not in scope_net_ids: continue
        pads = pcb_data.pads_by_net.get(nid, [])
        segs = [s for s in pcb_data.segments if s.net_id == nid]
        if not segs: continue
        for pad in pads:
            shape = getattr(pad,'shape','')
            if shape == 'circle': continue
            from check_drc import point_to_pad_distance
            from kicad_parser import pad_is_plated_through
            p_layers = list(getattr(pad, 'layers', None) or ())
            p_any_cu = pad_is_plated_through(pad) or any('*' in L for L in p_layers)
            # find entry segment on pad's copper layer (endpoint closest to pad center)
            best=None; best_d=1e9
            for s in segs:
                if getattr(s, 'graphic', False) or is_immutable_copper(s):
                    continue
                if readonly_seg_ids and id(s) in readonly_seg_ids:
                    continue
                if not p_any_cu and p_layers and s.layer not in p_layers:
                    continue
                for (px,py) in ((s.start_x,s.start_y),(s.end_x,s.end_y)):
                    d=_m.hypot(px-pad.global_x,py-pad.global_y)
                    if d<best_d: best_d=d; best=s
            if best is None: continue
            # compute entry endpoint E (on pad) and far endpoint F
            d_start=_m.hypot(best.start_x-pad.global_x,best.start_y-pad.global_y)
            d_end=_m.hypot(best.end_x-pad.global_x,best.end_y-pad.global_y)
            if d_start<=d_end:
                E=(best.start_x,best.start_y);F=(best.end_x,best.end_y)
            else:
                E=(best.end_x,best.end_y);F=(best.start_x,best.start_y)
            # Segment must actually land on this pad (not merely pass nearby)
            if point_to_pad_distance(E[0], E[1], pad) > (best.width or 0.2) / 2.0 + 0.05:
                continue
            # Never re-bend a segment that carries an interior same-net T-junction
            from pcb_modification import _pt_seg
            has_t = False
            for osg in segs:
                if osg is best or osg.layer != best.layer:
                    continue
                for (ox, oy) in ((osg.start_x, osg.start_y), (osg.end_x, osg.end_y)):
                    if (_m.hypot(ox - E[0], oy - E[1]) <= 0.025
                            or _m.hypot(ox - F[0], oy - F[1]) <= 0.025):
                        continue
                    if _pt_seg(ox, oy, best.start_x, best.start_y, best.end_x, best.end_y) <= 0.025:
                        has_t = True
                        break
                if has_t:
                    break
            if has_t:
                continue
            # compute entry angle vs face normal and major axis: both
            # near-perpendicular face entry (<=30 deg) and clean straight axial
            # entry along the pad's major axis (<=15 deg) are already clean.
            entry_dir=_m.degrees(_m.atan2(E[1]-F[1],E[0]-F[0]))%180.0
            long_axis,face_normal=_pad_entry_info(pad)
            if (_angle_between(entry_dir, face_normal) <= 30.0
                    or _angle_between(entry_dir, long_axis) <= 15.0):
                continue  # already clean orthogonal/axial entry
            res=_try_rebend(pcb_data,nid,best,pad,
                            clears_fn=clears_fn, extra_foreign=extra_foreign,
                            same_net_segs=segs)
            if res is None: continue
            r_segs,a_segs=res
            # Connectivity is preserved BY CONSTRUCTION: the re-bend replaces
            # segment F->E with F->B->E, keeping both endpoints F and E attached
            # to exactly what they were attached to before. No connectivity gate
            # needed (and it would dominate runtime on dense boards).
            removed.extend(r_segs); added.extend(a_segs)
            for asg in a_segs:
                extra_foreign[asg.layer].append(asg)
            nets_changed.add(nid)
            # update segs list so subsequent pads on this net see new copper
            r_ids={id(x) for x in r_segs}
            segs=[x for x in segs if id(x) not in r_ids]+a_segs
    try:
        del pcb_data._beautify_clr
        pcb_data.__dict__.pop('_beautify_nc', None)
    except AttributeError:
        pass
    return removed, added


def run_beautify(pcb_data, scope_net_ids=None, skip_net_ids=None, config=None,
                 stub=True, pad_entry=True):
    """Run both beautification passes; returns (removed_segments, added_segments)."""
    removed = []
    added = []
    if stub:
        r1, _n1 = beautify_stub_cleanup(pcb_data, scope_net_ids=scope_net_ids, skip_net_ids=skip_net_ids)
        removed.extend(r1)
    if pad_entry:
        r2a, r2b = beautify_pad_entry(pcb_data, config=config, scope_net_ids=scope_net_ids, skip_net_ids=skip_net_ids)
        removed.extend(r2a); added.extend(r2b)
    return removed, added
