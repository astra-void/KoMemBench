# KoMemBench reliability report (first-run questions)

This pass audited the scorer, the question labels and the dialogue, then added tooling that measures validity instead of assuming it. No gold answer was rewritten and no question was removed. No paid API request was made. All results below come from offline runs on 2026-11-23 against the provisional Dev and Test references. None of these references is independently certified.

## Confirmed issues

| # | Issue | Evidence | Status |
|---|---|---|---|
| 1 | **Declared multi-hop depth is not real depth.** `reasoning_depth` counts facts. In every first-run chain, no other fact shares the final hop's relation, so the bridge hop is unnecessary. | 4/4 Dev and 12/12 Test multi-hop questions have an empirical depth bound of 1. For 4/4 Dev and 11/12 Test items, BM25 given only the question also ranks an answer-bearing turn above every competing turn. The earlier manual Dev review in [DEV_EVALUATION_REPORT.md](DEV_EVALUATION_REPORT.md) found the same shortcuts. | Detected and flagged. The labels stay unchanged and need regeneration. |
| 2 | **The example chain has the same flaw.** Only one character has a workshop, so `ex_q_chain` needs no owner lookup. | `audit-reasoning` on `datasets/examples` | Flagged as `invalid_multi_hop` |
| 3 | **A future citation shadowed the audience check.** A cited turn after the cutoff that the character never heard was not counted as a visibility violation. | `test_future_and_inaccessible_states_are_not_mutually_exclusive` | Fixed in scoring 0.2.0 |
| 4 | **`character_knowledge_violation` ignored future citations**, while `character_knowledge_compliant` counted them. The two metrics could disagree on the same row. | `test_future_citation_is_a_knowledge_violation_for_a_character` and `test_compliance_is_exactly_the_negation_of_violation` | Fixed. They are now exact negations with equal availability. |
| 5 | **Over-abstention counted as a knowledge failure.** `character_knowledge_compliant` required a correct attempt or abstain decision, which conflated it with answerability. | `test_abstaining_on_answerable_character_question_is_not_a_knowledge_violation` | Fixed. Separate `over_abstention` metric added. |
| 6 | **Invalid IDs were folded into the knowledge metric**, and future citations on world questions had no metric. | `test_invalid_citation_*` and `test_world_question_future_citation_*` | Added `invalid_citation`, `future_citation` and `citation_scope_violation` |
| 7 | **Per-question evaluation rows expose hidden labels** for each public question ID: answerability, category and evidence counts. Nothing stripped them before publication. | Every `evaluate` output | Added `evaluate --public` and `compare --public` |
| 8 | **Release archives would ship local artifacts.** The sdist included `digest.txt`, an 843 KB repository dump, and a `graft/.cache` session file. | `uv build --sdist` listing | Excluded through `pyproject.toml` and `.gitignore` |
| 9 | **Lexically easy questions.** In 47% of answerable Dev and 53% of answerable Test questions, question-only BM25 ranks a required evidence turn first. The answer appears verbatim in the evidence for 88% and 92%. | `audit-quality` | Measured. Needs review. |
| 10 | **Reference and correction phenomena are explicit.** Only 29% of Dev and 36% of Test reference, omission and alias evidence uses a reference form. Of correction and temporal evidence, 40% and 38% contains a cue such as "정정" or "아니라". | `audit-quality` | Measured. Needs review. |
| 11 | **Templated questions.** Test has 246 cross-scenario question pairs with surface similarity of at least 0.75. | `audit-quality --dialogue-only` | Measured |

These items were checked and did not reproduce as bugs: duplicate or unknown prediction IDs (already rejected), typed exact match for integer, date and set answers, the precision denominator with invalid IDs (documented and kept), and turn and audience isolation in `view`.

## Changes made

**Implemented and tested**

- Scoring 0.2.0 (`evaluation/metrics.py`). Citation states are now independent. Knowledge metrics are consistent. The release adds `over_abstention`, the citation-scope metrics, `answer_type_valid` and `small_sample` markers, plus `answerability` and `view` groups. Two diagnostics are opt-in: `superseded_answer` and `validated_multi_hop_correct`. The `scoring_version` field and a change table are in [the evaluation contract](evaluation.md#scoring-versions).
- `audit-reasoning` (`validation/reasoning.py`) runs these checks:
  - world-model competitor analysis
  - bridge and answer leakage in the question
  - consolidating turns
  - question-only retrieval shortcuts
  - minimal sufficient evidence sets
  - leave-one-evidence-out with alternate paths
  - hop distance
  - unknown values visible to the character
  - superseded answers

  It produces an empirical depth upper bound and a regenerate-or-review action.
- A semantic layer (`evaluation/semantic.py`). Judgments are bound to a prediction hash. Only humans can certify, and human-human and machine-human disagreements are tracked. A conservative Korean surface rule judge and an offline judge-request builder (`semantic-judge-ko-v1`) are included. The `semantic-queue` and `semantic-import` commands are new, and `evaluate --judgments` adds the layer to a report.
- `audit-quality` (`validation/quality.py`) measures repetition, distinct-n, templates, openings, speaker balance, correction cues, answer repetition and leakage, question-evidence overlap, evidence BM25 rank, reference forms, temporal distance, balance and cross-scenario reuse. All thresholds are recorded in the output.
- `memory-run` (`evaluation/memory.py` and `evaluation/retrieval.py`) runs one chronological stream per scope and answers each question at its cutoff. It includes no-memory, full-context, BM25 and hybrid baselines and a JSON-lines bridge for external engines. Ingestion, retrieval and answer costs are recorded separately, along with Recall@K, MRR, p50 and p95 latency, footprint and throughput.
- Statistics and reproducibility (`evaluation/statistics.py` and `reproducibility.py`). Seeded question-level and scenario-cluster bootstraps are added. `compare` gives paired comparisons with sample-size guards and no significance language, and `--mode regression` checks shared questions across versions. Run manifests record dataset hashes, all implementation versions, git state, configuration and declared model metadata.
- Release safety. Label-bearing outputs are refused outside `private/` or `.komembench/`. This includes the full `evaluate` report and `memory-run` results for Dev and Test data, which is a deliberate CLI behavior change. The public example split is not affected. Reports carry a `reference_certification` field and banner text. Public redaction is added, and the sdist exclusions above apply.

**Designed, not executed:** LLM semantic judging and any afterstate integration. The judge request and the bridge protocol exist. Running a judge needs an authorized paid run, and afterstate needs its own adapter ([memory-systems.md](memory-systems.md#afterstate)).

## Measured offline results (Dev, provisional references, 55 questions)

| System, offline lexical reader, k=10 | Exact match | Full evidence | MRR | Recall@1 | Recall@10 | Retrieval p50 / p95 |
|---|---:|---:|---:|---:|---:|---:|
| no-memory | 12/55 | 0/43 | — | — | — | <0.01 ms |
| full-context | 8/55 | 15/43 | — | — | — | 0.01 / 0.03 ms |
| BM25 | 8/55 | 15/43 | 0.637 | 0.388 | 0.835 | 0.59 / 1.43 ms |
| hybrid | 8/55 | 15/43 | 0.638 | 0.395 | 0.835 | 4.72 / 8.37 ms |

The full-context row reproduces the existing lexical baseline exactly, which checks the harness for consistency. Retrieval metrics come from 43 answerable questions with required evidence. Latencies are wall-clock times on one laptop. The stored November 22 Sonnet 5.5 predictions were rescored under 0.2.0 without any new API call. They reproduce 46/55 exact matches, 34/43 answerable, 0/18 character knowledge violations and 7/10 temporal. The question-level bootstrap interval is [74.5%, 92.7%]. The scenario-cluster interval is withheld because Dev has 4 scenarios. With the reasoning audit attached, `validated_multi_hop_correct` has n = 0. The paired comparison against BM25 has 38 discordant pairs, all in Sonnet's favor. This is reported descriptively.

## Independent code review

A separate reviewer read the new code without being told these conclusions. It reported six defects, and all six were fixed with regression tests.

1. Without an event alignment, the audit could assign a bridge-naming turn to both hops and mark a genuine chain `invalid_multi_hop`. Lexical hop assignment now runs from the last hop and prefers unclaimed turns. It is recorded as `hop_assignment: lexical_fallback`, and on its own it can only raise a review flag.
2. Alternative-evidence precision counted accepted turns that were never cited and ignored an adjudicator's rejection. Evidence judgments now apply only to turns that were cited, in view and not already required, and they are resolved like answer judgments.
3. Full Dev and Test `evaluate` and `memory-run` outputs could be written anywhere. They now require a private destination unless `--public` is used.
4. Engine usage that was not reported was recorded as a real zero. It is now estimated from the exchanged text and marked as estimated.
5. Public redaction let a suppressed group be recovered by subtraction. Fields are now withheld whenever the suppressed remainder is below the threshold.
6. A bare number in a question made an integer-answer question invalid. That case is now a review flag.

The reviewer confirmed memory-harness isolation, bootstrap and McNemar arithmetic, metric availability, machine verdicts never certifying, and the BM25, cosine and RRF implementations. The Dev and Test audit results above did not change after the fixes.

## Tests

- `uv run pytest -q`: 133 passed. The 54 new tests cover metric regressions, the reasoning audit, the semantic layer, quality, the memory harness, statistics and the review findings below. The original 79 tests are unchanged and pass.
- `uv run ruff check` and `ruff format --check` are clean except for `src/komembench/planning/v02.py`. `uv run mypy` is clean on every module this pass touched (25 files). The repository-wide run reports errors only in `src/komembench/planning/v02.py`, which another session was writing during this pass and which was left alone.
- `validate datasets/examples`, `validate datasets/dev --provisional-dev` and `audit-splits` pass with no errors. The split audit still raises its 2 existing review flags, for repeated wording in the family and kitchen scenarios.
- Every README quick-start command ran. The private Dev memory outputs are in `.komembench/v01-reliability/memory/`, and the audits are in `.komembench/v01-reliability/`.

## Remaining limitations

- All new checks are lexical or structural. Korean omission and paraphrase can hide an alternate evidence path or a shortcut, so "no shortcut found" proves nothing. Thresholds such as top-10 retrieval, 20 turns and 0.45 overlap are documented heuristics and have not been calibrated against human judgments.
- The world-tier audit relies on private plans and alignments. Seven Dev and 20 Test questions were reworded after planning (`plan_answer_mismatch`), and for those questions the world checks describe the planned chain.
- Built-in footprints exclude index structures. Token counts for systems that report none are byte-based estimates.
- No human has adjudicated any semantic judgment. Machine-human agreement is therefore unmeasured.
- Statistical intervals ignore correlation within scenarios until a split has at least five scenarios. Dev has 4.

## Methodological impact

Category scores labeled multi-hop in the first run measure single-hop retrieval of a less salient fact, not chained reasoning. Scorer 0.1 could understate character-knowledge violations and could report over-abstention as a knowledge failure. Rescoring the stored Dev predictions changed no headline number, but earlier and later reports must state their scoring version. The high rank-1 lexical retrievability means that the full-context versus memory gap partly measures fact salience. Report results per category and by distance, and do not treat aggregates as general memory ability.

## Recommended next steps

1. Regenerate the multi-hop chains in the planner. Add at least one competing fact per later hop, realize the hops in separate sessions, and keep the anchor out of the final hop's turn. Accept a chain only when `audit-reasoning` returns `pass`.
2. Run independent human adjudication of the 184 references, the 16 flagged multi-hop items and the quality flags, and record `independently_certified` only afterward.
3. Calibrate the quality thresholds against a human-rated sample, and add a morphological analyzer as an optional dependency if lexical checks prove too noisy.
4. With authorization, run the semantic judge on the 9 queued Dev mismatches and measure machine-human agreement before using any provisional semantic score.
5. Write an afterstate bridge against its real API and run it with BM25 and hybrid at the same `k` and reader.
6. Grow Dev beyond four scenarios so that the scenario-cluster intervals become available.
