---
title: "Changing any v0.1 file blocks v0.2 export; a correction needs a recorded rebase, not an edited authorization"
author: Astra-void
date: 2026-11-24
branch: main
cost: { minutes: 26, tokens: 415411 }
id: l-685bd943
scope: repo
status: active
src: agent
touches:
  - docs/PRODUCTION.md
  - src/komembench/generation/v02_question_reviews.py
  - src/komembench/cli.py
  - src/komembench/generation/production_v02_export.py
  - tests/test_production_v02.py
  - ".komembench/gold-review/agent-fix-proposals.json"
  - src/komembench/generation/production_v02.py
  - datasets/v0.2/README.md
---

## Decided
- The v0.2 scope hash contains a digest of every file under datasets/dev and datasets/test. After
  the owner approved seven v0.1 question corrections (agent Gold review, 2026-11-24), `--export-only`
  refused with "recorded v0.2 authorization does not match the current scope". The owner asked for
  v0.2 to be rebased onto the corrected v0.1.
- A rebase is recorded in code, like the other owner approvals: `V01_REBASES` names the authorized
  digest, the corrected digest and the SHA-256 of the private corrections record. With the corrected
  release on disk the scope is computed from the authorized digest, so the recorded authorization
  still matches. A paid run on a rebased base is refused; only `--export-only` runs.
- The manifest no longer says v0.1 is unchanged when a rebase applies; it gives both digests.

## Tried and ruled out
- Editing `authorization.json` to the new scope hash: it would make the record claim the owner
  authorized spending for a scope they never saw. Left untouched.

## Watch out
- A v0.1 question fix must also be mirrored into `validation-audit/reviewed/<split>/questions.jsonl`,
  or `komembench gold-review` refuses to load ("published questions differ from the audited working set").
- Test references live only in `validation-audit/reviewed/test/provisional-references.jsonl`; Dev
  references live in `datasets/dev/private/provisional-gold.jsonl`.
- `datasets/v0.2/README.md` is hashed into MANIFEST.json: re-run the export after editing it.
- Review decisions are bound to a hash of question, reference and conversation, so a corrected
  question returns to the review queue as undecided.

In the code: `src/komembench/generation/production_v02.py` (`V01Rebase`, `V01_REBASES`,
`verified_v01_rebase`, `v02_scope`), `src/komembench/cli.py` (`run_v02_command`),
`src/komembench/generation/production_v02_export.py` (`v01_label`),
`.komembench/production-v01/validation-audit/corrections/v2/manifest.json`.
