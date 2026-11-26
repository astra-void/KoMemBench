---
title: "v0.2 question fixes are export-time overrides, and the anchor flag is mostly a false positive"
author: Astra-void
date: 2026-11-24
branch: main
cost: { minutes: 32, tokens: 265242 }
id: l-4cb55339
scope: repo
status: active
src: agent
touches:
  - docs/PRODUCTION.md
  - src/komembench/generation/production_v02.py
  - src/komembench/generation/production_v02_export.py
  - tests/test_production_v02.py
  - src/komembench/generation/v02_question_reviews.py
---

## Decided
- Reviewed fixes to v0.2 questions live in a table applied when the release is exported, not in the world plans. A fix may replace the question wording or the accepted variants, but never the canonical answer or its evidence, so every automatic check (answer-in-question, near-duplicate, evidence scope) reruns on the new wording and the plan hashes and paid-run scope stay untouched.
- A question whose gold is wrong in the realized dialogue is dropped rather than re-goldened: a new gold would need new evidence IDs and a supporting fact the plan does not have.
- The release can be rebuilt with no API call; it refuses if any request is still unsettled.

## Tried and ruled out
- Editing `.komembench/production-v02/world-plans/*.json`: their hashes are recorded in provenance and the paid run's scope, so changing them breaks resume and provenance.
- Putting a "review names an unplanned question" guard inside the export: tests export a single world, so it fired there. The check is a test over the full v0.2 scope instead.

## Watch out
- "anchor never realized before the cutoff" is a literal substring check on the planner's phrase. In the review 118 of 150 such flags were plain paraphrases.
- The real errors are invisible to the automatic checks: a planned fact overridden by a later message before the cutoff, a mishearing corrected on the spot, a plan label that misnames the realized fact. Unflagged questions can carry these too.

In the code:
- `src/komembench/generation/v02_question_reviews.py` (`QUESTION_REVIEWS`, `AgentQuestionReview`), applied in `audit_world` in `production_v02_export.py`.
- `uv run komembench run-production --version v0.2 --export-only`
- Verdicts with checked turns: `.komembench/production-v02/private/agent-question-review.jsonl` (private; test golds).
