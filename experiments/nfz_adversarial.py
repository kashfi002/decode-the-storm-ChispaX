"""Adversarial NFZ tests. Path: run loader -> select_fleet -> validator -> real engine.
Drone position/battery/cargo and hazards are INJECTED (synthetic states, not natural play).
Usage: python3 nfz_adversarial.py --repo PATH"""
import argparse, json, sys, copy, math
from pathlib import Path
HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser(); ap.add_argument("--repo", required=True); a = ap.parse_args()
repo = Path(a.repo).resolve(); sys.path.insert(0, str(repo)); sys.dont_write_bytecode = True
import run
from skyfleet.engine import SimulationEngine
from skyfleet.validator import validate_fleet_draft

BASE = json.loads((repo / "scenarios/pub_01_valley_ops.json").read_text())

def zone(x, y, r, start=0, end=239):
    return dict(id=f"Z{x}_{y}", x=x, y=y, radius=r, warn_tick=0, start_tick=start, end_tick=end)

def scenario():
    s = copy.deepcopy(BASE)
    s["storms"] = []; s["no_fly_zones"] = []; s["hub_blackouts"] = []
    s["wind_schedule"] = [dict(s["wind_schedule"][0], tick=0, vx=0.0, vy=0.0)]
    return s

def play(bot, filt, case, ticks=40):
    cls, _, mod, _ = run._load_controller_class(HERE / bot, sandboxed=True, suppress_output=True)
    if filt:
        cls.NFZ_FILTER = filt
    s = scenario()
    hub = s["hubs"][0]; hx, hy = hub["x"], hub["y"]
    ux = 1 if hx < 500 else -1          # test drone starts 200 units toward map centre
    start = (hx + ux * 200, hy)
    mid = (hx + ux * 100, hy)
    zones, batt, wind = case(start, mid, ux)
    s["no_fly_zones"] = zones
    s["wind_schedule"][0].update(vx=wind[0], vy=wind[1])
    meta = SimulationEngine(s, record_replay=False)
    cfg = meta.get_init_config()
    draft = cls(cfg).select_fleet(cfg)
    import inspect
    n = len(inspect.signature(validate_fleet_draft).parameters)
    args = [draft, cfg["fleet_budget"], cfg["max_fleet_size"], [h["id"] for h in cfg["hubs"]]][:n]
    norm, errs = validate_fleet_draft(*args)
    assert not errs, errs
    eng = SimulationEngine(s, record_replay=False, fleet_draft=norm)
    ctrl = cls(eng.get_init_config())
    d = eng.drones[0]
    d.update(x=float(start[0]), y=float(start[1]), battery=min(batt, d["max_battery"]))
    did = d["id"]
    oid = None
    if case in CARGO:
        ttl = CARGO[case]
        o = next(o for o in eng._all_orders if o["spawn_tick"] == 0 and o["weight"] <= d["max_payload"])
        ux = 1 if hx < 500 else -1
        o.update(x=start[0] + ux * 150, y=start[1], status="LOADED", assigned_drone=did,
                 expire_tick=ttl, deadline_tick=ttl, first_loaded_tick=0)
        oid = o["id"]
        d.update(cargo=[o["id"]], payload_weight=o["weight"])
    labels = []
    for _ in range(ticks):
        obs = eng.get_observation()
        acts = ctrl.decide(obs)
        labels += [x.get("debug_label") for x in acts if x["drone_id"] == did]
        eng.step(acts)
        if d["crashed"]:
            break
    hits = sum(e["type"] == "NFZ_VIOLATION" and e.get("drone_id") == did for e in eng.events)
    seen = []
    for l in labels:
        if l not in seen:
            seen.append(l)
    return dict(hits=hits, crash=int(d["crashed"]), batt=round(d["battery"], 1),
                delivered=sum(o["status"] == "DELIVERED" for o in eng._all_orders if CARGO.get(case) and o["id"] == oid),
                invalid=eng.invalid_actions, labels=",".join(map(str, seen[:4])))

# each case -> (zones, battery, wind); battery < 40 makes the controller head to charge
CASES = {
    "A1 block, detour exists":   lambda s, m, u: ([zone(*m, 40)], 35, (0, 0)),
    "A2 huge wall":              lambda s, m, u: ([zone(*m, 90)], 35, (0, 0)),
    "A3 temporary (8 ticks)":    lambda s, m, u: ([zone(*m, 60, 0, 8)], 35, (0, 0)),
    "B1 inside":                 lambda s, m, u: ([zone(s[0], s[1], 60)], 35, (0, 0)),
    "B2 overlap inside":         lambda s, m, u: ([zone(s[0], s[1], 60), zone(s[0] - u * 40, s[1], 60)], 35, (0, 0)),
    "B3 inside, side wind":      lambda s, m, u: ([zone(s[0], s[1], 60)], 35, (0, 6)),
    "C1 ends this tick":         lambda s, m, u: ([zone(s[0] - u * 40, s[1], 30, 0, 0)], 35, (0, 0)),
    "C2 starts next tick":       lambda s, m, u: ([zone(*m, 60, 1, 30)], 35, (0, 0)),
    "D1 low batt + block":       lambda s, m, u: ([zone(*m, 60)], 14, (0, 0)),
    "D2 wind + block":           lambda s, m, u: ([zone(*m, 50)], 35, (-5, 5)),
}
# loaded-delivery cases: full battery, target 250 units beyond the start; value = expire tick
CARGO = {}
def cargo(name, fn, ttl=200):
    CASES[name] = fn
    CARGO[fn] = ttl
cargo("E1 cargo, block",        lambda s, m, u: ([zone(s[0] + u * 75, s[1], 35)], 999, (0, 0)))
cargo("E2 cargo, tight expiry", lambda s, m, u: ([zone(s[0] + u * 75, s[1], 35)], 999, (0, 0)), 8)
cargo("E3 cargo, inside",       lambda s, m, u: ([zone(s[0] + u * 20, s[1], 60)], 999, (0, 0)))
cargo("E4 cargo, overlap",      lambda s, m, u: ([zone(s[0], s[1], 60), zone(s[0] + u * 50, s[1], 60)], 999, (0, 0)))
cargo("E5 cargo, ends tick 5",  lambda s, m, u: ([zone(s[0] + u * 75, s[1], 35, 0, 5)], 999, (0, 0)))
cargo("E6 cargo, starts t=2",   lambda s, m, u: ([zone(s[0] + u * 75, s[1], 45, 2, 60)], 999, (0, 0)))
cargo("E7 cargo, storm+block",  lambda s, m, u: ([zone(s[0] + u * 75, s[1], 35)], 999, (4, 4)))
out = {}
for name, case in CASES.items():
    for label, bot, filt in (("v1", "candidate_nfz.py", None), ("strict", "candidate_nfz_v2.py", "strict"),
                             ("detour", "candidate_nfz_v2.py", "detour"), ("full", "candidate_nfz_v2.py", "full")):
        r = play(bot, filt, case)
        out[f"{name} | {label}"] = r
        print(f"{name:<26}{label:<8}hits={r['hits']:<3}crash={r['crash']} batt={r['batt']:<7}deliv={r['delivered']} inv={r['invalid']} {r['labels']}")
(HERE / "nfz_adversarial_results.json").write_text(json.dumps(out, indent=1))
