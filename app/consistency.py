"""Reconstruct hip registration acquisitions and compare marker-frame coordinates.

The log records samples, not the solver's internal accepted point indices. Preserve
calculation boundaries and compare recorded samples without fitting a transform.
"""
from __future__ import annotations

import math
import re
from itertools import combinations
from statistics import median

SAMPLE = re.compile(r"^probe2(hipmarker|ndi)\s+(sparse|dense)\b(?:\s+point)?\s*:?\s*(.*)$", re.I)
XYZ = re.compile(r"x\s*:\s*([^,]+),\s*y\s*:\s*([^,]+),\s*z\s*:\s*([^,]+)", re.I)
POSE = re.compile(r"^hipmarker2ndi\s+NDIDATA\s*:\s*(.*)$", re.I)
# Bound quadratic distance matrices, augmenting paths and output size on corrupt logs.
MAX_POINTS = 256
MAX_ROUNDS = 24
MAX_TOTAL = 1500


def _numbers(parts, count):
    if len(parts) != count:
        return None
    try:
        values = [float(x) for x in parts]
    except ValueError:
        return None
    # Leave headroom for coordinate subtraction, rotation and distances.
    return values if all(math.isfinite(x) and abs(x) < 1e100 for x in values) else None


def _closure(hip, probe, pose):
    """Distance to R(w,x,y,z)^T * (probe_ndi - marker_ndi)."""
    q = pose[3:]
    norm = math.hypot(*q)
    if not norm:
        return None
    w, x, y, z = (v / norm for v in q)
    a, b, c = (u - v for u, v in zip(probe, pose))
    local = [
        (1-2*(y*y+z*z))*a + 2*(x*y+w*z)*b + 2*(x*z-w*y)*c,
        2*(x*y-w*z)*a + (1-2*(x*x+z*z))*b + 2*(y*z+w*x)*c,
        2*(x*z+w*y)*a + 2*(y*z-w*x)*b + (1-2*(x*x+y*y))*c,
    ]
    return math.dist(hip, local)


def _motion(a, b):
    """Two logged instants, not a continuous tracking or stability test."""
    delta = dict(line=a["line"], hip_mm=math.dist(a["xyz"], b["xyz"]))
    if a["closure_mm"] is not None and b["closure_mm"] is not None:
        m, n = a["marker_ndi"], b["marker_ndi"]
        q, r = m[3:], n[3:]
        dot = sum((x / math.hypot(*q)) * (y / math.hypot(*r)) for x, y in zip(q, r))
        delta.update(probe_mm=math.dist(a["probe_ndi"], b["probe_ndi"]),
                     marker_mm=math.dist(m[:3], n[:3]),
                     angle_deg=math.degrees(2 * math.acos(min(abs(dot), 1.0))))
    return delta


def _samples(events):
    """Join only consecutive records on one thread within the registration step.

    Interleaved threads are allowed. Marker coordinates remain usable on their
    own. A missing or malformed marker position must not shift sparse numbering.
    """
    pending = {}
    for ev in events:
        eid = ev["event_id"]
        if eid in ("hip_register", "hip_error", "hip_error_invalid",
                   "clear_sparse", "clear_dense", "unlock_coarse", "undo_sparse", "undo_dense"):
            pending.clear()
            yield eid, ev
            continue
        key = ev.get("thread")
        prior = pending.pop(key, None)
        if not ev.get("parsed") or not key:
            continue
        # FITRegister writes the three records separately. Preserve legacy
        # second precision and require monotonically ordered same-thread data.
        if prior and (prior[2][:8] != ev["time"][:8] or prior[2] > ev["time"]):
            prior = None
        msg = ev.get("message", "").strip()
        match = SAMPLE.match(msg)
        if match:
            frame, kind, text = match.groups()
            kind = kind.lower()
            xyz = XYZ.fullmatch(text)
            pos = _numbers(xyz.groups(), 3) if xyz else None
            if frame.lower() == "hipmarker":
                p = dict(line=ev["line"], time=ev["time"], xyz=pos, closure_mm=None)
                pending[key] = (kind, p, ev["time"])
                yield kind, p
            elif prior and prior[0] == kind and pos:
                p = prior[1]
                p.update(probe_ndi=pos, probe_line=ev["line"])
                pending[key] = ("pose", p, ev["time"])
            elif not prior or prior[0] != kind:
                # A probe-only record cannot substitute for a hip-marker point.
                yield kind, dict(line=ev["line"], time=ev["time"], xyz=None,
                                 closure_mm=None)
        elif prior and prior[0] == "pose" and (match := POSE.match(msg)):
            p = prior[1]
            pose = _numbers(match[1].split(","), 7)
            if pose and p["xyz"]:
                p.update(marker_ndi=pose, marker_line=ev["line"],
                         closure_mm=_closure(p["xyz"], p["probe_ndi"], pose))


def _episodes(events):
    """Use NLE-assigned sessions and steps. A reload starts a new interval."""
    block = []
    probe = None
    context = None
    for ev in events:
        eid = ev["event_id"]
        key = (ev.get("session_id"), ev.get("case_id"))
        if key != context or eid in ("plan_load", "operation_start", "page_postop",
                                     "startup", "exit", "crash"):
            if block:
                yield block, probe
            block = []
            if eid != "operation_start" or key != context:
                probe = None
            context = key
        if eid == "probe_error" and not block:
            probe = dict(line=ev["line"], error_mm=ev["value_mm"])
        if eid in ("exit", "crash", "operation_start"):
            continue
        if ev.get("context", {}).get("step_id") == "hip_register":
            block.append(ev)
    if block:
        yield block, probe


def _rounds(block):
    """Keep the first and last valid calculation snapshots, never mutable aliases."""
    rounds, notes = [], []
    active = {"sparse": [], "dense": []}
    current = None
    changed = False
    first_point = None
    entered = block[0]["line"]
    retained_dense = False

    def note(item, text):
        notes.append(dict(line=item["line"], text=text))

    def finish():
        nonlocal current, changed, first_point
        if changed and (active["dense"] or (active["sparse"] and not current)):
            note(active["dense"][-1] if active["dense"] else active["sparse"][-1],
                 "此段采点后未见有效的注册误差，未纳入比较")
        current = None
        changed = False
        first_point = None

    for eid, item in _samples(block):
        if eid == "hip_register":
            entered = item["line"]
        elif eid in active:
            if eid == "sparse" and active["dense"] and not retained_dense:
                # Never silently attach a new coarse sequence to old dense points.
                finish()
                active = {"sparse": [], "dense": []}
                note(item, "密集采点后重新采集稀疏点，未见明确清空，按新一轮分段")
            first_point = first_point or item
            active[eid].append(item)
            changed = True
        elif eid == "unlock_coarse":
            retained_dense = bool(active["dense"])
            if retained_dense:
                first_point = active["dense"][0]
                note(item, "解锁清空粗点，保留密集点，后续计算仍归原轮")
            else:
                finish()
                note(item, "解锁清空粗点，未记录密集点")
            active["sparse"] = []
        elif eid == "clear_sparse":
            retained_dense = False
            finish()
            active = {"sparse": [], "dense": []}
            note(item, "清空稀疏点，后续采集重新计轮")
        elif eid == "clear_dense":
            retained_dense = False
            finish()
            active["dense"] = []
            note(item, "清空密集点，保留此前稀疏点")
        elif eid in ("undo_sparse", "undo_dense"):
            kind = eid.removeprefix("undo_")
            if active[kind]:
                removed = active[kind].pop()
                note(item, f"撤销行 {removed['line']} 的采点")
                if first_point is removed:
                    first_point = None
                changed = bool(first_point)
                if not active["dense"]:
                    retained_dense = False
                if not active[kind] and current and not retained_dense:
                    current, changed, first_point = None, False, None
            else:
                note(item, "撤销操作缺少对应的采点记录")
        elif eid == "hip_error_invalid":
            note(item, "注册误差数值无效，未作为计算结果")
        elif eid == "hip_error":
            if not (active["dense"] or active["sparse"]) or not first_point:
                note(item, "计算前未找到髋骨阵列坐标，无法比较")
                continue
            if current is None:
                current = dict(n=len(rounds) + 1, entry=entered, calculations=[],
                               start=first_point["line"], time=first_point["time"])
                rounds.append(current)
            calc = dict(line=item["line"], time=item["time"], error_mm=item["value_mm"],
                        sparse=len(active["sparse"]), dense=len(active["dense"]))
            current["calculations"].append(calc)
            # Cap before copying, including when a damaged log repeatedly recalculates.
            if sum(map(len, active.values())) > MAX_POINTS:
                snap = {"reason": "单轮记录过多，未进行距离计算"}
            else:
                snap = {k: v.copy() for k, v in active.items()}
                bad = [p["line"] for ps in snap.values() for p in ps if p["xyz"] is None]
                if bad:
                    snap = {"reason": f"髋骨坐标缺失或无效（共 {len(bad)} 条，首处在行 {bad[0]}）"}
                elif not snap["dense"]:
                    snap["reason"] = "未记录密集点"
            current.setdefault("first", snap)
            current["last"] = snap
            changed = False
    finish()
    return rounds, notes


def _matching(matrix, limit):
    """Maximum bipartite matching. Unlike nearest distances, no point is reused."""
    edges = [[j for j, d in enumerate(row) if d <= limit] for row in matrix]
    used = {}

    def add(i, seen):
        for j in edges[i]:
            if j in seen:
                continue
            seen.add(j)
            if j not in used or add(used[j], seen):
                used[j] = i
                return True
        return False

    return sum(add(i, set()) for i in range(len(edges)))


def _nearest(matrix):
    result = []
    for row in matrix:
        i = min(range(len(row)), key=row.__getitem__)
        result.append(dict(index=i, mm=row[i]))
    return result


def _matrix(a, b):
    return [[math.dist(p["xyz"], q["xyz"]) for q in b] for p in a]


def _compare(a, b):
    matrix = _matrix(a["dense"], b["dense"])
    ab, ba = _nearest(matrix), _nearest(list(zip(*matrix)))
    distances = [pair["mm"] for pair in ab + ba]
    # Only a genuinely re-sampled landmark provides independent evidence.
    sparse = [math.dist(p["xyz"], q["xyz"]) if p["line"] != q["line"] else None
              for p, q in zip(a["sparse"], b["sparse"])]
    return dict(a=a["n"], b=b["n"], ab=ab, ba=ba, sparse_mm=sparse,
                median_mm=median(distances), max_mm=max(distances),
                matches={k: _matching(matrix, k) for k in (1, 2, 5)})


def _triples(sets):
    """Count combinations, not disjoint triplets. Bitsets avoid a cubic scan."""
    a, b, c = (s["dense"] for s in sets)

    def masks(points):
        return [sum(1 << i for i, v in enumerate(row) if v <= 2)
                for row in _matrix(points, c)]

    ac, bc = masks(a), masks(b)
    return sum((ac[i] & bc[j]).bit_count()
               for i, row in enumerate(_matrix(a, b))
               for j, v in enumerate(row) if v <= 2)


def _closest_with_ndi(sets, pairs):
    """Show how world and relative distances differ for an actual pair of tips."""
    by_round = {s["n"]: s["dense"] for s in sets}
    best = None
    for pair in pairs:
        a, b = pair["a"], pair["b"]
        for i, match in enumerate(pair["ab"]):
            if best and match["mm"] >= best["hip_mm"]:
                continue
            j = match["index"]
            p, q = by_round[a][i], by_round[b][j]
            if p["closure_mm"] is not None and q["closure_mm"] is not None:
                best = dict(a=a, b=b, i=i, j=j, other_line=q["line"], **_motion(p, q))
    return best


def _analyze(rounds, which, identified):
    sets = []
    result = dict(sets=sets, pairs=[], excluded=[])
    for r in rounds:
        snap = r[which]
        if "reason" in snap:
            result["excluded"].append(dict(n=r["n"], reason=snap["reason"]))
            continue
        sets.append(dict(n=r["n"], **snap))
    if len(sets) > MAX_ROUNDS or sum(len(s["dense"]) for s in sets) > MAX_TOTAL:
        result["reason"] = "本段采点过多，未计算跨轮距离。请按手术区间复核原文。"
        sets.clear()
        return result
    if not identified:
        result["reason"] = "未找到方案编号，不能确认各轮属于同一方案。"
    elif len(sets) < 2:
        result["reason"] = "至少需要同一方案内两轮带有效计算结果和密集点的采集记录。"
    for s in sets:
        d = s["dense"]
        s["span_mm"] = max((math.dist(p["xyz"], q["xyz"]) for p, q in combinations(d, 2)),
                           default=None)
        s["motion"] = [None] + [_motion(a, b) for a, b in zip(d, d[1:])]
        sp = s["sparse"]
        s["sides_mm"] = [math.dist(p["xyz"], q["xyz"])
                         for p, q in combinations(sp[:3], 2)]
    if "reason" not in result:
        result["pairs"] = [_compare(a, b) for a, b in combinations(sets, 2)]
        result["ndi_example"] = _closest_with_ndi(sets, result["pairs"])
        if len(sets) == 3:
            result["triples_within_2"] = _triples(sets)
    return result


def build_consistency(events):
    """Input is the full classified event stream before visibility/window filters."""
    out = []
    for block, probe in _episodes(events):
        rounds, notes = _rounds(block)
        if not rounds and not notes:
            continue
        start = block[0]
        info = dict(uuid=start.get("case_id"), session_id=start.get("session_id"),
                    start=start["line"], time=start["time"], probe=probe, notes=notes)
        info["first"] = _analyze(rounds, "first", bool(info["uuid"]))
        if any(len(r["calculations"]) > 1 for r in rounds):
            info["last"] = _analyze(rounds, "last", bool(info["uuid"]))
        info["rounds"] = [{k: v for k, v in r.items() if k not in ("first", "last")}
                          for r in rounds]
        out.append(info)
    return out
