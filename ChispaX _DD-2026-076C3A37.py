"""Decode the Storm - rolling-horizon fleet planner.

Every tick the controller keeps one plan per drone.  A plan is a tuple of trips
(hub, (order, order, ...)).  Plans are priced with a forecast of wind, storms,
no-fly zones, blackouts and battery use, in units of official score points, and are
improved with a deterministic large-neighbourhood search.  No map-specific data.
"""

from __future__ import annotations

import math
import random

PW = {"STANDARD": 1.0, "URGENT": 2.0, "CRITICAL": 4.0}
CLS = ("SCOUT", "RUNNER", "HEAVY")

PARAMS = {
    "total_value": 47000.0,   # prior for total weighted value on a map
    "mu_s": 0.04,             # price of one drone tick per class, in points
    "mu_r": 0.05,
    "mu_h": 0.09,
    "mu_batt": 0.6,           # share of recharge time that is priced
    "lam_e": 0.0105,          # price of one battery unit, in points
    "lam_w": 0.00020,         # credit of one unit of useful work, in points
    "reserve": 6.5,           # battery reserve on landing for new trips
    "reserve_air": 3.5,
    "spread": 1,       # same, once airborne
    "nfz_pad": 5.0,
    "storm_pad": 5.0,
    "recon": 3.0,             # points per hidden order
    "ev_event": 2600,         # plan evaluations on ticks with news
    "ev_quiet": 500,
    "max_trips": 3,
    "temp": 0.25,
}
FLEET_PATTERN = ("HEAVY", "SCOUT", "RUNNER", "HEAVY", "SCOUT", "RUNNER", "SCOUT", "RUNNER", "SCOUT", "RUNNER", "SCOUT", "SCOUT")

INF = float("inf")


def _hits(x1, y1, x2, y2, cx, cy, r):
    dx = x2 - x1
    dy = y2 - y1
    q = dx * dx + dy * dy
    if q <= 1e-12:
        return math.hypot(cx - x1, cy - y1) <= r
    k = ((cx - x1) * dx + (cy - y1) * dy) / q
    k = 0.0 if k < 0.0 else (1.0 if k > 1.0 else k)
    return math.hypot(cx - x1 - k * dx, cy - y1 - k * dy) <= r


class SkyFleetController:
    def select_fleet(self, config):
        specs = config["drone_specs"]
        budget = config["fleet_budget"]
        pattern = FLEET_PATTERN or ("RUNNER", "SCOUT")
        hubs = sorted(config["hubs"], key=lambda h: (-h["charge_pads"], h["id"]))
        slots = []
        for k in range(max(h["charge_pads"] for h in hubs) + 14):
            for h in hubs:
                slots.append(h["id"])
        if FLEET_PATTERN and FLEET_PATTERN[0] == "=":
            out = [{"S": "SCOUT", "R": "RUNNER", "H": "HEAVY"}[c] for c in FLEET_PATTERN[1:]]
            return [{"drone_class": c, "home_hub": slots[i]} for i, c in enumerate(out)]
        out = []
        left = budget
        cheapest = min(s["cost"] for s in specs.values())
        k = 0
        while len(out) < config["max_fleet_size"] and left >= cheapest:
            c = pattern[k % len(pattern)]
            k += 1
            if specs[c]["cost"] > left:
                c = max((x for x in CLS if specs[x]["cost"] <= left), key=lambda x: specs[x]["cost"])
            left -= specs[c]["cost"]
            out.append(c)
        # Trade leftover budget for upgrades.
        up = specs["RUNNER"]["cost"] - specs["SCOUT"]["cost"]
        for i in range(len(out)):
            if out[i] == "SCOUT" and left >= up:
                out[i] = "RUNNER"
                left -= up
        return [{"drone_class": c, "home_hub": slots[i]} for i, c in enumerate(out)]

    # ------------------------------------------------------------------ setup
    def __init__(self, config):
        self.P = PARAMS
        self.T = int(config["max_ticks"])
        self.specs = config["drone_specs"]
        self.spec = [
            (
                float(self.specs[c]["max_speed"]),
                float(self.specs[c]["max_payload"]),
                float(self.specs[c]["max_battery"]),
                float(self.specs[c]["base_drain"]),
                float(self.specs[c]["sensor_radius"]),
            )
            for c in CLS
        ]
        self.hubs = [h["id"] for h in config["hubs"]]
        self.node = {h["id"]: (float(h["x"]), float(h["y"])) for h in config["hubs"]}
        self.pads = {h["id"]: int(h["charge_pads"]) for h in config["hubs"]}
        self.stop = {h["id"]: 24.0 for h in config["hubs"]}
        self.rng = random.Random(7)
        self.zones = {}
        self.outs = {}
        for b in config.get("initial_hub_blackouts", []):
            self.outs[b["id"]] = (b["hub_id"], b["start_tick"], b["end_tick"])
        self.recon = {z["id"]: z for z in config.get("initial_recon_zones", [])}
        self.plan = {}
        self.dest = {}
        self.legs = {}
        self.wind = None
        self.wsig = None
        self.storm = []
        self.surge = {}
        self.O = {}
        self.seen = set()
        P = self.P
        self.M = []
        for mu in (P["mu_s"], P["mu_r"], P["mu_h"]):
            M = [0.0]
            for t in range(self.T + 200):
                f = 1.0 if t < self.T - 45 else max(0.0, (self.T - 6 - t) / 39.0)
                M.append(M[-1] + mu * f)
            self.M.append(M)

    # -------------------------------------------------------------- forecasts
    def _forecast(self, st):
        t = st["tick"]
        clear = False
        sig = (st["wind"]["vx"], st["wind"]["vy"], tuple((w["tick"], w["vx"], w["vy"]) for w in st["wind_forecast"]))
        n = self.T + 130
        wind = [None] * n
        cur = (st["wind"]["vx"] * 0.35, st["wind"]["vy"] * 0.35)
        fc = {w["tick"]: (w["vx"] * 0.35, w["vy"] * 0.35) for w in st["wind_forecast"]}
        for k in range(t, n):
            if k in fc:
                cur = fc[k]
            wind[k] = cur
        if self.wind is None or any(self.wind[k] != wind[k] for k in range(t, n)):
            clear = True
        self.wind = wind
        del sig
        zs = {z["id"]: (z["x"], z["y"], z["radius"], z["start_tick"], z["end_tick"]) for z in st["no_fly_zones"]}
        if any(k not in self.zones for k in zs):
            clear = True
        self.zones.update(zs)
        self.Z = [z for z in self.zones.values() if z[4] >= t]
        for b in st["hub_blackouts"]:
            self.outs[b["id"]] = (b["hub_id"], b["start_tick"], b["end_tick"])
        # storms
        ok = not clear and len(self.storm) == len(st["storms"])
        if ok:
            for s, tab in zip(st["storms"], self.storm):
                p = tab[t]
                if p is None or abs(p[0] - s["x"]) + abs(p[1] - s["y"]) > 0.5 or abs(p[2] - s["radius"]) > 1.0:
                    ok = False
                key = s["id"]
                if self.surge.get(key, ("CALM", 0))[0] != s["surge_status"]:
                    ok = False
        if not ok:
            clear = True
            self.storm = []
            for s in st["storms"]:
                old = self.surge.get(s["id"], ("CALM", 0))
                if old[0] != s["surge_status"]:
                    start = t + 10 if s["surge_status"] == "WARNING" else (old[1] if s["surge_status"] == "SURGE" and old[1] else t)
                    old = (s["surge_status"], start)
                    self.surge[s["id"]] = old
                tab = [None] * n
                x, y, vx, vy = s["x"], s["y"], s["vx"], s["vy"]
                for k in range(t, n):
                    r = s["base_radius"]
                    if old[0] != "CALM":
                        a = max(0.0, min(1.0, (k - old[1]) / 5.0))
                        if k > max(old[1] + 50, t + 8):
                            a = 0.0
                        r = r + (s["target_radius"] - r) * a
                    if k == t:
                        r = s["radius"]
                    tab[k] = (x, y, r)
                    if k + 1 < n:
                        w = wind[k + 1]
                        x += vx + w[0] * (0.15 / 0.35)
                        y += vy + w[1] * (0.15 / 0.35)
                        if x < 0.0:
                            x, vx = -x, abs(vx)
                        elif x > 1000.0:
                            x, vx = 2000.0 - x, -abs(vx)
                        if y < 0.0:
                            y, vy = -y, abs(vy)
                        elif y > 1000.0:
                            y, vy = 2000.0 - y, -abs(vy)
                self.storm.append(tab)
        if clear:
            self.legs = {}
        return clear

    # -------------------------------------------------------------- navigation
    def _step(self, x, y, qx, qy, stop, v0, t, avoid):
        """One tick of flight. Returns (nx, ny, aimx, aimy, storm_mult, nfz_hit, dist)."""
        w = self.wind[t]
        v = v0
        storms = self.storm
        inside = False
        for tab in storms:
            s = tab[t]
            if math.hypot(x - s[0], y - s[1]) <= s[2]:
                v *= 0.55
                inside = True
                break
        live = []
        for z in self.Z:
            dz = math.hypot(x - z[0], y - z[1])
            if z[3] <= t <= z[4]:
                live.append(z)
                if dz <= z[2]:
                    v *= 0.5
        # obstacles as (cx, cy, r, hard)
        obs = []
        nfp = self.P["nfz_pad"]
        out = None
        for z in self.Z:
            dz = math.hypot(x - z[0], y - z[1])
            r = z[2] + nfp
            if t + (dz + r) / v0 + 2 < z[3] or t + max(0.0, dz - r) / (v0 + 6) > z[4]:
                continue
            if dz < r:
                gx, gy = qx - x, qy - y
                g = math.hypot(gx, gy) or 1.0
                gx /= g
                gy /= g
                bb = (x - z[0]) * gx + (y - z[1]) * gy
                ex = -bb + math.sqrt(max(0.0, bb * bb - dz * dz + r * r))
                tgt_in = math.hypot(qx - z[0], qy - z[1]) < z[2] + stop
                if (dz > z[2] and bb >= 0) or (not tgt_in and t + ex / max(8.0, v - 5) + 1 < z[3]):
                    continue
                if tgt_in and t + g / max(8.0, v - 5) + 3 < z[3]:
                    continue
                if dz > 1e-6:
                    out = ((x - z[0]) / dz, (y - z[1]) / dz)
                else:
                    out = (-gx, -gy)
                # lean toward the goal when it does not cost safety
                ox, oy = out[0] + 0.5 * gx, out[1] + 0.5 * gy
                if ox * out[0] + oy * out[1] > 0.3:
                    o = math.hypot(ox, oy)
                    out = (ox / o, oy / o)
                continue
            obs.append((z[0], z[1], r))
        if avoid and not inside:
            for tab in storms:
                s = tab[t]
                k = t + int(max(0.0, math.hypot(x - s[0], y - s[1]) - s[2] * 0.5) / v0)
                s = tab[min(k, len(tab) - 1)]
                r = s[2] + self.P["storm_pad"]
                if math.hypot(x - s[0], y - s[1]) <= r or math.hypot(qx - s[0], qy - s[1]) <= r - stop:
                    continue
                obs.append((s[0], s[1], r))
        dx, dy = qx - x, qy - y
        d = math.hypot(dx, dy)
        gx, gy, lim = qx, qy, d - stop
        if out is not None:
            gx, gy, lim = x + out[0] * 100, y + out[1] * 100, 1e9
        elif obs and d > stop:
            bx = x + dx * (1 - stop / d)
            by = y + dy * (1 - stop / d)
            if any(_hits(x, y, bx, by, o[0], o[1], o[2]) for o in obs):
                best = None
                for i, o in enumerate(obs):
                    ox, oy = o[0] - x, o[1] - y
                    od = math.hypot(ox, oy)
                    if od <= o[2]:
                        continue
                    ln = math.sqrt(od * od - o[2] * o[2])
                    a0 = math.atan2(oy, ox)
                    da = math.asin(min(1.0, o[2] / od))
                    for sg in (1, -1):
                        a = a0 + sg * (da + 0.012)
                        px, py = x + math.cos(a) * ln, y + math.sin(a) * ln
                        # arc hugging the circle until the goal is visible
                        ta = math.atan2(py - o[1], px - o[0])
                        gd = math.hypot(qx - o[0], qy - o[1])
                        ga = math.atan2(qy - o[1], qx - o[0])
                        if gd > o[2]:
                            ga -= sg * -math.acos(o[2] / gd)
                            tail = math.sqrt(gd * gd - o[2] * o[2])
                        else:
                            tail = 0.0
                        arc = (ga - ta) * -sg
                        arc = arc % (2 * math.pi)
                        if arc > 6.0:
                            arc = 0.0
                        c = ln + arc * o[2] + tail
                        if px < 5 or py < 5 or px > 995 or py > 995:
                            c += 400
                        for j, o2 in enumerate(obs):
                            if j != i and _hits(x, y, px, py, o2[0], o2[1], o2[2]):
                                c += 300
                        if best is None or c < best[0]:
                            best = (c, px, py, ln)
                if best is not None:
                    gx, gy = best[1], best[2]
                    lim = max(best[3], 12.0)
                    m = math.hypot(gx - x, gy - y)
                    if m < 12.0:
                        a = math.atan2(gy - y, gx - x)
                        gx, gy = x + math.cos(a) * 100, y + math.sin(a) * 100
        dx, dy = gx - x, gy - y
        g = math.hypot(dx, dy) or 1.0
        base = math.atan2(dy, dx)
        first = None
        for da in (0.0, 0.2, -0.2, 0.45, -0.45, 0.8, -0.8, 1.2, -1.2, 1.7, -1.7, 2.4, -2.4, 3.14):
            if da == 0.0:
                ux, uy = dx / g, dy / g
            else:
                ux, uy = math.cos(base + da), math.sin(base + da)
            along = ux * w[0] + uy * w[1]
            s = along + math.sqrt(max(0.0, v * v - (w[0] * w[0] + w[1] * w[1] - along * along)))
            if s > lim and da == 0.0:
                s = max(0.0, lim)
            ax, ay = ux * s - w[0], uy * s - w[1]
            tx = min(1000.0, max(0.0, x + ax))
            ty = min(1000.0, max(0.0, y + ay))
            ax, ay = tx - x, ty - y
            m = math.hypot(ax, ay)
            if m > v:
                ax, ay = ax * v / m, ay * v / m
            nx = min(1000.0, max(0.0, x + ax + w[0]))
            ny = min(1000.0, max(0.0, y + ay + w[1]))
            hit = False
            for z in live:
                if _hits(x, y, nx, ny, z[0], z[1], z[2] + 0.05):
                    hit = True
            # do not end a tick inside a zone that is live on the next tick
            nxt = False
            for z in self.Z:
                if z[3] <= t + 1 <= z[4] and math.hypot(nx - z[0], ny - z[1]) <= z[2] + 0.05:
                    nxt = True
            r = (nx, ny, tx, ty, hit)
            if first is None:
                first = r
            if not hit and not nxt:
                first = r
                break
            if first[4] and not hit:
                first = r
        nx, ny, tx, ty, hit = first
        mult = 1.0
        for tab in storms:
            s = tab[t]
            if _hits(x, y, nx, ny, s[0], s[1], s[2]):
                mult = 2.4
                break
        return nx, ny, tx, ty, mult, hit, math.hypot(nx - x, ny - y)

    def _roll(self, ci, x, y, qx, qy, stop, t, avoid):
        v, _, _, base, _ = self.spec[ci]
        n = 0
        e = 0.0
        wt = 0.0
        viol = 0
        first = None
        T = len(self.wind) - 2
        while math.hypot(qx - x, qy - y) > stop + 0.01:
            if n >= 70 or t >= T:
                return None
            r = self._step(x, y, qx, qy, stop, v, t, avoid)
            if first is None:
                first = (r[2], r[3], r[0], r[1])
            x, y = r[0], r[1]
            e += (base + 0.035 * r[6]) * r[4]
            wt += 0.12 * r[4]
            if r[5]:
                viol += 1
                e += 6.0
            n += 1
            t += 1
        for z in self.Z:
            if z[3] <= t <= z[4] and stop < 22 and math.hypot(x - z[0], y - z[1]) <= z[2]:
                viol += 1
        return (n, e, wt, viol, x, y, first)

    def _fly(self, ci, x, y, qx, qy, stop, t):
        d = math.hypot(qx - x, qy - y) - stop
        if d <= 0.01:
            r = self._roll(ci, x, y, qx, qy, stop, t, False)
            return r
        v, _, _, base, _ = self.spec[ci]
        w = self.wind[t]
        # fast path with no hazard nearby
        g = d + stop
        ux, uy = (qx - x) / g, (qy - y) / g
        est = d / max(6.0, v - 7) + 2
        clear = True
        near_storm = False
        ex, ey = x + ux * d, y + uy * d
        for z in self.Z:
            if t <= z[4] and t + est + 1 >= z[3] and _hits(x, y, ex, ey, z[0], z[1], z[2] + 12):
                clear = False
        L = len(self.wind) - 1
        for tab in self.storm:
            a = tab[min(t, L)]
            b = tab[min(L, t + int(est))]
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            if _hits(x, y, ex, ey, mx, my, max(a[2], b[2]) + 10 + math.hypot(a[0] - b[0], a[1] - b[1]) / 2 + 5):
                clear = False
                near_storm = True
        if clear:
            left = d
            n = 0
            k = t
            while left > 0.01:
                if k >= L or n > 70:
                    return None
                w = self.wind[k]
                al = ux * w[0] + uy * w[1]
                s = al + math.sqrt(max(0.0, v * v - (w[0] * w[0] + w[1] * w[1] - al * al)))
                if s < 2:
                    return None
                left -= s
                n += 1
                k += 1
            return (n, n * base + 0.035 * d, 0.12 * n, 0, ex, ey, None)
        a = self._roll(ci, x, y, qx, qy, stop, t, False)
        if near_storm:
            b = self._roll(ci, x, y, qx, qy, stop, t, True)
            if a is None:
                return b
            if b is not None and b[0] + 0.12 * b[1] + 40 * b[3] < a[0] + 0.12 * a[1] + 40 * a[3]:
                return b
        return a

    def leg(self, ci, a, b, t):
        key = (ci, a, b, t)
        r = self.legs.get(key, 0)
        if r == 0:
            p = self.node[a] if isinstance(a, str) else a
            q = self.node[b]
            stop = self.stop.get(b)
            if stop is None:
                stop = self.spec[ci][4] - 2.0
            r = self._fly(ci, p[0], p[1], q[0], q[1], stop, t)
            self.legs[key] = r
        return r

    # --------------------------------------------------------------- pricing
    def _home(self, ci, a, t, w):
        """Cheapest landing: (energy, ticks, hub)."""
        key = (ci, a, t, round(w, 1))
        r = self.homes.get(key)
        if r is None:
            best = (INF, 99, None)
            if a in self.pads:
                best = (0.0, 0, a)
            else:
                p = self.node[a] if isinstance(a, str) else a
                hs = sorted(self.hubs, key=lambda h: math.hypot(self.node[h][0] - p[0], self.node[h][1] - p[1]))
                for h in hs[:2]:
                    g = self.leg(ci, a, h, t)
                    if g is not None:
                        e = g[1] + g[2] * w + 30 * g[3]
                        if e < best[0]:
                            best = (e, g[0], h)
            if best[2] is not None and best[1] > 0 and a not in self.pads:
                best = (best[0] * (1.0 + 0.5 / best[1]), best[1], best[2])
            r = best
            self.homes[key] = r
        return r

    def value(self, oid, td, tl):
        o = self.O[oid]
        if td >= self.T:
            return 0.0
        if o["recon"]:
            return o["val"] * max(0.2, 1.0 - 0.5 * td / self.T) if td <= o["expire"] else 0.0
        if td > o["expire"]:
            return 0.0
        v = o["val"]
        if o["decay"] > 0.0:
            f = o["first"]
            v *= max(0.35, 1.0 - o["decay"] * max(0, td - (tl if f is None else f)))
        if td <= o["dead"]:
            if o["pw"] > 1.0:
                return v * (700.0 + 60.0 * (o["dead"] - td) / o["span"]) + o["work"]
            return v * 700.0 + o["work"]
        return v * 225.0 + o["work"]

    def _seq(self, ci, a, seq, t, w):
        """Fly a delivery sequence. Returns (t, energy, node, w, points, need) or None."""
        key = (ci, a, seq, t, round(w, 2))
        r = self.seqs.get(key, 0)
        if r != 0:
            return r
        e = 0.0
        pts = 0.0
        tl = t - 1
        t0 = t
        r = None
        for oid in seq:
            g = self.leg(ci, a, oid, t)
            if g is None:
                break
            o = self.O[oid]
            t += g[0]
            e += g[1] + g[2] * w
            if o["recon"]:
                gain = self.value(oid, t, tl)
                a = (round(g[4], 1), round(g[5], 1))
            else:
                gain = self.value(oid, t, tl)
                t += 1
                e += 0.3
                w -= o["w"]
                a = oid
            if gain <= 0.0:
                break
            pts += gain - 6.25 * g[3]
        else:
            h = self._home(ci, a, t, w)
            left = max(0, self.T - t)
            r = (t, e, a, w, pts, e + min(h[0], 1.0 * left + 2.0))
        del t0
        self.seqs[key] = r
        return r

    def _charge(self, hub, t, amount):
        """Tick at which `amount` has been added when charging starts at t."""
        if amount <= 0.0:
            return t
        k = int(math.ceil(amount / 9.0 - 1e-9))
        out = [(s, e) for (h, s, e) in self.outs.values() if h == hub and e >= t]
        if not out:
            return t + k
        while k > 0:
            if t > self.T:
                return t
            if not any(s <= t <= e for s, e in out):
                k -= 1
            t += 1
        return t

    def ev(self, i, route):
        key = (i, route)
        r = self.memo.get(key)
        if r is None:
            self.nev += 1
            r = self._ev(self.D[i], route)
            self.memo[key] = r
        return r

    def _ev(self, d, route):
        ci = d["ci"]
        cap = self.spec[ci][1]
        bmax = self.spec[ci][2]
        t = self.t
        b = d["b"]
        w = d["w"]
        a = d["at"]
        own = d["cargo"]
        O = self.O
        P = self.P
        pts = 0.0
        used = 0.0
        for h, seq in route:
            if h is None:
                s = self._seq(ci, a, seq, t, w)
                if s is None or s[5] + P["reserve_air"] > b:
                    return -INF
                t, e, a, w, g, _ = s
                b -= e
                used += e
                pts += g
                continue
            res = P["reserve"]
            opts = []
            if a == h:
                opts.append((t, b, 0.0))
            else:
                g = self.leg(ci, a, h, t)
                if g is not None:
                    e = g[1] + g[2] * w
                    if b - e >= P["reserve_air"]:
                        opts.append((t + g[0], b - e, e + 600 * g[3]))
            add = 0.0
            fresh = False
            for o in seq:
                if o not in own and not O[o]["recon"]:
                    add += O[o]["w"]
                    fresh = True
            if w + add > cap + 1e-6:
                return -INF
            sol = self._trip(ci, h, seq, opts[0], w + add, fresh, bmax, res) if opts else None
            if sol is None or (sol[6] > 6 and a != h):
                # recharge at another hub on the way
                for h2 in self.hubs:
                    if h2 == h:
                        continue
                    if a == h2:
                        t1, b1, e1 = t, b, 0.0
                    else:
                        g = self.leg(ci, a, h2, t)
                        if g is None:
                            continue
                        e1 = g[1] + g[2] * w
                        if b - e1 < P["reserve_air"]:
                            continue
                        t1, b1 = t + g[0], b - e1
                    for fill in (0.6, 1.0):
                        amt = bmax * fill - b1
                        if amt <= 0:
                            continue
                        t2 = self._charge(h2, t1, amt)
                        b2 = min(bmax, b1 + 9.0 * math.ceil(amt / 9.0))
                        if t2 >= self.T:
                            continue
                        g = self.leg(ci, h2, h, t2)
                        if g is None:
                            continue
                        e2 = g[1] + g[2] * w
                        if b2 - e2 < res:
                            continue
                        s2 = self._trip(ci, h, seq, (t2 + g[0], b2 - e2, e1 + e2 + 600 * g[3]), w + add, fresh, bmax, res)
                        if s2 is not None and (sol is None or s2[4] > sol[4] + 1e-9):
                            sol = s2
            if sol is None:
                return -INF
            t, b, a, w, g, e, _ = sol
            pts += g
            used += e
        hm = self._home(ci, a, t, w)
        if hm[0] + 1.0 > b and b < 1.0 * (self.T - t) + 2.0:
            return -INF
        tend = min(self.T, t + hm[1])
        if t >= self.T - 12:
            hm = (0.0, 0, None)
        used += hm[0]
        M = self.M[ci]
        lack = (bmax - (b - hm[0])) / 9.0 * P["mu_batt"]
        cost = M[tend] - M[self.t] + (M[tend + 1] - M[tend]) * lack
        return pts - cost - P["lam_e"] * used

    def _trip(self, ci, h, seq, opt, w, fresh, bmax, res):
        t, b, e0 = opt
        ld = 1 if fresh else 0
        c = t
        s = None
        for _ in range(4):
            if c >= self.T:
                return None
            s = self._seq(ci, h, seq, c + ld, w)
            if s is None or s[5] + res > bmax:
                return None
            lack = s[5] + res - b
            c2 = self._charge(h, t, lack)
            if c2 <= c:
                break
            c = c2
        else:
            return None
        got = min(bmax, b + 9.0 * max(0, math.ceil((s[5] + res - b) / 9.0 - 1e-9)))
        return (s[0], got - s[1], s[2], s[3], s[4], e0 + s[1], c - t)

    # ---------------------------------------------------------------- search
    def _ways(self, i, route, oid):
        o = self.O[oid]
        d = self.D[i]
        n = len(route)
        ci = d["ci"]
        if o["w"] > self.spec[ci][1]:
            return
        mine = oid in d["cargo"]
        if mine or o["recon"]:
            for k, (h, seq) in enumerate(route):
                for p in range(len(seq) + 1):
                    yield route[:k] + ((h, seq[:p] + (oid,) + seq[p:]),) + route[k + 1:]
            if not (n and route[0][0] is None):
                yield ((None, (oid,)),) + route
            if mine and d["low"]:
                for h in self.hubs:
                    yield ((h, (oid,)),) + route
            return
        hub = o["hub"]
        cap = self.spec[ci][1]
        for k, (h, seq) in enumerate(route):
            if h == hub:
                s = o["w"]
                for q in seq:
                    s += self.O[q]["w"]
                if s <= cap + 1e-6 and len(seq) < 7:
                    for p in range(len(seq) + 1):
                        yield route[:k] + ((h, seq[:p] + (oid,) + seq[p:]),) + route[k + 1:]
        if n and route[0][0] is None and d["dock"] == hub and d["w"] + o["w"] <= cap + 1e-6:
            seq = route[0][1]
            for p in range(len(seq) + 1):
                yield ((hub, seq[:p] + (oid,) + seq[p:]),) + route[1:]
        if n < self.P["max_trips"] + (1 if n and route[0][0] is None else 0):
            for k in range(1 if n and route[0][0] is None else 0, n + 1):
                yield route[:k] + ((hub, (oid,)),) + route[k:]

    def _best(self, i, route, oid):
        key = (i, route, oid)
        r = self.ins.get(key)
        if r is None:
            base = self.ev(i, route)
            bs = -INF
            br = None
            for c in self._ways(i, route, oid):
                s = self.ev(i, c)
                if s > bs:
                    bs = s
                    br = c
            r = (bs - base if br is not None and base > -INF else (bs + 1000.0 if br is not None else -INF), br)
            self.ins[key] = r
        return r

    def _fill(self, R, pool, noise):
        """Greedy insertion of the pool into the routes R (dict)."""
        rng = self.rng
        pool = list(pool)
        cand = {}
        for oid in pool:
            own = self.owner.get(oid)
            ds = (own,) if own is not None else self.ids
            cand[oid] = {i: self._best(i, R[i], oid) for i in ds}
        while pool:
            top = None
            for oid in pool:
                b1 = -INF
                bi = None
                b2 = 0.0
                for i, c in cand[oid].items():
                    if c[0] > b1:
                        b2 = max(0.0, b1)
                        b1 = c[0]
                        bi = i
                    elif c[0] > b2:
                        b2 = c[0]
                if bi is None or b1 <= 0.02:
                    continue
                sc = b1 + 0.5 * (b1 - b2)
                if noise:
                    sc *= 1.0 + noise * (rng.random() - 0.5)
                if top is None or sc > top[0]:
                    top = (sc, oid, bi)
            if top is None:
                break
            _, oid, i = top
            R[i] = cand[oid][i][1]
            pool.remove(oid)
            for q in pool:
                if i in cand[q]:
                    cand[q][i] = self._best(i, R[i], q)
        return pool

    @staticmethod
    def _drop(route, gone):
        out = []
        for h, seq in route:
            s = tuple(q for q in seq if q not in gone)
            if s:
                out.append((h, s))
        return tuple(out)

    def _search(self, limit):
        R = {}
        used = set()
        for i in self.ids:
            r = self.plan.get(i, ())
            live = []
            own = self.D[i]["cargo"]
            for h, seq in r:
                s = tuple(q for q in seq if q in self.O and self.owner.get(q, i) == i and q not in used)
                if h is not None and s and all(q in own for q in s):
                    # everything already on board: deliver unless a charge stop is due
                    if self.D[i]["dock"] == h or not self.D[i]["low"]:
                        h = None
                if s:
                    used.update(s)
                    if live and h is None and live[-1][0] is None:
                        live[-1] = (None, live[-1][1] + s)
                    else:
                        live.append((h, s))
            r = tuple(live)
            while r and self.ev(i, r) == -INF:
                h, seq = r[-1]
                used.difference_update(seq[-1:])
                r = r[:-1] + (((h, seq[:-1]),) if len(seq) > 1 else ())
            R[i] = r
        pool = [q for q in self.O if q not in used]
        pool = self._fill(R, pool, 0.0)
        cur = sum(self.ev(i, R[i]) for i in self.ids if self.ev(i, R[i]) > -INF)
        best, bestR = cur, dict(R)
        rng = self.rng
        it = 0
        temp = self.P["temp"]
        while self.nev < limit and it < 60:
            it += 1
            asg = [(q, i) for i in self.ids for _, s in R[i] for q in s]
            if not asg:
                break
            S = dict(R)
            mode = rng.random()
            q0, i0 = asg[rng.randrange(len(asg))]
            gone = {q0}
            if mode < 0.3:
                gone.update(q for q, i in asg if i == i0)
            elif mode < 0.45:
                i1 = asg[rng.randrange(len(asg))][1]
                gone.update(q for q, i in asg if i == i0 or i == i1)
            else:
                x, y = self.node[q0]
                hb = self.O[q0]["hub"]
                near = sorted(
                    asg,
                    key=lambda c: (math.hypot(self.node[c[0]][0] - x, self.node[c[0]][1] - y)
                                   + (0 if self.O[c[0]]["hub"] == hb else 150)) * (0.5 + rng.random()),
                )
                gone.update(q for q, _ in near[: rng.randrange(1, 5)])
            for i in self.ids:
                S[i] = self._drop(S[i], gone)
            # forced sampling: a random unassigned order goes first now and then
            rest = self._fill(S, list(gone) if False else sorted(gone) + pool, 0.5)
            new = 0.0
            for i in self.ids:
                e = self.ev(i, S[i])
                if e == -INF:
                    if self.ev(i, R[i]) > -INF:
                        new = -INF
                        break
                    continue
                new += e
            f = temp * (1.0 - self.nev / max(1.0, limit))
            if new > cur + 1e-9 or (new > -INF and f > 0 and rng.random() < math.exp(min(0.0, (new - cur) / f))):
                R, cur, pool = S, new, rest
                if cur > best + 1e-9:
                    best, bestR = cur, dict(R)
        self.plan = bestR

    # ---------------------------------------------------------------- decide
    def decide(self, state):
        t = self.t = state["tick"]
        news = self._forecast(state)
        self.homes = {}
        self.seqs = {}
        self.memo = {}
        self.ins = {}
        self.nev = 0
        V = self.P["total_value"]
        O = {}
        lw = self.P["lam_w"]
        for o in state["orders"]:
            oid = o["id"]
            if oid not in self.seen:
                self.seen.add(oid)
                news = True
                self.node[oid] = (o["x"], o["y"])
                self.stop[oid] = 19.5
            hx, hy = self.node[o["origin_hub_id"]]
            O[oid] = {
                "hub": o["hub_id"], "w": o["weight"], "pw": PW.get(o["priority"], 1.0),
                "val": o["base_reward"] * PW.get(o["priority"], 1.0) / V,
                "dead": o["deadline_tick"], "expire": min(o["expire_tick"], self.T - 1),
                "span": max(1, o["deadline_tick"] - o["spawn_tick"]),
                "decay": o["decay_rate"] if o["perishable"] else 0.0,
                "first": o["first_loaded_tick"], "recon": False,
                "work": lw * (o["weight"] + 2.0) * math.hypot(o["x"] - hx, o["y"] - hy),
                "x": o["x"], "y": o["y"],
            }
        for z in state["recon_zones"]:
            zid = "Z:" + z["id"]
            self.node[zid] = (z["x"], z["y"])
            if zid not in self.seen:
                self.seen.add(zid)
                news = True
            if z["hidden_order_count"] > 0 and t < self.T - 35:
                O[zid] = {
                    "hub": None, "w": 0.0, "pw": 1.0, "val": self.P["recon"] * z["hidden_order_count"],
                    "expire": z["expire_tick"], "recon": True, "decay": 0.0, "first": None, "x": z["x"], "y": z["y"],
                }
        self.O = O
        self.owner = {}
        self.D = {}
        self.ids = []
        for d in state["drones"]:
            if d["crashed"]:
                self.plan.pop(d["id"], None)
                continue
            i = d["id"]
            self.ids.append(i)
            ci = CLS.index(d["drone_class"])
            dock = None
            for h in self.hubs:
                if math.hypot(d["x"] - self.node[h][0], d["y"] - self.node[h][1]) <= 24.9:
                    dock = h
                    break
            for q in d["cargo"]:
                self.owner[q] = i
            self.D[i] = {
                "ci": ci, "b": d["battery"], "w": d["payload_weight"], "cargo": frozenset(d["cargo"]),
                "at": dock if dock else (d["x"], d["y"]), "dock": dock, "x": d["x"], "y": d["y"],
                "low": d["battery"] < 0.6 * self.spec[ci][2],
            }
        if not self.ids:
            return []
        self._search(self.P["ev_event"] if news else self.P["ev_quiet"])
        return [self._act(i) for i in self.ids]

    def _act(self, i):
        d = self.D[i]
        t = self.t
        route = self.plan.get(i, ())
        ci = d["ci"]
        bmax = self.spec[ci][2]
        dock = d["dock"]
        x, y = d["x"], d["y"]
        planned = [q for _, s in route for q in s]
        # deliver anything on board that is in reach
        drop = [q for q in d["cargo"] if q in self.O and math.hypot(x - self.O[q]["x"], y - self.O[q]["y"]) <= 19.99]
        if drop:
            bad = dock is None and any(z[3] <= t <= z[4] and math.hypot(x - z[0], y - z[1]) <= z[2] for z in self.Z)
            q = max(drop, key=lambda k: (self.value(k, t, t), k))
            if not bad and self.value(q, t, t) > 0 and d["b"] > 1.0:
                return {"type": "DELIVER", "drone_id": i, "order_id": q, "debug_label": "deliver"}
        if route:
            self.dest.pop(i, None)
            h, seq = route[0]
            if h is None:
                return self._move(i, seq[0], route)
            if dock == h:
                fresh = [q for q in seq if q not in d["cargo"] and not self.O[q]["recon"]]
                s = self._seq(ci, h, seq, t + (1 if fresh else 0), d["w"] + sum(self.O[q]["w"] for q in fresh))
                need = (s[5] if s is not None else bmax) + self.P["reserve"]
                if d["b"] + 1e-6 >= min(need, bmax):
                    if fresh:
                        return {"type": "LOAD", "drone_id": i, "hub_id": h, "order_ids": fresh, "debug_label": "load"}
                    return self._move(i, seq[0], route)
                if self._power(h):
                    return {"type": "CHARGE", "drone_id": i, "hub_id": h, "debug_label": "charge"}
                r = self._detour(i, h)
                return r if r else {"type": "IDLE", "drone_id": i, "debug_label": "no_power"}
            # travelling to the next hub, perhaps through a charger
            g = self.leg(ci, d["at"], h, t)
            e = g[1] + g[2] * d["w"] if g is not None else INF
            if d["b"] - e >= self.P["reserve_air"] + (1.0 if dock else 0.0):
                if dock is not None and self._power(dock):
                    # top up here when the plan needs charging at the far end anyway
                    direct = self._trip_from(i, h, seq, (t + g[0], d["b"] - e))
                    if direct is None:
                        return {"type": "CHARGE", "drone_id": i, "hub_id": dock, "debug_label": "charge"}
                return self._move(i, h, route)
            if dock is not None:
                if self._power(dock) and d["b"] < bmax:
                    return {"type": "CHARGE", "drone_id": i, "hub_id": dock, "debug_label": "charge"}
                r = self._detour(i, dock)
                return r if r else {"type": "IDLE", "drone_id": i, "debug_label": "wait"}
            return self._land(i)
        del planned
        if dock is not None and dock == self.dest.get(i):
            self.dest.pop(i)
        if dock is not None:
            junk = [q for q in d["cargo"] if q in self.O]
            if junk:
                return {"type": "UNLOAD", "drone_id": i, "hub_id": dock, "order_ids": sorted(junk), "debug_label": "unload"}
            r = self._shift(i, dock)
            if r is not None:
                return r
            if d["b"] < bmax - 0.01 and self._power(dock):
                return {"type": "CHARGE", "drone_id": i, "hub_id": dock, "debug_label": "top_up"}
            return {"type": "IDLE", "drone_id": i, "debug_label": "idle"}
        h = self.dest.get(i)
        if h is not None:
            g = self.leg(ci, d["at"], h, t)
            if g is not None and not g[3] and d["b"] > g[1] + self.P["reserve_air"]:
                return self._move(i, h, ())
        return self._land(i)

    def _shift(self, i, dock):
        """Move an idle drone out of a hub about to close, or to an unattended hub."""
        d = self.D[i]
        t = self.t
        if t > self.T - 40:
            return None
        hx, hy = self.node[dock]
        shut = [z for z in self.Z if t < z[3] <= t + 9 and math.hypot(d["x"] - z[0], d["y"] - z[1]) <= z[2] + 3]
        held = [z for z in self.Z if z[3] <= t <= z[4] and math.hypot(d["x"] - z[0], d["y"] - z[1]) <= z[2] + 3]
        if held:
            return None
        crowd = {h: 0 for h in self.hubs}
        for j in self.ids:
            r = self.plan.get(j, ())
            h = self.dest.get(j)
            if h is None:
                for hb, _ in r:
                    if hb is not None:
                        h = hb
                if h is None:
                    q = self.D[j]
                    h = min(self.hubs, key=lambda k: math.hypot(self.node[k][0] - q["x"], self.node[k][1] - q["y"]))
            crowd[h] += 1
        if not shut:
            if not self.P["spread"] or d["b"] < 0.75 * self.spec[d["ci"]][2] or crowd[dock] < 3:
                return None
        best = None
        for h in self.hubs:
            if h == dock:
                continue
            if any(z[4] >= t and math.hypot(self.node[h][0] - z[0], self.node[h][1] - z[1]) <= z[2] + 25 for z in self.Z):
                continue
            g = self.leg(d["ci"], dock, h, t)
            if g is None or g[3] or g[1] + self.P["reserve"] > d["b"]:
                continue
            if not shut and (crowd[h] > 0 or not self._power(h)):
                continue
            c = (crowd[h], g[0])
            if best is None or c < best[0]:
                best = (c, h)
        if best is None:
            return None
        self.dest[i] = best[1]
        return self._move(i, best[1], ())

    def _trip_from(self, i, h, seq, opt):
        d = self.D[i]
        fresh = [q for q in seq if q not in d["cargo"] and not self.O[q]["recon"]]
        w = d["w"] + sum(self.O[q]["w"] for q in fresh)
        ci = d["ci"]
        return self._trip(ci, h, seq, (opt[0], opt[1], 0.0), w, bool(fresh), self.spec[ci][2], self.P["reserve"])

    def _power(self, h):
        return not any(hb == h and s <= self.t <= e for hb, s, e in self.outs.values())

    def _detour(self, i, h):
        """Leave a dark hub for a powered one when that beats waiting."""
        d = self.D[i]
        ends = [e for hb, s, e in self.outs.values() if hb == h and s <= self.t <= e]
        wait = max(ends) - self.t if ends else 0
        best = None
        for h2 in self.hubs:
            if h2 == h or not self._power(h2):
                continue
            g = self.leg(d["ci"], h, h2, self.t)
            if g is None or g[3] or g[1] + g[2] * d["w"] + self.P["reserve"] > d["b"]:
                continue
            if best is None or g[0] < best[0]:
                best = (g[0], h2)
        if best is not None and best[0] < wait:
            return self._move(i, best[1], ())
        return None

    def _land(self, i):
        d = self.D[i]
        t = self.t
        left = self.T - t
        if left <= 12 and d["b"] > 1.5 * left + 2.0 and not any(
            math.hypot(d["x"] - z[0], d["y"] - z[1]) <= z[2] and z[4] >= t for z in self.Z
        ):
            return {"type": "IDLE", "drone_id": i, "debug_label": "hold"}
        best = None
        for h in self.hubs:
            g = self.leg(d["ci"], d["at"], h, t)
            if g is None:
                continue
            e = g[1] + g[2] * d["w"]
            c = g[0] + 0.15 * e + 40 * g[3] + (0 if self._power(h) else 6)
            if d["b"] < e + 0.8:
                c += 1000 + e
            if best is None or c < best[0]:
                best = (c, h)
        if (best is None or best[0] > 900) and d["b"] > 0.62 * left + 0.5 and not any(
            math.hypot(d["x"] - s[t][0], d["y"] - s[t][1]) <= s[t][2] + 60 for s in self.storm
        ):
            return {"type": "IDLE", "drone_id": i, "debug_label": "hold"}
        return self._move(i, best[1] if best else self.hubs[0], ())

    def _after(self, i, tgt, route):
        """Point the drone will want to reach once it is done at tgt."""
        flat = []
        for h, seq in route:
            if h is not None:
                flat.append(h)
            flat.extend(seq)
        if tgt in flat:
            k = flat.index(tgt)
            for q in flat[k + 1:]:
                if q != tgt:
                    return self.node[q]
        if tgt in self.pads:
            return None
        x, y = self.node[tgt]
        return min((self.node[h] for h in self.hubs), key=lambda p: math.hypot(p[0] - x, p[1] - y))

    def _polish(self, x, y, v, t, q, rad, nxt):
        """Pick the best landing point of a last hop inside the target disc."""
        w = self.wind[t]
        for tab in self.storm:
            if math.hypot(x - tab[t][0], y - tab[t][1]) <= tab[t][2]:
                v *= 0.55
                break
        m = math.hypot(nxt[0] - q[0], nxt[1] - q[1]) or 1.0
        rr = min(rad, m)
        ux, uy = (nxt[0] - q[0]) / m, (nxt[1] - q[1]) / m
        for f in (1.0, 0.75, 0.5, 0.25, 0.0):
            px, py = q[0] + ux * rr * f, q[1] + uy * rr * f
            ax, ay = px - w[0], py - w[1]
            if not (0.0 <= ax <= 1000.0 and 0.0 <= ay <= 1000.0 and 0.0 <= px <= 1000.0 and 0.0 <= py <= 1000.0):
                continue
            if math.hypot(ax - x, ay - y) > v - 0.01:
                continue
            if any(z[3] <= t + 2 and t <= z[4] and _hits(x, y, px, py, z[0], z[1], z[2] + 1) for z in self.Z):
                continue
            if any(_hits(x, y, px, py, s[t][0], s[t][1], s[t][2]) for s in self.storm):
                continue
            return ax, ay
        return None

    def _move(self, i, tgt, route):
        d = self.D[i]
        ci = d["ci"]
        q = self.node[tgt]
        stop = self.stop.get(tgt)
        if stop is None:
            stop = self.spec[ci][4] - 2.0
        t = self.t
        v = self.spec[ci][0]
        x, y = d["x"], d["y"]
        if math.hypot(q[0] - x, q[1] - y) <= stop:
            stop = 1.0
        r0 = self._roll(ci, x, y, q[0], q[1], stop, t, False)
        r1 = self._roll(ci, x, y, q[0], q[1], stop, t, True) if self.storm else None
        avoid = False
        if r1 is not None and (r0 is None or r1[0] + 0.12 * r1[1] + 40 * r1[3] < r0[0] + 0.12 * r0[1] + 40 * r0[3]):
            avoid = True
        if r0 is not None and r1 is not None and tgt in self.pads and d["b"] < r0[1] + r0[2] * d["w"] + 4.0:
            avoid = r1[1] + r1[2] * d["w"] < r0[1] + r0[2] * d["w"]
        s = self._step(x, y, q[0], q[1], stop, v, t, avoid)
        ax, ay = s[2], s[3]
        if math.hypot(s[0] - q[0], s[1] - q[1]) <= stop + 0.05 and stop > 2.0 and stop < 30.0:
            nxt = self._after(i, tgt, route)
            if nxt is not None:
                p = self._polish(x, y, v, t, q, stop, nxt)
                if p is not None:
                    ax, ay = p
        return {"type": "MOVE", "drone_id": i, "x": float(ax), "y": float(ay), "debug_label": "to_" + str(tgt)[:20]}
