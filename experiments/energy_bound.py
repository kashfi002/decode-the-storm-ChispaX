"""Rigorous energy LOWER bounds for B1-B3/D1. Usage: python3 energy_bound.py --repo PATH"""
import json, math, sys
from pathlib import Path
repo = Path(sys.argv[sys.argv.index("--repo") + 1]).resolve()
sys.path.insert(0, str(repo)); sys.dont_write_bytecode = True
from skyfleet.helpers import *
hubs = json.loads((repo / "scenarios/pub_01_valley_ops.json").read_text())["hubs"]
h0 = hubs[0]; u = 1 if h0["x"] < 500 else -1
start, mid = (h0["x"] + u * 200, h0["y"]), (h0["x"] + u * 100, h0["y"])
R = 60.0
for cls, sp in DRONE_SPECS.items():
    v, base = sp["max_speed"], sp["base_drain"]
    # B1/B3: starts at zone centre. B2 is a superset of B1's zones, so B1's bound also holds.
    for name, wind, batt in (("B1/B2", 0.0, 35), ("B3", 6.0, 35)):
        drift = WIND_DRIFT_FACTOR * wind
        slow, fast = v * NFZ_SPEED_MULT + drift, v + drift
        D = min(math.dist(start, (h["x"], h["y"])) for h in hubs) - HUB_DOCK_RADIUS
        kin = math.ceil(R / slow)
        kout = max(0, math.ceil((D - kin * slow) / fast))
        lb = kin * (base + NFZ_EXTRA_DRAIN) + kout * base + DIST_DRAIN_COEFF * D
        print(f"{name:6}{cls:7} bound={lb:.2f} batt={batt} ->", "IMPOSSIBLE" if lb > batt else "not excluded")
    # D1: zone midway to hub 0. Path with >=1 hit costs at least straight line + one penalty.
    D = min(math.dist(start, (h["x"], h["y"])) for h in hubs) - HUB_DOCK_RADIUS
    hit = math.ceil(D / v) * base + DIST_DRAIN_COEFF * D + NFZ_EXTRA_DRAIN
    d = math.dist(start, mid)  # equals distance(mid, hub 0)
    around = 2 * math.sqrt(d * d - R * R) + R * (math.pi - 2 * math.acos(R / d)) - HUB_DOCK_RADIUS
    other = min((math.dist(start, (h["x"], h["y"])) - HUB_DOCK_RADIUS for h in hubs[1:]), default=1e9)
    L = min(around, other)
    clean = math.ceil(L / v) * base + DIST_DRAIN_COEFF * L
    lb = min(hit, clean)
    print(f"D1    {cls:7} clean={clean:.2f} with_hit={hit:.2f} batt=14 ->", "IMPOSSIBLE" if lb > 14 else "not excluded")
