"""FGAR engine: Functional Gap & Adaptive Reconfiguration.

Python implementation of the engine used by the CampusForge AI web client.
It follows the same rules (R1-R9, V1-V6) and the same evaluation order, and
tests/test_equivalence.py checks that both implementations produce identical
node states on the same inputs. The module has no web or database
dependencies and can be imported and tested on its own.
"""
from __future__ import annotations

import heapq
import math
import re
import time

VERSION = "1.0.0"
FN_SEV = {"FULL": 0, "AT_RISK": 1, "PARTIAL": 2, "BLOCKED": 3, "UNCOVERED": 4}
CLS_ORDER = {"DIRECT": 0, "CONDITIONAL": 1, "INCOMPATIBLE": 2}
DEFAULT_WEIGHTS = {"cost": 20, "time": 15, "coverage": 25, "compatibility": 15, "confidence": 10, "stability": 15}
OBJECTIVES = ["cost", "time", "coverage", "compatibility", "confidence", "stability"]
OPTIMISTIC = {"FUNCTION": "FULL", "RESOURCE": "OPERATIONAL", "COMPONENT": "SATISFIED", "CONSTRAINT": "OK"}


def now_ms() -> float:
    return time.perf_counter() * 1000.0


def clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def round2(x: float) -> float:
    """Round like JavaScript Math.round(x * 100) / 100 (half up)."""
    return math.floor(x * 100 + 0.5) / 100


def uniq(seq):
    out, seen = [], set()
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def num(x, default=0.0):
    try:
        v = float(x)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- resources
def provides(res, tag) -> bool:
    return bool(res) and tag in (res.get("provides") or {})


def requirements_of(res, roles):
    out = set(res.get("requires") or [])
    prov = res.get("provides") or {}
    for cap in roles:
        for t in prov.get(cap) or []:
            out.add(t)
    return sorted(out)


class Context:
    """Catalog index plus effective statuses (catalog default, then overrides)."""

    def __init__(self, catalog, overrides=None, owned=None, skip_alternatives=False):
        self.catalog = catalog
        self.by_id = {}
        self.by_cap = {}
        for r in catalog:
            self.by_id[r["id"]] = r
            for cap in (r.get("provides") or {}):
                self.by_cap.setdefault(cap, []).append(r)
        self.overrides = dict(overrides or {})
        self.owned = set(owned or [])
        self.skip_alternatives = skip_alternatives

    def status_of(self, rid):
        if rid in self.overrides:
            return self.overrides[rid]
        r = self.by_id.get(rid)
        return (r.get("status") or "AVAILABLE") if r else "UNKNOWN"

    def available(self, rid) -> bool:
        return self.status_of(rid) == "AVAILABLE"

    def providers(self, tag):
        return self.by_cap.get(tag, [])

    def unit_cost(self, rid) -> float:
        if rid in self.owned:
            return 0.0
        r = self.by_id.get(rid)
        return num(r.get("cost")) if r else 0.0

    def lead_days(self, rid) -> float:
        if rid in self.owned:
            return 0.0
        r = self.by_id.get(rid)
        return num(r.get("leadDays")) if r else 0.0

    def set_status(self, rid, status):
        self.overrides[rid] = status

    def derive(self, skip_alternatives=None):
        return Context(self.catalog, self.overrides, self.owned,
                       self.skip_alternatives if skip_alternatives is None else skip_alternatives)


def resource_key(ctx, qty=1):
    def key(r):
        return (0 if r["id"] in ctx.owned else 1, ctx.unit_cost(r["id"]) * (qty or 1),
                ctx.lead_days(r["id"]), -(r.get("confidence") or 0), r["id"])
    return key


def member_roles(project, config):
    m = {}

    def ensure(rid):
        if rid not in m:
            m[rid] = {"roles": [], "comps": [], "auxTags": [], "qty": 1}
        return m[rid]

    assign = (config or {}).get("assign") or {}
    for c in project["components"]:
        rid = assign.get(c["id"])
        if not rid:
            continue
        e = ensure(rid)
        if c["capability"] not in e["roles"]:
            e["roles"].append(c["capability"])
        e["comps"].append(c["id"])
        e["qty"] = max(e["qty"], c.get("qty") or 1)
    for a in (config or {}).get("aux") or []:
        e = ensure(a["res"])
        if a["tag"] not in e["roles"]:
            e["roles"].append(a["tag"])
        e["auxTags"].append(a["tag"])
    return m


def cost_time(roles, ctx):
    cost, max_lead, effort, lines = 0.0, 0.0, 0.0, []
    for rid, info in roles.items():
        r = ctx.by_id.get(rid)
        if not r:
            continue
        qty = info["qty"] or 1
        unit, lead, eff = ctx.unit_cost(rid), ctx.lead_days(rid), num(r.get("effortDays"))
        cost += unit * qty
        if lead > max_lead:
            max_lead = lead
        effort += eff
        lines.append({"rid": rid, "qty": qty, "unit": unit, "total": round2(unit * qty), "lead": lead, "effort": eff,
                      "owned": rid in ctx.owned, "aux": len(info["comps"]) == 0, "comps": list(info["comps"]),
                      "auxTags": list(info["auxTags"])})
    return {"cost": round2(cost), "maxLead": max_lead, "effort": round2(effort),
            "days": math.ceil(max_lead + effort), "lines": lines}


# ---------------------------------------------------------------- graph
class Graph:
    def __init__(self):
        self.nodes, self.out, self.inn, self.edges = {}, {}, {}, []

    def add_node(self, nid, **data):
        d = {"id": nid}
        d.update(data)
        self.nodes[nid] = d
        self.out[nid] = []
        self.inn[nid] = []

    def add_edge(self, frm, to, typ, **extra):
        if frm not in self.nodes or to not in self.nodes:
            return None
        e = {"from": frm, "to": to, "type": typ}
        e.update(extra)
        self.edges.append(e)
        self.out[frm].append(e)
        self.inn[to].append(e)
        return e


def build_graph(project, config, ctx) -> Graph:
    g = Graph()
    g.project, g.config = project, config
    roles = member_roles(project, config)
    g.roles, g.member_ids = roles, list(roles.keys())
    g.add_node("K:budget", type="CONSTRAINT", kind="budget", limit=num(project.get("budget")))
    g.add_node("K:deadline", type="CONSTRAINT", kind="deadline", limit=num(project.get("deadlineDays")))
    for f in project["functions"]:
        g.add_node("F:" + f["id"], type="FUNCTION", ref=f)
    assign = (config or {}).get("assign") or {}
    for c in project["components"]:
        g.add_node("C:" + c["id"], type="COMPONENT", ref=c, assigned=assign.get(c["id"]) or None)
    for rid, info in roles.items():
        res = ctx.by_id.get(rid)
        g.add_node("R:" + rid, type="RESOURCE", ref=res, rid=rid, roles=list(info["roles"]), comps=list(info["comps"]),
                   aux=len(info["comps"]) == 0, auxTags=list(info["auxTags"]), qty=info["qty"],
                   reqs=requirements_of(res, info["roles"]) if res else [], unprovided=[])
    for f in project["functions"]:
        for cid in f.get("requires") or []:
            g.add_edge("F:" + f["id"], "C:" + cid, "REQUIRES")
        for d in f.get("dependsOn") or []:
            g.add_edge("F:" + f["id"], "F:" + d["fn"], "DEPENDS_ON", strength="soft" if d.get("type") == "soft" else "hard")
    for c in project["components"]:
        rid = assign.get(c["id"])
        if rid:
            g.add_edge("C:" + c["id"], "R:" + rid, "IMPLEMENTED_BY")
        g.add_edge("K:budget", "C:" + c["id"], "BOUNDS")
        g.add_edge("K:deadline", "C:" + c["id"], "BOUNDS")
    for rid in g.member_ids:
        n = g.nodes["R:" + rid]
        for t in n["reqs"]:
            provs = [p for p in g.member_ids if p != rid and provides(ctx.by_id.get(p), t)]
            if not provs:
                n["unprovided"].append(t)
            for p in provs:
                g.add_edge("R:" + rid, "R:" + p, "NEEDS", tag=t)
    g.metrics = cost_time(roles, ctx)
    compute_order(g)
    return g


def compute_order(g: Graph):
    """Iterative Tarjan; strongly connected units are emitted dependencies first."""
    index, low, on_stack, stack, sccs = {}, {}, set(), [], []
    idx = 0
    for start in g.nodes:
        if start in index:
            continue
        index[start] = low[start] = idx
        idx += 1
        stack.append(start)
        on_stack.add(start)
        work = [[start, 0]]
        while work:
            frame = work[-1]
            v = frame[0]
            outs = g.out[v]
            if frame[1] < len(outs):
                w = outs[frame[1]]["to"]
                frame[1] += 1
                if w not in index:
                    index[w] = low[w] = idx
                    idx += 1
                    stack.append(w)
                    on_stack.add(w)
                    work.append([w, 0])
                elif w in on_stack:
                    low[v] = min(low[v], index[w])
            else:
                work.pop()
                if work:
                    u = work[-1][0]
                    low[u] = min(low[u], low[v])
                if low[v] == index[v]:
                    comp = []
                    while True:
                        w = stack.pop()
                        on_stack.discard(w)
                        comp.append(w)
                        if w == v:
                            break
                    sccs.append(comp)
    g.sccs, g.scc_of, g.rank = sccs, {}, {}
    for i, comp in enumerate(sccs):
        for n in comp:
            g.scc_of[n] = i
            g.rank[n] = i
    g.self_loop = {e["from"] for e in g.edges if e["from"] == e["to"]}
    g.cycles = [list(c) for c in sccs if len(c) > 1 or c[0] in g.self_loop]


# ---------------------------------------------------------------- evaluation rules
def eval_node(g, nid, S, ctx):
    n = g.nodes[nid]
    t = n["type"]
    if t == "RESOURCE":
        return eval_resource(g, n, S, ctx)
    if t == "COMPONENT":
        return eval_component(g, n, S, ctx)
    if t == "FUNCTION":
        return eval_function(g, n, S)
    return eval_constraint(g, n)


def eval_resource(g, n, S, ctx):
    rid = n["rid"]
    watch = [rid]
    if not n.get("ref"):
        return {"state": "UNAVAILABLE", "res": "UNRESOLVED", "rule": "R1", "reason": {"code": "res_unknown", "p": {"res": rid}}, "watch": watch}
    st = ctx.status_of(rid)
    if st != "AVAILABLE":
        return {"state": "UNAVAILABLE", "res": None, "rule": "R1", "reason": {"code": "res_unavailable", "p": {"res": rid, "status": st}}, "watch": watch}
    by_tag = {}
    for e in g.out[n["id"]]:
        if e["type"] == "NEEDS":
            by_tag.setdefault(e["tag"], []).append(e["to"])
    lost, via = [], []
    for tag, provs in by_tag.items():
        ok = any((S.get(p) or {}).get("state") == "OPERATIONAL" for p in provs)
        if not ok:
            lost.append(tag)
            via.extend(p[2:] for p in provs)
    missing = n["unprovided"]
    if not lost and not missing:
        return {"state": "OPERATIONAL", "res": None, "rule": "R2", "reason": {"code": "res_ok", "p": {"res": rid}}, "watch": watch}
    res = "RESOLVABLE"
    if ctx.skip_alternatives:
        res = "UNRESOLVED"
    else:
        for t in lost + list(missing):
            found = False
            for p in ctx.providers(t):
                watch.append(p["id"])
                if p["id"] != rid and ctx.available(p["id"]):
                    found = True
            if not found:
                res = "UNRESOLVED"
    return {"state": "UNSUPPORTED", "res": res, "rule": "R2",
            "reason": {"code": "res_unsupported", "p": {"res": rid, "lost": lost, "via": uniq(via), "missing": list(missing)}}, "watch": watch}


def classify_alternatives(g, c, current, ctx, watch):
    """Rule R4: classify substitutes from statuses only (order independent)."""
    avail_member = []
    for m in g.member_ids:
        if m == current:
            continue
        watch.append(m)
        if ctx.available(m):
            avail_member.append(m)

    def config_provides(t):
        return any(provides(ctx.by_id.get(m), t) for m in avail_member)

    supplied = []
    if current and ("R:" + current) in g.nodes:
        for e in g.inn["R:" + current]:
            if e["type"] == "NEEDS" and e["tag"] not in supplied:
                supplied.append(e["tag"])
    out = []
    for cand in ctx.providers(c["capability"]):
        if cand["id"] == current:
            continue
        watch.append(cand["id"])
        if not ctx.available(cand["id"]):
            continue
        unmet = []
        for t in requirements_of(cand, [c["capability"]]):
            if not provides(cand, t) and not config_provides(t) and t not in unmet:
                unmet.append(t)
        blocking = []
        for t in unmet:
            found = False
            for p in ctx.providers(t):
                watch.append(p["id"])
                if p["id"] != cand["id"] and p["id"] != current and ctx.available(p["id"]):
                    found = True
            if not found:
                blocking.append(t)
        side = [t for t in supplied if not provides(cand, t) and not config_provides(t)]
        out.append({"id": cand["id"], "cls": "DIRECT" if not unmet else ("INCOMPATIBLE" if blocking else "CONDITIONAL"),
                    "needs": unmet, "blocking": blocking, "sideEffects": side,
                    "cost": round2(ctx.unit_cost(cand["id"]) * (c.get("qty") or 1)), "lead": ctx.lead_days(cand["id"]),
                    "confidence": cand.get("confidence") or 0})
    out.sort(key=lambda a: (CLS_ORDER[a["cls"]], a["cost"], a["lead"], a["id"]))
    return out


def _ids(alts, cls):
    return [a["id"] for a in alts if a["cls"] == cls]


def eval_component(g, n, S, ctx):
    c, rid, watch = n["ref"], n["assigned"], []
    if not rid:
        alts = [] if ctx.skip_alternatives else classify_alternatives(g, c, None, ctx, watch)
        ok = any(a["cls"] != "INCOMPATIBLE" for a in alts)
        return {"state": "UNASSIGNED", "res": "RESOLVABLE" if ok else "UNRESOLVED", "rule": "R4" if ok else "R3",
                "reason": {"code": "comp_unassigned", "p": {"comp": c["id"], "cap": c["capability"], "direct": _ids(alts, "DIRECT"),
                                                            "conditional": _ids(alts, "CONDITIONAL"), "incompatible": _ids(alts, "INCOMPATIBLE")}},
                "alts": alts, "watch": watch}
    r = ctx.by_id.get(rid)
    rs = S.get("R:" + rid)
    mismatch = bool(r) and not provides(r, c["capability"])
    if not mismatch and rs and rs.get("state") == "OPERATIONAL":
        return {"state": "SATISFIED", "res": None, "rule": "R3", "reason": {"code": "comp_ok", "p": {"comp": c["id"], "res": rid}}, "watch": watch}
    alts = [] if ctx.skip_alternatives else classify_alternatives(g, c, rid, ctx, watch)
    alt_ok = any(a["cls"] != "INCOMPATIBLE" for a in alts)
    support_ok = (not mismatch) and bool(rs and rs.get("state") == "UNSUPPORTED" and rs.get("res") == "RESOLVABLE")
    resolvable = (not ctx.skip_alternatives) and (alt_ok or support_ok)
    if mismatch:
        code = "comp_mismatch"
    else:
        code = "comp_failed_unsupported" if rs and rs.get("state") == "UNSUPPORTED" else "comp_failed_unavailable"
    return {"state": "FAILED", "res": "RESOLVABLE" if resolvable else "UNRESOLVED", "rule": "R4" if resolvable else "R3",
            "reason": {"code": code, "p": {"comp": c["id"], "res": rid, "cap": c["capability"], "direct": _ids(alts, "DIRECT"),
                                           "conditional": _ids(alts, "CONDITIONAL"), "incompatible": _ids(alts, "INCOMPATIBLE"), "support": support_ok}},
            "alts": alts, "watch": watch}


def eval_function(g, n, S):
    f = n["ref"]
    sat = total = resolvable = 0
    missing, at_risk, deps = [], [], []
    for e in g.out[n["id"]]:
        if e["type"] == "REQUIRES":
            total += 1
            cs = S.get(e["to"])
            if cs and cs.get("state") == "SATISFIED":
                sat += 1
            elif cs and cs.get("res") == "RESOLVABLE":
                resolvable += 1
                at_risk.append(e["to"][2:])
            else:
                missing.append(e["to"][2:])
        elif e["type"] == "DEPENDS_ON":
            deps.append(e)
    if total == 0 or sat == total:
        own = "FULL"
    elif sat + resolvable == total:
        own = "AT_RISK"
    elif sat + resolvable > 0:
        own = "PARTIAL"
    else:
        own = "UNCOVERED"
    state, upstream = own, []
    for e in deps:
        ds = S.get(e["to"])
        if not ds:
            continue
        eff = None
        if e["strength"] == "soft":
            if ds["state"] in ("UNCOVERED", "BLOCKED"):
                eff = "PARTIAL"
        elif ds["state"] in ("UNCOVERED", "BLOCKED"):
            eff = "BLOCKED"
        elif ds["state"] == "PARTIAL":
            eff = "PARTIAL"
        if eff:
            upstream.append({"fn": e["to"][2:], "state": ds["state"], "strength": e["strength"]})
            if FN_SEV[eff] > FN_SEV[state]:
                state = eff
    inherited = state != own
    code = ("fn_blocked" if state == "BLOCKED" else "fn_degraded") if inherited else "fn_" + own.lower()
    return {"state": state, "res": None, "rule": "R6" if inherited else "R5", "coverage": (sat / total) if total else 1,
            "reason": {"code": code, "p": {"fn": f["id"], "sat": sat, "total": total, "missing": missing, "atRisk": at_risk, "upstream": upstream}}}


def eval_constraint(g, n):
    m = g.metrics
    if n["kind"] == "budget":
        ok = m["cost"] <= n["limit"] + 1e-9
        return {"state": "OK" if ok else "VIOLATED", "res": None, "rule": "V4",
                "reason": {"code": "k_budget_ok" if ok else "k_budget_violated", "p": {"cost": m["cost"], "limit": n["limit"]}}}
    ok = m["days"] <= n["limit"]
    return {"state": "OK" if ok else "VIOLATED", "res": None, "rule": "V5",
            "reason": {"code": "k_deadline_ok" if ok else "k_deadline_violated", "p": {"days": m["days"], "limit": n["limit"]}}}


class _View:
    def __init__(self, local, base):
        self.local, self.base = local, base

    def get(self, k, default=None):
        if k in self.local:
            return self.local[k]
        return self.base.get(k, default)


def eval_scc(g, members, S, ctx):
    """Rule R7: evaluate a cycle as one unit from an optimistic start until stable."""
    local = {m: {"state": OPTIMISTIC[g.nodes[m]["type"]], "res": None} for m in members}
    view = _View(local, S)
    evals = iters = 0
    changed = True
    max_iter = len(members) * 6 + 6
    while changed and iters < max_iter:
        changed = False
        iters += 1
        for m in members:
            r = eval_node(g, m, view, ctx)
            evals += 1
            o = local[m]
            if o["state"] != r["state"] or o["res"] != r["res"]:
                changed = True
            local[m] = r
    return local, evals, iters


def _add_watch(W, nid, r):
    for w in (r or {}).get("watch") or []:
        W.setdefault(w, set()).add(nid)


def _remove_watch(W, nid, r):
    for w in (r or {}).get("watch") or []:
        s = W.get(w)
        if s:
            s.discard(nid)


def analyze(g, ctx):
    """Full recomputation (reference algorithm)."""
    t0 = now_ms()
    S, W, evaluated = {}, {}, 0
    for members in g.sccs:
        if len(members) == 1 and members[0] not in g.self_loop:
            r = eval_node(g, members[0], S, ctx)
            evaluated += 1
            S[members[0]] = r
            _add_watch(W, members[0], r)
        else:
            local, evals, _ = eval_scc(g, members, S, ctx)
            evaluated += evals
            for nid, r in local.items():
                S[nid] = r
                _add_watch(W, nid, r)
    return {"states": S, "watchIndex": W, "evaluated": evaluated, "ms": now_ms() - t0, "cycles": g.cycles}


def propagate(g, A, changes, ctx):
    """Incremental, event-driven propagation (rules R7, R8, R9). Mutates A.
    Status changes must already be applied to ctx."""
    t0 = now_ms()
    S, W = A["states"], A["watchIndex"]
    heap, queued, done_scc, watch_set = [], set(), set(), set()
    audit, changed, examined, seeds, outside = [], [], [], [], []
    evaluated = 0

    def push(nid):
        if nid not in queued and nid in g.nodes:
            queued.add(nid)
            heapq.heappush(heap, (g.rank[nid], nid))

    for ch in changes:
        nid = "R:" + ch["res"]
        audit.append({"kind": "event", "res": ch["res"], "from": ch.get("from"), "to": ch["to"], "inConfig": nid in g.nodes})
        if nid in g.nodes:
            seeds.append(nid)
            push(nid)
        else:
            outside.append(ch["res"])
    for ch in changes:
        for w in list(W.get(ch["res"], ())):
            if w not in queued:
                watch_set.add(w)
                push(w)
    while heap:
        _, nid0 = heapq.heappop(heap)
        sid = g.scc_of[nid0]
        if sid in done_scc:
            continue
        done_scc.add(sid)
        members = g.sccs[sid]
        if len(members) == 1 and nid0 not in g.self_loop:
            results = [(nid0, eval_node(g, nid0, S, ctx))]
            evaluated += 1
        else:
            local, evals, iters = eval_scc(g, members, S, ctx)
            results = list(local.items())
            evaluated += evals
            audit.append({"kind": "cycle", "nodes": list(members), "iterations": iters, "rule": "R7"})
        for nid, r in results:
            old = S.get(nid)
            _remove_watch(W, nid, old)
            _add_watch(W, nid, r)
            S[nid] = r
            examined.append(nid)
            if not old or old["state"] != r["state"] or old["res"] != r["res"]:
                changed.append(nid)
                audit.append({"kind": "change", "node": nid, "from": old["state"] if old else None, "fromRes": old["res"] if old else None,
                              "to": r["state"], "res": r["res"], "rule": r["rule"], "reason": r["reason"], "viaWatch": nid in watch_set})
                for e in g.inn[nid]:
                    if e["from"] not in members:
                        push(e["from"])
            else:
                audit.append({"kind": "stable", "node": nid, "state": r["state"], "res": r["res"], "rule": "R8", "viaWatch": nid in watch_set})
    return {"audit": audit, "changed": changed, "examined": examined, "evaluated": evaluated, "seeds": seeds,
            "watchers": list(watch_set), "outside": outside, "ms": now_ms() - t0, "total": len(g.nodes)}


def clone_analysis(A):
    return {"states": dict(A["states"]), "watchIndex": {k: set(v) for k, v in A["watchIndex"].items()},
            "evaluated": A["evaluated"], "ms": A["ms"], "cycles": A["cycles"]}


def compare_states(S1, S2):
    diffs = []
    for k in set(S1) | set(S2):
        a, b = S1.get(k), S2.get(k)
        if not a or not b or a["state"] != b["state"] or a["res"] != b["res"]:
            diffs.append({"node": k, "a": a and (a["state"], a["res"]), "b": b and (b["state"], b["res"])})
    return diffs


def downstream(g, nid):
    seen, out, q = {nid}, [], [nid]
    while q:
        x = q.pop(0)
        for e in g.inn.get(x, []):
            if e["from"] in seen:
                continue
            seen.add(e["from"])
            if g.nodes[e["from"]]["type"] == "FUNCTION":
                out.append(e["from"][2:])
            if g.nodes[e["from"]]["type"] != "CONSTRAINT":
                q.append(e["from"])
    return out


def gap_report(project, g, A):
    S = A["states"]
    fns = []
    for f in project["functions"]:
        s = S.get("F:" + f["id"]) or {}
        fns.append({"id": f["id"], "mandatory": bool(f.get("mandatory")), "state": s.get("state"), "coverage": s.get("coverage"),
                    "rule": s.get("rule"), "reason": s.get("reason"), "downstream": downstream(g, "F:" + f["id"])})
    comps = []
    for c in project["components"]:
        s = S.get("C:" + c["id"]) or {}
        comps.append({"id": c["id"], "capability": c["capability"], "assigned": ((g.config or {}).get("assign") or {}).get(c["id"]),
                      "state": s.get("state"), "res": s.get("res"), "rule": s.get("rule"), "reason": s.get("reason"), "alts": s.get("alts") or []})
    resources = [{"id": rid, **{k: (S.get("R:" + rid) or {}).get(k) for k in ("state", "res", "rule", "reason")}} for rid in g.member_ids]
    count = lambda st: sum(1 for f in fns if f["state"] == st)
    return {"fns": fns, "comps": comps, "resources": resources, "cycles": [list(c) for c in g.cycles],
            "summary": {"full": count("FULL"), "atRisk": count("AT_RISK"), "partial": count("PARTIAL"), "blocked": count("BLOCKED"),
                        "uncovered": count("UNCOVERED"), "unresolved": count("PARTIAL") + count("BLOCKED") + count("UNCOVERED")}}


# ---------------------------------------------------------------- validation
def diff_assign(project, a, b):
    aa, bb, out = (a or {}).get("assign") or {}, (b or {}).get("assign") or {}, []
    for c in project["components"]:
        x, y = aa.get(c["id"]) or None, bb.get(c["id"]) or None
        if x != y:
            out.append({"comp": c["id"], "from": x, "to": y})
    return out


def diff_aux(a, b):
    sa = [x["res"] for x in (a or {}).get("aux") or []]
    sb = [x["res"] for x in (b or {}).get("aux") or []]
    return {"added": [x for x in uniq(sb) if x not in sa], "removed": [x for x in uniq(sa) if x not in sb]}


def config_metrics(project, config, ctx, g, S, baseline):
    m = g.metrics
    wsum = csum = 0.0
    for f in project["functions"]:
        w = 2 if f.get("mandatory") else 1
        wsum += w
        s = S.get("F:" + f["id"])
        if not s:
            continue
        st = s["state"]
        cv = 1 if st == "FULL" else 0.75 if st == "AT_RISK" else ((s.get("coverage") or 0) * 0.5 if st == "PARTIAL" else 0)
        csum += w * cv
    req_total = unmet = adapters = 0
    conf_sum, conf_n = 0.0, 0
    for rid in g.member_ids:
        n = g.nodes["R:" + rid]
        r = n.get("ref")
        if not r:
            continue
        req_total += len(n["reqs"])
        s = S.get("R:" + rid)
        if s and s["state"] == "UNSUPPORTED":
            unmet += len(s["reason"]["p"]["lost"]) + len(s["reason"]["p"]["missing"])
        if r.get("adapter"):
            adapters += 1
        conf_sum += r.get("confidence") or 0
        conf_n += 1
    changes = diff_assign(project, baseline, config) if baseline else []
    owned_total = len(ctx.owned)
    owned_used = sum(1 for rid in g.member_ids if rid in ctx.owned)
    comps = project["components"]
    return {"cost": m["cost"], "days": m["days"], "maxLead": m["maxLead"], "effort": m["effort"],
            "coverage": csum / wsum if wsum else 1,
            "compatibility": clamp01(1 - 0.12 * adapters - (0.6 * unmet / req_total if req_total else 0)),
            "confidence": conf_sum / conf_n if conf_n else 0,
            "stability": 1 - len(changes) / len(comps) if baseline and comps else 1,
            "changes": changes, "adapters": adapters, "ownedUsed": owned_used, "ownedTotal": owned_total,
            "utilization": owned_used / owned_total if owned_total else None, "resources": len(g.member_ids), "lines": m["lines"]}


def validate(project, config, ctx, baseline=None):
    vctx = ctx if ctx.skip_alternatives else ctx.derive(skip_alternatives=True)
    g = build_graph(project, config, vctx)
    A = analyze(g, vctx)
    S, violations = A["states"], []
    for rid in g.member_ids:
        r = vctx.by_id.get(rid)
        if not r:
            violations.append({"code": "V1", "p": {"res": rid, "status": "UNKNOWN"}})
            continue
        if not vctx.available(rid):
            violations.append({"code": "V1", "p": {"res": rid, "status": vctx.status_of(rid)}})
        s = S.get("R:" + rid)
        if s and s["state"] == "UNSUPPORTED":
            violations.append({"code": "V2", "p": {"res": rid, "tags": s["reason"]["p"]["lost"] + s["reason"]["p"]["missing"]}})
    assign = (config or {}).get("assign") or {}
    for c in project["components"]:
        rid = assign.get(c["id"])
        r = vctx.by_id.get(rid) if rid else None
        if r and not provides(r, c["capability"]):
            violations.append({"code": "V6", "p": {"comp": c["id"], "res": rid, "cap": c["capability"]}})
    for f in project["functions"]:
        if f.get("mandatory"):
            s = S.get("F:" + f["id"])
            if not s or s["state"] != "FULL":
                violations.append({"code": "V3", "p": {"fn": f["id"], "state": s["state"] if s else "UNKNOWN"}})
    m = g.metrics
    if m["cost"] > num(project.get("budget")) + 1e-9:
        violations.append({"code": "V4", "p": {"cost": m["cost"], "budget": num(project.get("budget"))}})
    if m["days"] > num(project.get("deadlineDays")):
        violations.append({"code": "V5", "p": {"days": m["days"], "deadline": num(project.get("deadlineDays"))}})
    fn_states = {f["id"]: (S.get("F:" + f["id"]) or {}).get("state", "UNKNOWN") for f in project["functions"]}
    return {"valid": not violations, "violations": violations, "metrics": config_metrics(project, config, vctx, g, S, baseline), "fnStates": fn_states}


# ---------------------------------------------------------------- reconfiguration
def close_requirements(project, assign, ctx, limit=2, max_depth=6, branch=2):
    base = member_roles(project, {"assign": assign, "aux": []})
    roles = {rid: list(info["roles"]) for rid, info in base.items()}
    closures, failure = [], [None]
    key = resource_key(ctx, 1)

    def missing(roles_map):
        ids, need = list(roles_map.keys()), []
        for rid, caps in roles_map.items():
            r = ctx.by_id.get(rid)
            if not r:
                continue
            for t in requirements_of(r, caps):
                ok = any(m != rid and ctx.available(m) and provides(ctx.by_id.get(m), t) for m in ids)
                if not ok and t not in need:
                    need.append(t)
        return sorted(need)

    def rec(roles_map, aux, depth):
        if len(closures) >= limit:
            return
        miss = missing(roles_map)
        if not miss:
            closures.append(list(aux))
            return
        t = miss[0]
        if depth >= max_depth:
            if failure[0] is None:
                failure[0] = {"aux": list(aux), "tag": t, "reason": "depth"}
            return
        provs = sorted([r for r in ctx.providers(t) if ctx.available(r["id"]) and r["id"] not in roles_map], key=key)[:branch]
        if not provs:
            if failure[0] is None:
                failure[0] = {"aux": list(aux), "tag": t, "reason": "no_provider"}
            return
        for p in provs:
            nxt = dict(roles_map)
            nxt[p["id"]] = [t]
            rec(nxt, aux + [{"res": p["id"], "tag": t}], depth + 1)
            if len(closures) >= limit:
                return

    rec(roles, [], 0)
    return {"closures": closures, "failure": failure[0]}


def config_signature(project, cfg):
    a = "|".join(c["id"] + "=" + ((cfg.get("assign") or {}).get(c["id"]) or "-") for c in project["components"])
    x = ",".join(sorted(q["res"] for q in cfg.get("aux") or []))
    return a + "#" + x


def _partial_cost(project, assign, ctx, base_assign, comp_by_id):
    seen, nulls, changes = {}, 0, 0
    for cid, rid in assign.items():
        c = comp_by_id.get(cid)
        if cid in base_assign and (base_assign[cid] or None) != (rid or None):
            changes += 1
        if not rid:
            nulls += 1
            continue
        seen[rid] = max(seen.get(rid, 0), (c.get("qty") if c else 1) or 1)
    cost = lead = conf = 0.0
    infeasible = open_ = 0
    for rid, qty in seen.items():
        r = ctx.by_id[rid]
        cost += ctx.unit_cost(rid) * qty
        lead = max(lead, ctx.lead_days(rid))
        conf += 1 - (r.get("confidence") or 0)
        for t in r.get("requires") or []:
            in_set = any(m != rid and provides(ctx.by_id.get(m), t) for m in seen)
            if not in_set:
                open_ += 1
                if not any(ctx.available(p["id"]) for p in ctx.providers(t)):
                    infeasible += 1
    return (cost / max(1, num(project.get("budget")) or 1) + lead / max(1, num(project.get("deadlineDays")) or 1)
            + 0.15 * conf + 0.5 * nulls + 0.08 * changes + 0.03 * open_ + 10 * infeasible)


def _beam_search(project, order, domains, fixed, base, ctx, width):
    comp_by_id = {c["id"]: c for c in project["components"]}
    base_assign = (base or {}).get("assign") or {}
    beam = [({}, 0.0)]
    for cid in order:
        nxt = []
        for a, _ in beam:
            for rid in domains[cid]:
                a2 = dict(a)
                a2[cid] = rid
                merged = dict(fixed)
                merged.update(a2)
                nxt.append((a2, _partial_cost(project, merged, ctx, base_assign, comp_by_id)))
        nxt.sort(key=lambda x: x[1])
        beam = nxt[:width]
    return [a for a, _ in beam]


def reconfigure(project, base, ctx, mode="adaptive", analysis=None, weights=None, max_domain=None,
                exhaustive_limit=1500, beam_width=80, closures=2, keep=300, max_rejected=6):
    t0 = now_ms()
    vctx = ctx.derive(skip_alternatives=True)
    comps = project["components"]
    comp_by_id = {c["id"]: c for c in comps}
    mandatory = {cid for f in project["functions"] if f.get("mandatory") for cid in (f.get("requires") or [])}
    base_assign = (base or {}).get("assign") or {}
    if mode == "global":
        free = [c["id"] for c in comps]
    else:
        A = analysis or analyze(build_graph(project, base, ctx), ctx)
        free = [c["id"] for c in comps if (A["states"].get("C:" + c["id"]) or {}).get("state") != "SATISFIED"]
    fixed = {c["id"]: base_assign.get(c["id"]) or None for c in comps if c["id"] not in free}
    domains, unresolved = {}, []
    for cid in free:
        c = comp_by_id[cid]
        dom = [r["id"] for r in sorted([r for r in ctx.providers(c["capability"]) if ctx.available(r["id"])], key=resource_key(ctx, c.get("qty")))]
        b = base_assign.get(cid)
        if b and b in dom and dom.index(b) > 0:
            dom.remove(b)
            dom.insert(0, b)
        if max_domain and len(dom) > max_domain:
            dom = dom[:max_domain]
        if not dom:
            unresolved.append({"comp": cid, "cap": c["capability"], "mandatory": cid in mandatory})
        if cid not in mandatory or not dom:
            dom.append(None)
        domains[cid] = dom
    order = sorted(free, key=lambda cid: len(domains[cid]))
    product = 1
    for cid in order:
        product *= len(domains[cid])
        if product > 1e12:
            break
    if not free:
        strategy, assignments = "none", [{}]
    elif product <= exhaustive_limit:
        strategy, assignments = "exhaustive", []

        def rec(i, acc):
            if i == len(order):
                assignments.append(dict(acc))
                return
            cid = order[i]
            for rid in domains[cid]:
                acc[cid] = rid
                rec(i + 1, acc)
            acc.pop(cid, None)

        rec(0, {})
    else:
        strategy = "beam"
        assignments = _beam_search(project, order, domains, fixed, base, vctx, beam_width)
    seen, valid, rejected, stats = set(), [], [], {}
    validations = 0
    for a in assignments:
        assign = dict(fixed)
        assign.update(a)
        cl = close_requirements(project, assign, vctx, limit=closures)
        lst = cl["closures"] if cl["closures"] else [cl["failure"]["aux"] if cl["failure"] else []]
        for aux in lst:
            cfg = {"assign": assign, "aux": aux}
            sig = config_signature(project, cfg)
            if sig in seen:
                continue
            seen.add(sig)
            v = validate(project, cfg, vctx, base)
            validations += 1
            item = {"config": cfg, "valid": v["valid"], "violations": v["violations"], "metrics": v["metrics"], "fnStates": v["fnStates"], "signature": sig}
            if v["valid"]:
                valid.append(item)
            else:
                rejected.append(item)
                for code in uniq(x["code"] for x in v["violations"]):
                    stats[code] = stats.get(code, 0) + 1
    rank_configurations(valid, weights or DEFAULT_WEIGHTS, project)
    rejected.sort(key=lambda x: (len(x["violations"]), x["metrics"]["cost"]))
    return {"mode": mode, "strategy": strategy, "free": free, "domains": domains, "unresolved": unresolved,
            "valid": valid[:keep], "validCount": len(valid), "rejected": rejected[:max_rejected], "rejectedCount": len(rejected),
            "rejectionStats": stats, "explored": len(assignments), "product": product, "validations": validations, "ms": now_ms() - t0}


# ---------------------------------------------------------------- ranking
def objective_scores(m, project):
    return {"cost": clamp01(1 - m["cost"] / max(num(project.get("budget")), 1e-9)),
            "time": clamp01(1 - m["days"] / max(num(project.get("deadlineDays")), 1e-9)),
            "coverage": clamp01(m["coverage"]), "compatibility": clamp01(m["compatibility"]),
            "confidence": clamp01(m["confidence"]), "stability": clamp01(m["stability"])}


def rank_configurations(items, weights, project):
    weights = weights or DEFAULT_WEIGHTS
    sum_w = sum(max(0.0, num(weights.get(k))) for k in OBJECTIVES) or 1
    for it in items:
        s = objective_scores(it["metrics"], project)
        score, breakdown = 0.0, {}
        for k in OBJECTIVES:
            w = max(0.0, num(weights.get(k)))
            c = w * s[k] / sum_w
            breakdown[k] = {"s": s[k], "w": w, "c": c}
            score += c
        it["score"], it["breakdown"] = score, breakdown
    items.sort(key=lambda it: (-it["score"], it["metrics"]["cost"], it["signature"]))
    for i, it in enumerate(items):
        it["rank"] = i + 1
    return items


def explain_rank(items, i):
    if i >= len(items) or "breakdown" not in items[i]:
        return None
    it = items[i]
    ks = [k for k in OBJECTIVES if it["breakdown"][k]["w"] > 0]
    strengths = sorted(ks, key=lambda k: -it["breakdown"][k]["c"])[:2]
    weakest = min(ks, key=lambda k: it["breakdown"][k]["s"]) if ks else None
    nxt = items[i + 1] if i + 1 < len(items) else None
    vs = None
    if nxt and "breakdown" in nxt:
        vs = sorted(({"k": k, "d": it["breakdown"][k]["c"] - nxt["breakdown"][k]["c"]} for k in ks), key=lambda x: -abs(x["d"]))[:2]
    return {"strengths": strengths, "weakest": weakest, "vsNext": vs, "margin": it["score"] - nxt["score"] if nxt else None}


# ---------------------------------------------------------------- project parser (offline rules)
def normalize_text(s) -> str:
    s = str(s or "").lower()
    s = "".join(chr(ord(ch) - 0x0660 + 48) if "\u0660" <= ch <= "\u0669" else chr(ord(ch) - 0x06F0 + 48) if "\u06F0" <= ch <= "\u06F9" else ch for ch in s)
    s = re.sub("[\u0625\u0623\u0622\u0671]", "\u0627", s)
    s = s.replace("\u0649", "\u064A").replace("\u0629", "\u0647").replace("\u0640", "")
    s = re.sub("[\u064B-\u0652]", "", s)
    return re.sub("[\u2010-\u2015]", "-", s.replace("\u2082", "2"))


def _match_terms(norm, terms):
    hits = []
    for term in terms:
        t = normalize_text(term)
        if re.fullmatch(r"[\x00-\x7F]+", t):
            if re.search(r"(^|[^a-z0-9])" + re.escape(t) + r"([^a-z0-9]|$)", norm):
                hits.append(term)
        elif t in norm:
            hits.append(term)
    return hits


def _apply_suppress(norm, rules, caps, feat, evidence):
    """Overlap rules from the lexicon, identical to applySuppress in engine.js."""
    def has(i):
        return bool(feat.get(i[8:])) if i.startswith("feature:") else i in caps
    for rule in rules:
        drop = rule["drop"] if isinstance(rule["drop"], list) else [rule["drop"]]
        drops = [d for d in drop if has(d)]
        by = rule.get("by") or []
        by = by if isinstance(by, list) else [by]
        if not drops or not any(has(b) for b in by):
            continue
        if rule.get("unless") and _match_terms(norm, rule["unless"]):
            continue
        for i in drops:
            is_f = i.startswith("feature:")
            key, kind = (i[8:], "feature") if is_f else (i, "capability")
            at = next((n for n, e in enumerate(evidence) if e["kind"] == kind and e["id"] == key), -1)
            ev = evidence.pop(at) if at >= 0 else None
            if is_f:
                feat.pop(key, None)
            else:
                caps.remove(key)
            becomes = rule.get("becomes") or ""
            if becomes.startswith("feature:"):
                f = becomes[8:]
                if not feat.get(f):
                    feat[f] = True
                    evidence.append({"kind": "feature", "id": f, "terms": list(ev["terms"]) if ev else []})


ID_CAPS = ["rfid_identification", "fingerprint_identification", "keypad_input"]
NOT_STREAM = ID_CAPS + ["image_capture", "audio_input", "door_state_sensing"]


def parse_project_text(text, lex):
    """Offline rule-based extraction for every kind of project, identical to parseProjectText in engine.js."""
    norm = normalize_text(text)
    evidence, warnings, caps, feat = [], [], [], {}
    for cap, terms in lex["sensing"].items():
        hits = _match_terms(norm, terms)
        if hits:
            caps.append(cap)
            evidence.append({"kind": "capability", "id": cap, "terms": hits})
    for k, terms in lex["features"].items():
        hits = _match_terms(norm, terms)
        if hits:
            feat[k] = True
            evidence.append({"kind": "feature", "id": k, "terms": hits})
    _apply_suppress(norm, lex.get("suppress") or [], caps, feat, evidence)
    if feat.get("push") or (feat.get("phone") and feat.get("bluetooth")):
        feat["mobile"] = True
    F = lambda name: bool(feat.get(name))
    votes = {}
    for key, d in (lex.get("domainHints") or {}).items():
        if (F(key[8:]) if key.startswith("feature:") else key in caps):
            votes[d] = votes.get(d, 0) + 1
    domain, best = "other", 0
    for d, terms in lex["domains"].items():
        n = len(_match_terms(norm, terms)) + votes.get(d, 0)
        if n > best:
            best, domain = n, d
    T, fns = lex["templates"], []

    def add(name, caps_list, mandatory, depends=None):
        key = "f" + str(len(fns) + 1)
        fns.append({"key": key, "name": {"en": name["en"], "ar": name["ar"]}, "mandatory": mandatory, "capabilities": caps_list, "dependsOn": depends or []})
        return key

    def dep(key):
        return [{"key": key, "type": "hard"}] if key else []

    sensing, cap_fn = [], {}
    has_th = "temp_sensing" in caps and "humidity_sensing" in caps
    for cap in caps:
        if has_th and cap == "humidity_sensing":
            continue
        if has_th and cap == "temp_sensing":
            key = add(T["tempHum"], ["temp_sensing", "humidity_sensing"], True)
            sensing.append(key)
            cap_fn["temp_sensing"] = cap_fn["humidity_sensing"] = key
            continue
        key = add(T["sense"][cap], [cap], cap != "image_capture")
        sensing.append(key)
        cap_fn[cap] = key
    if F("fall"):
        o = cap_fn.get("orientation_sensing")
        sensing.append(add(T["fall"], ["fall_detection"] if o else ["orientation_sensing", "fall_detection"], True, dep(o)))
    id_input = any(c in caps for c in ID_CAPS)
    stream = F("fall") or any(c not in NOT_STREAM for c in caps)
    base_hw = any(F(x) for x in ("actuation", "display", "switching", "pump", "lock", "drive", "servo", "arm", "stepper", "sound", "haptic", "touch", "sdcard", "bluetooth"))
    app_ui = any(F(x) for x in ("web", "mobile", "auth", "records", "files", "maps", "chatbot", "game", "desktop"))
    appish = app_ui or F("api")
    scan_hw = F("scan") and not F("mobile") and not F("web") and (bool(sensing) or base_hw or not app_ui)
    hw_feat = base_hw or scan_hw
    physical = bool(sensing) or hw_feat or any(F(x) for x in ("battery", "solar", "enclosure", "fabrication", "vision", "face", "objects"))
    sw = (not physical) and (appish or F("predict") or F("stt") or F("tts") or F("simulation"))
    data_sw = sw and (F("predict") or F("simulation")) and not app_ui
    via_phone = F("bluetooth") and F("mobile") and not F("remote")
    wants_store = F("storage") or F("dashboard") or F("anomaly")
    acq = tx = store = None
    if sensing or hw_feat:
        acq = add(T["acquire"], ["mcu"], True, [{"key": x, "type": "soft"} for x in sensing])
    remote = F("remote") or F("storage") or F("dashboard") or F("alerts") or F("anomaly") or F("broker") or (bool(acq) and ((F("mobile") and not F("bluetooth")) or F("web")))
    if remote and not sw and not via_phone:
        tx = add(T["transmit"], ["wireless_uplink", "message_broker"] if F("broker") else ["wireless_uplink"], True, dep(acq))
    if wants_store and (data_sw or (not sw and not via_phone and (stream or not (appish or id_input)))):
        store = add(T["store"], ["timeseries_db", "server_host"], True, dep(tx))
    if F("dashboard") and store:
        add(T["dashboard"], ["dashboard_ui"], True, dep(store))
    late_alerts = F("alerts") and not F("mobile") and sw and appish
    if F("alerts") and not F("mobile") and not late_alerts:
        add(T["alerts"], ["alert_notifications"], True, dep(tx))
    if F("actuation"):
        add(T["actuate"], ["relay_drive", "actuator_valve"], True, dep(acq))
    if F("display"):
        add(T["display"], ["local_display"], True, dep(acq))
    if F("anomaly"):
        add(T["anomaly"], ["anomaly_detection"], False, dep(store))
    vehicle = "vehicle_presence" in caps
    cap_box = [None]

    def capture():
        if not cap_box[0]:
            cap_box[0] = next(f["key"] for f in fns if f["capabilities"][0] == "image_capture") if "image_capture" in caps else add(T["sense"]["image_capture"], ["image_capture"], False)
        return cap_box[0]

    if F("vision") and (vehicle or not (F("face") or F("objects"))):
        cap = capture()
        if vehicle:
            add(T["detect"], ["edge_compute", "ml_inference_vehicle"], False, dep(cap))
        else:
            add(T["objects"], ["edge_compute", "vision_inference"], False, dep(cap))
    after = dep(acq)
    for name, caps_list in (("switching", ["relay_drive"]), ("pump", ["relay_drive", "water_pump"]), ("lock", ["relay_drive", "door_lock_actuation"]),
                            ("drive", ["motor_driver", "robot_chassis"]), ("servo", ["servo_actuation"]), ("stepper", ["stepper_actuation"]),
                            ("sound", ["audio_output"]), ("haptic", ["haptic_feedback"]), ("touch", ["touch_screen"])):
        if name == "servo":
            if F("servo") or F("arm"):
                add(T["arm"] if F("arm") else T["servo"], caps_list, True, after)
        elif F(name):
            add(T[name], caps_list, True, after)
    if scan_hw:
        add(T["scan"], ["code_scanning"], True, after)
    if F("sdcard"):
        add(T["sdcard"], ["local_storage"], True, after)
    bt = add(T["bluetooth"], ["bluetooth_link"], True, after) if F("bluetooth") else None
    if F("battery"):
        add(T["battery"], ["battery_power"], True)
    if F("solar"):
        add(T["solar"], ["solar_charging"], True)
    if F("fabrication"):
        cad = add(T["cad"], ["cad_model"], True)
        add(T["fabricate"], ["fabricated_parts"], True, dep(cad))
    if F("enclosure"):
        add(T["enclosure"], ["device_enclosure"], True)
    if F("face"):
        cap = capture()
        add(T["face"], ["edge_compute", "face_recognition"], True, dep(cap))
    if F("objects"):
        cap = capture()
        add(T["objects"], ["edge_compute", "vision_inference"], True, dep(cap))
    data = add(T["knowledge"] if F("chatbot") else T["dataset"], ["training_data"], True) if (F("predict") or F("chatbot")) else None
    model = add(T["predict"], ["prediction_model"], True, dep(data)) if F("predict") else None
    chat = add(T["chatbot"], ["chat_assistant"], True, dep(data)) if F("chatbot") else None
    sim = add(T["simulation"], ["simulation_model"], True) if F("simulation") else None
    if F("game"):
        add(T["game"], ["game_engine"], True)
    web_ui = F("web") or (F("dashboard") and not store) or (sw and not F("mobile") and not F("desktop") and (F("records") or F("auth") or F("files")))
    need_records = F("records") or F("auth") or (wants_store and not store and (appish or id_input or via_phone))
    need_backend = F("api") or web_ui or F("files") or bool(chat) or need_records or (bool(model) and F("mobile")) or (F("mobile") and (bool(tx) or F("maps")))
    backend = add(T["backend"], ["backend_api"], True, dep(tx) + dep(model) + dep(chat)) if need_backend else None
    if need_records:
        add(T["records"], ["records_db"], True, dep(backend) if backend else dep(bt if via_phone else tx))
    if late_alerts:
        add(T["alerts"], ["alert_notifications"], True, dep(backend))
    auth = add(T["auth"], ["user_auth"], True, dep(backend)) if F("auth") else None
    if F("files"):
        add(T["files"], ["file_storage"], True, dep(backend))
    if F("stt"):
        mic = cap_fn.get("audio_input")
        add(T["stt"], ["speech_to_text"] if mic else ["audio_input", "speech_to_text"], True, dep(mic))
    if F("tts"):
        add(T["tts"], ["text_to_speech"], True)
    ui = dep(backend) + dep(auth)
    web = add(T["web"], ["web_frontend"], True, ui) if web_ui else None
    mob = add(T["mobile"], ["mobile_app"], True, dep(bt) + ui) if F("mobile") else None
    if F("desktop"):
        add(T["desktop"], ["desktop_app"], True, dep(model) + dep(sim) + ui)
    if F("maps"):
        add(T["maps"], ["map_display"], True, dep(mob or web))
    if mob and (F("alerts") or F("push")):
        add(T["push"], ["push_notifications"], True, dep(mob))
    if F("scan") and not scan_hw:
        add(T["scanApp"], ["code_scanning"], True, dep(mob or web))
    if not fns:
        warnings.append("no_functions")
    if not sensing and fns and not sw:
        warnings.append("no_sensing")
    budget = deadline = None
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*(?:omr|ro|r\.o\.?|rial|rials|\u0631\u064A\u0627\u0644|\u0631\.\u0639|\u0631\u0639)(?![a-z])", norm)
    if not m:
        m = re.search(r"(?:budget|\u0645\u064A\u0632\u0627\u0646\u064A\u0647)[^0-9]{0,20}([0-9]+(?:\.[0-9]+)?)", norm)
    if m:
        budget = float(m.group(1))
    for pattern, mult in ((r"([0-9]+)\s*(?:days?|\u064A\u0648\u0645|\u0627\u064A\u0627\u0645|\u064A\u0648\u0645\u0627)", 1),
                          (r"([0-9]+)\s*(?:weeks?|\u0627\u0633\u0628\u0648\u0639|\u0627\u0633\u0627\u0628\u064A\u0639)", 7),
                          (r"([0-9]+)\s*(?:months?|\u0634\u0647\u0631|\u0627\u0634\u0647\u0631|\u0634\u0647\u0648\u0631)", 30)):
        d = re.search(pattern, norm)
        if d:
            deadline = int(d.group(1)) * mult
            break
    else:
        if "\u0627\u0633\u0628\u0648\u0639\u064A\u0646" in norm:
            deadline = 14
        elif "\u0634\u0647\u0631\u064A\u0646" in norm:
            deadline = 60
    confidence = min(1, (len(evidence) + 1) / (len(fns) + 2)) if fns else 0
    return {"schema": "fgar.extraction/1", "source": "offline-rules", "domain": domain, "constraints": {"budget": budget, "deadlineDays": deadline},
            "functions": fns, "evidence": evidence, "warnings": warnings, "confidence": round2(confidence)}


def project_from_extraction(ex, qty=None):
    comps, cap_to_comp = [], {}
    for f in ex["functions"]:
        for cap in f["capabilities"]:
            if cap not in cap_to_comp:
                cid = "c" + str(len(comps) + 1)
                cap_to_comp[cap] = cid
                comps.append({"id": cid, "capability": cap, "qty": max(1, min(50, int(num((qty or {}).get(cap), 1)) or 1))})
    key_to_id = {f["key"]: "f" + str(i + 1) for i, f in enumerate(ex["functions"])}
    functions = [{"id": key_to_id[f["key"]], "name": dict(f["name"]), "mandatory": bool(f.get("mandatory")),
                  "requires": [cap_to_comp[c] for c in f["capabilities"]],
                  "dependsOn": [{"fn": key_to_id[d["key"]], "type": "soft" if d.get("type") == "soft" else "hard"} for d in f.get("dependsOn") or [] if d.get("key") in key_to_id]}
                 for f in ex["functions"]]
    return {"functions": functions, "components": comps}


def analyze_project(project, catalog, which="current"):
    st = project[which]
    ctx = Context(catalog, overrides=st.get("overrides"), owned=project.get("owned"))
    g = build_graph(project, st["config"], ctx)
    return ctx, g, analyze(g, ctx)
