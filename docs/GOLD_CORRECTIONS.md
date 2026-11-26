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
uv run komembench run-production --export-only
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
change archived first-run files, world plans, authorization records or paid requests.
They preserve canonical answers, answerability, cutoff and perspective. Evidence
may be added or replaced, and the corrected question and reference are validated
again. Each affected new-question QA record retains the original agent review
and adds a separate `gold_correction` record. Current evidence IDs, distances and
the revised reasoning bucket are reflected in the queue. The public manifest
and run summary include only the correction version, digest and count.

## Declared-depth, category and difficulty corrections (2026-11-25, 2026-11-26)

At the owner's request, the reasoning audit ran on the full corrected release
(570 questions, every question matched to its world plan). Of the 109 questions
declared to need two or more facts, 92 had an empirical depth bound of 1: all 16
from the first generation run and 76 of 93 from the second. In each one, no other fact in the world shares
the final hop's predicate. For example, only one person states a free day, so
"the free day of the person now leading the interviews" needs no lookup of who
leads them. The second run placed the hops in different storylines but never added
competing facts for the final hop.

The owner chose to lower those 92 declared depths to 1 (finding `R01`). On
2026-11-26 the owner also moved them out of `multi_hop` into `factual_recall`
(finding `R02`): with no competing fact for the final hop, each one tests recall
of a single less salient fact. Question text, answers, evidence and supporting facts
stay the same. The `multi_hop` category, and so
`multi_hop_correct`, now holds only the 17 questions that still declare depth 2 or
more (4 Dev, 13 Test), and the release has no `multi_hop` question at depth 1.
`factual_recall` grows by the same 92 questions. Twenty-four of the 92 already had
a correction; the changes were merged into those entries, and 68 new entries were
added. The bundle is now `gold-review-2026-11-25-v4` with 142 corrected questions.
None of these changes touched a public file, and each repeated export was
byte-identical.

In the private QA records the 76 second-run questions move from the `multi_hop` bucket
to `long_range` with skill `A_long_range`, and their difficulty score drops by 2
for the removed hop. The owner then had the labels follow the recomputed score
(finding `R03`). That lowered 63 labels by one band: 59 from hard to medium and 4
from medium to easy. Dev now has 28 hard, 126 medium and 14 easy questions (was 45,
113 and 10). Test has 67 hard, 315 medium and 20 easy (was 109, 273 and 20). Every
second-run label now matches its score. The 16 first-run questions have no such score
and keep their labels. The audit
still reports `final_relation_unambiguous` on these questions, but no longer marks
them invalid, because they are no longer declared multi-hop. Real multi-hop
questions require planner changes and regeneration. Each later hop needs at least
one competing fact. Pass the original world plans to the audit; released question
IDs hash the original prefixed IDs, and the audit maps them back. Inputs, the
scripts and before-and-after copies are in
`.komembench/gold-depth-correction/2026-11-25/` (the category and difficulty
steps in its `category/` and `difficulty/` folders). This is an agent
correction requested by the owner. It is not human certification.

## Audit records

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
