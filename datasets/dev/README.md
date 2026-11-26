# Development split

The local KoMemBench Dev split contains 5,250 Korean messages and 168 retained questions across seven independent scenarios, including both pilot scenarios. The local inputs are in `conversations.jsonl` and `questions.jsonl`. Provisional scoring references are in `private/provisional-gold.jsonl`. Independent human review is pending.

Run `uv run komembench dev-baseline` from the repository root for full-context and no-memory results. [Dev baseline and adapter instructions](../../docs/evaluation.md#provisional-dev-baselines)
