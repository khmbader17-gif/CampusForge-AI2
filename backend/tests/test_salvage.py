"""Salvage Matcher (reverse FGAR): Python against the JavaScript reference, invariants, safety and the server check."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import SessionLocal, User, hash_password
from app.fgar.engine import Context, validate
from app.fgar.salvage import match, merge_catalog, reference, sanitize_resource, tags_of
from app.main import app

FIX = json.loads((Path(__file__).parent / "fixtures" / "js_salvage_reference.json").read_text(encoding="utf-8"))
CATALOG, PROJECTS = FIX["catalog"], {p["id"]: p for p in FIX["projects"]}
H = {"X-Requested-With": "CampusForge"}
_scratch = {}


def scratch(pid):
    if pid not in _scratch:
        _scratch[pid] = reference(PROJECTS[pid], CATALOG)
    return _scratch[pid]


def run(case):
    return match(PROJECTS[case["project"]], CATALOG, case["salvaged"], scratch(case["project"]))


def close(a, b):
    return abs(a - b) < 1e-9


@pytest.mark.parametrize("case", FIX["cases"], ids=[c["name"] for c in FIX["cases"]])
def test_python_matches_javascript(case):
    py, js = run(case), case["out"]
    for k in ("status", "enables", "refKind", "daysSaved", "stockRejected"):
        assert py[k] == js[k], k
    for k in ("savings", "savingsPct", "reuse"):
        assert close(py[k], js[k]), k
    for k in ("ref", "best", "circular"):
        assert (py[k] is None) == (js[k] is None), k
        if js[k]:
            assert py[k]["signature"] == js[k]["signature"] and close(py[k]["cost"], js[k]["cost"]) and py[k]["days"] == js[k]["days"], k
    assert py["best"] is None or (py["best"]["used"] == js["best"]["used"] and py["best"]["support"] == js["best"]["support"])
    assert py["circular"] is None or (py["circular"]["used"] == js["circular"]["used"] and close(py["circular"]["extraCost"], js["circular"]["extraCost"]))
    assert len(py["modules"]) == len(js["modules"])
    for a, b in zip(py["modules"], js["modules"]):
        assert (a["rid"], a["used"], a["covers"], a["support"], a["reason"]) == (b["rid"], b["used"], b["covers"], b["support"], b["reason"])
        assert (a["delta"] is None) == (b["delta"] is None) and (a["delta"] is None or close(a["delta"], b["delta"]))
    for k in ("scratchValid", "salvageValid", "candidates", "strategy"):
        assert py["stats"][k] == js["stats"][k], k


def test_invariants_on_every_case():
    for case in FIX["cases"]:
        out, p, sv = run(case), PROJECTS[case["project"]], case["salvaged"]
        assert out["savings"] >= 0, case["name"]
        if out["best"]:
            ctx = Context(CATALOG + sv).derive(skip_alternatives=True)
            assert validate(p, out["best"]["config"], ctx)["valid"], case["name"]
            stock = {r["id"]: r["stock"] for r in sv}
            assert all(l["qty"] <= stock[l["rid"]] for l in out["best"]["lines"] if l["rid"] in stock), case["name"]
            if out["status"] == "READY":
                assert out["best"]["used"] or out["best"]["support"]
        if out["circular"]:
            assert len(out["circular"]["used"]) > len(out["best"]["used"]) and out["circular"]["extraCost"] >= 0


def test_stock_limits_are_enforced():
    case = next(c for c in FIX["cases"] if c["out"]["stockRejected"] > 0)
    out = run(case)
    assert out["stockRejected"] > 0 and any(m["reason"] == "stock" for m in out["modules"])


def test_library_resources_survive_the_sanitiser():
    allowed = tags_of(CATALOG)
    for case in FIX["cases"]:
        for r in case["salvaged"]:
            c = sanitize_resource(r, allowed)
            assert c and c["provides"] == r["provides"] and close(c["cost"], r["cost"]) and close(c["confidence"], r["confidence"]) and c["stock"] == r["stock"]


def test_sanitiser_rejects_what_the_catalog_does_not_define():
    allowed = tags_of(CATALOG)
    base = {"id": "S-TEST-1", "provides": {"local_display": []}, "requires": ["linux_host"]}
    assert sanitize_resource(base, allowed)["provides"] == {"local_display": []}
    assert sanitize_resource(dict(base, id="R-ESP32"), allowed) is None                       # not a salvage id
    assert sanitize_resource(dict(base, provides={"teleport": []}), allowed) is None          # unknown capability
    assert sanitize_resource(dict(base, provides={"mcu": ["warp_core"]}), allowed) is None    # unknown interface
    assert sanitize_resource(dict(base, requires=["nope"]), allowed) is None
    assert sanitize_resource(dict(base, provides={}), allowed) is None
    c = sanitize_resource(dict(base, cost=-5, confidence=7, stock=500, leadDays="x", status="UNAVAILABLE"), allowed)
    assert (c["cost"], c["confidence"], c["stock"], c["leadDays"], c["status"]) == (0, 1, 100, 0, "AVAILABLE")


def test_merge_catalog_keeps_catalog_ids_and_limits_size():
    good = FIX["cases"][0]["salvaged"][0]
    p = {"salvage": [dict(good, id="R-ESP32"), good, dict(good), {"id": "S-BAD", "provides": {"teleport": []}}]}
    merged = merge_catalog(CATALOG, p)
    assert len(merged) == len(CATALOG) + 1 and merged[-1]["id"] == good["id"]
    many = {"salvage": [dict(good, id="S-MANY-%d" % i) for i in range(60)]}
    assert len(merge_catalog(CATALOG, many)) == len(CATALOG) + 40
    assert merge_catalog(CATALOG, {}) is CATALOG


def project_from(case_name):
    case = next(c for c in FIX["cases"] if c["name"] == case_name)
    out, tpl = run(case), PROJECTS[case["project"]]
    p = {k: v for k, v in tpl.items() if k not in ("baseline", "owned")}
    p.update(id="u-salvage", sample=False, owned=[], salvage=case["salvaged"],
             original={"config": out["best"]["config"], "overrides": {}}, current={"config": out["best"]["config"], "overrides": {}})
    return p, out


def test_server_check_reads_embedded_salvaged_parts():
    p, out = project_from("laptop:whole:v0:p-park")
    assert out["status"] == "READY" and out["savings"] > 0
    stripped = dict(p, salvage=[])
    tampered = dict(p, salvage=[dict(r, provides={"teleport": []}) for r in p["salvage"]])
    with TestClient(app) as c:
        # a student with the whole platform open (new sign-ups only send ideas until an administrator opens it)
        with SessionLocal() as db:
            if not db.scalar(select(User).where(User.email == "salvage@uni.edu")):
                db.add(User(email="salvage@uni.edu", name="Salvage", password_hash=hash_password("salvage pass 1"), role="student", status="active"))
                db.commit()
        r = c.post("/api/auth/login", json={"email": "salvage@uni.edu", "password": "salvage pass 1"}, headers=H)
        assert r.status_code == 200
        sid = c.get("/api/me").json()["id"]
        sub = {"projects": {"a": {"submittedAt": 1, "project": p}, "b": {"submittedAt": 1, "project": stripped}, "c": {"submittedAt": 1, "project": tampered}}}
        assert c.put("/api/store/doc?path=submissions/%s" % sid, json={"data": sub}, headers=H).status_code == 200
        checks = {k: v["serverCheck"] for k, v in c.get("/api/store/doc?path=submissions/%s" % sid).json()["data"]["projects"].items()}
        assert checks["a"]["valid"] is True and close(checks["a"]["cost"], out["best"]["cost"])
        assert checks["b"]["valid"] is False and "V1" in checks["b"]["violations"]
        assert checks["c"]["valid"] is False
        r = c.post("/api/engine/analyze", json={"project": p}, headers=H)
        assert r.status_code == 200 and r.json()["summary"]["unresolved"] == 0
