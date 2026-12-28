#!/usr/bin/env python3
"""Compare the starter bot with safety_bot.py under each experiment's switches.

Uses run.py's own loader and scenario loop with sandboxed builtins. Reads the
repository only; synthetic variants are written to a temporary directory.

  python3 harness.py --repo PATH                      # E0..E4 on the public maps
  python3 harness.py --repo PATH --sweep              # reserve 0/4/8/16
  python3 harness.py --repo PATH --stress             # synthetic variants (NOT hidden maps)
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent

OFF = dict(FEASIBILITY=False, EXPIRY_CHECK=False, POWERED_HUB=False,
           NEED_CHARGE=False, NFZ_REFUSE=False)


def cfg(**on):
    return dict(OFF, **on)


E1 = cfg(FEASIBILITY=True, EXPIRY_CHECK=True)
E2 = dict(E1, POWERED_HUB=True)
E2N = dict(E2, NFZ_REFUSE=True)
E3 = dict(E2, NEED_CHARGE=True)
E4 = dict(E3, NFZ_REFUSE=True)
EXPERIMENTS = {
    "E0": None,                        # original bot
    "OFF": OFF,                        # safety_bot with all switches off (must equal E0)
    "E1": E1,
    "E1-noexpiry": cfg(FEASIBILITY=True),
    "E2-alone": cfg(POWERED_HUB=True),  # starter + powered hubs only
    "E2": E2,
    "E3": E3,
    "E2N": E2N,
    "E4": E4,
}


def run_one(run, bot_path, flags, scenario_path):
    cls, _, mod, load_ms = run._load_controller_class(bot_path, sandboxed=True, suppress_output=True)
    for key, value in (flags or {}).items():
        setattr(cls, key, value)
    res = run._run_single_scenario(cls, scenario_path, record_replay=True, bot_mod=mod,
                                   load_cpu_ms=load_ms, suppress_output=True)
    replay = res["replay"]
    pads = {h["id"]: h for h in replay["hubs"]}
    wait = nopower = stuck = 0
    for frame in replay["frames"]:
        out = [pads[h["id"]] for h in frame["hubs"] if h["power_status"] == "OUTAGE"]
        for d in frame["drones"]:
            wait += d["status"] == "WAITING_PAD"
            nopower += d["status"] == "NO_POWER"
            # docked below full at a dead hub, whatever action was sent
            stuck += (not d["crashed"] and d["battery"] < d["max_battery"]
                      and any((d["x"] - h["x"]) ** 2 + (d["y"] - h["y"]) ** 2 <= 625 for h in out))
    sc, st, c = res["score"], res["score"]["stats"], res["score"]["components"]
    return dict(score=sc["total_score"], value=c["delivery_value"], sla=c["ontime_sla"],
                eff=c["energy_efficiency"], safety=c["fleet_safety"], early=c["early_bonus"],
                deliv=st["delivered_orders"], ontime=st["ontime_orders"], late=st["late_orders"],
                crash=st["crashed_drones"], invalid=st["invalid_actions"], nfz=st["nfz_violations"],
                padwait=wait, nopower=nopower, outage_docked=stuck,
                cpu_s=round((res["init_cpu_ms"] + res["cpu_total_ms"]) / 1000, 2),
                max_tick_ms=res["max_tick_ms"])


def summary(rows):
    scores = [r["score"] for r in rows.values()]
    avg, low = sum(scores) / len(scores), min(scores)
    return dict(avg=round(avg, 2), min=round(low, 2), J=round(0.7 * avg + 0.3 * low, 2),
                crash=sum(r["crash"] for r in rows.values()),
                invalid=sum(r["invalid"] for r in rows.values()),
                nfz=sum(r["nfz"] for r in rows.values()),
                max_cpu_s=max(r["cpu_s"] for r in rows.values()))


def variants(s):
    """Synthetic stress variants of one public scenario."""
    def budget(v):
        v["fleet_budget"] = int(v["fleet_budget"] * 0.8)

    def heavy(v):
        for o in v["orders"] + v.get("hidden_orders", []):
            o["weight"] = round(min(16.0, o["weight"] * 1.3), 1)

    def onepad(v):
        for h in v["hubs"]:
            h["charge_pads"] = 1

    def rotating(v):
        ids = [h["id"] for h in v["hubs"]]
        v["hub_blackouts"] = [
            {"id": f"SYN{i}", "hub_id": ids[i % len(ids)], "warn_tick": 25 + 50 * i,
             "start_tick": 40 + 50 * i, "end_tick": 79 + 50 * i} for i in range(4)]

    def windy_short_warning(v):
        for w in v["wind_schedule"]:
            w["vx"] *= 2
            w["vy"] *= 2
        for z in v.get("no_fly_zones", []):
            z["warn_tick"] = z["start_tick"] - 5
        for st in v.get("storms", []):
            for sg in st.get("surges", []):
                sg["warn_tick"] = sg["start_tick"] - 3

    for name, fn in (("T1-budget", budget), ("T2-heavy", heavy), ("T3-1pad", onepad),
                     ("T4-rotating", rotating), ("T8-wind", windy_short_warning)):
        v = copy.deepcopy(s)
        fn(v)
        yield name, v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--bot", default=str(HERE / "safety_bot.py"))
    ap.add_argument("--exp", default="E0,OFF,E1,E1-noexpiry,E2-alone,E2,E3,E4")
    ap.add_argument("--reserve", type=float, default=8.0)
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--stress", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()
    repo = Path(a.repo).resolve()
    sys.path.insert(0, str(repo))
    sys.dont_write_bytecode = True
    import run

    maps = sorted((repo / "scenarios").glob("*.json"))
    tmp = tempfile.TemporaryDirectory()
    if a.stress:
        made = []
        for p in maps:
            for name, v in variants(json.loads(p.read_text())):
                q = Path(tmp.name) / f"{p.stem}__{name}.json"
                q.write_text(json.dumps(v))
                made.append(q)
        maps = made

    names = a.exp.split(",")
    jobs = []
    for name in names:
        if a.sweep and name != "E0":
            jobs += [(f"{name} R={r}", name, r) for r in (0, 4, 8, 16)]
        else:
            jobs.append((name, name, a.reserve))
    out = {}
    for label, name, reserve in jobs:
        flags = EXPERIMENTS[name]
        bot = repo / "bot.py" if flags is None else Path(a.bot)
        if flags is not None:
            flags = dict(flags, RESERVE=float(reserve))
        rows = {}
        for p in maps:
            try:
                rows[p.stem] = run_one(run, bot, flags, p)
            except Exception as exc:  # an exception or bad draft scores 0 on that map
                print(f"  {label} {p.stem}: {type(exc).__name__}: {exc}")
                rows[p.stem] = dict(score=0.0, crash=0, invalid=0, nfz=0, cpu_s=0.0, error=str(exc))
        out[label] = dict(maps=rows, summary=summary(rows))

    if a.stress:
        print("SYNTHETIC variants of public maps. These are not the private maps.")
        groups = sorted({m.split("__")[1] for m in next(iter(out.values()))["maps"]})
        for label, data in out.items():
            print(f"\n{label}: {data['summary']}")
            for g in groups:
                rows = {k: v for k, v in data["maps"].items() if k.endswith(g)}
                s = summary(rows)
                print(f"  {g:<12} avg {s['avg']:>7} min {s['min']:>7} J {s['J']:>7} "
                      f"crash {s['crash']:>2} nfz {s['nfz']:>2}")
    else:
        for label, data in out.items():
            print(f"\n=== {label}")
            keys = ["score", "value", "sla", "eff", "safety", "early", "deliv", "ontime", "late",
                    "crash", "invalid", "nfz", "padwait", "nopower", "outage_docked", "cpu_s",
                    "max_tick_ms"]
            print(f"{'metric':<14}" + "".join(f"{m[:6]:>10}" for m in data["maps"]))
            for k in keys:
                print(f"{k:<14}" + "".join(f"{r.get(k, '-'):>10}" for r in data["maps"].values()))
            print(data["summary"])
        print("\n{:<16}{:>8}{:>8}{:>8}{:>7}{:>5}{:>5}{:>7}".format(
            "experiment", "avg", "min", "J", "crash", "inv", "nfz", "cpu_s"))
        for label, data in out.items():
            s = data["summary"]
            print("{:<16}{:>8}{:>8}{:>8}{:>7}{:>5}{:>5}{:>7}".format(
                label, s["avg"], s["min"], s["J"], s["crash"], s["invalid"], s["nfz"], s["max_cpu_s"]))
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
