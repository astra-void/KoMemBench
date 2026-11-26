---
title: datasets/ is one combined release; v0.1 is archived so v0.2 can still rebuild
author: Astra-void
date: 2026-11-24
branch: main
cost: { minutes: 9, tokens: 176813 }
id: l-f7640811
scope: repo
status: active
replaces: l-685bd943
src: agent
touches:
  - docs/PRODUCTION.md
  - src/komembench/planning/v02.py
  - src/komembench/planning/v02_worlds.py
  - tests/test_production_v02.py
  - datasets/dev/README.md
  - datasets/test/README.md
  - src/komembench/generation/production_export.py
  - src/komembench/generation/production_v02.py
---

## Decided
- The owner asked to drop the separate v0.2 folder and merge everything. `datasets/dev` and
  `datasets/test` now hold the cumulative release (20 scenarios, 570 questions) and
  `datasets/MANIFEST.json` describes it. Scenario and question IDs keep their `pilot_`/`v01_`/`v02_`
  prefixes: renaming them would break gold links, agent-review keys and review-queue hashes.
- v0.1 itself moved, byte for byte, to `.komembench/production-v01/release/{dev,test}`. The v0.2
  export and the v0.1 Gold review read v0.1 from there. The v0.1 digest still names each file by its
  old `datasets/<split>/` path, so it stays `9f48cc80…`, the recorded rebase still applies and the
  owner's authorization still matches. `--export-only` rebuilt byte-identical files.
- Still true from before: any change to a v0.1 file (now in the archive) blocks the v0.2 export; a
  correction needs a recorded entry in `V01_REBASES`, never an edited `authorization.json`.

## Tried and ruled out
- Writing v0.2 straight over `datasets/dev` and `datasets/test` while v0.2 still read v0.1 from
  there: the digest changes, `--export-only` refuses, and the v0.1 base would be lost.

## Watch out
- The release directory is `datasets/`, which also holds the public `examples/` split. The export
  resets only `dev/`, `test/` (keeping their READMEs) and `MANIFEST.json`, and refuses to write into
  the v0.1 archive.
- A v0.1 question fix goes into the archive and into
  `validation-audit/reviewed/<split>/questions.jsonl`; then rerun `--export-only` to update `datasets/`.
- `datasets/README.md`, `datasets/dev/README.md` and `datasets/test/README.md` are hashed into
  `MANIFEST.json`: rerun the export after editing them.

In the code: `src/komembench/generation/production_export.py` (`V01_RELEASE`),
`src/komembench/generation/production_v02.py` (`v01_release_digest`),
`src/komembench/generation/production_v02_export.py` (`export_v02`, `reset_release`, `file_hashes`),
`src/komembench/review/workflow.py` (`load_working_set`).
