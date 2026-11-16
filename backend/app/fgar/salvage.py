"""Salvage Matcher: reverse FGAR.

Python port of the matching and safety parts of ``src/salvage.js`` in the web
client. The teardown library and the Arabic/English text recognition stay in
the client; this module

* checks salvaged parts that arrive inside a project (``sanitize_resource``,
  ``merge_catalog``), so the server never accepts a capability or interface
  tag that its catalog does not already define, and
* reproduces the reverse matching (``reference`` and ``match``):
  the engine runs once on the catalog alone and once with the salvaged parts,
  configurations that need more units than the student has are rejected, and
  the cheapest valid configuration is chosen (ties: more reuse, then fewer
  days), together with the most circular alternative when it reuses more.

``tests/test_salvage.py`` checks that both implementations return the same
results on every library item and sample project.
"""
from __future__ import annotations

import math
import re

from .engine import Context, config_signature, now_ms, reconfigure, round2, validate

VERSION = "1.0.0"
KEEP = 5000
HAZARDS = ("low", "caution", "danger")
SKILLS = ("easy", "medium", "advanced")
STATUS_RANK = {"READY": 0, "NO_GAIN": 1, "INVALID": 2}
_ID = re.compile(r"^S-[A-Z0-9][A-Z0-9-]{1,80}$")
MAX_SALVAGE = 40


def tags_of(catalog):
    """Every capability and interface tag the catalog already uses."""
    s = set()
    for r in catalog or []:
        for k, v in (r.get("provides") or {}).items():
            s.add(k)
            s.update(t for t in (v or []))
        s.update(r.get("requires") or [])
    return s


def _num(x, lo, hi, d):
    if isinstance(x, bool):
        return d
    try:
        v = float(x)
    except (TypeError, ValueError):
        return d
    if not math.isfinite(v):
        return d
    return min(hi, max(lo, v))


def _str(x, n):
    return x[:n] if isinstance(x, str) else ""


def _js_round(x):
    return math.floor(x + 0.5)


def _intish(v):
    return int(v) if float(v).is_integer() else v


def sanitize_resource(r, allowed):
    """Return a clean salvaged resource, or None when anything is out of bounds."""
    if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not _ID.match(r["id"]):
        return None
    prov = r.get("provides")
    if not isinstance(prov, dict):
        return None
    clean = {}
    for k, v in list(prov.items())[:12]:
        if k not in allowed or not isinstance(v, list):
            return None
        req = [t for t in v if isinstance(t, str)]
        if any(t not in allowed for t in req):
            return None
        clean[k] = req[:8]
    if not clean:
        return None
    reqs = [t for t in (r.get("requires") or []) if isinstance(t, str)] if isinstance(r.get("requires"), list) else []
    if any(t not in allowed for t in reqs):
        return None
    names = r.get("names")
    nm = _str(r.get("name"), 160)
    names = {"en": _str(names.get("en"), 160), "ar": _str(names.get("ar"), 160)} if isinstance(names, dict) else {"en": nm or r["id"], "ar": nm or r["id"]}
    sv = r.get("salvage") if isinstance(r.get("salvage"), dict) else {}
    desc = r.get("desc")
    return {
        "id": r["id"], "name": nm or r["id"], "names": names, "category": _str(r.get("category"), 30) or "processing",
        "provides": clean, "requires": reqs[:8],
        "cost": round2(_num(r.get("cost"), 0, 1000, 0)), "leadDays": _intish(_num(r.get("leadDays"), 0, 365, 0)),
        "effortDays": _intish(_num(r.get("effortDays"), 0, 60, 0)), "confidence": round2(_num(r.get("confidence"), 0, 1, 0.5)),
        "status": "AVAILABLE", "salvaged": True, "synthetic": False, "indicative": True, "verified": False,
        "stock": int(_js_round(_num(r.get("stock"), 1, 100, 1))),
        "desc": {"en": _str(desc.get("en"), 600), "ar": _str(desc.get("ar"), 600)} if isinstance(desc, dict) else {"en": "", "ar": ""},
        "salvage": {"item": _str(sv.get("item"), 40), "mode": _str(sv.get("mode"), 20), "module": _str(sv.get("module"), 40),
                    "condition": _str(sv.get("condition"), 20), "hazard": sv.get("hazard") if sv.get("hazard") in HAZARDS else "low",
                    "skill": sv.get("skill") if sv.get("skill") in SKILLS else "medium",
                    "source": sv.get("source") if sv.get("source") in ("ai", "kit") else "library"},
    }


def merge_catalog(catalog, project):
    """The catalog a project is analysed with: catalog parts plus its own valid salvaged parts.
    Catalog ids always win, and at most 40 salvaged parts are read."""
    items = project.get("salvage") if isinstance(project, dict) else None
    if not isinstance(items, list) or not items:
        return catalog
    allowed, have, extra = tags_of(catalog), {r.get("id") for r in catalog}, []
    for r in items[:MAX_SALVAGE]:
        c = sanitize_resource(r, allowed)
        if c and c["id"] not in have:
            have.add(c["id"])
            extra.append(c)
    return catalog + extra if extra else catalog


def _cheapest(items):
    best = None
    for it in items:
        m, b = it["metrics"], (best["metrics"] if best else None)
        if best is None or m["cost"] < b["cost"] or (m["cost"] == b["cost"] and (m["days"] < b["days"] or (m["days"] == b["days"] and it["signature"] < best["signature"]))):
            best = it
    return best


def reference(project, catalog, owned=None, overrides=None, config=None, weights=None):
    """Step 1: the reference without salvaged parts (the current configuration when it is valid,
    otherwise the cheapest valid configuration from the catalog alone)."""
    t0 = now_ms()
    ctx0 = Context(catalog, overrides=overrides or {}, owned=owned or [])
    x0 = reconfigure(project, None, ctx0, mode="global", keep=KEEP, weights=weights)
    ref, kind = None, "none"
    if config:
        v = validate(project, config, ctx0.derive(skip_alternatives=True), None)
        if v["valid"]:
            ref, kind = {"config": config, "metrics": v["metrics"], "signature": config_signature(project, config)}, "current"
    if ref is None:
        c = _cheapest(x0["valid"])
        if c:
            ref, kind = {"config": c["config"], "metrics": c["metrics"], "signature": c["signature"]}, "cheapest"
    return {"kind": kind, "ref": ref, "validCount": x0["validCount"], "strategy": x0["strategy"], "ms": now_ms() - t0}


def _brief(c):
    m = c["metrics"]
    return {"config": c["config"], "signature": c["signature"], "cost": m["cost"], "days": m["days"], "coverage": m["coverage"], "confidence": m["confidence"],
            "lines": [{"rid": l["rid"], "qty": l["qty"], "unit": l["unit"], "total": l["total"], "lead": l["lead"], "effort": l["effort"], "aux": l["aux"],
                       "comps": list(l["comps"]), "auxTags": list(l["auxTags"])} for l in m["lines"]]}


def match(project, catalog, salvaged, scratch, owned=None, overrides=None, weights=None):
    """Step 2: run the engine with the salvaged parts and choose (see module docstring)."""
    t0 = now_ms()
    ids = {r["id"] for r in salvaged}
    stock = {r["id"]: max(1, int(r.get("stock") or 1)) for r in salvaged}
    ctx1 = Context(list(catalog) + list(salvaged), overrides=overrides or {}, owned=owned or [])
    x1 = reconfigure(project, None, ctx1, mode="global", keep=KEEP, weights=weights)
    vctx = ctx1.derive(skip_alternatives=True)
    cands, seen = [], set()

    def add(config, metrics, signature):
        if signature not in seen:
            seen.add(signature)
            cands.append({"config": config, "metrics": metrics, "signature": signature})

    for it in x1["valid"]:
        add(it["config"], it["metrics"], it["signature"])
    if scratch and scratch.get("ref"):
        v = validate(project, scratch["ref"]["config"], vctx, None)
        if v["valid"]:
            add(scratch["ref"]["config"], v["metrics"], scratch["ref"]["signature"])
    ok, stock_out = [], []
    for c in cands:
        over = [l for l in c["metrics"]["lines"] if l["rid"] in stock and l["qty"] > stock[l["rid"]]]
        if over:
            stock_out.append({"signature": c["signature"], "over": [{"rid": l["rid"], "need": l["qty"], "have": stock[l["rid"]]} for l in over]})
            continue
        a = c["config"].get("assign") or {}
        aux = c["config"].get("aux") or []
        c["used"] = [k["id"] for k in project["components"] if a.get(k["id"]) in ids]
        c["support"] = [x["res"] + ":" + x["tag"] for x in aux if x["res"] in ids]
        c["members"] = {a[k] for k in c["used"]} | {x["res"] for x in aux if x["res"] in ids}
        ok.append(c)
    ok.sort(key=lambda c: (c["metrics"]["cost"], -len(c["used"]), -len(c["support"]), c["metrics"]["days"], c["signature"]))
    best = ok[0] if ok else None
    circular = None
    if best:
        more = [c for c in ok if len(c["used"]) > len(best["used"])]
        more.sort(key=lambda c: (-len(c["used"]), c["metrics"]["cost"], c["metrics"]["days"], c["signature"]))
        circular = more[0] if more else None
    caps = {k["capability"] for k in project["components"]}
    modules = []
    for r in salvaged:
        assign = (best["config"].get("assign") or {}) if best else {}
        covers = [k["id"] for k in project["components"] if assign.get(k["id"]) == r["id"]] if best else []
        in_best = bool(best and r["id"] in best["members"])
        reason, delta = None, None
        if not in_best:
            users = [c for c in ok if r["id"] in c["members"]]
            if users:
                reason, delta = "costlier", round2(min(c["metrics"]["cost"] for c in users) - best["metrics"]["cost"])
            elif any(o["rid"] == r["id"] for s in stock_out for o in s["over"]):
                reason = "stock"
            elif any(k in caps for k in (r.get("provides") or {})):
                reason = "incompatible"
            else:
                reason = "not_needed"
        modules.append({"rid": r["id"], "used": in_best, "covers": covers, "support": bool(best and in_best and not covers), "reason": reason, "delta": delta})
    ref = scratch.get("ref") if scratch else None
    status = "INVALID" if not best else ("READY" if (best["used"] or best["support"]) else "NO_GAIN")
    savings = round2(ref["metrics"]["cost"] - best["metrics"]["cost"]) if best and ref else 0
    out = {
        "status": status, "enables": (not ref) and bool(best), "refKind": scratch["kind"] if scratch else "none",
        "ref": _brief(ref) if ref else None,
        "best": dict(_brief(best), used=best["used"], support=best["support"]) if best else None,
        "circular": dict(_brief(circular), used=circular["used"], support=circular["support"], extraCost=round2(circular["metrics"]["cost"] - best["metrics"]["cost"])) if circular else None,
        "savings": savings,
        "savingsPct": _js_round(10000 * savings / ref["metrics"]["cost"]) / 10000 if ref and ref["metrics"]["cost"] > 0 else 0,
        "daysSaved": (ref["metrics"]["days"] - best["metrics"]["days"]) if best and ref else 0,
        "reuse": len(best["used"]) / len(project["components"]) if best else 0,
        "modules": modules, "stockRejected": len(stock_out),
        "stats": {"scratchValid": scratch["validCount"] if scratch else 0, "salvageValid": x1["validCount"], "candidates": len(cands),
                  "strategy": x1["strategy"], "explored": x1["explored"], "ms": now_ms() - t0},
    }
    return out
