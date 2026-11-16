"""The Python engine must reproduce the web client's engine exactly (states, resolutions and search results)."""
import json
from pathlib import Path

import pytest

from app.fgar.engine import Context, analyze, build_graph, clone_analysis, compare_states, propagate, reconfigure

FIX = json.loads((Path(__file__).parent / "fixtures" / "js_reference.json").read_text("utf-8"))


def states(S):
    return {k: [v["state"], v.get("res")] for k, v in S.items()}


@pytest.mark.parametrize("case", FIX["cases"], ids=lambda c: c["name"])
def test_same_results_as_web_engine(case):
    ctx = Context(case["catalog"], owned=case["owned"])
    g = build_graph(case["project"], case["config"], ctx)
    A = analyze(g, ctx)
    assert states(A["states"]) == case["initial"]
    for ev in case["events"]:
        ctx2 = Context(case["catalog"], owned=case["owned"], overrides={c["res"]: c["to"] for c in ev["changes"]})
        A2 = clone_analysis(A)
        r = propagate(g, A2, [{"res": c["res"], "from": ctx.status_of(c["res"]), "to": c["to"]} for c in ev["changes"]], ctx2)
        assert states(A2["states"]) == ev["states"]
        assert r["evaluated"] == ev["evaluated"] and len(r["changed"]) == ev["changed"]
        assert compare_states(A2["states"], analyze(g, ctx2)["states"]) == []
        if "rc" in ev:
            rc = reconfigure(case["project"], case["config"], ctx2, mode="adaptive", analysis=A2)
            assert (rc["validCount"], rc["rejectedCount"], rc["strategy"]) == (ev["rc"]["validCount"], ev["rc"]["rejectedCount"], ev["rc"]["strategy"])
            assert (rc["valid"][0]["signature"] if rc["valid"] else None) == ev["rc"]["top"]
            if ev["rc"]["topScore"] is not None:
                assert abs(rc["valid"][0]["score"] - ev["rc"]["topScore"]) < 1e-12


def test_cycles_match_networkx():
    nx = pytest.importorskip("networkx")
    for case in FIX["cases"]:
        g = build_graph(case["project"], case["config"], Context(case["catalog"], owned=case["owned"]))
        G = nx.DiGraph()
        G.add_nodes_from(g.nodes)
        G.add_edges_from((e["from"], e["to"]) for e in g.edges)
        ours = sorted(sorted(c) for c in g.cycles)
        theirs = sorted(sorted(c) for c in nx.strongly_connected_components(G) if len(c) > 1)
        assert ours == theirs
