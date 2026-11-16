"""Measure incremental propagation against full recomputation on synthetic graphs.
Every number printed is measured on the machine that runs this script."""
import json
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.fgar.engine import Context, analyze, build_graph, clone_analysis, compare_states, propagate  # noqa: E402

instances = json.loads((Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "bench_instances.json").read_text("utf-8"))
print(f"{'functions':>9} {'nodes':>6} {'edges':>6} {'inc evals':>9} {'full evals':>10} {'inc ms':>8} {'full ms':>8} {'speed-up':>8} {'identical':>9}")
for item in instances:
    ctx = Context(item["catalog"])
    g = build_graph(item["project"], item["config"], ctx)
    base = analyze(g, ctx)
    rnd = random.Random(7 + item["functions"])
    inc_t, full_t, inc_e, same, trials = [], [], [], 0, 15
    for _ in range(trials):
        rid = g.member_ids[rnd.randrange(len(g.member_ids))]
        ctx.set_status(rid, "UNAVAILABLE")
        A = clone_analysis(base)
        t0 = time.perf_counter()
        r = propagate(g, A, [{"res": rid, "from": "AVAILABLE", "to": "UNAVAILABLE"}], ctx)
        t1 = time.perf_counter()
        full = analyze(g, ctx)
        t2 = time.perf_counter()
        inc_t.append((t1 - t0) * 1000)
        full_t.append((t2 - t1) * 1000)
        inc_e.append(r["evaluated"])
        same += 0 if compare_states(A["states"], full["states"]) else 1
        ctx.set_status(rid, "AVAILABLE")
    mi, mf = statistics.median(inc_t), statistics.median(full_t)
    print(f"{item['functions']:>9} {len(g.nodes):>6} {len(g.edges):>6} {statistics.mean(inc_e):>9.1f} {base['evaluated']:>10} {mi:>8.3f} {mf:>8.3f} {mf / max(mi, 1e-9):>7.1f}x {same:>4}/{trials}")
