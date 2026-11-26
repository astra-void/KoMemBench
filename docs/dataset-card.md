# Dataset card

| Attribute | Provisional v0.1 status |
|---|---|
| Example split | One fictional friendship scenario, 30 messages, 12 questions, 2 unanswerable |
| Dev | Four fictional worlds including the two pilot worlds, 2,400 messages, 55 retained questions |
| Test | Six held-out fictional worlds, 7,600 messages, 129 retained questions |
| Inputs | Korean chat dialogue, stable speaker and message identifiers, audiences, question and cutoff |
| Private labels | Typed answers and variants, evidence IDs, answerability, difficulty, category, fact availability, provenance |
| Intended uses | Evaluation of long-range conversational memory systems using neutral JSONL |
| Data origin | Scripted example and hosted dialogue generated from curated fictional blueprints |

**v0.2 (current release).** `datasets/dev` and `datasets/test` now hold the combined v0.2 splits. The v0.1 splits in the table above are kept unchanged in `.komembench/production-v01/release/`.

| Attribute | v0.2 |
|---|---|
| Dev | 7 scenarios and 5,250 messages: the v0.1 Dev conversations, unchanged, plus 3 new worlds |
| Test | 13 scenarios and 14,750 messages: the v0.1 Test conversations, unchanged, plus 7 new worlds |
| Questions | The 184 v0.1 questions, seven of them corrected after an owner-delegated agent review, plus the auto-validated subset of 407 new candidates |
| Model | Claude Sonnet 5.5 for all new dialogue and for automated assessment |
| Certification | v0.2 questions are auto-validated only. None is human-certified until review |

[Plan and execution](V02_PLAN.md)

The example was authored for this repository and checked against its deterministic world. It has no independent human certification. It is sized for smoke testing. Example scores are from an intentionally mixed demonstration submission and do not establish benchmark difficulty or model performance.

The v0.1 dialogue audit reviewed 200 candidates and excluded 16. The retained references remain provisional and await independent human adjudication. Dev can be used for controlled benchmarking and adapter development. Test references are held privately. Generated scenarios share patterns in their event plans, and the family and kitchen dialogues contain repeated wording. Results should be interpreted alongside the category coverage and evidence distances.

Automated audits of the v0.1 references found the following. They flag items for regeneration or review and change no labels. Rerun the audits in a workspace with the private references. [Reliability report](RELIABILITY_REPORT.md)

- **Multi-hop.** All 16 questions labeled multi-hop, 4 in Dev and 12 in Test, have an empirical depth bound of 1. In every chain, no other fact shares the final hop's relation, so the bridge hop is not needed. Treat `multi_hop` scores as single-hop retrieval of a less salient fact until the chains are regenerated with competing facts.
- **v0.2 multi-hop.** The same audit on the full v0.2 release bounds 76 of the 93 new multi-fact questions at depth 1. All 92 such questions in the release are now labeled `factual_recall` at depth 1. The `multi_hop` category keeps only the 17 questions (4 Dev, 13 Test) that still declare depth 2 or more. Sixty-three of the moved v0.2 questions also dropped one difficulty band, since the removed hop no longer counts toward their score. [Depth, category and difficulty corrections](GOLD_CORRECTIONS.md#declared-depth-category-and-difficulty-corrections-2026-11-25-2026-11-26)
- **Lexical retrievability.** For 47% of answerable Dev questions and 53% of answerable Test questions, BM25 given only the question text ranks a required evidence turn first. The answer appears verbatim in the evidence for 88% and 92% respectively.
- **Explicitness.** Of the reference, omission and alias questions, 29% in Dev and 36% in Test use a demonstrative or reference form in their evidence. Of the correction and temporal questions, 40% and 38% have an explicit correction cue such as "정정" in the evidence turn.
- **Templates.** Test has 246 cross-scenario question pairs with at least 0.75 surface similarity, which shows shared question templates across worlds.

Fictional Korean can still skew toward particular regions, age groups, speech levels and LLM styles. Scripted relations and timestamped scenes simplify real interactions. Audience membership represents what a character was able to read. Inferences beyond explicit state and unmodeled knowledge are handled by scenario and question review. Split audits catch repeated identities, exact duplicates, and lexical paraphrase candidates. Semantic duplicates and template or position shortcuts require reviewer judgment and diagnostic analysis.

**Licensing status:** Apache-2.0 covers the code. No dataset license has been granted yet. CC BY 4.0 is only proposed for a dataset release. Before publishing, confirm the applicable API terms and account settings, who can license each contribution, attribution requirements, Korean and other applicable copyright and database rights, and whether release terms permit the intended evaluation and redistribution. Review outputs for personal details and recognizable third-party material. Verify the treatment of generated material before attaching license claims. [Apache License](https://www.apache.org/licenses/LICENSE-2.0) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [Anthropic Commercial Terms](https://www.anthropic.com/legal/commercial-terms)

**Certification status:** No v0.1 reference set records an independent human certification. The example records `not_performed`, and Dev and Test record `awaiting_human_review`. Evaluation reports carry `reference_certification` and say in their text that the scores are not certified benchmark results. Do not present any v0.1 score as independently certified.

**Public and local artifacts:** The example split, schemas, blueprints and `results/example-*` are reproducible from a public checkout. Dev and Test data, provisional references, world plans, event alignments, audits and paid-run ledgers exist only in the organizer's workspace (`datasets/dev`, `datasets/test` and `.komembench/`). Git and source distributions exclude them. Commands that write hidden labels refuse destinations outside `private/` or `.komembench/`, and `--public` evaluations contain no per-question rows.
