---
title: v0.2 question templates produce ungrammatical Korean and overclaim firsts and aliases
author: Astra-void
date: 2026-11-24
branch: main
cost: { minutes: 14, tokens: 95370 }
id: l-779198e7
scope: repo
status: active
src: agent
touches:
  - docs/PRODUCTION.md
  - src/komembench/cli.py
  - src/komembench/generation/production_v02_export.py
  - src/komembench/generation/v02_question_reviews.py
  - tests/test_production_v02.py
  - src/komembench/planning/v02_worlds.py
---

## Decided
- In the v0.2 release these questions are reworded at export (`QUESTION_REVIEWS`), not in the world builders, because the builders feed the paid run's scope hash. A future version should fix the templates themselves.

## Watch out
- The question templates in `planning/v02_worlds.py` join a subject and a verb-modified noun with 의 ("사람의 사는 곳", "곳의 여는 방법", "X가 들은 X의 Y"). That is not natural Korean, and it was the most common fix (42 of 57 in the unflagged review).
- Template claims the dialogue may not honour: "처음 맡은/가졌던" (someone else may have held it first), "다들 ~라고 부르는" (the alias may be used once), "이제 ~말을 쓰는 사이" (a 존댓말 switch can be a joke taken back two turns later), and "있는 곳" for something only planned to go there.
- Facts stated once early are often contradicted later by the generated dialogue (a person's availability, a booking time). No automatic check sees this; only reading the dialogue up to the cutoff does.

In the code: templates in `src/komembench/planning/v02_worlds.py`; review table `src/komembench/generation/v02_question_reviews.py`.
