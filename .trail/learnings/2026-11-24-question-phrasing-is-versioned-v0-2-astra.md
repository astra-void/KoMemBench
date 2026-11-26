---
title: "Question phrasing is versioned: v0.2 worlds stay pinned, new worlds get the revised templates"
author: Astra-void
date: 2026-11-24
branch: main
cost: { minutes: 11, tokens: 113471 }
id: l-b49f0b81
scope: repo
status: active
replaces: l-779198e7
src: agent
touches:
  - datasets/v0.2/README.md
  - docs/PRODUCTION.md
  - docs/dataset-card.md
  - src/komembench/cli.py
  - src/komembench/generation/production_v02.py
  - src/komembench/generation/production_v02_export.py
  - tests/test_production_v02.py
  - src/komembench/generation/v02_question_reviews.py
  - src/komembench/planning/v02.py
  - src/komembench/planning/v02_worlds.py
---

## Decided
- `WorldSpec.phrasing` selects the question templates. New worlds default to "revised" (`REVISED_TEMPLATES`, clause-label particles in `ATTACH`, `phrase`). The ten v0.2 builders pass "v0.2", because question wording is inside the plan fingerprints that the paid run's scope hash covers.
- Both phrasings consume the same random draw, so a world's question IDs, cutoffs and facts don't depend on phrasing; only the text does.

## Tried and ruled out
- Fixing `TEMPLATES` in place: it changes every v0.2 plan fingerprint, the scope hash no longer matches the recorded authorization, and `--export-only` refuses.

## Watch out
- A new clause label ("~하는 시간", "~한 곳") must be added to `ATTACH` with the particle its verb takes, or it keeps the ungrammatical "X의 …". A label not listed is treated as a noun.
- "X라고 부르는 사람" means the person who calls others X; use "불리는" or "별명이 붙은".
- A test pins the v0.2 plan-fingerprint digest; if it fails, the change touched the frozen v0.2 plans.

In the code: `src/komembench/planning/v02.py`, `src/komembench/planning/v02_worlds.py`, tests in `tests/test_production_v02.py`.
