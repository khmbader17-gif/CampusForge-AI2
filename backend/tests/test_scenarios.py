"""The ten required scenarios, checked against hand-written expectations (shared with the web client's suite)."""
import json
from pathlib import Path

import pytest

from app.fgar.engine import Context, analyze, build_graph, compare_states, propagate, reconfigure, validate

FIX = json.loads((Path(__file__).parent / "fixtures" / "js_reference.json").read_text("utf-8"))


def gap_sets(project, S):
    unresolved, at_risk = [], []
    for f in project["functions"]:
        s = S.get("F:" + f["id"])
        if s and s["state"] == "AT_RISK":
            at_risk.append(f["id"])
        elif s and s["state"] != "FULL":
            unresolved.append(f["id"])
    return sorted(unresolved), sorted(at_risk)


@pytest.mark.parametrize("sc", FIX["scenarios"], ids=lambda s: s["id"])
def test_scenario(sc):
    project, config = sc["project"], sc["config"]
    ctx = Context(sc["catalog"])
    g = build_graph(project, config, ctx)
    A = analyze(g, ctx)
    for si, step in enumerate(sc["steps"] or [None]):
        exp = sc["expect"][si] if si < len(sc["expect"]) else {}
        if step:
            changes = [{"res": c["res"], "from": ctx.status_of(c["res"]), "to": c["to"]} for c in step]
            for c in changes:
                ctx.set_status(c["res"], c["to"])
            prop = propagate(g, A, changes, ctx)
            assert compare_states(A["states"], analyze(g, ctx)["states"]) == []
            assert len(set(prop["examined"])) == len(prop["examined"])
            if exp.get("stopsAt"):
                assert any(a["kind"] == "stable" and a["node"] == exp["stopsAt"] for a in prop["audit"])
        S = A["states"]
        unresolved, at_risk = gap_sets(project, S)
        if "unresolved" in exp:
            assert unresolved == sorted(exp["unresolved"])
        if "atRisk" in exp:
            assert at_risk == sorted(exp["atRisk"])
        for k, want in (exp.get("states") or {}).items():
            got = S[k]["state"] + "/" + str(S[k]["res"]) if "/" in want else S[k]["state"]
            assert got == want, (k, got, want)
        if exp.get("alt"):
            alt = next((a for a in S[exp["alt"]["node"]].get("alts") or [] if a["id"] == exp["alt"]["id"]), None)
            assert alt and alt["cls"] == exp["alt"]["cls"]
        if exp.get("cycle"):
            assert any(all(x in c for x in exp["cycle"]) for c in g.cycles)
        if exp.get("coverage"):
            assert abs(S[exp["coverage"]["node"]]["coverage"] - exp["coverage"]["value"]) < 1e-9
        if exp.get("baselineInvalid"):
            v = validate(project, config, ctx, config)
            assert not v["valid"] and any(x["code"] == exp["baselineInvalid"] for x in v["violations"])
        if exp.get("reconfig"):
            er = exp["reconfig"]
            rc = reconfigure(project, config, ctx, mode="adaptive", analysis=A)
            if "minValid" in er:
                assert rc["validCount"] >= er["minValid"]
            if "maxValid" in er:
                assert rc["validCount"] <= er["maxValid"]
            if "top" in er:
                assert all(rc["valid"][0]["config"]["assign"].get(k) == v for k, v in er["top"].items())
            if "rejectedHas" in er:
                assert rc["rejectionStats"].get(er["rejectedHas"], 0) > 0
            if "unresolvedComp" in er:
                assert any(u["comp"] == er["unresolvedComp"] for u in rc["unresolved"])
            assert all(v["valid"] and v["metrics"]["cost"] <= project["budget"] + 1e-9 and v["metrics"]["days"] <= project["deadlineDays"] for v in rc["valid"])
