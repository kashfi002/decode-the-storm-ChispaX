# Decode the Storm: reproduction and audit, 28 Dec 2026

Labels: CONFIRMED = run or read in source here. DERIVED = follows from confirmed facts. HYPOTHESIS = plausible, untested. UNKNOWN.
No controller, harness or repository file was changed. Variants were scratch copies. Repository SHA-256 hashes match before and after the runs.

## 1. Reproduction (CONFIRMED, Python 3.13.18 and 3.9.25)
| config | avg | min | J | crashes | invalid | NFZ |
|---|---|---|---|---|---|---|
| E0 | 173.49 | 100.22 | 151.51 | 36 | 0 | 0 |
| OFF | 173.49 | 100.22 | 151.51 | 36 | 0 | 0 |
| E1 | 508.7 | 468.64 | 496.68 | 0 | 0 | 0 |
| E1-noexpiry | 494.31 | 449.24 | 480.79 | 0 | 0 | 0 |
| E2-alone | 219.53 | 105.22 | 185.24 | 33 | 0 | 0 |
| E2 | 516.93 | 482.79 | 506.69 | 0 | 0 | 0 |
| E3 | 498.25 | 434.49 | 479.12 | 0 | 25 | 0 |
| E4 | 498.25 | 434.49 | 479.12 | 0 | 25 | 0 |

Differences from the recorded JSON, excluding timing: main 0 of 480, reserve sweep 0 of 480, margin variant 0 of 120; also 0 on 3.9.25.
E2 = FEASIBILITY, EXPIRY_CHECK, POWERED_HUB on; NEED_CHARGE, NFZ_REFUSE off; RESERVE=8.
The class defaults at safety_bot.py:173-178 are the E4 configuration (J 479.12, 25 invalid), although the module docstring calls them the submission configuration.

## 2. Python 3.9
- CONFIRMED: the controller runs on 3.9.25 through harness.py with identical scores.
- CONFIRMED: `run.py --check` and `run.py --all` crash on 3.9 at skyfleet/security.py:350 (`ast.MatchClass`, added in 3.10), for the stock bot.py too. The guide states Python 3.9+ (p1, p2).
- CONFIRMED: `--check --all` passes on 3.13.18 for an E2-default copy (timing, determinism, security scan).
- UNKNOWN: the judge's Python version.

## 3. Invalid actions in E3/E4
- CONFIRMED: one episode. pub_01, D06_H, O091, ticks 126-150. True distance 20.000127, observed 19.999572. The order expired.
- CONFIRMED: the engine tests the unrounded distance (engine.py, DELIVER branch); the observation rounds x and y to 3 decimals.
- DERIVED: distance error is at most about 0.00071, so a 0.001 margin covers it.
- CONFIRMED: margin 0.001 at safety_bot.py:407 gives E2 identical on all four maps; E3 J 479.17 with 0 invalid; synthetic E3 invalid 49 -> 0.
- CONFIRMED: margin 0.1 (the 19.9 variant) changes E2 as well: J 506.69 -> 510.77.
- LOAD/UNLOAD/CHARGE use the same rounded-position test against 25. DERIVED: same latent risk. CONFIRMED: 0 disagreements in 28,800 checks per configuration (E2, E3). A hub margin has not been tested.

## 4. NEED_CHARGE
| map | charge-for ticks | intentions | ended in LOAD | ticks waiting while another local order was feasible |
|---|---|---|---|---|
| pub_01 | 227 | 69 | 51 | 74 |
| pub_02 | 222 | 63 | 49 | 72 |
| pub_03 | 366 | 98 | 57 | 134 |
| pub_04 | 223 | 47 | 35 | 62 |

An intention is a distinct (drone, order) pair.
- CONFIRMED (code): safety_bot.py:435-451 waits for the highest-ranked order that charging can make feasible, even if a lower-ranked one is feasible now. The intention is not remembered between ticks.
- CONFIRMED: loading a feasible order first did not robustly help (J at R=0/4/8/16: 418.34/447.48/478.13/507.55, against 442.17/444.13/479.17/511.75).
- CONFIRMED: the gap to E2 depends on RESERVE (section 5).
- UNKNOWN: the main cause of the gap at R=8.

## 5. Sensitivity of J to RESERVE (small perturbations)
| config | R range | runs | mean J | sd | J range | mean min | crashes |
|---|---|---|---|---|---|---|---|
| E2 | 7-9 | 9 | 502.0 | 5.9 | 493.82-512.05 | 456.3 | 0 |
| E2 | 14-18 | 7 | 510.9 | 6.1 | 504.32-520.35 | 469.6 | 0 |
| E3 + 0.001 | 7-9 | 9 | 478.1 | 6.4 | 469.13-486.91 | 435.4 | 0 |
| E3 + 0.001 | 14-18 | 7 | 512.3 | 6.1 | 502.26-521.3 | 461.9 | 0 |

DERIVED: differences of about 10 J or less between single runs are not reliable evidence. R is a real parameter, so this spread is a sensitivity measure, not pure noise.

## 6. Synthetic stress (public-map variants T1, T2, T3, T4, T8; NOT private maps)
| config | avg | min | J | crashes | invalid | NFZ |
|---|---|---|---|---|---|---|
| E0 | 158.14 | 69.66 | 131.59 | 168 | 0 | 8 |
| E2 | 472.87 | 385.33 | 446.61 | 0 | 0 | 1 |
| E2 + NFZ_REFUSE | 471.96 | 385.33 | 445.97 | 0 | 0 | 0 |
| E3 | 456.07 | 359.83 | 427.2 | 1 | 49 | 11 |
| E4 | 460.74 | 359.83 | 430.47 | 1 | 49 | 0 |

E2 + NFZ_REFUSE on the public maps is identical in summary to E2.

## 7. Simulator against engine
- CONFIRMED, one tick: 11,534 MOVEs from E2 and E3 runs; max position error 0.000696, max drain error 0.000032.
- CONFIRMED, multi-tick: random legs on the public maps (seed 1, random start and target, full battery). Battery actual minus predicted:

| ticks ahead | samples | worst | 1st percentile |
|---|---|---|---|
| 1-5 | 17,908 | -1.58 | 0.00 |
| 6-10 | 15,175 | -7.57 | 0.00 |
| 11-20 | 18,441 | -16.86 | 0.00 |
| 21+ | 8,914 | -76.70 | -11.29 |

- Of 3,581 legs predicted safe, 4 crashed and 6 more ended over 8 battery short. All 10 had an unwarned NFZ, unwarned surge, or wind change beyond the 20-tick forecast in the flight window (association, not a per-case causal proof).
- DERIVED: RESERVE does not guarantee safety on long legs.

## 8. outage_docked
It counts any non-crashed, below-full drone within 25 of a dead hub, whatever it is doing.
Under E2: pub_03 51 DOCKED + 3 MOVING (longest idle streak 42 ticks); pub_04 106 DOCKED + 7 MOVING + 1 LOADING (longest 32). NO_POWER ticks are 0.
UNKNOWN: whether those waits were avoidable.

## 9. Corrections to the handoff
- phase2_reserve_sweep.json also holds E1 rows (E1 R=8 J 496.68), not mentioned in the README.
- "19.9 lowers J" holds for E3/E4 only.
- capture_errors.py covers one map and uses /mnt/data paths.

## 10. Not tested
Private maps, judge hardware and runner, Viewer, fleet drafts, batching, recon choices, relay. Phase 0's 27/9 split of baseline crashes was not rechecked.

## Proposed next change (awaiting approval)
1. Set class defaults to E2 (NEED_CHARGE=False, NFZ_REFUSE=False).
2. Apply the 0.001 margin to the DELIVER test and the hub-radius tests.
Acceptance: E2 per-map scores unchanged on the public maps, 0 invalid, 0 crashes, stress not worse, `--check --all` passes.

## Commands
Run from a work folder holding harness.py, safety_bot.py, safety_bot_margin.py and the three recorded JSON files; R is the repository path; PYTHONDONTWRITEBYTECODE=1.

```
python3 harness.py --repo $R --json out/main.json
python3 harness.py --repo $R --exp E1,E2 --sweep --json out/sweep.json
python3 harness.py --repo $R --bot $PWD/safety_bot_margin.py --exp E3,E4 --json out/margin.json
python3 -I cmp.py
uv python install 3.9   # same three harness commands with that interpreter
python3 $R/run.py --bot $PWD/e2_bot.py --check --all
python3 harness.py --repo $R --stress --exp E0,E2,E3,E4 --json out/stress.json
cd diag; python3 invalid.py; python3 eps.py; python3 boundary.py; python3 charge.py; python3 abl.py
python3 noise.py; python3 diff_sim.py; python3 diff_sim_attr.py; python3 nfz.py; python3 outage.py
```
The diag scripts have this session's absolute paths at the top of common.py.

## Raw per-map metrics

**E0**

| metric | pub_01 | pub_02 | pub_03 | pub_04 |
|---|---|---|---|---|
| score | 200.95 | 176.9 | 215.88 | 100.22 |
| value | 99.05 | 89.19 | 102.47 | 52.09 |
| sla | 49.75 | 43.44 | 42.65 | 22.33 |
| eff | 48.49 | 40.46 | 65.81 | 25.17 |
| safety | 0.0 | 0.0 | 0.0 | 0.0 |
| early | 3.66 | 3.81 | 4.95 | 0.63 |
| deliv | 28 | 26 | 38 | 15 |
| ontime | 22 | 20 | 26 | 10 |
| late | 6 | 6 | 12 | 5 |
| crash | 9 | 8 | 9 | 10 |
| invalid | 0 | 0 | 0 | 0 |
| nfz | 0 | 0 | 0 | 0 |
| padwait | 0 | 0 | 10 | 0 |
| nopower | 0 | 0 | 95 | 80 |
| outage_docked | 0 | 0 | 98 | 82 |

**OFF**

| metric | pub_01 | pub_02 | pub_03 | pub_04 |
|---|---|---|---|---|
| score | 200.95 | 176.9 | 215.88 | 100.22 |
| value | 99.05 | 89.19 | 102.47 | 52.09 |
| sla | 49.75 | 43.44 | 42.65 | 22.33 |
| eff | 48.49 | 40.46 | 65.81 | 25.17 |
| safety | 0.0 | 0.0 | 0.0 | 0.0 |
| early | 3.66 | 3.81 | 4.95 | 0.63 |
| deliv | 28 | 26 | 38 | 15 |
| ontime | 22 | 20 | 26 | 10 |
| late | 6 | 6 | 12 | 5 |
| crash | 9 | 8 | 9 | 10 |
| invalid | 0 | 0 | 0 | 0 |
| nfz | 0 | 0 | 0 | 0 |
| padwait | 0 | 0 | 10 | 0 |
| nopower | 0 | 0 | 95 | 80 |
| outage_docked | 0 | 0 | 98 | 82 |

**E1**

| metric | pub_01 | pub_02 | pub_03 | pub_04 |
|---|---|---|---|---|
| score | 519.13 | 529.35 | 517.69 | 468.64 |
| value | 205.0 | 208.96 | 204.67 | 168.27 |
| sla | 98.01 | 104.98 | 93.31 | 83.58 |
| eff | 81.06 | 79.06 | 86.33 | 84.74 |
| safety | 125.0 | 125.0 | 125.0 | 125.0 |
| early | 10.06 | 11.35 | 8.38 | 7.05 |
| deliv | 83 | 84 | 93 | 60 |
| ontime | 61 | 64 | 62 | 47 |
| late | 22 | 20 | 31 | 13 |
| crash | 0 | 0 | 0 | 0 |
| invalid | 0 | 0 | 0 | 0 |
| nfz | 0 | 0 | 0 | 0 |
| padwait | 4 | 27 | 64 | 131 |
| nopower | 0 | 0 | 119 | 191 |
| outage_docked | 0 | 0 | 123 | 197 |

**E1-noexpiry**

| metric | pub_01 | pub_02 | pub_03 | pub_04 |
|---|---|---|---|---|
| score | 496.07 | 524.67 | 507.25 | 449.24 |
| value | 195.3 | 206.44 | 200.42 | 157.87 |
| sla | 89.01 | 105.02 | 90.4 | 78.1 |
| eff | 77.35 | 77.6 | 81.97 | 82.56 |
| safety | 125.0 | 125.0 | 125.0 | 125.0 |
| early | 9.41 | 10.61 | 9.46 | 5.71 |
| deliv | 80 | 80 | 86 | 56 |
| ontime | 55 | 64 | 56 | 44 |
| late | 25 | 16 | 30 | 12 |
| crash | 0 | 0 | 0 | 0 |
| invalid | 0 | 0 | 0 | 0 |
| nfz | 0 | 0 | 0 | 0 |
| padwait | 1 | 19 | 85 | 132 |
| nopower | 0 | 0 | 99 | 191 |
| outage_docked | 0 | 0 | 105 | 197 |

**E2-alone**

| metric | pub_01 | pub_02 | pub_03 | pub_04 |
|---|---|---|---|---|
| score | 272.41 | 216.86 | 283.62 | 105.22 |
| value | 126.94 | 106.73 | 135.7 | 58.31 |
| sla | 64.64 | 53.19 | 58.1 | 20.91 |
| eff | 75.3 | 52.05 | 83.92 | 25.09 |
| safety | 0.0 | 0.0 | 0.0 | 0.0 |
| early | 5.53 | 4.89 | 5.9 | 0.91 |
| deliv | 40 | 33 | 48 | 15 |
| ontime | 31 | 27 | 32 | 9 |
| late | 9 | 6 | 16 | 6 |
| crash | 8 | 7 | 8 | 10 |
| invalid | 0 | 0 | 0 | 0 |
| nfz | 0 | 0 | 0 | 0 |
| padwait | 0 | 0 | 5 | 0 |
| nopower | 0 | 0 | 0 | 0 |
| outage_docked | 0 | 0 | 1 | 0 |

**E2**

| metric | pub_01 | pub_02 | pub_03 | pub_04 |
|---|---|---|---|---|
| score | 513.61 | 554.95 | 516.38 | 482.79 |
| value | 202.05 | 222.24 | 206.4 | 177.08 |
| sla | 97.06 | 114.16 | 92.46 | 89.63 |
| eff | 79.69 | 80.95 | 83.37 | 83.82 |
| safety | 125.0 | 125.0 | 125.0 | 125.0 |
| early | 9.81 | 12.6 | 9.15 | 7.26 |
| deliv | 81 | 84 | 91 | 62 |
| ontime | 61 | 68 | 59 | 51 |
| late | 20 | 16 | 32 | 11 |
| crash | 0 | 0 | 0 | 0 |
| invalid | 0 | 0 | 0 | 0 |
| nfz | 0 | 0 | 0 | 0 |
| padwait | 1 | 13 | 64 | 51 |
| nopower | 0 | 0 | 0 | 0 |
| outage_docked | 0 | 0 | 54 | 114 |

**E3**

| metric | pub_01 | pub_02 | pub_03 | pub_04 |
|---|---|---|---|---|
| score | 528.2 | 498.83 | 531.48 | 434.49 |
| value | 221.58 | 195.27 | 216.15 | 152.88 |
| sla | 101.47 | 90.3 | 97.47 | 69.81 |
| eff | 83.33 | 79.36 | 83.0 | 80.4 |
| safety | 112.5 | 125.0 | 125.0 | 125.0 |
| early | 9.32 | 8.9 | 9.86 | 6.4 |
| deliv | 79 | 74 | 82 | 50 |
| ontime | 55 | 49 | 50 | 35 |
| late | 24 | 25 | 32 | 15 |
| crash | 0 | 0 | 0 | 0 |
| invalid | 25 | 0 | 0 | 0 |
| nfz | 0 | 0 | 0 | 0 |
| padwait | 5 | 24 | 145 | 81 |
| nopower | 0 | 0 | 0 | 0 |
| outage_docked | 0 | 0 | 53 | 214 |

**E4**

| metric | pub_01 | pub_02 | pub_03 | pub_04 |
|---|---|---|---|---|
| score | 528.2 | 498.83 | 531.48 | 434.49 |
| value | 221.58 | 195.27 | 216.15 | 152.88 |
| sla | 101.47 | 90.3 | 97.47 | 69.81 |
| eff | 83.33 | 79.36 | 83.0 | 80.4 |
| safety | 112.5 | 125.0 | 125.0 | 125.0 |
| early | 9.32 | 8.9 | 9.86 | 6.4 |
| deliv | 79 | 74 | 82 | 50 |
| ontime | 55 | 49 | 50 | 35 |
| late | 24 | 25 | 32 | 15 |
| crash | 0 | 0 | 0 | 0 |
| invalid | 25 | 0 | 0 | 0 |
| nfz | 0 | 0 | 0 | 0 |
| padwait | 5 | 24 | 145 | 81 |
| nopower | 0 | 0 | 0 | 0 |
| outage_docked | 0 | 0 | 53 | 214 |

