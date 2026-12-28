# Decode the Storm — Phase 2A.5 Experiments Update

## Install into your VS Code project

1. Extract this ZIP.
2. Copy the included `experiments` folder into the root of your existing `decode-the-storm-main` project.
3. When Windows asks whether to merge folders, choose **Merge**. For same-name files, replace with the files from this update pack. The old copies of `harness.py`, `e2_bot.py`, `candidate_guardplan.py`, and `candidate_nfz.py` are preserved in `archive/pre_phase2a5/`.
4. Do **not** replace the root `bot.py`, and do not edit `skyfleet/` or `scenarios/`.

## Current experimental candidate

`candidate_nfz_v3.py` is the current experimental leader. It is not a final submission guarantee. Keep `candidate_nfz_v2.py` and `e2_bot.py` as fallbacks/reference versions.

## Run from the project root (PowerShell)

Public-map comparison: original bot (E0) versus candidate v3 with E2 settings:

```powershell
py experiments\harness.py --repo . --bot experiments\candidate_nfz_v3.py --exp E0,E2 --json experiments\results\phase2a5\local_public_comparison.json
```

Synthetic stress comparison (modified public scenarios, NOT hidden maps):

```powershell
py experiments\harness.py --repo . --bot experiments\candidate_nfz_v3.py --exp E0,E2 --stress --json experiments\results\phase2a5\local_stress_comparison.json
```

Security, sandbox, determinism and cargo-observability checks:

```powershell
py experiments\checks_v3.py --repo .
```

NFZ adversarial tests (injected/synthetic states):

```powershell
py experiments\v3_tests.py --repo .
```

Official runner checks for the candidate on all public maps:

```powershell
py run.py --bot experiments\candidate_nfz_v3.py --check --all
```

Optional full seven-controller comparison (may take longer):

```powershell
py experiments\run_all.py --repo . --json experiments\results\phase2a5\full_comparison.json
```

## Important notes

- Run commands from the project root, where `run.py`, `skyfleet`, and `scenarios` are located.
- If `py` is unavailable, replace it with `python`.
- If a command fails, retain the complete terminal output; do not interpret a failed run as a score of zero unless the harness explicitly reports that result.
- `checks_v3.py` and `v3_tests.py` use the candidate files located beside them in `experiments/`.
- The reports describe four official public maps and synthetic variations; they do not establish performance on the seven private maps.
- The documented full runner checks were performed under Python 3.13.5 in the independent check described in the handoff. Do not infer judge-runtime compatibility from that.
