# Generation and pilot

## Generate KoMemBench v0.1

`komembench run-production --target-messages 10000 --target-questions 200` shows the fixed v0.1 scope and existing ledger commitments. Obtain explicit production approval before adding `--allow-paid --prices-checked YYYY-MM-DD`. The interactive confirmation covers the full run. A subsequent invocation with the paid flags resumes the same recorded scope and budget.

The runner preserves the two pilot worlds, starts independent story threads in the eight new worlds together, and waits for validation before using a scene as context. It journals the original Batch results, runs structural and automated semantic checks, and retries invalid scenes within the shared ledger. If a retry cannot resolve a scene, its dependent scenes stay blocked. The completed dev and test directories hold provisional conversations and questions. The candidate answers, evidence, audit records, authorization, and checkpoint are kept in `.komembench/production-v01/`.

```bash
uv sync --locked --extra anthropic
uv run komembench generate --pilot --dry-run
uv run komembench preview --pilot
```

The seed-42 pilot plans 300 messages and 12 questions in two independent fictional worlds. Each world has five scenes of 30 messages. The ten requests are staged in five dependent waves. The default assignment gives Sonnet 120 messages and Haiku 180. Both models generate ordinary and complex scenes. Use `--sonnet-fraction` or a configuration JSON with `sonnet`, `haiku`, `sonnet_fraction` and `output_tokens_per_message` to adjust the allocation. Recalculate the forecast and authorize any changed batch separately.

The dry run writes five private payload previews and a forecast. Each later wave stands in for the still-unavailable preceding dialogue. The live scheduler rebuilds requests from current reviewed continuity. It sends previous world-state facts with character-specific knowledge grants and up to six whole preceding turns within 2,048 UTF-8 bytes. At most one scene per scenario can be ready. A denial, malformed draft, interrupted batch, or unresolved review blocks advancement in that scenario.

The prompt requests natural Korean conversation and uses structured JSON output at low effort. Both pilot models explicitly request global inference. Sonnet 5.5 uses `thinking.type=between_tools`. Haiku 5.5 uses `thinking.type=disabled`. Local validation enforces the exact number of turns, audience, event ordering, and required tags. Reviewers verify meaning, chronology, Korean, and evidence in the actual dialogue. [Anthropic Batch API](https://platform.claude.com/docs/en/api/messages/batches/create) · [Thinking](https://platform.claude.com/docs/en/build-with-claude/thinking) · [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) · [Data residency](https://platform.claude.com/docs/en/manage-claude/data-residency)

## Generate the KoMemBench v0.2 expansion

`komembench run-production --version v0.2` previews the Sonnet-only expansion: ten new scenarios, 10,000 messages and 407 candidate questions. It shows the expected cost, the pessimistic cost and the worst-case commitment, and makes no network call.

The paid run is started by the owner in an interactive terminal:

```bash
uv run komembench run-production --version v0.2 --allow-paid --prices-checked "$(date +%F)" --cap 19.50
```

`--cap` may not exceed $19.50 or the remaining project budget. The owner types the displayed phrase once. The authorization and the state are kept separately in `.komembench/production-v02/`, so the v0.1 journal is never touched.

The run reuses the ledger, Batch transport, retry chain and checkpoint. It assesses every scene with Sonnet and routes each scene to accept, review or reject; a rejected scene is regenerated at most five times. On completion it exports the cumulative release with question QA, a manifest and a human review queue. [v0.2 plan, cost and execution](V02_PLAN.md)

## Execute the exploratory pilot

After checking official rates and obtaining one explicit approval for the fixed 300-message pilot, initialize the ledger if needed and run `uv run komembench run-pilot --allow-paid --prices-checked "$(date +%F)"` in an interactive terminal. Confirm the displayed pilot phrase. The runner uses the checkout ledger, the $2 pilot maximum and the project ceiling. Each wave awaits both results, records usage and validates both scenes before proceeding. It resumes known Batch IDs and halts on an uncertain submission, unresolved result or failed validation. Paid retries require separate authorization.

The pilot records format repairs separately from provider dialogue. A speaker may be added to their own audience and a small count difference may be resolved by splitting or joining untagged text with the same speaker and listeners. Failed checks still block continuation. The private directory `.komembench/pilot-private/` contains wave validations, the assembled pilot, candidate evidence and `review-ko.md` after completion. Record human judgments through the existing review commands before final assembly or release.

Use `komembench preview --pilot --provisional-retry --retry SCENARIO/SCENE` to preview one failed scene in the first blocked exploratory wave. After owner approval for that retry, use `komembench submit` with the same options plus `--retry-reason`, `--allow-paid` and `--prices-checked`. Confirm the displayed batch phrase. Resume with `run-pilot` under its existing authorization. It reconciles the retry if needed, reuses the successful peer scene and continues with the next wave once both scenes pass.

## Execute one approved wave

1. Confirm current official rates and the account’s Batch quota, available credits, and global inference setting. `uv run komembench check-provider --pilot --live` performs read-only model metadata lookups with the exported `ANTHROPIC_API_KEY`. Review the exact scenes, model IDs, costs, and limits with `uv run komembench preview --pilot`. With no initialized ledger this command shows the empty-ledger defaults as a forecast.
2. Obtain explicit owner authorization for the exact ready wave. Initialize the authoritative checkout ledger once with `uv run komembench budget init`. Inspect it with `uv run komembench budget show` and repeat the preview against that ledger.
3. In an interactive terminal run `uv run komembench submit --pilot --allow-paid --prices-checked "$(date +%F)"`. The owner enters the displayed batch-specific `PAY …` phrase after checking the forecast. The CLI checks model metadata, readiness, and available budget again before attempting the Batch POST.
4. Use `status --batch LOCAL_ID --live`, then `retrieve --batch LOCAL_ID --live` once ended. Check `reconcile --batch LOCAL_ID` for usage, cost, and per-request outcomes. Follow the recovery procedure for interrupted jobs. [Budget and recovery](budget.md)
5. Inspect each scene, send the private packet to a Korean reviewer, and record the reviewer’s actual decision. Pause before submitting the next wave. Every retry requires a new per-batch authorization. [Korean reviewer guide](REVIEW_GUIDE_KO.md)

```bash
uv run komembench inspect-scene --scenario BLUEPRINT --batch LOCAL_ID --request-id REQUEST_ID --output PRIVATE_PACKET.json
uv run komembench review-scene --scenario BLUEPRINT --batch LOCAL_ID --request-id REQUEST_ID --review HUMAN_REVIEW.json
```

The `inspect-scene` packet includes the original draft, current draft, accepted earlier dialogue, prior and expected world states, planned events, candidate evidence, token usage, and diagnostics. The review file records the current hash, reviewer, date, six ratings, six defect checks, and the decision. Approval also records an evidence span for every event. Earlier approval-only Phase 1 records can be upgraded by submitting a complete new review for the same content. The original decision is retained.

`revise-scene` takes the same scenario, batch and request identifiers, plus `--draft-hash CURRENT_HASH --draft CORRECTED_DRAFT.json --editor HUMAN_EDITOR --notes REASON`. It retains the provider draft, preserves prior reviews for audit, and requires review of the new hash. It refuses revisions after any dependent request has been submitted. A scene with `rejected` or `regenerate` decision is eligible for `submit --pilot --retry SCENARIO/SCENE --retry-reason REASON` with the ordinary payment flags and interactive confirmation.

## Review and assemble questions

```bash
uv run komembench assemble --scenario BLUEPRINT --blind --output PRIVATE_BLIND.json
uv run komembench assemble --scenario BLUEPRINT --output PRIVATE_CANDIDATES.json
uv run komembench assemble --scenario BLUEPRINT --review HUMAN_QUESTION_REVIEWS.json --output EMPTY_PRIVATE_DIRECTORY
```

The first packet presents only each question and its permitted dialogue. The second adds proposed answers and cited messages. Save both independent first-pass judgments before sharing candidates. The last command writes gold after reviewing the exact hash and checking all questions. When a third reviewer resolves disagreement, retain both initial judgments. Question changes can use `--questions-from REVISED_BLUEPRINT` with the original generation blueprint still supplied to `--scenario`. Only the question specifications can differ. `--supplemental-evidence PRIVATE_JSON` maps opaque question IDs to additional required message IDs when an earlier antecedent or context turn is needed. Each citation must be visible and at or before cutoff. Use the same amendments for preview and final assembly. Any change produces a new question packet hash.

## Pilot decision and release

Run `uv run komembench pilot-quality` for the attempt log and gates. After both scenarios are approved, supply `--approved PRIVATE_SCENARIO_A --approved PRIVATE_SCENARIO_B` to include question judgments. Review the initial validation, accepted evidence, defect counts, evidence placement, repeated dialogue, and model-by-complexity summaries. Compare naturalness and failures descriptively with this sample size. A separately authorized matched comparison can be planned after the primary pilot. Its cost and reviews are outside the current ten-request forecast.

Full generation requires human-approved scenes, independently reviewed questions with accessible evidence, no unresolved critical defects or contamination, median Korean naturalness of at least 4/5, and at least 90% first-pass agreement on answerability and evidence support. Measure retries and forecast 10,000 messages from real cost per accepted message, including all pilot attempts and a 25% uncertainty margin. Compare the estimate with remaining project headroom. An absent measurement fails its gate. Human reviewers still inspect systemic shortcuts, dialect and genre coverage, and the adequacy of the cost projection before any scale-up authorization.

To prepare a release, bundle reviewed private scenario directories using `komembench bundle SCENARIO_A SCENARIO_B --output SPLIT_DIR`. Audit private identities and question similarity with `komembench audit-splits EXAMPLES_DIR DEV_DIR TEST_DIR`. Use `export-public --dataset TEST_DIR --compare EXAMPLES_DIR --compare DEV_DIR --output EMPTY_PUBLIC_DIR`. Release only that output’s conversations and questions. Keep blueprints, answer candidates, reviewer packets, gold, and provenance access-controlled. Hosted public questions have opaque IDs.
