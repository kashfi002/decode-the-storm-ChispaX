"""Bounded beam search for an escape in B1-B3/D1, replayed in the real engine.
Usage: python3 escape_search.py --repo PATH"""
import math, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
exec((HERE / "nfz_adversarial.py").read_text().split("out = {}\nfor name, case")[0])
from skyfleet.helpers import in_nfz

def search(eng, ctrl_mod, d, depth=30, width=400):
    step = ctrl_mod.step_move
    w = eng.get_observation()["wind"]
    zones = eng.no_fly_zones
    hubs = [(h["x"], h["y"]) for h in eng.hubs]
    far = lambda x, y: min(math.hypot(x - a, y - b) for a, b in hubs)
    beam = [(d["x"], d["y"], d["battery"], [])]
    for t in range(depth):
        nxt = {}
        z = [q for q in zones if q["start_tick"] <= t <= q["end_tick"]]
        for x, y, b, path in beam:
            for i in range(73):
                tx, ty = (x, y) if i == 72 else (x + 300 * math.cos(i * math.pi / 36), y + 300 * math.sin(i * math.pi / 36))
                tx, ty = max(0.0, min(1000.0, tx)), max(0.0, min(1000.0, ty))
                nx, ny, drain, _ = step(x, y, d["payload_weight"], d["max_speed"], d["base_drain"], tx, ty, w, [], z)
                if b < drain + 1e-6:
                    continue
                node = (nx, ny, b - drain, path + [(tx, ty)])
                if far(nx, ny) <= 24.9:
                    return node
                key = (round(nx / 4), round(ny / 4))
                if key not in nxt or nxt[key][2] < node[2]:
                    nxt[key] = node
        beam = sorted(nxt.values(), key=lambda n: -(n[2] - 0.08 * far(n[0], n[1])))[:width]
        if not beam:
            return None

for name in ("B1 inside", "B2 overlap inside", "B3 inside, side wind", "D1 low batt + block"):
    cls, _, mod, _ = run._load_controller_class(HERE / "candidate_nfz_v2.py", sandboxed=False, suppress_output=True)
    s = scenario(); h = s["hubs"][0]; u = 1 if h["x"] < 500 else -1
    start, mid = (h["x"] + u * 200, h["y"]), (h["x"] + u * 100, h["y"])
    s["no_fly_zones"], batt, wind = CASES[name](start, mid, u)
    s["wind_schedule"][0].update(vx=wind[0], vy=wind[1])
    for dclass in ("RUNNER", "SCOUT"):
      cfg = SimulationEngine(s, record_replay=False).get_init_config()
      draft = [dict(x, drone_class=dclass) for x in cls(cfg).select_fleet(cfg)][:1]
      args = [draft, cfg["fleet_budget"], cfg["max_fleet_size"], [x["id"] for x in cfg["hubs"]]]
      norm, errs = validate_fleet_draft(*args[:len(__import__("inspect").signature(validate_fleet_draft).parameters)])
      assert not errs, errs
      eng = SimulationEngine(s, record_replay=False, fleet_draft=norm)
      d = eng.drones[0]; d.update(x=float(start[0]), y=float(start[1]), battery=min(batt, d["max_battery"]))
      info = f"{name}: class={d['drone_class']} batt={d['battery']}"
      found = search(eng, mod, d)
      if not found:
          print(info, "-> no path found (bounded search, NOT a proof)"); continue
      for tx, ty in found[3]:
          eng.step([{"type": "MOVE", "drone_id": d["id"], "x": tx, "y": ty}])
      print(info, f"-> ESCAPE ticks={len(found[3])} engine_crashed={d['crashed']} batt={d['battery']:.2f} "
            f"nfz_hits={eng.nfz_violations} first_target=({found[3][0][0]:.0f},{found[3][0][1]:.0f}) start={start} hubs={[(x['x'],x['y']) for x in eng.hubs]}")
      # does the unmodified v2 controller survive the same state?
      e2 = SimulationEngine(s, record_replay=False, fleet_draft=norm); d2 = e2.drones[0]
      d2.update(x=float(start[0]), y=float(start[1]), battery=min(batt, d2["max_battery"]))
      c = cls(e2.get_init_config())
      for _ in range(40):
        e2.step(c.decide(e2.get_observation()))
      print(f"    v2 live controller: crashed={d2['crashed']} hits={e2.nfz_violations}")
