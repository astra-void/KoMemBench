---
title: Released IDs drop the pilot_/v01_/v02_ prefix at export; plans and the v0.1 archive keep it
author: Astra-void
date: 2026-11-24
branch: main
cost: { minutes: 1, tokens: 3068 }
id: l-0bc59e6c
scope: repo
status: active
replaces: l-f7640811
src: agent
touches:
  - src/komembench/generation/production_v02_export.py
  - src/komembench/generation/production_export.py
  - src/komembench/generation/production_v02.py
---

## Decided
- The owner asked for one dataset with no version distinction, then for the ID prefixes to go too.
  `datasets/dev` and `datasets/test` hold the cumulative release, and the v0.2 export strips a
  leading `pilot_`, `v01_` or `v02_` from scenario, speaker, message, world, entity and fact IDs in
  every record it writes (public files, identities, Dev gold, Test references, question-qa and the
  review queue). `v02_bookclub_m00001` becomes `bookclub_m00001`.
- The rename happens only at export. World plans, fingerprints, `plan_question_id` (the key for
  agent question reviews), `provenance.json` and the v0.1 archive in
  `.komembench/production-v01/release/` keep the original IDs, so the scope hash `20bab630…`, the v0.1
  digest `9f48cc80…` and the paid-run authorization still match.
- Question IDs are content hashes (`kmb_q_…`) and never carried a prefix.

## Tried and ruled out
- Renaming scenario IDs in the world builders: it changes every plan fingerprint and the scope
  hash, so `--export-only` would refuse the settled paid results.
- Rewriting the v0.1 archive: its digest is part of the authorized scope.

## Watch out
- To match a released ID to plans, provenance or the v0.1 archive, add the prefix back
  (`pilot_` for radio and gallery, `v01_` for the other v0.1 scenarios, `v02_` for the rest).
- A new scenario whose name equals another's once the prefix is gone (say `v01_lab` next to
  `v02_lab`) would merge two IDs; `release_dataset` refuses that, so give new scenarios unique names.
- The export resets only `datasets/dev`, `datasets/test` (keeping their READMEs) and
  `datasets/MANIFEST.json`; `datasets/examples` stays. Rerun `--export-only` after editing a README,
  since they are hashed into the manifest.

In the code: `src/komembench/generation/production_v02_export.py` (`RELEASE_PREFIX`, `release_id`,
`release_dataset`, `export_v02`), `src/komembench/generation/production_export.py` (`V01_RELEASE`),
`src/komembench/generation/production_v02.py` (`v01_release_digest`).
