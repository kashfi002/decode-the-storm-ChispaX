"""E2 vs v2 vs v3: existing adversarial suite + warning-activation grid + SCOUT escape.
Usage: python3 v3_tests.py --repo PATH"""
import inspect, json, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
exec((HERE / "nfz_adversarial.py").read_text().split("out = {}\nfor name, case")[0])

def play(bot, start_after, loaded, wind, batt, ttl, warn=0, dclass=None, case=None, ticks=40):
    cls, _, _, _ = run._load_controller_class(HERE / bot, sandboxed=True, suppress_output=True)
    if bot == "e2_bot.py":
        import harness
        for k, v in dict(harness.E2, RESERVE=8.0).items():
            setattr(cls, k, v)
    s = scenario(); h = s["hubs"][0]; u = 1 if h["x"] < 500 else -1
    start, mid = (h["x"] + u * 200, h["y"]), (h["x"] + u * 100, h["y"])
    if case:
        s["no_fly_zones"], batt, wind = CASES[case](start, mid, u)
    else:
        cx = start[0] + u * 75 if loaded else mid[0]
        z = zone(cx, start[1], 45, start_after, 60); z["warn_tick"] = warn
        s["no_fly_zones"] = [z]
    s["wind_schedule"][0].update(vx=wind[0], vy=wind[1])
    cfg = SimulationEngine(s, record_replay=False).get_init_config()
    draft = cls(cfg).select_fleet(cfg)
    if dclass:
        draft = [dict(draft[0], drone_class=dclass)]
    args = [draft, cfg["fleet_budget"], cfg["max_fleet_size"], [x["id"] for x in cfg["hubs"]]]
    norm, errs = validate_fleet_draft(*args[:len(inspect.signature(validate_fleet_draft).parameters)])
    assert not errs, errs
    eng = SimulationEngine(s, record_replay=False, fleet_draft=norm)
    ctrl = cls(eng.get_init_config()); d = eng.drones[0]
    d.update(x=float(start[0]), y=float(start[1]), battery=min(batt, d["max_battery"]))
    oid = None
    if loaded or (case and CASES[case] in CARGO):
        if case:
            ttl = CARGO[CASES[case]]
        fits = [o for o in eng._all_orders if o["spawn_tick"] == 0 and o["weight"] <= d["max_payload"]]
        o = (max if loaded == "heavy" else min)(fits, key=lambda o: o["weight"]) if loaded else fits[0]
        o.update(x=start[0] + u * 150, y=start[1], status="LOADED", assigned_drone=d["id"],
                 expire_tick=ttl, deadline_tick=ttl, first_loaded_tick=0)
        oid = o["id"]; d.update(cargo=[oid], payload_weight=o["weight"])
    t0 = time.process_time()
    for _ in range(ticks):
        eng.step(ctrl.decide(eng.get_observation()))
        if d["crashed"]:
            break
    hits = sum(e["type"] == "NFZ_VIOLATION" and e.get("drone_id") == d["id"] for e in eng.events)
    return dict(hits=hits, crash=int(d["crashed"]), invalid=eng.invalid_actions,
                deliv=sum(o["id"] == oid and o["status"] == "DELIVERED" for o in eng._all_orders),
                cpu=time.process_time() - t0)

BOTS = (("E2", "e2_bot.py"), ("v2", "candidate_nfz_v2.py"), ("v3", "candidate_nfz_v3.py"))
out = {}
def group(title, rows):
    tot = {b: dict(hits=0, crash=0, deliv=0, invalid=0) for b, _ in BOTS}
    print(f"\n== {title} (hits/crash/delivered per bot: E2 | v2 | v3)")
    for name, kw in rows:
        line = []
        for b, f in BOTS:
            r = play(f, **kw); out[f"{name}|{b}"] = r
            for k in tot[b]:
                tot[b][k] += r[k]
            line.append(f"{r['hits']}/{r['crash']}/{r['deliv']}")
        print(f"{name:<44}" + " | ".join(line))
    print("TOTAL", tot)

blank = dict(start_after=0, loaded=None, wind=(0, 0), batt=999, ttl=200)
group("existing adversarial", [(n, dict(blank, case=n)) for n in CASES])
group("warning grid", [(f"t={t} {l or 'empty'} wind={w} batt={b} ttl={x}",
                        dict(start_after=t, loaded=l, wind=w, batt=b, ttl=x))
      for t in (1, 2, 3, 5) for l in (None, "light", "heavy") for w in ((0, 0), (4, 4), (-5, 5))
      for b, x in (((35, 200),) if l is None else ((999, 200), (45, 200), (999, 10)))])
group("no warning lead (warn=start)", [(f"t={t} light", dict(blank, start_after=t, warn=t, loaded="light"))
                                       for t in (1, 2, 3, 5)])
group("SCOUT inside/low battery", [(f"SCOUT {n}", dict(blank, case=n, dclass="SCOUT"))
      for n in ("B1 inside", "B2 overlap inside", "B3 inside, side wind", "D1 low batt + block")])
(HERE / "results" / "v3_tests.json").write_text(json.dumps(out, indent=1))
