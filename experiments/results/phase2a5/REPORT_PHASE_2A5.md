# Phase 2A.5 — warning lookahead and NFZ escape (Python 3.12.3)

## Result
`candidate_nfz_v3.py` = v2 plus `_lookahead` and `_escape`. `candidate_nfz_v2.py` is unchanged.

|set|bot|avg|min|J|crash|invalid|nfz|
|---|---|---|---|---|---|---|---|
|public|E2|516.93|482.79|506.69|0|0|0|
|public|v2|541.76|511.19|532.59|0|0|0|
|public|v3|541.76|511.19|532.59|0|0|0|
|synthetic|E2|472.87|385.33|446.61|0|0|1|
|synthetic|v2|501.65|427.55|479.42|0|0|0|
|synthetic|v3|501.87|427.55|479.58|0|0|0|

The +0.16 synthetic J is too small to treat as a score gain (one map up 4.51, one down 0.14). v3 is a safety change.

|suite (hits / crashes / deliveries)|E2|v2|v3|
|---|---|---|---|
|existing adversarial, 17 cases|49/4/7|25/4/7|22/4/7|
|warning grid, 96 cases|272/0/72|68/0/56|0/0/69|
|no warning lead, 4 cases|12/0/4|6/0/3|7/0/4|
|SCOUT B1, B2, B3, D1|13/2/0|13/2/0|11/1/0|

## Root causes
- E6 (CONFIRMED): v2's post-filter tests only `world.nfzs(0)`, so a warned zone is ignored until it is active. `World.nfzs(k)` already held the future zones. v3: 3 hits -> 0, delivery kept.
- B2 with SCOUT (CONFIRMED): survivable, but v2 crashes because its survivability test assumes straight flight to a hub from the next tick. v3 holds an escape heading for 1-8 ticks first: survives, 3 hits.

## B1-B3 and D1 feasibility (as injected: pub_01 geometry, start 200 units from hub 0)
|drone|B1, B2, B3|D1|
|---|---|---|
|RUNNER (the drone the tests use)|impossible (energy >= 38.92 > 35)|impossible (>= 15.13 > 14)|
|HEAVY|impossible|impossible|
|SCOUT|survivable (engine replay)|UNKNOWN (bound 12.83 < 14, search found no path)|

"Impossible" is DERIVED from lower bounds in `energy_bound.py` (distance, base drain, half speed and +6 per tick inside a zone). It applies to these states only.

## Warning semantics (CONFIRMED by source)
Zones are visible from `warn_tick` to `end_tick`; status is WARNING before `start_tick`. A step at tick t uses zones with start <= t <= end. The private-map lead time is UNKNOWN.

## Regressions and risks
- 3 warning cases lose the delivery that v2 makes without hits: heavy cargo, wind (4,4), battery 45, activation at t=1, 2, 3. Cause not investigated.
- With no warning lead, v3 takes 1 more hit than v2 at t=1 (and delivers where v2 does not).
- The grid uses one zone size and position per load state, ends at tick 60, and is synthetic. v3 was tuned while looking at these cases; no held-out set.
- Routes use one waypoint or a wait; multi-zone oscillation is untested. Candidate routes aim around the current goal only.
- B1, B3 (SCOUT) still take 3 hits.
- Private maps untested. No guarantee against crashes.

## Checks
- `run.py --check`: passed (pub_01): security, sandbox load, timing (avg 1.18 ms, max 3.40 ms per tick), determinism, score 561.41.
- `checks_v3.py`: 24 scenarios, run twice, no nondeterminism.
- Python 3.9: grammar parse only. Not executed on 3.9 or 3.13.

## Commands (from `experiments/`, R=../reference/decode-the-storm-main)
    python3 run_all.py --repo $R --json results/comparison_v3_py312.json
    python3 v3_tests.py --repo $R
    python3 escape_search.py --repo $R
    python3 energy_bound.py --repo $R
    python3 checks_v3.py --repo $R
    python3 $R/run.py --bot candidate_nfz_v3.py --check

## Public maps
|map|E2|v2|v3|v3 deliv/SLA/eff/nfz/crash/invalid/cpu_s|
|---|---|---|---|---|
|pub_01_valley_ops|513.61|561.41|561.41|91/109.31/86.99/0/0/0/0.3|
|pub_02_gale_corridor|554.95|576.6|576.6|88/119.54/85.57/0/0/0/0.56|
|pub_03_cold_chain_surge|516.38|517.83|517.83|92/92.46/84.12/0/0/0/0.24|
|pub_04_frontier_relay|482.79|511.19|511.19|66/96.68/89.88/0/0/0/0.57|

## Synthetic variants (NOT private maps)
|map|E2|v2|v3|v3 deliv/SLA/eff/nfz/crash/invalid/cpu_s|
|---|---|---|---|---|
|pub_01_valley_ops__T1-budget|475.6|507.94|507.94|72/91.69/84.59/0/0/0/0.27|
|pub_01_valley_ops__T2-heavy|493.93|527.13|527.13|80/99.34/88.79/0/0/0/0.31|
|pub_01_valley_ops__T3-1pad|492.92|510.94|510.94|81/90.54/84.52/0/0/0/0.4|
|pub_01_valley_ops__T4-rotating|480.16|496.2|496.2|79/86.66/84.68/0/0/0/0.43|
|pub_01_valley_ops__T8-wind|491.14|546.28|546.28|88/103.2/86.32/0/0/0/0.34|
|pub_02_gale_corridor__T1-budget|475.68|477.44|477.44|73/82.47/84.41/0/0/0/0.48|
|pub_02_gale_corridor__T2-heavy|465.37|496.77|496.77|87/82.05/88.61/0/0/0/0.59|
|pub_02_gale_corridor__T3-1pad|518.39|537.26|537.26|86/104.5/84.08/0/0/0/0.64|
|pub_02_gale_corridor__T4-rotating|487.49|512.71|512.71|79/95.44/81.66/0/0/0/0.89|
|pub_02_gale_corridor__T8-wind|442.97|478.12|478.12|83/84.4/83.13/0/0/0/1.08|
|pub_03_cold_chain_surge__T1-budget|468.96|468.96|468.96|80/73.74/87.3/0/0/0/0.32|
|pub_03_cold_chain_surge__T2-heavy|508.09|539.63|539.63|93/99.08/89.52/0/0/0/0.39|
|pub_03_cold_chain_surge__T3-1pad|526.67|528.21|528.21|95/96.04/84.19/0/0/0/0.38|
|pub_03_cold_chain_surge__T4-rotating|459.73|486.69|486.69|83/83.88/83.2/0/0/0/0.4|
|pub_03_cold_chain_surge__T8-wind|551.34|552.42|552.42|96/103.91/88.55/0/0/0/0.45|
|pub_04_frontier_relay__T1-budget|419.18|472.37|472.37|59/82.74/91.62/0/0/0/0.6|
|pub_04_frontier_relay__T2-heavy|428.72|479.02|483.53|61/88.9/92.59/0/0/0/0.8|
|pub_04_frontier_relay__T3-1pad|416.3|492.96|492.96|60/89.71/88.58/0/0/0/0.86|
|pub_04_frontier_relay__T4-rotating|469.49|494.49|494.35|65/89.16/87.09/0/0/0/0.93|
|pub_04_frontier_relay__T8-wind|385.33|427.55|427.55|56/68.1/83.07/0/0/0/0.97|

## Per case: hits/crash/delivered
|case|E2|v2|v3|
|---|---|---|---|
|A1 block, detour exists|0/0/0|0/0/0|0/0/0|
|A2 huge wall|0/0/0|0/0/0|0/0/0|
|A3 temporary (8 ticks)|0/0/0|0/0/0|0/0/0|
|B1 inside|4/1/0|4/1/0|4/1/0|
|B2 overlap inside|5/1/0|5/1/0|5/1/0|
|B3 inside, side wind|4/1/0|4/1/0|4/1/0|
|C1 ends this tick|1/0/0|0/0/0|0/0/0|
|C2 starts next tick|0/0/0|0/0/0|0/0/0|
|D1 low batt + block|2/1/0|2/1/0|2/1/0|
|D2 wind + block|0/0/0|0/0/0|0/0/0|
|E1 cargo, block|4/0/1|0/0/1|0/0/1|
|E2 cargo, tight expiry|4/0/1|0/0/1|0/0/1|
|E3 cargo, inside|6/0/1|3/0/1|3/0/1|
|E4 cargo, overlap|7/0/1|4/0/1|4/0/1|
|E5 cargo, ends tick 5|4/0/1|0/0/1|0/0/1|
|E6 cargo, starts t=2|4/0/1|3/0/1|0/0/1|
|E7 cargo, storm+block|4/0/1|0/0/1|0/0/1|
|t=1 empty wind=(0, 0) batt=35 ttl=200|0/0/0|0/0/0|0/0/0|
|t=1 empty wind=(4, 4) batt=35 ttl=200|0/0/0|0/0/0|0/0/0|
|t=1 empty wind=(-5, 5) batt=35 ttl=200|0/0/0|0/0/0|0/0/0|
|t=1 light wind=(0, 0) batt=999 ttl=200|6/0/1|1/0/0|0/0/1|
|t=1 light wind=(0, 0) batt=45 ttl=200|7/0/1|0/0/0|0/0/1|
|t=1 light wind=(0, 0) batt=999 ttl=10|6/0/1|1/0/1|0/0/1|
|t=1 light wind=(4, 4) batt=999 ttl=200|5/0/1|1/0/1|0/0/1|
|t=1 light wind=(4, 4) batt=45 ttl=200|6/0/1|0/0/1|0/0/1|
|t=1 light wind=(4, 4) batt=999 ttl=10|5/0/1|1/0/0|0/0/1|
|t=1 light wind=(-5, 5) batt=999 ttl=200|7/0/1|1/0/0|0/0/1|
|t=1 light wind=(-5, 5) batt=45 ttl=200|7/0/1|0/0/0|0/0/1|
|t=1 light wind=(-5, 5) batt=999 ttl=10|7/0/1|1/0/1|0/0/1|
|t=1 heavy wind=(0, 0) batt=999 ttl=200|6/0/1|1/0/1|0/0/1|
|t=1 heavy wind=(0, 0) batt=45 ttl=200|7/0/1|0/0/0|0/0/1|
|t=1 heavy wind=(0, 0) batt=999 ttl=10|6/0/1|1/0/1|0/0/1|
|t=1 heavy wind=(4, 4) batt=999 ttl=200|5/0/1|1/0/1|0/0/1|
|t=1 heavy wind=(4, 4) batt=45 ttl=200|6/0/1|0/0/1|0/0/0|
|t=1 heavy wind=(4, 4) batt=999 ttl=10|5/0/1|1/0/0|0/0/1|
|t=1 heavy wind=(-5, 5) batt=999 ttl=200|7/0/1|1/0/1|0/0/1|
|t=1 heavy wind=(-5, 5) batt=45 ttl=200|7/0/1|0/0/0|0/0/1|
|t=1 heavy wind=(-5, 5) batt=999 ttl=10|7/0/1|1/0/1|0/0/1|
|t=2 empty wind=(0, 0) batt=35 ttl=200|0/0/0|0/0/0|0/0/0|
|t=2 empty wind=(4, 4) batt=35 ttl=200|0/0/0|0/0/0|0/0/0|
|t=2 empty wind=(-5, 5) batt=35 ttl=200|0/0/0|0/0/0|0/0/0|
|t=2 light wind=(0, 0) batt=999 ttl=200|4/0/1|3/0/1|0/0/1|
|t=2 light wind=(0, 0) batt=45 ttl=200|7/0/1|0/0/0|0/0/1|
|t=2 light wind=(0, 0) batt=999 ttl=10|4/0/1|3/0/1|0/0/1|
|t=2 light wind=(4, 4) batt=999 ttl=200|4/0/1|3/0/1|0/0/1|
|t=2 light wind=(4, 4) batt=45 ttl=200|6/0/1|0/0/1|0/0/1|
|t=2 light wind=(4, 4) batt=999 ttl=10|4/0/1|3/0/1|0/0/1|
|t=2 light wind=(-5, 5) batt=999 ttl=200|5/0/1|2/0/1|0/0/1|
|t=2 light wind=(-5, 5) batt=45 ttl=200|7/0/1|0/0/0|0/0/1|
|t=2 light wind=(-5, 5) batt=999 ttl=10|5/0/1|2/0/1|0/0/1|
|t=2 heavy wind=(0, 0) batt=999 ttl=200|4/0/1|3/0/1|0/0/1|
|t=2 heavy wind=(0, 0) batt=45 ttl=200|7/0/1|0/0/0|0/0/1|
|t=2 heavy wind=(0, 0) batt=999 ttl=10|4/0/1|3/0/1|0/0/1|
|t=2 heavy wind=(4, 4) batt=999 ttl=200|4/0/1|3/0/1|0/0/1|
|t=2 heavy wind=(4, 4) batt=45 ttl=200|6/0/1|0/0/1|0/0/0|
|t=2 heavy wind=(4, 4) batt=999 ttl=10|4/0/1|3/0/1|0/0/1|
|t=2 heavy wind=(-5, 5) batt=999 ttl=200|5/0/1|2/0/1|0/0/1|
|t=2 heavy wind=(-5, 5) batt=45 ttl=200|7/0/1|0/0/0|0/0/1|
|t=2 heavy wind=(-5, 5) batt=999 ttl=10|5/0/1|2/0/1|0/0/1|
|t=3 empty wind=(0, 0) batt=35 ttl=200|0/0/0|0/0/0|0/0/0|
|t=3 empty wind=(4, 4) batt=35 ttl=200|0/0/0|0/0/0|0/0/0|
|t=3 empty wind=(-5, 5) batt=35 ttl=200|0/0/0|0/0/0|0/0/0|
|t=3 light wind=(0, 0) batt=999 ttl=200|2/0/1|2/0/1|0/0/1|
|t=3 light wind=(0, 0) batt=45 ttl=200|7/0/1|0/0/0|0/0/1|
|t=3 light wind=(0, 0) batt=999 ttl=10|2/0/1|2/0/1|0/0/1|
|t=3 light wind=(4, 4) batt=999 ttl=200|2/0/1|2/0/1|0/0/1|
|t=3 light wind=(4, 4) batt=45 ttl=200|6/0/1|0/0/1|0/0/1|
|t=3 light wind=(4, 4) batt=999 ttl=10|2/0/1|2/0/1|0/0/1|
|t=3 light wind=(-5, 5) batt=999 ttl=200|3/0/1|2/0/1|0/0/1|
|t=3 light wind=(-5, 5) batt=45 ttl=200|7/0/1|0/0/0|0/0/1|
|t=3 light wind=(-5, 5) batt=999 ttl=10|3/0/1|2/0/1|0/0/1|
|t=3 heavy wind=(0, 0) batt=999 ttl=200|2/0/1|2/0/1|0/0/1|
|t=3 heavy wind=(0, 0) batt=45 ttl=200|7/0/1|0/0/0|0/0/1|
|t=3 heavy wind=(0, 0) batt=999 ttl=10|2/0/1|2/0/1|0/0/1|
|t=3 heavy wind=(4, 4) batt=999 ttl=200|2/0/1|2/0/1|0/0/1|
|t=3 heavy wind=(4, 4) batt=45 ttl=200|6/0/1|0/0/1|0/0/0|
|t=3 heavy wind=(4, 4) batt=999 ttl=10|2/0/1|2/0/1|0/0/1|
|t=3 heavy wind=(-5, 5) batt=999 ttl=200|3/0/1|2/0/1|0/0/1|
|t=3 heavy wind=(-5, 5) batt=45 ttl=200|7/0/1|0/0/0|0/0/1|
|t=3 heavy wind=(-5, 5) batt=999 ttl=10|3/0/1|2/0/1|0/0/1|
|t=5 empty wind=(0, 0) batt=35 ttl=200|0/0/0|0/0/0|0/0/0|
|t=5 empty wind=(4, 4) batt=35 ttl=200|0/0/0|0/0/0|0/0/0|
|t=5 empty wind=(-5, 5) batt=35 ttl=200|0/0/0|0/0/0|0/0/0|
|t=5 light wind=(0, 0) batt=999 ttl=200|0/0/1|0/0/1|0/0/1|
|t=5 light wind=(0, 0) batt=45 ttl=200|0/0/1|0/0/1|0/0/1|
|t=5 light wind=(0, 0) batt=999 ttl=10|0/0/1|0/0/1|0/0/1|
|t=5 light wind=(4, 4) batt=999 ttl=200|0/0/1|0/0/1|0/0/1|
|t=5 light wind=(4, 4) batt=45 ttl=200|0/0/1|0/0/1|0/0/1|
|t=5 light wind=(4, 4) batt=999 ttl=10|0/0/1|0/0/1|0/0/1|
|t=5 light wind=(-5, 5) batt=999 ttl=200|0/0/1|0/0/1|0/0/1|
|t=5 light wind=(-5, 5) batt=45 ttl=200|0/0/1|0/0/1|0/0/1|
|t=5 light wind=(-5, 5) batt=999 ttl=10|0/0/1|0/0/1|0/0/1|
|t=5 heavy wind=(0, 0) batt=999 ttl=200|0/0/1|0/0/1|0/0/1|
|t=5 heavy wind=(0, 0) batt=45 ttl=200|0/0/1|0/0/1|0/0/1|
|t=5 heavy wind=(0, 0) batt=999 ttl=10|0/0/1|0/0/1|0/0/1|
|t=5 heavy wind=(4, 4) batt=999 ttl=200|0/0/1|0/0/1|0/0/1|
|t=5 heavy wind=(4, 4) batt=45 ttl=200|0/0/1|0/0/1|0/0/1|
|t=5 heavy wind=(4, 4) batt=999 ttl=10|0/0/1|0/0/1|0/0/1|
|t=5 heavy wind=(-5, 5) batt=999 ttl=200|0/0/1|0/0/1|0/0/1|
|t=5 heavy wind=(-5, 5) batt=45 ttl=200|0/0/1|0/0/1|0/0/1|
|t=5 heavy wind=(-5, 5) batt=999 ttl=10|0/0/1|0/0/1|0/0/1|
|t=1 light|6/0/1|1/0/0|2/0/1|
|t=2 light|4/0/1|3/0/1|3/0/1|
|t=3 light|2/0/1|2/0/1|2/0/1|
|t=5 light|0/0/1|0/0/1|0/0/1|
|SCOUT B1 inside|3/0/0|3/0/0|3/0/0|
|SCOUT B2 overlap inside|5/1/0|5/1/0|3/0/0|
|SCOUT B3 inside, side wind|3/0/0|3/0/0|3/0/0|
|SCOUT D1 low batt + block|2/1/0|2/1/0|2/1/0|
