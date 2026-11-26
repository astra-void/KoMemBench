---
title: "Read the provider's reason before retrying a rejected Batch submission"
author: Astra-void
date: 2026-11-23
branch: main
cost: { minutes: 124, tokens: 1208222 }
id: l-5031023e
scope: repo
status: active
src: agent
touches:
  - README.md
  - datasets/v0.2/README.md
  - docs/PRODUCTION.md
  - docs/dataset-card.md
  - docs/generation.md
  - docs/methodology.md
  - src/komembench/cli.py
  - src/komembench/generation/batch.py
  - src/komembench/generation/budget.py
  - src/komembench/generation/production_v02.py
---

## Decided
- `AnthropicTransport.create` in `src/komembench/generation/batch.py` now appends the API's
  `error.message` to `SubmissionRejected`. Before this it said only "HTTP 400", and an
  account usage-limit stop looked the same as a malformed request.
- On 2026-11-23 the v0.2 run stopped with a bare 400. Its two request bodies were identical
  to accepted ones. The real cause was "You have reached your specified API usage limits"
  (an owner-set Console limit, which resets on the 1st of the month). Retrying cannot fix
  that, and the limit belongs to the account owner, not the agent.

## Tried and ruled out
- Diffing the rejected params against accepted ones, and checking custom_id reuse: neither
  showed anything. The free `client.messages.count_tokens` probe with the same
  model/system/messages returned the provider message at once.

## Watch out
- anthropic SDK 1.x uses `httpx2`, not `httpx`; tests that build provider errors must
  importorskip `httpx2`. The SDK is the optional `anthropic` extra: run those tests with
  `uv run --extra anthropic pytest`.
