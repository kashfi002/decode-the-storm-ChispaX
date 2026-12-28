# Decode the Storm — Experiments Folder

Copy this entire `experiments/` folder into the root of your extracted `decode-the-storm-main/` repository.

**Do not replace the root `bot.py`.** It is the original starter controller and is kept as the baseline. Do not edit `skyfleet/` or `scenarios/` for these experiments.

## Folder contents

### Active experiment files

- `baseline_bot.py` — backup of the original starter bot.
- `e2_bot.py` — E2 safety controller/reference.
- `candidate_guardplan.py` — Guard Plan candidate.
- `candidate_nfz.py` — latest NFZ-aware candidate supplied in the conversation. It is an experimental candidate, not an approved final submission.
- `harness.py` — experiment harness that uses the original repository runner/engine.

### Historical files

`archive/` contains earlier candidates for comparison. They are not the current recommended controller.

`diagnostics/phase2a3_legacy.py` is an earlier diagnostic script. Its direct-tracing path was previously found to initialize the engine without the validated controller fleet draft. Do not treat its diagnostic trace as authoritative until that issue is repaired.

`results/` holds previously recorded JSON outputs and audit material. These are historical evidence, not fresh results from your own machine. Check the exact configuration and provenance before comparing them.

## Run comparisons (Windows)

Run these commands from the root of `decode-the-storm-main/` after copying this folder into it.

Compare the original starter bot (E0) with the candidate NFZ controller under the harness's E2 experiment configuration:

```powershell
py experiments/harness.py --repo . --bot experiments/candidate_nfz.py --exp E0,E2 --json experiments/results/local_public_comparison.json
```

Run the same comparison on the harness's synthetic stress variants (these are NOT private hidden maps):

```powershell
py experiments/harness.py --repo . --bot experiments/candidate_nfz.py --exp E0,E2 --stress --json experiments/results/local_stress_comparison.json
```

If `py` is unavailable, use `python` instead.

The harness creates JSON output files at the paths above. Keep new results separately; do not overwrite the archived reference files.

## Important interpretation notes

1. `E0` runs the original root `bot.py`. `E2` runs the file passed through `--bot` with the E2 switches applied by the harness. The candidate also has additional class defaults for Guard Plan and NFZ policy; these remain part of the candidate's behavior.
2. Do not use `OFF` as an equivalence check with `candidate_nfz.py`: that candidate has extra Guard Plan/NFZ behavior beyond the original E0/E2 switch set.
3. The harness's `outage_docked` field is a rough proximity proxy. It does not prove a drone is stuck or unnecessarily idle.
4. Synthetic stress scenarios are generated from public maps. They are not the seven private judging maps.
5. Results previously reported in chat were measured in a specific runtime. Re-run on your own machine and record the Python version.
6. The current `candidate_nfz.py` had zero crashes, invalid actions and NFZ hits on the four tested public maps and zero crashes/invalid actions/NFZ hits in the previously reported 20 synthetic variants. That is limited evidence, not a guarantee for unseen maps.
7. A previous audit found long-horizon battery prediction can be significantly wrong beyond the known forecast horizon. Never treat a multi-tick projection as a safety guarantee; use current observations and per-tick re-evaluation.
8. Check Python compatibility carefully. The controller may run under Python 3.9 while the supplied repository's security checker/runner may have a separate Python-version issue. Do not modify protected security or engine files to work around it without organizer approval.

## Suggested Git workflow

From the repository root:

```bash
git switch -c experiments/safety-candidates
git add experiments/
git commit -m "Add safety controller experiments and results"
git push -u origin experiments/safety-candidates
```

Keep the GitHub repository private until the competition rules and organizer guidance allow public sharing.
