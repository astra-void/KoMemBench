# Development split

The local KoMemBench v0.1 Dev split contains 2,400 Korean messages and 55 retained questions across four independent scenarios, including both pilot scenarios. An audit of the 59 original candidates excluded four. The local inputs are in `conversations.jsonl` and `questions.jsonl`. Provisional scoring references are in `private/provisional-gold.jsonl`. Independent human review is pending.

Run `uv run komembench dev-baseline` from the repository root for full-context and no-memory results. [Dev baseline and adapter instructions](../../docs/evaluation.md#provisional-v01-dev-baselines)
