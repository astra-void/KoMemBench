# Generation and pilot

## Offline preparation

```bash
uv run komembench generate --pilot --dry-run
uv run komembench generate --scenario generation/blueprints/friendship.yaml --dry-run --output results/friendship-preview
```

The pilot plans 300 messages and 12 questions between two fictional worlds. It has five dependent scenes per world with 30 messages each. Its private payload previews contain all 10 requests, and later requests use a placeholder for the preceding dialogue. Live generation rebuilds each request with the reviewed predecessor, the canonical state, the character profiles, and up to six recent turns, capped at 2,048 bytes. A scenario has at most one ready scene at a time. Two independent scenarios can share a batch.

The defaults assign 120 messages to Sonnet 5.5 and 180 to Haiku 5.5. The allocation aims for the configured share by message volume while favoring Sonnet for complex scenes. Both models receive both complexities where feasible. Use `--sonnet-fraction` to vary the allocation. Blueprints set the number of messages per scene, with 20–50 suggested for hosted generation. A `--config` JSON file can set `sonnet`, `haiku`, `sonnet_fraction`, and `output_tokens_per_message`. Use known compatible models and corresponding reviewed rates.

The request uses structured JSON output with low effort. Sonnet 5.5 uses `thinking.type=between_tools`, and Haiku 5.5 uses `thinking.type=disabled`. Structured outputs are checked locally for dialogue length, actor, audience, sequencing and event alignment. Refusals, truncations and malformed replies go to the failed scene queue. [Anthropic Batch API](https://platform.claude.com/docs/en/api/messages/batches/create) · [Thinking configuration](https://platform.claude.com/docs/en/build-with-claude/thinking) · [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)

Regenerate the offline example in an empty location with `uv run python tests/fixtures/build_example.py --output results/rebuilt-example`.

## Future paid pilot

Use the following procedure only after the project owner separately authorizes API spend. Have an independent native Korean reviewer available for every scene and the final question set.

1. Review current official rates and install the optional Anthropic SDK. Initialize the ledger and export `ANTHROPIC_API_KEY` into the shell environment.
2. Run `uv run komembench preview --pilot`. Review the ready requests and the displayed estimate, reservation and remaining cap.
3. Run `uv run komembench submit --pilot --allow-paid --prices-checked "$(date +%F)"` in an interactive terminal and enter the batch-specific `PAY …` phrase after reading the displayed forecast.
4. Use `status` and `retrieve` with the returned local ID as described in the [budget guide](budget.md). Each result uses its own custom request ID.
5. Run `inspect-scene --scenario BLUEPRINT --batch LOCAL_ID --request-id REQUEST_ID`. Check the planned scene, canonical input and dialogue even when all automatic checks pass. Verify event participants, actions and objects, local and cross-scene continuity, visibility and timeline, Korean naturalness and speech level, and incidental fact or benchmark leakage. Record a decision with `review-scene --scenario BLUEPRINT --batch LOCAL_ID --request-id REQUEST_ID --draft-hash SHA256 --decision approved --reviewer REVIEWER --notes NOTES`. For rejection, use `--decision rejected` and record the reason. An admissible retry uses `submit --pilot --retry SCENARIO/SCENE --retry-reason REASON` with the same live authorization flags.
6. Repeat from preview as scenes become available. Run `assemble --scenario BLUEPRINT` for review, then `assemble --scenario BLUEPRINT --review REVIEW_JSON --output EMPTY_DIRECTORY`. The review JSON contains `artifact_hash`, `reviewer`, `notes`, and `approved_question_ids`. Use the exact private hash and review all question wording, canonical answers, evidence, cutoff and perspective.

## Pilot decision

Before expanding to the v0.1 target of roughly 10 scenarios, 10,000 messages, and 200 questions, require all selected scenes and questions to have independent approval with no unresolved event, privacy, logical, or contamination errors. In the pilot, record first-pass acceptance, model-specific rejection reasons, model and token usage, retry costs, and evidence and abstention agreement. Ask a second native reviewer to rate naturalness and label all pilot questions with evidence and cutoff, then adjudicate disagreements. Proposed gates are at least 90% first-pass agreement on answerability and support, a median naturalness rating of at least 4/5 against a written rubric, and a full-generation estimate including rework under the remaining cap. Treat the measured results as provisional for the two pilot genres.

For scale, write independent blueprints spanning different world identities, scenario lengths and genres. Mix salient and ordinary scenes across both models, use held-out scenario partitions, compare category and distance distributions, and check for shortcuts such as model voice, formulaic question wording, and positional patterns. Stage the first full-generation batches within the measured budget envelope.

## Release workflow

Assemble each reviewed scenario into its own empty private output directory. Use `komembench bundle SCENARIO_DIR_A SCENARIO_DIR_B --output SPLIT_DIR` to collect one split. Run `komembench audit-splits EXAMPLES_DIR DEV_DIR TEST_DIR` against all private split inputs, resolve flagged near-duplicate questions, and use `export-public --dataset TEST_DIR --compare EXAMPLES_DIR --compare DEV_DIR --output EMPTY_PUBLIC_DIR`. Publish only the two files created in the public directory. Maintain the organizer’s test gold and its provenance in a separate access-controlled location. Avoid publishing test blueprints, drafts or fixture exports that encode hidden answers.
