---
title: v0.2 plan wording can make scenes impossible to pass; recover with owner-approved guidance
author: Astra-void
date: 2026-11-23
branch: main
cost: { minutes: 124, tokens: 1208222 }
id: l-7ee06b8b
scope: repo
status: active
src: agent
touches:
  - README.md
  - datasets/v0.2/README.md
  - docs/PRODUCTION.md
  - docs/dataset-card.md
  - docs/generation.md
  - docs/methodology.md
  - src/komembench/cli.py
  - src/komembench/generation/batch.py
  - src/komembench/generation/budget.py
  - src/komembench/generation/production_v02.py
---

## Decided
- Some v0.2 scenes fail all 5 attempts because the plan itself contradicts itself, not because
  generation is bad. With the owner's per-scene approval, such scenes get `RECOVERIES` entries in
  `src/komembench/generation/production_v02.py`: up to 3 extra attempts, guidance that corrects
  the plan wording, and an `assessor_note` sent to the assessor as `known_plan_issue`.
  Plan fingerprints and the scope hash stay unchanged.
- Defects seen in the v0.2 world builders (`planning/v02_worlds.py`), worth fixing at the source
  for the next version:
  - The reveal style "상대가 잘못 알고 있던 부분을 바로잡으면서 나온다" attached to an alias event
    (someone simply calls someone '선배님'/'도하야') makes the model invent a fake address-term
    correction (lab_people_s1, jeju_people_s1).
  - The medium "개인톡"/"개인 메시지" assigned to scenes with 3-4 participants who are all in
    the audience. The draft then switches its audience midway (uniproj_report_s2, lab_scope_s5).
  - "메시지를 몇 번 나눠 보내다가" used for a face-to-face scene (uniproj_midterm_s1).
  - Item or place names that contain the speaker's own name (handled by `term_forms`).

## Watch out
- Recovery guidance must quote evidence terms exactly as written. Guidance that paraphrased
  '월·목' as "월요일과 목요일" made one recovery attempt fail the local evidence check.
- A scene that fails and blocks nothing downstream still keeps its whole scenario out of the
  release: export only includes complete scenarios. "Dropping a filler scene" is never free.
