---
title: "v0.2 multi-hop chains mostly collapse to one hop, and the reasoning audit needs original IDs to see the plans"
author: Astra-void
date: 2026-11-25
branch: main
cost: { minutes: 8, tokens: 307250 }
id: l-944bb5aa
scope: repo
status: active
src: agent
touches:
  - src/komembench/generation/production_v02.py
  - tests/test_production_v02.py
  - docs/PRODUCTION.md
  - datasets/README.md
  - datasets/examples/private/gold.jsonl
  - datasets/examples/private/provenance.json
  - results/example-evaluation.json
  - results/example-report.md
  - src/komembench/evaluation/metrics.py
  - src/komembench/generation/gold_corrections.py
---

## Decided
- The audit was run on the combined release on 2026-11-25. 92 of 109 questions with declared depth 2 or more come out as `invalid_multi_hop`: all 16 from v0.1 and 76 of 93 from v0.2. Cross-storyline hops kept the hops in separate turns, but the planner never added a competing fact for the final hop's predicate. One person has a free day, one place has opening hours, one door has a rule, so the final hop alone identifies the answer.
- Fixing this needs planner changes (a competing fact for every later hop) and regeneration. Rewording the questions does not fix it.

## Watch out
- `komembench audit-reasoning` cannot audit the released `datasets/` directly. The world plans and event alignments still use `v01_`/`v02_`/`pilot_` IDs, while the release strips them. Released question IDs are `kmb_q_` + digest([original scenario_id, original spec id])[:24], so after stripping, every question silently falls back to the gold-only tier. That tier's flags (`question_only_retrieval_shortcut`, `answer_restated_after_evidence`) and "0 invalid multi-hop" look plausible but are wrong. Check `world_tier` on the rows.
- Stripped plans fail the fingerprint check, so recompute `digest` after mapping.
- The provisional Dev-only guard in `validate_dataset` blocks Test, even though the audit only reads the references privately.

In the code: src/komembench/validation/reasoning.py (world_context specs keys), src/komembench/generation/production_v02_export.py (release_id), plans in .komembench/production-v0{1,2}/world-plans, pilots from generation/blueprints/pilot-*.yaml. Outputs: .komembench/v02-reliability-check/{dev,test}-reasoning.json.
