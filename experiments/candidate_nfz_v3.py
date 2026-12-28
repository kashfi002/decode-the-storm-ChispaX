"""Decode the Storm, Phase 2A: starter baseline plus a simulator-based safety core.

Experiment switches are class attributes. With all of them off, decide() follows
the starter bot.py. The values below are the submission configuration.
"""

from __future__ import annotations

import math

from skyfleet.helpers import (
    CHARGE_RATE_PER_TICK,
    DELIVERY_RADIUS,
    DIST_DRAIN_COEFF,
    DRONE_SPECS,
    HUB_DOCK_RADIUS,
    NFZ_EXTRA_DRAIN,
    NFZ_SPEED_MULT,
    STORM_BATTERY_MULT,
    STORM_SPEED_MULT,
    STORM_WIND_COUPLING,
    WEIGHT_DRAIN_COEFF,
    WIND_DRIFT_FACTOR,
    distance,
    in_nfz,
    in_storm,
    intersects_nfz,
    intersects_storm,
    nearest_hub,
)

PRIORITY_RANK = {"CRITICAL": 3, "URGENT": 2, "STANDARD": 1}
MAP_LIMIT = 1000.0
FUTURE_STORM_PAD = 0.5  # extra storm radius for predicted ticks (not the current one)
MAX_LEG_TICKS = 120


def step_move(x, y, payload, speed, base_drain, tx, ty, wind, storms, nfzs):
    """One MOVE tick, in the same order as SimulationEngine.step().

    nfzs holds only zones that are ACTIVE on this tick. Returns (nx, ny, drain, nfz_hit).
    """
    eff = (
        speed
        * (STORM_SPEED_MULT if in_storm(x, y, storms) else 1.0)
        * (NFZ_SPEED_MULT if in_nfz(x, y, nfzs) else 1.0)
    )
    dx, dy = tx - x, ty - y
    dist = math.hypot(dx, dy)
    if dist > 1e-6:
        step_len = min(dist, eff)
        mx = dx / dist * step_len + WIND_DRIFT_FACTOR * wind["vx"]
        my = dy / dist * step_len + WIND_DRIFT_FACTOR * wind["vy"]
    else:
        mx = WIND_DRIFT_FACTOR * wind["vx"]
        my = WIND_DRIFT_FACTOR * wind["vy"]
    nx = max(0.0, min(MAP_LIMIT, x + mx))
    ny = max(0.0, min(MAP_LIMIT, y + my))
    drain = (
        base_drain
        + DIST_DRAIN_COEFF * math.hypot(nx - x, ny - y)
        + WEIGHT_DRAIN_COEFF * payload
    ) * (STORM_BATTERY_MULT if intersects_storm(x, y, nx, ny, storms) else 1.0)
    hit = intersects_nfz(x, y, nx, ny, nfzs)
    if hit:
        drain += NFZ_EXTRA_DRAIN
    return nx, ny, drain, hit


class World:
    """Projection of the hazards from one observation. Offset k means tick + k.

    Approximations for k > 0: wind holds its last known value beyond the forecast;
    a storm in WARNING or SURGE uses its target radius for the whole projection;
    a CALM storm is assumed to stay calm; only warned NFZs and blackouts exist.
    """

    def __init__(self, state, blackouts):
        self.tick = state["tick"]
        self.max_ticks = state["max_ticks"]
        self.wind0 = state["wind"]
        self.forecast = sorted(state["wind_forecast"], key=lambda w: w["tick"])
        self.hubs = state["hubs"]
        self.nfz_all = state["no_fly_zones"]
        self.blackouts = blackouts
        self._winds = {}
        self._nfz = {}
        self._storm_frames = [[dict(s) for s in state["storms"]]]
        self._motion = [dict(s) for s in state["storms"]]

    def wind(self, k):
        if k not in self._winds:
            current = self.wind0
            for entry in self.forecast:
                if entry["tick"] <= self.tick + k:
                    current = entry
            self._winds[k] = current
        return self._winds[k]

    def storms(self, k):
        while len(self._storm_frames) <= k:
            i = len(self._storm_frames)
            wind = self.wind(i)  # engine updates wind first, then moves storms
            frame = []
            for s in self._motion:
                for axis, vel, w in (("x", "vx", wind["vx"]), ("y", "vy", wind["vy"])):
                    pos = s[axis] + s[vel] + STORM_WIND_COUPLING * w
                    if pos < 0.0:
                        pos = -pos
                        s[vel] = abs(s[vel])
                    elif pos > MAP_LIMIT:
                        pos = 2.0 * MAP_LIMIT - pos
                        s[vel] = -abs(s[vel])
                    s[axis] = max(0.0, min(MAP_LIMIT, pos))
                radius = s["radius"]
                if s["surge_status"] != "CALM":
                    radius = max(radius, s["target_radius"])
                frame.append({"x": s["x"], "y": s["y"], "radius": radius + FUTURE_STORM_PAD})
            self._storm_frames.append(frame)
        return self._storm_frames[k]

    def nfzs(self, k):
        if k not in self._nfz:
            t = self.tick + k
            self._nfz[k] = [
                {"x": z["x"], "y": z["y"], "radius": z["radius"]}
                for z in self.nfz_all
                if z["start_tick"] <= t <= z["end_tick"]
            ]
        return self._nfz[k]

    def outage_end(self, hub_id, k):
        """End tick of a known outage covering tick + k, else None."""
        t = self.tick + k
        for hid, start, end in self.blackouts:
            if hid == hub_id and start <= t <= end:
                return end
        return None

    def docked_hub(self, x, y):
        for h in self.hubs:
            if distance(x, y, h["x"], h["y"]) <= HUB_DOCK_RADIUS:
                return h
        return None

    def fly(self, spec, x, y, batt, payload, k, tx, ty, radius):
        """Fly until within radius of (tx, ty).

        Returns (ok, x, y, battery, k, nfz_hits, path). ok is False on a predicted crash.
        path lists (x, y, battery) after each tick.
        """
        speed, base = spec["max_speed"], spec["base_drain"]
        hits = 0
        path = []
        for _ in range(MAX_LEG_TICKS):
            if distance(x, y, tx, ty) <= radius or self.tick + k >= self.max_ticks:
                return True, x, y, batt, k, hits, path
            nx, ny, drain, hit = step_move(
                x, y, payload, speed, base, tx, ty, self.wind(k), self.storms(k), self.nfzs(k)
            )
            if batt + 1e-6 < drain:
                return False, nx, ny, 0.0, k + 1, hits + hit, path
            x, y, batt = nx, ny, batt - drain
            hits += hit
            k += 1
            path.append((x, y, batt))
            if batt <= 0.0 and self.docked_hub(x, y) is None:
                return False, x, y, 0.0, k, hits, path
        return False, x, y, batt, k, hits, path


class SkyFleetController:
    FEASIBILITY = True   # E1: simulate trips before accepting or continuing them
    EXPIRY_CHECK = True  # E1: the trip must also deliver before the order expires
    POWERED_HUB = True   # E2: choose charging and end hubs by power and pad load
    NEED_CHARGE = False  # E3: charge until a trip is feasible, not to a threshold
    NFZ_REFUSE = False   # E4: refuse moves and trips that would touch an active NFZ
    RESERVE = 8.0        # battery that must remain at the end hub
    THRESHOLD = 40.0     # starter bot's charging threshold (used when NEED_CHARGE is off)

    # Observed positions are rounded to 3 decimals; the engine tests unrounded ones.
    DELIVER_MARGIN = 0.001
    HUB_MARGIN = 0.001
    # Guard also accepts a move if deliver-then-reach-a-hub stays feasible after it.
    GUARD_PLAN = True
    # Do not let the mission-plan fallback authorise a tick that touches an active NFZ.
    PLAN_NFZ_REFUSE = True
    # "off" | "strict" (do not enter) | "exit" (leave fast if inside) | "wait" (hold one tick)
    NFZ_POLICY = "wait"

    # v2 post-filter on every MOVE: "off" | "strict" | "detour" | "full" (detour + exit)
    NFZ_FILTER = "full"
    ESCAPE = True      # v3: exit-then-hub rollout when inside a zone and about to crash
    LOOKAHEAD = True   # v3: plan around zones that activate while the drone is en route
    ANGLES = (15, 30, 45, 60, 75, 90, 105, 120)

    def __init__(self, config: dict) -> None:
        self.hubs = {h["id"]: h for h in config["hubs"]}
        self.blackouts = sorted(
            (b["hub_id"], b["start_tick"], b["end_tick"])
            for b in config.get("initial_hub_blackouts", [])
        )
        self.heading = {}

    def select_fleet(self, config: dict) -> list[dict] | None:
        """Unchanged from the starter bot (fleet experiments are a later phase)."""
        budget = int(config["fleet_budget"])
        max_size = int(config["max_fleet_size"])
        hub_ids = [h["id"] for h in config["hubs"]]
        pattern = ["RUNNER", "SCOUT", "HEAVY"]
        draft = []
        spent = 0
        idx = 0
        while len(draft) < max_size:
            dclass = pattern[idx % len(pattern)]
            cost = int(DRONE_SPECS[dclass]["cost"])
            if spent + cost <= budget:
                draft.append({"drone_class": dclass, "home_hub": hub_ids[idx % len(hub_ids)]})
                spent += cost
                idx += 1
            elif spent + int(DRONE_SPECS["SCOUT"]["cost"]) <= budget:
                draft.append({"drone_class": "SCOUT", "home_hub": hub_ids[idx % len(hub_ids)]})
                spent += int(DRONE_SPECS["SCOUT"]["cost"])
                idx += 1
            else:
                break
        return draft if draft else None

    # ---- hub selection -------------------------------------------------

    def _pad_wait(self, state, drone, hub):
        """Rough extra ticks waiting for a pad: others ahead of us by battery ratio."""
        ratio = drone["battery"] / drone["max_battery"]
        ahead = 0
        for other in state["drones"]:
            if other["id"] == drone["id"] or other["crashed"]:
                continue
            o_ratio = other["battery"] / other["max_battery"]
            there = distance(other["x"], other["y"], hub["x"], hub["y"]) <= HUB_DOCK_RADIUS
            coming = self.heading.get(other["id"]) == hub["id"]
            if (there or coming) and o_ratio < min(ratio, 0.999):
                ahead += 1
        return max(0, ahead - hub["charge_pads"] + 1) * 5

    def _reach_hub(self, world, state, drone, x, y, batt, payload, k, reserve):
        """Best hub reachable from a point, or None. Returns (hub, battery, k, hits)."""
        spec = DRONE_SPECS[drone["drone_class"]]
        best = None
        for hub in sorted(world.hubs, key=lambda h: (distance(x, y, h["x"], h["y"]), h["id"])):
            ok, _, _, left, k_end, hits, _ = world.fly(
                spec, x, y, batt, payload, k, hub["x"], hub["y"], HUB_DOCK_RADIUS
            )
            if not ok or left < reserve or (self.NFZ_REFUSE and hits):
                continue
            if not self.POWERED_HUB:
                return hub, left, k_end, hits
            end = world.outage_end(hub["id"], k_end)
            power_wait = 0 if end is None else end - (world.tick + k_end) + 1
            score = (k_end - k) + power_wait + self._pad_wait(state, drone, hub)
            if best is None or score < best[0]:
                best = (score, hub, left, k_end, hits)
        return None if best is None else best[1:]

    def _any_hub(self, world, drone, x, y, batt, payload, k, margin):
        """True if some hub is still reachable (survival, ignoring power and pads)."""
        if world.docked_hub(x, y) is not None:
            return True
        spec = DRONE_SPECS[drone["drone_class"]]
        for hub in sorted(world.hubs, key=lambda h: distance(x, y, h["x"], h["y"])):
            ok, _, _, left, _, _, _ = world.fly(
                spec, x, y, batt, payload, k, hub["x"], hub["y"], HUB_DOCK_RADIUS
            )
            if ok and left >= margin:
                return True
        return False

    # ---- trip planning ---------------------------------------------------

    def _trip(self, world, state, drone, order, batt, k, loaded):
        """Simulate (pickup) -> deliver -> safe hub. Returns True if acceptable."""
        spec = DRONE_SPECS[drone["drone_class"]]
        x, y, payload = drone["x"], drone["y"], drone["payload_weight"]
        total_hits = 0
        if not loaded:
            hub = self.hubs[order["hub_id"]]
            ok, x, y, batt, k, hits, _ = world.fly(
                spec, x, y, batt, payload, k, hub["x"], hub["y"], HUB_DOCK_RADIUS
            )
            if not ok:
                return False
            total_hits += hits
            if self.EXPIRY_CHECK and world.tick + k > order["expire_tick"]:
                return False
            payload += order["weight"]
            k += 1  # LOAD takes a tick
        ok, x, y, batt, k, hits, _ = world.fly(
            spec, x, y, batt, payload, k, order["x"], order["y"], DELIVERY_RADIUS
        )
        total_hits += hits
        if not ok or distance(x, y, order["x"], order["y"]) > DELIVERY_RADIUS:
            return False
        arrive = world.tick + k
        if arrive >= world.max_ticks or (self.EXPIRY_CHECK and arrive > order["expire_tick"]):
            return False
        if world.docked_hub(x, y) is None:
            drain = 0.3 * (STORM_BATTERY_MULT if in_storm(x, y, world.storms(k)) else 1.0)
            if in_nfz(x, y, world.nfzs(k)):
                drain += NFZ_EXTRA_DRAIN
                total_hits += 1
            if batt < drain:
                return False
            batt -= drain
        if self.NFZ_REFUSE and total_hits:
            return False
        k += 1  # DELIVER takes a tick
        payload = max(0.0, payload - order["weight"])
        if world.tick + k >= world.max_ticks:
            return True
        return self._reach_hub(world, state, drone, x, y, batt, payload, k, self.RESERVE) is not None

    def _charge_ticks(self, world, state, drone, order, hub):
        """Fewest ticks of charging at this hub that make the trip acceptable, else None."""
        batt = drone["battery"]
        wait = self._pad_wait(state, drone, hub)
        n = 0
        while batt < drone["max_battery"]:
            n += 1
            if world.outage_end(hub["id"], n - 1) is not None:
                return None
            batt = min(drone["max_battery"], batt + CHARGE_RATE_PER_TICK)
            if self._trip(world, state, drone, order, batt, n + wait, False):
                return n
        return None

    def _docked_for_action(self, x, y, hub):
        """True if LOAD, UNLOAD or CHARGE at this hub is safe to issue."""
        return distance(x, y, hub["x"], hub["y"]) <= HUB_DOCK_RADIUS - self.HUB_MARGIN

    # ---- actions ----------------------------------------------------------

    def _move(self, world, state, drone, tx, ty, label):
        action = self._move_base(world, state, drone, tx, ty, label)
        if self.NFZ_FILTER == "off" or not self.FEASIBILITY or action["type"] != "MOVE":
            return action
        action = self._nfz_filter(world, state, drone, action, label)
        if action["type"] != "MOVE":
            return action
        if in_nfz(drone["x"], drone["y"], world.nfzs(0)):
            return self._escape(world, state, drone, action) if self.ESCAPE else action
        if self.LOOKAHEAD:
            if str(action.get("debug_label", "")).startswith("guard"):
                tx, ty = action["x"], action["y"]
            return self._lookahead(world, state, drone, action, tx, ty, label)
        return action

    # ---- v3: escape from inside a zone ------------------------------------

    def _tick(self, world, drone, x, y, batt, k, tx, ty):
        """One predicted MOVE at offset k: (x, y, battery, hit) or None on a crash."""
        spec = DRONE_SPECS[drone["drone_class"]]
        nx, ny, drain, hit = step_move(x, y, drone["payload_weight"], spec["max_speed"],
                                       spec["base_drain"], tx, ty, world.wind(k),
                                       world.storms(k), world.nfzs(k))
        if batt + 1e-6 < drain or (batt - drain <= 0.0 and world.docked_hub(nx, ny) is None):
            return None
        return nx, ny, batt - drain, hit

    def _hub_left(self, world, drone, x, y, batt, k):
        """Most battery left on reaching any hub by straight flight, else -1."""
        if world.docked_hub(x, y) is not None:
            return batt
        spec = DRONE_SPECS[drone["drone_class"]]
        best = -1.0
        for hub in world.hubs:
            ok, _, _, left, _, _, _ = world.fly(spec, x, y, batt, drone["payload_weight"], k,
                                                hub["x"], hub["y"], HUB_DOCK_RADIUS)
            if ok:
                best = max(best, left)
        return best

    def _escape(self, world, state, drone, action):
        """Override only when the planned move leads to a predicted crash."""
        first = self._tick(world, drone, drone["x"], drone["y"], drone["battery"], 0,
                           action["x"], action["y"])
        if first is not None and self._hub_left(world, drone, *first[:3], 1) >= 0:
            return action
        best = None
        for i in range(48):
            angle = i * math.pi / 24
            dx, dy = math.cos(angle) * 100.0, math.sin(angle) * 100.0
            x, y, batt, goal0 = drone["x"], drone["y"], drone["battery"], None
            for k in range(8):  # hold the heading k+1 ticks, then fly to a hub
                goal = (max(0.0, min(MAP_LIMIT, x + dx)), max(0.0, min(MAP_LIMIT, y + dy)))
                goal0 = goal0 or goal
                node = self._tick(world, drone, x, y, batt, k, *goal)
                if node is None:
                    break
                x, y, batt = node[:3]
                left = self._hub_left(world, drone, x, y, batt, k + 1)
                if left >= 0 and (best is None or left > best[0]):
                    best = (left, goal0)
        if best is None:
            return action
        return {"type": "MOVE", "drone_id": drone["id"], "x": best[1][0], "y": best[1][1],
                "debug_label": "nfz_escape"}

    # ---- v3: warning-zone lookahead ---------------------------------------

    def _route(self, world, drone, legs, radius, hold=0):
        """Roll out hold ticks, then each leg. Returns (hits, ticks, x, y, battery) or None."""
        x, y, batt, k, hits = drone["x"], drone["y"], drone["battery"], 0, 0
        for _ in range(hold):
            node = self._tick(world, drone, x, y, batt, k, x, y)
            if node is None:
                return None
            x, y, batt, hit = node
            hits, k = hits + hit, k + 1
        for n, (tx, ty) in enumerate(legs):
            near = radius if n == len(legs) - 1 else 12.0
            while distance(x, y, tx, ty) > near and world.tick + k < world.max_ticks:
                if k >= MAX_LEG_TICKS:
                    return None
                node = self._tick(world, drone, x, y, batt, k, tx, ty)
                if node is None:
                    return None
                x, y, batt, hit = node
                hits, k = hits + hit, k + 1
        return hits, k, x, y, batt

    def _lookahead(self, world, state, drone, action, tx, ty, label):
        """Avoid zones that will be ACTIVE when the drone gets there."""
        if not any(z["end_tick"] >= world.tick for z in world.nfz_all):
            return action
        x, y = drone["x"], drone["y"]
        order = None
        if drone["cargo"] and label == "to_drop":
            order = next((o for o in state["orders"] if o["id"] == drone["cargo"][0]), None)
        radius = DELIVERY_RADIUS if order is not None else HUB_DOCK_RADIUS
        first = (action["x"], action["y"])
        now = self._tick(world, drone, x, y, drone["battery"], 0, *first)
        if now is None:
            return action
        # v2 plan: this move, then straight to the goal
        spec = DRONE_SPECS[drone["drone_class"]]
        ok, _, _, _, _, later, _ = world.fly(spec, now[0], now[1], now[2], drone["payload_weight"],
                                             1, tx, ty, radius)
        base_hits = now[3] + later
        if not base_hits:
            return action

        head = math.atan2(ty - y, tx - x)
        plans = [([(tx, ty)], 0)]
        for z in world.nfz_all:
            if z["end_tick"] < world.tick:
                continue
            for side in (-1.0, 1.0):
                for scale, pad in ((1.15, 10.0), (1.5, 30.0)):
                    r = z["radius"] * scale + pad
                    wp = (max(0.0, min(MAP_LIMIT, z["x"] - math.sin(head) * side * r)),
                          max(0.0, min(MAP_LIMIT, z["y"] + math.cos(head) * side * r)))
                    plans.append(([wp, (tx, ty)], 0))
        for hold in (1, 2, 3, 5, 8, 12, 20):
            plans.append(([(tx, ty)], hold))

        best = None
        for legs, hold in plans:
            res = self._route(world, drone, legs, radius, hold)
            if res is None:
                continue
            hits, k, ex, ey, batt = res
            if hits >= base_hits:
                continue
            if order is not None and world.tick + k > min(order["expire_tick"], world.max_ticks - 1):
                continue
            end = dict(drone, payload_weight=max(0.0, drone["payload_weight"]
                                                  - (order["weight"] if order else 0.0)))
            if world.tick + k < world.max_ticks and self._hub_left(world, end, ex, ey, batt, k + 1) < 0:
                continue
            if best is None or (hits, k) < best[0]:
                best = ((hits, k), legs[0], hold)
        if best is None:
            return action
        _, target, hold = best
        if hold:
            here = world.docked_hub(x, y)
            if here is not None and self._docked_for_action(x, y, here):
                return self._dock(world, drone, here, "warn_hold")
            target = (x, y)
        return {"type": "MOVE", "drone_id": drone["id"], "x": target[0], "y": target[1],
                "debug_label": "warn_wait" if hold else "warn_route"}

    def _nfz_filter(self, world, state, drone, action, label):
        """Replace a MOVE that touches an active NFZ, only if the replacement stays survivable."""
        zones = world.nfzs(0)
        if not zones:
            return action
        did = drone["id"]
        x, y = drone["x"], drone["y"]
        spec = DRONE_SPECS[drone["drone_class"]]
        payload = drone["payload_weight"]
        margin = max(0.05, self.RESERVE * 0.5)

        def step(px, py):
            return step_move(x, y, payload, spec["max_speed"], spec["base_drain"],
                             px, py, world.wind(0), world.storms(0), zones)

        def survivable(px, py):
            nx, ny, drain, hit = step(px, py)
            if drone["battery"] < drain:
                return False
            return self._any_hub(world, drone, nx, ny, drone["battery"] - drain, payload, 1, margin)

        def move(px, py, tag):
            return {"type": "MOVE", "drone_id": did, "x": px, "y": py, "debug_label": tag}

        def point(angle, length=200.0):
            return (max(0.0, min(MAP_LIMIT, x + math.cos(angle) * length)),
                    max(0.0, min(MAP_LIMIT, y + math.sin(angle) * length)))

        within = [z for z in zones if distance(x, y, z["x"], z["y"]) <= z["radius"]]
        px, py, _, hit = step(action["x"], action["y"])
        if within:
            if self.NFZ_FILTER != "full":
                return action

            def ticks_inside(qx, qy):
                cx, cy, batt = x, y, drone["battery"]
                for k in range(40):
                    cx, cy, drain, _ = step_move(cx, cy, payload, spec["max_speed"],
                                                 spec["base_drain"], qx, qy, world.wind(k),
                                                 world.storms(k), world.nfzs(k))
                    batt -= drain
                    if batt < 0:
                        break
                    if not in_nfz(cx, cy, world.nfzs(k)):
                        return k + 1
                return 99

            best_n, best = ticks_inside(action["x"], action["y"]), None
            for i in range(24):
                qx, qy = point(i * math.pi / 12, 600.0)
                n = ticks_inside(qx, qy)
                if n < best_n and survivable(qx, qy):
                    best_n, best = n, (qx, qy)
            return action if best is None else move(best[0], best[1], "nfz_exit")

        if not hit:
            return action
        here = world.docked_hub(x, y)
        if here is not None and self._docked_for_action(x, y, here):
            return self._dock(world, drone, here, "nfz_hold")

        if self.NFZ_FILTER in ("detour", "full"):
            head = math.atan2(action["y"] - y, action["x"] - x)
            zone = min(zones, key=lambda z: distance(x, y, z["x"], z["y"]) - z["radius"])
            cross = math.cos(head) * (zone["y"] - y) - math.sin(head) * (zone["x"] - x)
            side = -1.0 if cross >= 0 else 1.0  # turn away from the zone centre
            cargo = None
            if drone["cargo"] and label == "to_drop":
                cargo = next((o for o in state["orders"] if o["id"] == drone["cargo"][0]), None)
            for deg in self.ANGLES:
                for sign in (side, -side):
                    qx, qy = point(head + sign * math.radians(deg))
                    nx, ny, drain, bad = step(qx, qy)
                    if bad or not survivable(qx, qy):
                        continue
                    if cargo is not None and not self._trip(
                        world, state, dict(drone, x=nx, y=ny), cargo,
                        drone["battery"] - drain, 1, True
                    ):
                        continue
                    return move(qx, qy, "nfz_detour")

        # hold position (drift only), then any heading that stays clear
        if not step(x, y)[3] and survivable(x, y):
            return move(x, y, "nfz_wait")
        for i in range(24):
            qx, qy = point(i * math.pi / 12)
            if not step(qx, qy)[3] and survivable(qx, qy):
                return move(qx, qy, "nfz_divert")
        return action  # crossing is the only survivable choice left

    def _move_base(self, world, state, drone, tx, ty, label):
        """MOVE with the per-tick guard. Falls back to a safe hub, or stays docked."""
        action = {"type": "MOVE", "drone_id": drone["id"], "x": tx, "y": ty, "debug_label": label}
        if not self.FEASIBILITY:
            return action
        spec = DRONE_SPECS[drone["drone_class"]]
        margin = max(0.05, self.RESERVE * 0.5)
        order = None
        if self.GUARD_PLAN and drone["cargo"] and label == "to_drop":
            order = next((o for o in state["orders"] if o["id"] == drone["cargo"][0]), None)
        here = world.docked_hub(drone["x"], drone["y"])
        if here is not None and not self._docked_for_action(drone["x"], drone["y"], here):
            here = None

        def safe(px, py, allow_nfz):
            nx, ny, drain, hit = step_move(
                drone["x"], drone["y"], drone["payload_weight"], spec["max_speed"],
                spec["base_drain"], px, py, world.wind(0), world.storms(0), world.nfzs(0),
            )
            if drone["battery"] < drain or (hit and self.NFZ_REFUSE and not allow_nfz):
                return False
            left = drone["battery"] - drain
            if self._any_hub(world, drone, nx, ny, left, drone["payload_weight"], 1, margin):
                return True
            if order is None or (hit and self.PLAN_NFZ_REFUSE):
                return False
            return self._trip(world, state, dict(drone, x=nx, y=ny), order, left, 1, True)

        def step(px, py):
            return step_move(
                drone["x"], drone["y"], drone["payload_weight"], spec["max_speed"],
                spec["base_drain"], px, py, world.wind(0), world.storms(0), world.nfzs(0),
            )

        def move(px, py, tag):
            return {"type": "MOVE", "drone_id": drone["id"], "x": px, "y": py, "debug_label": tag}

        x, y = drone["x"], drone["y"]
        zones = world.nfzs(0)
        within = [z for z in zones if distance(x, y, z["x"], z["y"]) <= z["radius"]]
        entering = not within and step(tx, ty)[3]

        if self.NFZ_POLICY == "exit" and within:
            z = within[0]
            ux, uy = x - z["x"], y - z["y"]
            n = math.hypot(ux, uy) or 1.0
            ex = max(0.0, min(MAP_LIMIT, z["x"] + ux / n * (z["radius"] + 20)))
            ey = max(0.0, min(MAP_LIMIT, z["y"] + uy / n * (z["radius"] + 20)))
            # leave radially only if the planned move would stay inside
            px, py = step(tx, ty)[:2]
            if distance(px, py, z["x"], z["y"]) <= z["radius"] and safe(ex, ey, True):
                return move(ex, ey, "nfz_exit")

        if self.NFZ_POLICY == "wait" and entering:
            if here is not None:
                return self._dock(world, drone, here, "nfz_wait")
            nx, ny, drain, hit = step(x, y)  # MOVE to own position: drift only
            if not hit and drone["battery"] >= drain:
                left = drone["battery"] - drain
                cargo = next((o for o in state["orders"] if drone["cargo"]
                              and o["id"] == drone["cargo"][0]), None)
                if cargo is not None:  # waiting must still allow delivery before expiry
                    ok = self._trip(world, state, dict(drone, x=nx, y=ny), cargo, left, 1, True)
                else:
                    ok = self._any_hub(world, drone, nx, ny, left, drone["payload_weight"], 1, margin)
                if ok:
                    return move(x, y, "nfz_wait")

        if self.NFZ_POLICY == "strict" and entering:
            if here is not None:
                return self._dock(world, drone, here, "nfz_hold")
            for hub in sorted(world.hubs, key=lambda h: distance(x, y, h["x"], h["y"])):
                if not step(hub["x"], hub["y"])[3] and safe(hub["x"], hub["y"], False):
                    return move(hub["x"], hub["y"], "nfz_divert")

        if safe(tx, ty, False):
            return action
        if here is not None:
            return self._dock(world, drone, here, "guard_hold")
        inside = in_nfz(drone["x"], drone["y"], world.nfzs(0))
        hubs = sorted(world.hubs, key=lambda h: distance(drone["x"], drone["y"], h["x"], h["y"]))
        for allow_nfz in (inside, True):
            for hub in hubs:
                if safe(hub["x"], hub["y"], allow_nfz):
                    return {"type": "MOVE", "drone_id": drone["id"], "x": hub["x"], "y": hub["y"],
                            "debug_label": "guard_divert"}
        hub = hubs[0]  # nothing is predicted safe: best remaining attempt
        return {"type": "MOVE", "drone_id": drone["id"], "x": hub["x"], "y": hub["y"],
                "debug_label": "guard_lost"}

    def _dock(self, world, drone, hub, label):
        """CHARGE when it can help, otherwise IDLE (free while docked)."""
        did = drone["id"]
        powered = world.outage_end(hub["id"], 0) is None
        if drone["battery"] < drone["max_battery"] and (powered or not self.POWERED_HUB):
            return {"type": "CHARGE", "drone_id": did, "hub_id": hub["id"], "debug_label": label}
        return {"type": "IDLE", "drone_id": did, "debug_label": label}

    def _go_charge(self, world, state, drone, here, label):
        """Charge here, or fly to the hub chosen for charging."""
        at_hub = self._docked_for_action(drone["x"], drone["y"], here)
        target = here
        if self.POWERED_HUB:
            choice = self._reach_hub(
                world, state, drone, drone["x"], drone["y"], drone["battery"],
                drone["payload_weight"], 0, 0.05,
            )
            if choice is not None:
                target = choice[0]
        self.heading[drone["id"]] = target["id"]
        if at_hub and target["id"] == here["id"]:
            return self._dock(world, drone, here, label)
        return self._move(world, state, drone, target["x"], target["y"], "to_charge")

    def decide(self, state: dict) -> list[dict]:
        for b in state["hub_blackouts"]:
            key = (b["hub_id"], b["start_tick"], b["end_tick"])
            if key not in self.blackouts:
                self.blackouts.append(key)
        world = World(state, self.blackouts)
        actions = []
        orders = {o["id"]: o for o in state["orders"]}
        available = [o for o in state["orders"] if o["status"] == "AVAILABLE"]
        claimed = {}
        for drone in state["drones"]:
            if drone["crashed"]:
                self.heading.pop(drone["id"], None)
                continue
            actions.append(self._decide_drone(world, state, drone, orders, available, claimed))
        return actions

    def _decide_drone(self, world, state, drone, orders, available, claimed):
        did = drone["id"]
        dx, dy = drone["x"], drone["y"]
        here = nearest_hub(dx, dy, state["hubs"])
        at_hub = self._docked_for_action(dx, dy, here)
        self.heading.pop(did, None)

        # 1. Loaded drone
        if drone["cargo"]:
            target = orders.get(drone["cargo"][0])
            if target:
                if distance(dx, dy, target["x"], target["y"]) <= DELIVERY_RADIUS - self.DELIVER_MARGIN:
                    return {"type": "DELIVER", "drone_id": did, "order_id": target["id"],
                            "debug_label": "deliver"}
                if not self.FEASIBILITY or self._trip(
                    world, state, drone, target, drone["battery"], 0, True
                ):
                    return self._move(world, state, drone, target["x"], target["y"], "to_drop")
                full = self._trip(world, state, drone, target, drone["max_battery"], 0, True)
                if at_hub and not full and drone["battery"] >= drone["max_battery"]:
                    return {"type": "UNLOAD", "drone_id": did, "hub_id": here["id"],
                            "order_ids": [target["id"]], "debug_label": "give_up"}
                return self._go_charge(world, state, drone, here, "charge_loaded")
            # Cargo on board but its order is not observed: never fall through to LOAD.
            return self._go_charge(world, state, drone, here, "cargo_unknown")

        # 2. Starter rule: charge below a fixed threshold
        if not self.NEED_CHARGE and drone["battery"] < self.THRESHOLD:
            return self._go_charge(world, state, drone, here, "charge")

        def fits(o):
            return o["id"] not in claimed and o["weight"] <= drone["max_payload"]

        # 3. Load the best acceptable order at this hub
        if at_hub:
            local = sorted(
                (o for o in available if o["hub_id"] == here["id"] and fits(o)),
                key=lambda o: (PRIORITY_RANK.get(o["priority"], 1), o["base_reward"],
                               -o["deadline_tick"]),
                reverse=True,
            )
            for o in local:
                wait_ticks = 0
                if self.FEASIBILITY and not self._trip(
                    world, state, drone, o, drone["battery"], 0, False
                ):
                    if not self.NEED_CHARGE:
                        continue
                    wait_ticks = self._charge_ticks(world, state, drone, o, here)
                    if wait_ticks is None:
                        continue
                claimed[o["id"]] = did
                if wait_ticks:
                    self.heading[did] = here["id"]
                    return {"type": "CHARGE", "drone_id": did, "hub_id": here["id"],
                            "debug_label": "charge_for_" + o["id"]}
                return {"type": "LOAD", "drone_id": did, "hub_id": here["id"],
                        "order_ids": [o["id"]], "debug_label": "load_" + o["priority"][:4]}

        # 4. Fly to the hub of the best acceptable order
        remote = sorted(
            (o for o in available if fits(o)),
            key=lambda o: (
                PRIORITY_RANK.get(o["priority"], 1), o["base_reward"],
                -distance(dx, dy, self.hubs[o["hub_id"]]["x"], self.hubs[o["hub_id"]]["y"]),
            ),
            reverse=True,
        )
        for o in remote:
            if at_hub and o["hub_id"] == here["id"] and self.FEASIBILITY:
                continue  # already rejected above
            if self.FEASIBILITY and not self._trip(
                world, state, drone, o, drone["battery"], 0, False
            ):
                continue
            hub = self.hubs[o["hub_id"]]
            claimed[o["id"]] = did
            return self._move(world, state, drone, hub["x"], hub["y"], "seek_" + hub["id"])

        # 5. Nothing acceptable
        if self.FEASIBILITY:
            if drone["battery"] < drone["max_battery"] or not at_hub:
                return self._go_charge(world, state, drone, here, "no_trip")
            return {"type": "IDLE", "drone_id": did, "debug_label": "idle"}
        if at_hub and drone["battery"] < drone["max_battery"]:
            return {"type": "CHARGE", "drone_id": did, "hub_id": here["id"], "debug_label": "top_up"}
        if not at_hub:
            return {"type": "MOVE", "drone_id": did, "x": here["x"], "y": here["y"],
                    "debug_label": "idle_rtb"}
        return {"type": "IDLE", "drone_id": did, "debug_label": "idle"}
