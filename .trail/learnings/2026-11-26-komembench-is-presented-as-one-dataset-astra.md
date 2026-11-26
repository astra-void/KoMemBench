---
title: KoMemBench is presented as one dataset; the run-specific code and private paths keep their old names
author: Astra-void
date: 2026-11-26
branch: main
cost: { minutes: 47, tokens: 502858 }
id: l-df5a9932
scope: repo
status: active
src: agent
touches:
  - README.md
  - datasets/README.md
  - docs/GOLD_CORRECTIONS.md
  - docs/dataset-card.md
  - docs/RELIABILITY_PASS_2026_11_25_KO.md
  - docs/LEADERBOARD_READINESS_KO.md
  - src/komembench/cli.py
  - src/komembench/evaluation/leaderboard_prompt.py
  - src/komembench/evaluation/memory.py
  - src/komembench/review/blind.py
---

## Decided
- The owner asked (2026-11-26) to merge everything still split into v0.1 and v0.2. They chose docs, CLI and the public manifest only; internal code modules and private storage keep their names.
- `run-production` has no `--version` option. It always runs the combined pipeline (the former v0.2 path), and `--export-only` rebuilds the whole release. The first paid run is complete and can no longer be started from the CLI; its library code (`generation/production.py`, `production_export.py`) is still used by tests and by the archive layout.
- The public `datasets/MANIFEST.json` describes one dataset: `provenance_counts` has only generated_messages, released_questions and human_certified_questions, `certification` is one string, and the first-run digests (`v01_release_digest`, `v01_authorized_digest`) are no longer public. They stay in the private `summary.json` and `provenance.json`, which the rebuild still checks.
- Docs say "first run" / "second run" where history matters, never v0.1/v0.2. `docs/V02_PLAN.md` became `docs/PRODUCTION.md`. Dated reports keep their numbers but are titled as covering the first run's questions.

## Tried and ruled out
- Renaming the v02 modules, `phrasing="v0.2"`, `SPECIFICATION = "v0.2-production-1"` or `.komembench/production-v01|v02`: plan fingerprints, the paid-run scope hash and the recorded authorizations depend on them, so a rename risks refusing `--export-only`.

## Watch out
- `dataset_version` in the manifest is still "v0.2"; it labels the whole release, not a part of it. The leaderboard candidate uses `v0.3.0-rc1`.
- Older learnings and `.trail` notes still show `run-production --version v0.2 --export-only`; that flag no longer exists.

In the code: `src/komembench/cli.py` (`run_v02_command`, the `run-production` parser), `src/komembench/generation/production_v02_export.py` (`certification_label`, manifest block in `export_v02`), `docs/PRODUCTION.md`, `docs/generation.md#generate-the-dataset`.
