#!/usr/bin/env python3
"""python reproduce.py --repo PATH_TO_STARTER_REPO
Step 1 reproduces recorded E2. Step 2 compares the two candidates. The repo is only read."""
import argparse, hashlib, json, sys
from pathlib import Path
import harness

K = Path(__file__).resolve().parent
ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--repo", required=True)
repo = Path(ap.parse_args().repo).resolve()
if not (repo / "run.py").is_file():
    sys.exit(f"run.py not found in {repo}")
sys.dont_write_bytecode = True
sys.path.insert(0, str(repo))
import run

def hashes():
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in repo.rglob("*")
            if p.is_file() and ".git" not in p.parts and "__pycache__" not in p.parts}

before = hashes()
maps = sorted((repo / "scenarios").glob("*.json"))
recorded = json.loads((K / "results/main.json").read_text())["E2"]["maps"]
print("Python", sys.version.split()[0])
for name in ("e2_bot", "candidate_margin", "candidate_guardplan"):
    rows = {p.stem: harness.run_one(run, K / f"{name}.py", dict(harness.E2, RESERVE=8.0), p) for p in maps}
    print(name, [r["score"] for r in rows.values()], harness.summary(rows))
    if name == "e2_bot":
        diff = [(m, k, v, rows.get(m, {}).get(k)) for m, r in recorded.items() for k, v in r.items()
                if k not in ("cpu_s", "max_tick_ms") and rows.get(m, {}).get(k) != v]
        print("  E2 differences from record:", len(diff), diff[:8])
print("Repository unchanged:", before == hashes())
