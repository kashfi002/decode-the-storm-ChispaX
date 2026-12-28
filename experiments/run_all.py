"""Compare controllers on 4 public maps + 20 synthetic variants via harness.run_one.
Usage: python3 run_all.py --repo PATH [--json out.json]"""
import argparse, json, sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import harness
ap = argparse.ArgumentParser(); ap.add_argument("--repo", required=True); ap.add_argument("--json", default="comparison.json")
a = ap.parse_args()
repo = Path(a.repo).resolve(); sys.path.insert(0, str(repo)); sys.dont_write_bytecode = True
import run
public = sorted((repo / "scenarios").glob("*.json"))
tmp = tempfile.TemporaryDirectory(); stress = []
for p in public:
    for name, v in harness.variants(json.loads(p.read_text())):
        q = Path(tmp.name) / f"{p.stem}__{name}.json"; q.write_text(json.dumps(v)); stress.append(q)
bots = {"E2": ("e2_bot.py", {}), "GuardPlan": ("candidate_guardplan.py", {}), "NFZ_v1": ("candidate_nfz.py", {}),
        "v2_strict": ("candidate_nfz_v2.py", {"NFZ_FILTER": "strict"}),
        "v2_detour": ("candidate_nfz_v2.py", {"NFZ_FILTER": "detour"}),
        "v2_full": ("candidate_nfz_v2.py", {"NFZ_FILTER": "full"}),
        "v3": ("candidate_nfz_v3.py", {"NFZ_FILTER": "full"})}
out = {}
for label, (f, extra) in bots.items():
    flags = dict(harness.E2, RESERVE=8.0, **extra)
    out[label] = {}
    for group, maps in (("public", public), ("stress", stress)):
        rows = {p.stem: harness.run_one(run, HERE / f, flags, p) for p in maps}
        out[label][group] = dict(maps=rows, summary=harness.summary(rows))
        print(label, group, out[label][group]["summary"], flush=True)
    Path(a.json).write_text(json.dumps(out, indent=1))
print("\nper-map public")
for label, d in out.items():
    for m, r in d["public"]["maps"].items():
        print(label, m, {k: r[k] for k in ("score","value","sla","eff","safety","early","deliv","crash","invalid","nfz","cpu_s")})
