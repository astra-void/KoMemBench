---
title: "v0.2 question fixes are export-time overrides, and the anchor flag is mostly a false positive"
author: Astra-void
date: 2026-11-24
branch: main
cost: { minutes: 1, tokens: 4129 }
id: l-c591ae26
scope: repo
status: active
replaces: l-4cb55339
src: agent
touches:
  - docs/PRODUCTION.md
---

## Decided
- Reviewed v0.2 question fixes are a table applied at export. A fix replaces wording or accepted variants only, never the canonical answer or evidence, so the automatic checks rerun on the new wording.
- A question whose gold is wrong in the realized dialogue is dropped, not re-goldened: a new gold needs evidence and a supporting fact the plan lacks.

## Tried and ruled out
- Fixing the plans in `planning/v02_worlds.py`: their fingerprints are part of the paid run's scope hash, so resume and provenance would no longer match. (`world-plans/*.json` are only snapshots.)

## Watch out
- "anchor never realized" is a literal substring check on the planner's phrase; 118 of 150 such flags were paraphrases.
- Real errors raise no flag: a fact overridden later before the cutoff, a mishearing corrected on the spot, a plan label that misnames the fact.

In the code: `generation/v02_question_reviews.py` (`QUESTION_REVIEWS`) applied in `audit_world`; rebuild with `komembench run-production --version v0.2 --export-only`.
