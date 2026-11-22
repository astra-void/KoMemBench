# KoMemBench

KoMemBench is an independent benchmark for long-term conversational memory in Korean. It measures whether systems can answer from earlier turns, track corrections and changing relationships, resolve Korean omissions and references, cite evidence, and abstain when a character could not know the answer.

[한국어 README](README.ko.md)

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

## Submit answers

Use one JSON object per question. The input contract is independent of any retrieval system or memory architecture.

```json
{"question_id":"ex_q_owner_before","answer":"미라의 것"}
{"question_id":"ex_q_chain","answer":"은행나무 공방","evidence_message_ids":["ex_friends_m00004","ex_friends_m00015"]}
{"question_id":"ex_q_donor","abstained":true}
```

Use `komembench view --dataset datasets/examples --question-id ex_q_early_private` to get one question with the dialogue visible to the evaluated character at the cutoff turn. See the [evaluation contract](docs/evaluation.md) for typed answers and evidence rules.

## Research and generation

- [Methodology](docs/methodology.md) covers deterministic ground truth, the scenario timeline, and Korean discourse phenomena.
- [Generation and pilot](docs/generation.md) covers staged Batch generation, independent review, and release preparation.
- [Budget](docs/budget.md) covers reservations, explicit authorization, and recovery.
- [Dataset card](docs/dataset-card.md) covers composition, limitations, and licensing.
- [Phase 2 pilot report](docs/PHASE2_REPORT.md) records verification, the first-wave checkpoint, and the scale-up decision.
- [Korean review guide](docs/REVIEW_GUIDE_KO.md) describes scene and question review.

Run the offline test suite and static checks with `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`, and `uv run mypy`. The code is licensed under Apache-2.0. CC BY 4.0 is proposed for reviewed dataset releases.
