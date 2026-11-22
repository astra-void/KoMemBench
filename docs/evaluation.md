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

Reports include `multi_hop_correct` as exact match on answerable multi-hop questions. `character_knowledge_compliant` combines the attempt or abstention decision with citation scope on perspective rows with sufficient submission fields. For answerable perspective rows without a citation field it is unavailable. `required_evidence_coverage_all_answerable` counts missing citations as incomplete across all questions with required evidence. The original evidence coverage metric still uses only rows with a citation field. Unreviewed semantic-equivalence cases list the affected question IDs and the lexical score remains unchanged until a separate adjudication process establishes equivalence.
