---
title: Never edit v0.2 recovery text that was already sent; add a revision for later attempts
author: Astra-void
date: 2026-11-23
branch: main
cost: { minutes: 99, tokens: 517224 }
id: l-3d4a2406
scope: repo
status: active
src: agent
touches:
  - src/komembench/generation/production_v02.py
  - src/komembench/generation/batch.py
  - tests/test_generation.py
  - src/komembench/generation/production_v02_export.py
  - tests/test_production_v02.py
  - docs/PRODUCTION.md
---

## Decided
- When a run resumes, `collect_v02_work` in `src/komembench/generation/production_v02.py`
  rebuilds each past assessment request and compares it with the ledger. Changing an
  `assessor_note` that was already sent fails with "assessment does not match the source draft",
  and the run stops before submitting anything. So a second owner approval goes into a
  `Revision(from_attempt, guidance, assessor_note)` on the `Recovery`. Earlier attempts keep the
  exact text they were sent. Scene requests are not compared by content, but the guidance is
  staged the same way so that `summary.json` records what each attempt received.
- When the assessor keeps listing non-violations under `critical_issues` (each item
  retracting itself, "...위반 아님"), more attempts do not help. An assessor note telling it to
  list only real violations did not change this in two more attempts. The owner delegated
  review of the exact draft to the agent. That is recorded in `AGENT_REVIEWS`, keyed to the
  draft's request_id. The scene keeps the `review` status, so it stays in the human queue, and
  `summary.json → agent_reviews` marks it `human_certified: false`.

## Tried and ruled out
- Editing the existing recovery entry in place for the second approval: the integrity check
  refused to resume.

## Watch out
- The v0.2 export used to `rmtree` `datasets/v0.2`, which deleted the tracked README.
  `reset_release` now keeps it.
