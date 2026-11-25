# Full-release Gold corrections (2026-11-25)

The owner requested fixes after a review of all 570 released questions and the
12 public examples. The cumulative release retains 570 questions and unchanged
dialogue. Seventy-four released records receive question, evidence, accepted
variant or reasoning-annotation corrections. Four public example questions gain
contextual evidence through the fixture builder's supplemental annotations.

The numeric-sign scoring fix is version **0.3.0**. Old scores must be recomputed;
see [the scoring contract](evaluation.md#scoring-versions).

## Rebuilding the corrected release

Run the offline export as usual:

```bash
uv run komembench run-production --version v0.2 --export-only
```

The private bundle at
`.komembench/production-v02/private/gold-corrections.json` is an additional export
input. `generation/gold_corrections.py` binds it to the realized conversations and
to each original question and reference using SHA-256. Full-release export
refuses stale dialogue, changed questions/references, duplicate corrections,
missing references, and out-of-scope evidence. Partial exports do not inherit a
review of the full release. Back up the private bundle with the generation data;
an existing corrected release refuses a full rebuild if its bundle is missing.

Corrections apply after planning and the original automatic QA. They do not
change archived v0.1 files, world plans, authorization records or paid requests.
They preserve canonical answers, answerability, cutoff and perspective. Evidence
may be added or replaced, and the corrected question and reference are validated
again. Each affected new-question QA record retains the original agent review
and adds a separate `gold_correction` record. Current evidence IDs, distances and
the revised reasoning bucket are reflected in the queue. The public manifest
and run summary include only the correction version, digest and count.

The private audit directory
`.komembench/gold-full-review/2026-11-25/` preserves the original review, backups,
changes, scoring reproductions and post-fix verification. Individual decisions
and Test answers remain private. The correction bundle is a single-agent model
review, not independent human certification; no human approvals are created.

## Validation

Validation covers the public splits and examples, all private references, ID
coverage, evidence existence, cutoff, audience, accessible facts, unchanged
dialogue and archive digests, and corrected queue metadata. A second offline
export checks byte-for-byte reproducibility. Unit tests cover sign handling and
correction guards, and the complete test suite checks existing behavior.

Gold corrections resolve the recorded findings, not every possible dialogue
quality issue. The earlier non-Hangul and repetition review flags remain in the
release metadata. The original reasoning audit's heuristic warnings remain
separate from independently validated reasoning depth.
