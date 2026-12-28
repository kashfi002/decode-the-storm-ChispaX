"""Security check, determinism, cargo-observability assertion (4 public + 20 synthetic).
Usage: python3 checks.py --repo PATH"""
import argparse, json, sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import harness
ap = argparse.ArgumentParser(); ap.add_argument("--repo", required=True); a = ap.parse_args()
repo = Path(a.repo).resolve(); sys.path.insert(0, str(repo)); sys.dont_write_bytecode = True
import run
from skyfleet.security import validate_bot_source
bot = HERE / "candidate_nfz_v3.py"
print("python", sys.version.split()[0], "| security:", validate_bot_source(bot.read_text()))
maps = []
tmp = tempfile.TemporaryDirectory()
for p in sorted((repo / "scenarios").glob("*.json")):
    maps.append(p)
    for n, v in harness.variants(json.loads(p.read_text())):
        q = Path(tmp.name) / f"{p.stem}__{n}.json"; q.write_text(json.dumps(v)); maps.append(q)
loaded = missing = 0; diff = []
for p in maps:
    res = []
    for _ in range(2):
        cls, _, mod, ms = run._load_controller_class(bot, sandboxed=True, suppress_output=True)
        orig = cls.decide
        def decide(self, state, orig=orig):
            global loaded, missing
            ids = {o["id"] for o in state["orders"]}
            for d in state["drones"]:
                for c in d["cargo"]:
                    loaded += 1; missing += c not in ids
            return orig(self, state)
        cls.decide = decide
        r = run._run_single_scenario(cls, p, record_replay=False, bot_mod=mod, load_cpu_ms=ms, suppress_output=True)
        res.append((r["score"]["total_score"], r["score"]["stats"]))
    if res[0] != res[1]:
        diff.append(p.stem)
print(f"maps={len(maps)} cargo_observations={loaded} missing_from_orders={missing} nondeterministic={diff}")
