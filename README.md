# KoMemBench

KoMemBench is an independent benchmark for long-term conversational memory in Korean. It measures whether systems can answer from earlier turns, track corrections and changing relationships, resolve Korean omissions and references, cite evidence, and abstain when a character could not know the answer.

[한국어 README](README.ko.md)

Review the 184 provisional Gold answers locally with `uv run komembench gold-review`. The Korean interface shows scoped conversation evidence, automated diagnostics, and resumable Approve / Reject / Unsure decisions. It keeps Dev/Test labels private and does not replace independent human certification. [Local review walkthrough](docs/GOLD_REVIEW_KO.md)

## Quick start

Python 3.12+ and [uv](https://docs.astral.sh/uv/) are required for the commands below. Run them from the repository root.

```bash
uv sync --locked --extra anthropic
uv run komembench plan --scenario generation/blueprints/friendship.yaml --seed 42
uv run komembench generate --pilot --dry-run
uv run komembench validate datasets/examples
uv run komembench evaluate --dataset datasets/examples --predictions results/example-submission.jsonl --output results/example-evaluation.json
uv run komembench report --input results/example-evaluation.json
```

The offline example contains one fictional conversation with 30 messages and 12 questions. Its gold is included for reproducible evaluation. The candidate pilot covers 300 messages across two separate worlds. The dry run writes five Batch payload previews and a forecast to `results/pilot-dry-run/`. Offline commands work without credentials.

In the workspace containing the v0.1 Dev data, `uv run komembench dev-baseline` runs the full-context and no-memory conditions on 55 provisionally audited questions. [Dev baseline and adapter instructions](docs/evaluation.md#provisional-v01-dev-baselines)

## Submit answers

Use one JSON object per question. The input contract is independent of any retrieval system or memory architecture.

```json
{"question_id":"ex_q_owner_before","answer":"미라의 것"}
{"question_id":"ex_q_chain","answer":"은행나무 공방","evidence_message_ids":["ex_friends_m00004","ex_friends_m00015"]}
{"question_id":"ex_q_donor","abstained":true}
```

Use `komembench view --dataset datasets/examples --question-id ex_q_early_private` to get one question with the dialogue visible to the evaluated character at the cutoff turn. See the [evaluation contract](docs/evaluation.md) for typed answers and evidence rules.

## Reliability checks

The following commands run offline. Label-bearing outputs go under `private/` or `.komembench/`.

- `komembench audit-reasoning` compares each question's declared multi-hop depth with what the world and dialogue actually require.
- `komembench audit-quality` measures repetition, answer leakage, lexical shortcuts, temporal distance and balance.
- `komembench memory-run` streams identical, time- and audience-bounded turns into no-memory, full-context, BM25, hybrid or external memory systems. It records Recall@K, MRR, latency, storage and per-stage cost. [Memory-system adapter](docs/memory-systems.md)
- `komembench compare` reports paired differences and cross-version regressions without significance claims.
- `komembench semantic-queue` and `evaluate --judgments` add hash-bound semantic adjudication beside exact match.
- `evaluate --public` withholds per-question rows before publication.

v0.1 references are provisional, and no score is independently certified. Every label marked multi-hop in v0.1 reduces to single-hop under the audit, and so do 76 of the 93 new v0.2 chains. They are now labeled `factual_recall` at depth 1, so `multi_hop` scores cover only the 17 remaining chains. [Reliability report](docs/RELIABILITY_REPORT.md) · [Depth and category corrections](docs/GOLD_CORRECTIONS.md#declared-depth-category-and-difficulty-corrections-2026-11-25-2026-11-26)

## Research and generation

- [Methodology](docs/methodology.md) covers deterministic ground truth, the scenario timeline, and Korean discourse phenomena.
- [Generation and pilot](docs/generation.md) covers staged Batch generation, independent review, and release preparation.
- [Budget](docs/budget.md) covers reservations, explicit authorization, and recovery.
- [Dataset card](docs/dataset-card.md) covers composition, limitations, and licensing.
- [v0.2 plan](docs/V02_PLAN.md) covers the Sonnet-only expansion to 20 scenarios and 20,000 messages, its cost, and how to run it.
- [Phase 2 pilot report](docs/PHASE2_REPORT.md) records verification, the first-wave checkpoint, and the scale-up decision.
- [Korean review guide](docs/REVIEW_GUIDE_KO.md) describes scene and question review.

Run the offline test suite and static checks with `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, and `uv run mypy`. The code is licensed under Apache-2.0. CC BY 4.0 is proposed for reviewed dataset releases.
