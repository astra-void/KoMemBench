# Evaluation contract

A dataset directory contains `conversations.jsonl` and `questions.jsonl`. Each conversation line contains its ordered messages, speaker roster, and split. Each message includes an ID, one-based turn, timestamp with offset, speaker ID, and audience including the speaker. Each question supplies the prompt, scenario, cutoff turn, and optional perspective. The evaluator also reads `private/gold.jsonl`. Public inputs omit the answer, answerability, category, difficulty, evidence, and generation annotations.

Use `komembench view` to create the input for an individual question. For the perspective track, it includes messages addressed to that speaker at or before the cutoff and the speakers present in that view. For general questions it includes all audiences through the cutoff. For a controlled evaluation, feed the system only the question’s allowable view. A system with direct access to the unfiltered transcript can see future and private turns.

## Submission and scoring

| Field | Contract |
|---|---|
| `question_id` | Exactly one prediction per submitted question |
| `answer` | Text or entity as a string, integer as a JSON integer, date as ISO `YYYY-MM-DD`, set as a JSON array of strings |
| `evidence_message_ids` | Optional unique message IDs. An empty array explicitly submits no citations |
| `abstained` | Set to `true` and omit the answer or supply `null` to abstain |

Missing predictions are incorrect and shown in coverage. Duplicate and unknown question IDs are rejected. Exact match checks the typed canonical value and curated variants. String comparison uses NFKC, casefolding, and Unicode letter or digit runs. Token F1 compares multisets of those runs against the best matching variant. Korean spacing, particles, paraphrases and ellipsis can all depress lexical scores. Integer, date, and set rows use typed exact equality for token F1. Nonmatching valid text and entity answers enter the semantic-review queue.

Correct explicit abstention counts toward exact match on unanswerable questions. Answerability measures the decision to attempt or abstain separately from correctness. Temporal correctness reports exact match on answerable temporal and correction questions. Evidence precision includes all submitted citation IDs in its denominator. Recall and full coverage refer to the independently approved evidence set. Invalid, future and inaccessible IDs are reported separately. Evidence recall, F1 and coverage apply only when required evidence exists and a submission supplies a citation field. Omitted citations carry an unavailable score. On unanswerable items with citations, precision is zero because the agreed required set is empty.

Perspective compliance reports inaccessible citations among perspective submissions with an evidence field, plus the rate of attempted answers on unanswerable perspective questions. These indicators describe visible behavior. A system’s internal retrieval or inference process is outside the submission contract.

Reports group results by category, difficulty, reasoning depth, scenario, and distance from the earliest required evidence turn to the cutoff. Reported 95% Wilson intervals use a minimum denominator of 10 for selected binary metrics and do not model correlations within scenarios. The small example has one scenario and its reported interval is illustrative.

## Running both tracks

`view` defaults to the full-context reference condition. Use `view --phase ingestion` to generate eligible turns without question text for the organizer to stream in order. Use `view --phase question --recent-context N` to generate the question-time input for long-term memory evaluation. The default recent window is zero. The organizer must enforce the configured window and keep histories isolated when reusing state. Label separately generated submissions with `evaluate --track long-term-memory` or `evaluate --track full-context`. The track label records the declared condition and leaves scoring unchanged. [Track methodology](methodology.md)

Reports include `multi_hop_correct` as exact match on answerable questions labeled multi-hop. That label is a *declared* depth. Use `--reasoning-audit` to add `validated_multi_hop_correct` and a `validated_reasoning_depth` grouping (see [Validated reasoning depth](#validated-reasoning-depth)). `character_knowledge_violation` is true when a perspective row cites a turn outside the character's view (another audience or after the cutoff) or attempts an answer the character cannot know. `character_knowledge_compliant` is its exact negation and has the same availability: perspective rows with a citation field, plus unanswerable perspective rows. `required_evidence_coverage_all_answerable` counts missing citations as incomplete across all questions with required evidence. The original evidence coverage metric still uses only rows with a citation field. Unreviewed semantic-equivalence cases list the affected question IDs and the lexical score remains unchanged until a separate adjudication process establishes equivalence.

## Scoring versions

Every evaluation records `scoring_version`. Compare scores only within one version.

**0.3.0** preserves numeric signs and decimal points in text normalization. For
example, `-1도` no longer matches `1도` or `+1도`. Mathematical Unicode minus and
full-width minus are normalized to ASCII minus; whitespace between a sign and
its number is ignored. Ordinary punctuation and Korean NFKC normalization still
apply. Recompute older scores before comparing them with 0.3.0 results. Signed
temperature and freezer-location regressions are covered in
`tests/test_metric_regressions.py`.

**0.2.0** changes these definitions. Each change has a regression test in `tests/test_metric_regressions.py`.

| Change | Before (0.1) | Now (0.2.0) |
|---|---|---|
| Citation states | A cited turn was *either* future *or* inaccessible; the future check shadowed the audience check | Future and inaccessible are independent. A later turn the character never heard is in both lists and in `out_of_view_evidence_ids` |
| `knowledge_visibility_violation` | Missed out-of-audience turns that were also after the cutoff | Any cited turn outside the perspective's audience |
| `character_knowledge_violation` | Ignored future citations; set even when no citation field existed | Out-of-view citation or an attempted answer to an unknowable question; unavailable for answerable rows without citations |
| `character_knowledge_compliant` | Also required the right attempt/abstain decision, so over-abstention counted as a knowledge failure; counted invalid IDs | Exactly `not character_knowledge_violation`. Over-abstention is `over_abstention`; invalid IDs are `invalid_citation` |
| New row metrics | — | `over_abstention`, `citation_scope_violation`, `invalid_citation`, `future_citation`, `answer_type_valid`, `superseded_answer`, `validated_multi_hop_correct` |
| New groups | — | `answerability`, `view` (world or character), optional `validated_reasoning_depth` |

`answer_exact`, token F1, evidence precision, recall and F1, answerability and the temporal metrics are unchanged. `superseded_answer` is a diagnostic. It is available only when an audit supplies values that were true earlier on the timeline, and it never changes exact match. Micro evidence recall pools every required citation, including rows that submitted no citation field. Macro recall uses only rows with a citation field. Groups with fewer than 10 questions carry `small_sample: true` and a † in Markdown reports.

## Validated reasoning depth

`reasoning_depth` counts the structured facts behind a question. The dialogue may not require combining them. `komembench audit-reasoning` derives an *empirical depth upper bound* and flags questions for regeneration or human review. It never edits gold or removes questions.

```bash
uv run komembench audit-reasoning --dataset datasets/examples \
  --plan generation/blueprints/friendship.yaml \
  --provenance datasets/examples/private/provenance.json \
  --output .komembench/example-reasoning-audit.json
```

With the private world plan and event alignment, it checks the following.

- **World structure.** A chain's earlier hop is only needed if a competing fact shares the later hop's predicate. With no competitor, the final relation identifies the answer alone (`final_relation_unambiguous`).
- **Wording.** It flags an accepted answer in the question (`answer_in_question`) and an intermediate entity named by the question (`bridge_in_question`).
- **Consolidation.** It flags one permitted turn that names both the chain anchor and the answer. The flag is `later_consolidation` when the turn comes after the required evidence and `composite_evidence_message` otherwise.
- **Retrieval shortcut.** A BM25 retriever that receives only the question can rank an answer-bearing turn in the top *k* (default 10), ahead of every turn with a competing answer (`question_only_retrieval_shortcut`).
- **Evidence structure.** It lists minimal sufficient evidence sets and flags redundant required turns and hops realized in one turn or less than `--min-hop-gap` turns apart.
- **Leave one evidence out.** For each required turn it reports `necessary_lexically`, `redundant_within_required` or `alternate_path_found` with the alternate permitted turns. Removing a turn is never treated as proof that the question becomes unanswerable.
- **Unanswerable items.** It flags a value the question treats as unknown when that value appears in the permitted view.

Without a plan, a gold-only tier checks wording, evidence counts, question-only retrieval and restated answers. It cannot prove a collapse. A found shortcut lowers the bound. A missing shortcut does not prove the declared depth. The audit contains hidden labels, so the CLI writes it only under `private/` or `.komembench/`. Pass it to `evaluate --reasoning-audit` for validated-depth groups and the `superseded_answer` diagnostic.

## Semantic adjudication

Exact match stays primary. `evaluate --judgments FILE` adds a separate `semantic` section and never changes `answer_exact`. Each JSONL judgment binds to a prediction through `prediction_answer_sha256`, the SHA-256 of the canonical answer that `evaluate` reports per row. A changed prediction makes old judgments stale, and they are counted and ignored. Each judgment records its verdict (`equivalent`, `partially_correct`, `not_equivalent` or `ambiguous`), a rationale, a timestamp and the judge: `human` annotator or adjudicator, `llm` with provider, model, prompt version and configuration, or deterministic `rule`.

- `semantic_accepted_certified` counts exact matches plus human `equivalent` verdicts. Human disagreement leaves an item uncertified until an adjudicator decides.
- `semantic_accepted_provisional` also counts unanimous LLM or rule verdicts. Label it as provisional wherever it appears.
- `machine_human_agreement` and the `disagreements` list track machine and human verdicts on the same item.
- Evidence judgments name cited, non-required turns that a human accepts as alternative support. They feed `evidence_precision_with_certified_alternatives` only.

`komembench semantic-queue` writes the review queue with references and a provider-neutral judge request (`semantic-judge-ko-v1`). It can also write conservative rule judgments that strip Korean possessive, copula and politeness endings. Both outputs contain hidden answers and must go under a private directory. KoMemBench never sends judge requests. After an authorized external run, `komembench semantic-import` records the responses with the model, provider and sampling configuration.

## Uncertainty, comparisons and regressions

`evaluate` adds seeded question-level bootstrap intervals to `answer_exact` and `answerable_accuracy`. With at least five scenarios it adds a scenario-cluster bootstrap. With fewer scenarios that interval is `null` because question-level intervals ignore correlation within a scenario. Every evaluation also embeds a run manifest with the following.

- SHA-256 hashes of public inputs and, separately, private references
- Scoring, semantic, retrieval, harness and audit versions
- The git commit and whether the tree was dirty
- The command and configuration
- Declared external metadata from `--run-metadata`, such as model and provider IDs, prompt version, seed and sampling parameters

`komembench compare --baseline A.json --candidate B.json` pairs two private evaluations by question. It reports means, the mean difference with a bootstrap interval, discordant counts and an exact McNemar p-value, plus per-category and per-scenario differences with small-sample markers. With fewer than 30 paired questions or 10 discordant pairs, the assessment says the data are insufficient. Otherwise it only says whether the interval excludes zero. It never declares significance. `--mode regression` compares one system across benchmark or scorer versions on shared question IDs only. It lists questions that regressed or improved and reports incompatible scoring versions or reference hashes.

## Offline reference triage

`audit-references --dataset DIR --references PRIVATE_JSONL --output PRIVATE_DIR`
checks proposed references without certifying them. It compares a label-free lexical
reader with each reference, checks accepted-answer self scores and duplicate scoped
questions, and flags numeric variant differences and deictic evidence. Numeric triage
recognizes explicit Korean minus wording and per-person rate wording; it does not infer
unit or clock conversions. Every report records its implementation hash and parameters.

With `--reasoning-audit FILE`, it also writes full permitted, question-only,
required-only, final-hop-only and individual required-turn removal inputs for multi-hop
questions. The reasoning audit must match the input hash and cover all references.
Inputs preserve cutoff and audience filtering and contain no reference labels.
An ablated input is never automatically labelled unanswerable: alternate evidence may
remain. A lexical reader's failure on the original input cannot establish hop necessity.
Both reports and controls require private destinations, including when references are
explicitly supplied for Test.

The provisional surface rule `korean-surface-rule-2` preserves ambiguous noun endings
such as `바다`, `민요`, `동거`, and `사이다`. Bare short endings are not sufficient
evidence of semantic equivalence. Explicit possessives and long copulas are still
handled. Regenerate old rule judgments to use this version; deterministic exact match
and human certification policy are unchanged.

## Public reports

Per-question rows reveal answerability, category, citation counts and evidence distance for each public question ID. For Dev and Test data, `evaluate` writes the full per-question report only under `private/` or `.komembench/`. Before publishing results on a hidden split, use `evaluate --public` or `compare --public`. These options remove per-question rows and question IDs, suppress groups smaller than 10 and mark the report `publication: public`. Every report states its reference status. Until the references record an independent certification, Markdown reports say the numbers are not certified benchmark results.

## Memory-system benchmarking

`komembench memory-run` streams permitted turns into a memory system and scores it offline. It includes no-memory, full-context, BM25 and hybrid baselines and a JSON-lines bridge for external engines. [Memory-system adapter](memory-systems.md)

## Dataset quality diagnostics

`komembench audit-quality` measures the following.

- Repetition: exact and near-duplicate turns, distinct-n and repeated four-word templates
- Formulaic openings, speaker balance and explicit correction markers
- Answer repetition in the permitted view and answers leaked into question wording
- Overlap between question and evidence wording, and the question-only BM25 rank of the evidence
- Reference forms in reference, omission and alias evidence
- Turn and time distance from the last evidence, category and difficulty balance
- Cross-scenario template reuse

All thresholds are recorded in the output. Label-based checks require a private destination. Use `--dialogue-only` for a public dialogue report.

## Provisional v0.1 Dev baselines

In the workspace with the v0.1 data, run both conditions with the bundled offline lexical baseline.

```bash
uv run komembench validate datasets/dev --provisional-dev
uv run komembench dev-baseline --dataset datasets/dev --output results/dev-baselines
```

- **Full-context** receives the entire permitted view in order. The built-in baseline retrieves the single turn with the highest character-bigram Dice overlap, preferring the more recent turn on ties. It emits an unambiguous quoted span, an integer for a width question when a numeric expression with units is present, or the retrieved turn as its answer. It abstains when it retrieves no turn.
- **No-memory** receives the same public question and zero messages, with no ingestion or previous questions. The built-in baseline therefore always abstains. A model adapter can still try to answer from the question alone.

For a model or system of your choice, append `--runner python /path/to/adapter.py` to the second command. The runner is started once per question per condition. It reads one UTF-8 JSON object from stdin, then writes one submission JSON object to stdout. The input has the same `question`, `messages`, and `speakers` fields as `view`. With no messages, the speaker roster is empty or contains only the question's perspective speaker. Keep adapter calls stateless and restrict their inputs to stdin. Use a trusted command and an isolated runner environment for third-party systems.

```python
import json
import sys

view = json.load(sys.stdin)
json.dump(
    {"question_id": view["question"]["question_id"], "abstained": True},
    sys.stdout,
)
```

The scorer loads only the Dev references at `datasets/dev/private/provisional-gold.jsonl` for this workflow. The command writes predictions, score JSON, and a report for each condition, plus `summary.json` with context-size and score summaries. It rejects other splits before reading provisional references. Use `evaluate --provisional-dev --track full-context` or `--track no-memory` with an independently generated Dev submission. These runs are for development and smoke testing. The provisional references still require independent human adjudication.

## Independent long-term-memory submissions

Use one isolated session per question. The organizer controls the message stream and holds back the question until ingestion ends. The standard setting supplies zero recent raw turns at question time. Record any other setting and evaluate it as a separate condition.

1. Run `komembench view --dataset datasets/dev --question-id QUESTION_ID --phase ingestion`. Initialize an empty memory session with the supplied speaker roster. Deliver the `messages` entries individually in increasing `turn` order, waiting for each ingestion to complete. Preserve message IDs. Neither evaluation questions nor labels are part of ingestion.
2. Run `komembench view --dataset datasets/dev --question-id QUESTION_ID --phase question --recent-context 0`. Give the system the `question` object and any speaker roster from this view. Let it query its retained state for the isolated session. The organizer withholds the raw ingestion log from the question-time input and enforces the recent-context window. Keep the session isolated from other questions, scenarios and perspectives.
3. Record a single submission row per public question ID using `schema/submission.schema.json`. Use `evidence_message_ids` to cite the original IDs. Set `abstained` to `true` and use a null answer when the retained evidence is insufficient. An empty citations array records an explicit absence of citations. Keep a companion manifest identifying the system and version, model ID if used, settings, recent-context window, ingestion failures and any blocked IDs.
4. Score the resulting UTF-8 submission JSONL with the existing evaluator. The organizer supplies the references inside the scorer. The independent system receives only the public views.

```bash
uv run komembench evaluate --dataset datasets/dev --provisional-dev \
  --track long-term-memory --predictions submission.jsonl --output .komembench/evaluation.json
```

The submission format also supports the full-context and no-memory tracks. The organizer records the condition beside the scores. [Submission schema](../schema/submission.schema.json)
