#!/usr/bin/env python3
"""python phase2a3.py --repo PATH   (writes phase2a3_results.json; the repo is only read)"""
import argparse, json, sys, tempfile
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
from skyfleet.engine import SimulationEngine

base = dict(harness.E2, RESERVE=8.0)
CONFIGS = {
    "E2": ("e2_bot", base),
    "margin": ("candidate_margin", base),
    "A guard_off": ("candidate_guardplan", dict(base, GUARD_PLAN=False)),
    "B guard_on": ("candidate_guardplan", dict(base, GUARD_PLAN=True)),
    "C fix": ("candidate_fix", base),
}
tmp = tempfile.TemporaryDirectory()
public = sorted((repo / "scenarios").glob("*.json"))
stress = []
for p in public:
    for name, v in harness.variants(json.loads(p.read_text())):
        q = Path(tmp.name) / f"{p.stem}__{name}.json"
        q.write_text(json.dumps(v))
        stress.append(q)

out = {}
for group, maps in (("PUBLIC", public), ("SYNTHETIC (not private maps)", stress)):
    print("\n==", group)
    for label, (bot, flags) in CONFIGS.items():
        rows = {p.stem: harness.run_one(run, K / f"{bot}.py", flags, p) for p in maps}
        s = harness.summary(rows)
        for key in ("deliv", "sla", "eff"):
            s[key] = round(sum(r[key] for r in rows.values()), 2)
        out[f"{group} | {label}"] = dict(summary=s, maps=rows)
        print(f"{label:<12}", s, [r["score"] for r in rows.values()] if group == "PUBLIC" else "")

print("\n== Determinism (public, timing ignored)")
for label, (bot, flags) in CONFIGS.items():
    same = all(
        harness.run_one(run, K / f"{bot}.py", flags, p)[k] == v
        for p in public
        for k, v in out[f"PUBLIC | {label}"]["maps"][p.stem].items()
        if k not in ("cpu_s", "max_tick_ms"))
    print(f"{label:<12}", "same" if same else "DIFFERENT")

# Direct engine loop: NFZ contacts (predicted by the controller's one-tick model) and unseen cargo.
target = [q for q in stress if q.stem == "pub_04_frontier_relay__T2-heavy"]
for label in ("E2", "B guard_on", "C fix"):
    bot, flags = CONFIGS[label]
    events, unseen = [], 0
    for path in public + stress:
        cls, _, mod, _ = run._load_controller_class(K / f"{bot}.py", sandboxed=True, suppress_output=True)
        for key, value in flags.items():
            setattr(cls, key, value)
        sc = json.loads(path.read_text())
        eng = SimulationEngine(sc, record_replay=False)
        ctl = cls(eng.get_init_config())
        for tick in range(sc.get("max_ticks", 240)):
            obs = eng.get_observation()
            ids = {o["id"] for o in obs["orders"]}
            unseen += sum(bool(d["cargo"]) and d["cargo"][0] not in ids
                          for d in obs["drones"] if not d["crashed"])
            acts = ctl.decide(obs)
            if path in target:
                world = mod.World(obs, ctl.blackouts)
                drones = {d["id"]: d for d in obs["drones"]}
                for a in acts:
                    if a["type"] != "MOVE":
                        continue
                    d = drones[a["drone_id"]]
                    spec = mod.DRONE_SPECS[d["drone_class"]]
                    go = lambda x, y: mod.step_move(
                        d["x"], d["y"], d["payload_weight"], spec["max_speed"], spec["base_drain"],
                        x, y, world.wind(0), world.storms(0), world.nfzs(0))
                    if go(a["x"], a["y"])[3]:
                        events.append(dict(
                            tick=tick, drone=d["id"], label=a.get("debug_label"), x=d["x"], y=d["y"],
                            battery=d["battery"], cargo=list(d["cargo"]), to=(a["x"], a["y"]),
                            active_nfz=world.nfzs(0),
                            hubs_reachable_this_tick_without_hit=[
                                h["id"] for h in world.hubs if not go(h["x"], h["y"])[3]]))
            eng.step(acts)
    out[f"trace | {label}"] = dict(nfz_events=events, unseen_cargo_drone_ticks=unseen)
    print(f"\n== {label}: unseen-cargo drone-ticks = {unseen}; NFZ events on pub_04 T2-heavy:")
    for e in events:
        print(" ", e)

(K / "phase2a3_results.json").write_text(json.dumps(out, indent=1))
