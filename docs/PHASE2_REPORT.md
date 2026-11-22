# Phase 2 pilot readiness report

**22 November 2026 (Asia/Seoul)**

**First pilot wave:** Ready for separate owner authorization after confirming the workspace’s Batch quota, available credits and global inference setting. **10,000-message generation:** **NO-GO.** The live pilot has zero generated scenes and zero reviewed questions. Actual API spend incurred during Phase 2 was **$0.00**. Anthropic account activity for this work consisted of read-only model metadata lookups. The checkout’s live ledger remains uninitialized.

## Baseline and changes

The existing fixture contained 30 hand-authored messages, 12 evaluation questions and three scenes. The initial suite passed 38 tests, Ruff, formatting and mypy over 20 source modules. The two pilot blueprints produced 150 messages each across ten 30-turn scenes, with four Sonnet scenes and six Haiku scenes, five waves and 12 planned questions. The existing ledger already reserved before submit, disabled SDK retries, blocked duplicate reservations, preserved ambiguous reservations, and reconciled complete result sets by request ID.

- Hosted question assembly previously constructed gold with approval and evidence verification labels before independent review. It now generates private candidates. Final gold requires two distinct human judgments tied to the exact artifact hash and adjudication of any unresolved rows. Hosted public question IDs are opaque. The public schemas and example files retain their existing contracts.
- Event IDs and keyword matches previously offered little support for ownership, referents, causal ordering, and knowledge checks. The validator now replays aligned world transitions against their preconditions and flags suspect ownership language, missing subject or object cues, possible early or private knowledge leaks, temporal uncertainty, question text copied into dialogue, and event clustering. A developer-supplied test with `며칠만 빌려줄게` matched structural alignment and still raised a transfer-specific flag. The flag indicates review work. Every hosted event requires a human-selected evidence span.
- Scene review now includes six Korean-language ratings, six defect checks, selected evidence, identity, date, and decision. Corrections retain original provider text, receive a new hash, and invalidate active approval. The scheduler rechecks review-gated readiness under the ledger lock before submission. It refuses edits that would invalidate already-submitted descendants.
- The new prompt asks for natural speech levels, omissions, address forms, indirect requests, conversational repairs, clear referents in context, and sparse important facts. The pilot questions were edited where phrasing presupposed an exact future line or extra incidental context. The request builder retains whole recent turns and handles prerequisites produced earlier within the same scene.
- A separate $2 pilot allocation now counts against the $30 project cap under the same lock. Definitive POST rejection records a terminal attempt and releases its reservation. Ambiguous submission or partial retrieval keeps the reservation. Successful result rows retain original response content and usage privately, including billable incomplete generations.
- The evaluator documents and exposes separate ingestion and question inputs for long-term memory and a full-context reference condition. It reports multi-hop accuracy, observable character-knowledge compliance, complete coverage across all answerable items, and a queue of unreviewed lexical mismatches. Prior metric values reproduced exactly on the example. [Methodology](methodology.md) · [Evaluation contract](evaluation.md)

## Anthropic compatibility

The locked Python SDK is **1.17.0**, sending `anthropic-version: 2023-06-01`. Both exact model IDs resolved with the configured credential through `GET /v1/models/{id}`. Both returned support for Batch and structured output, the required thinking mode, a 1,000,000-token input limit and a 128,000-token output limit. The documented rules allow Sonnet `between_tools` and Haiku `disabled` at this pilot’s `low` effort. Each request specifies `inference_geo: global`, `output_config.format.type: json_schema` and `max_tokens: 5012`. The small schema constrains structure. The local validator enforces 30 turns. No optional streaming, tools, output-length beta, or sampling overrides are sent. [Models API](https://platform.claude.com/docs/en/api/models/retrieve) · [Thinking](https://platform.claude.com/docs/en/build-with-claude/thinking) · [Structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) · [API versions](https://platform.claude.com/docs/en/api/versioning)

Batch POST wraps independent Messages requests as `requests` containing `custom_id` and `params`. The result stream is JSONL and can arrive out of order. All expected IDs must match before usage settles. Anthropic documents `errored`, `expired` and `canceled` as unbilled outcomes. A successful response can include billable output despite refusal, truncation or malformed application JSON. Request IDs are unique within a batch. The documented API does not promise cross-submission idempotency from those IDs. The SDK mock exercised the real serializer, result parser, and zero-retry setting without network I/O. [Create Batch](https://platform.claude.com/docs/en/api/messages/batches/create) · [Result processing](https://platform.claude.com/docs/en/build-with-claude/batch-processing) · [Python SDK](https://github.com/anthropics/anthropic-sdk-python)

Each Batch is limited to 100,000 requests and 256 MB. Processing can expire after 24 hours and results are available for 29 days from creation. Anthropic documents Start, Build, and Scale ceilings of 1,000, 2,000, and 4,000 Batch HTTP requests per minute, with 200,000, 300,000 and 500,000 queued requests respectively. Account-specific quotas, workspace routing policy and available credits still need confirmation in the Claude Console. Model metadata alone does not validate a live Batch POST or its bill. [Rate limits](https://platform.claude.com/docs/en/api/rate-limits) · [Data residency](https://platform.claude.com/docs/en/manage-claude/data-residency)

Official Batch rates checked on 22 November 2026 are $1 input and $5 output per million tokens for Sonnet 5.5, and $0.05 input and $0.25 output for Haiku 5.5 through 100,000 prompt tokens. Beyond 100,000, Haiku rates are $0.25 input and $1.25 output. The opening requests are forecast below the boundary and use global routing without caching. [Official pricing](https://platform.claude.com/docs/en/about-claude/pricing)

## Offline verification

| Check | Result |
|---|---|
| Locked dependency sync with the Anthropic extra | Passed in offline mode with a checkout-local uv cache |
| Full pytest suite | 47 passed, including five staged waves against the actual pilot plans using an isolated mock ledger. The focused Batch suite passed eight checks. |
| Ruff lint and format check | Both passed |
| mypy | Passed, 23 source modules |
| Existing and rebuilt examples | Both passed 177 automatic checks with zero errors or flags |
| Rebuild parity | Conversations, questions, gold and identities matched byte for byte. The checked-in example provenance was preserved. The rebuilt provenance records the enhanced diagnostics. |
| Contract and neutral scorer | All four JSON schemas matched byte for byte. Existing metric values reproduced, including normalized exact match of 10/12. |
| Audit of public data | Public export produced only `conversations.jsonl` and `questions.jsonl`. Perspective and cutoff isolation were tested for ingestion and question time. |
| Budget and recovery | Tests covered project and pilot exhaustion, concurrent and duplicate reservations, definitive POST rejection, timeout recovery, interrupted JSONL retrieval, billable malformed outputs, retry lineage and all five mock waves. |
| Credentials and repository | `.env` is ignored. A pattern scan found no common credential formats in tracked files or Phase 2 additions. No paid generation call or remote publication occurred. |

Mocks verify request handling and review gates. They use synthetic draft text and transient test identities confined to isolated test storage. No simulated rating, approval, evidence label or dollar amount is part of the live pilot record. No automated system has certified Korean naturalness or semantic sufficiency. [Korean review guide](REVIEW_GUIDE_KO.md)

## Paid wave 1 authorization checkpoint

Seed 42, prompt `scene-v2`, two requests, 60 planned messages. The full 300-message forecast is **$0.07485860 estimated** and **$0.19124490 reserved** before retries. Later waves use placeholder continuity in that forecast and will be rebuilt and repriced against approved dialogue. [Forecast](../results/pilot-forecast.json)

| First ready scene | Exact model ID | Estimated input / output tokens | Reserved input / capped output tokens | Estimated / reserved USD |
|---|---|---:|---:|---:|
| `pilot_radio/rad_rehearsal` | `claude-sonnet-5-5` | 3,228 / 2,378 | 10,824 / 5,012 | $0.01511800 / $0.03588400 |
| `pilot_gallery/gal_meeting` | `claude-haiku-5-5` | 3,215 / 2,378 | 10,775 / 5,012 | $0.00075525 / $0.00179175 |
| **Total** | | **6,443 / 4,756** | **21,599 / 10,024** | **$0.01587325 / $0.03767575** |

No checkout ledger exists yet, so there are no recorded expenditures or commitments. With a newly initialized ledger, the default remaining allowances are $2.00 for the pilot and $30.00 for the project. Reserving this wave would leave **$1.96232425** and **$29.96232425**, respectively. These are client-side token estimates and reservations. Actual billing will come from returned usage and the provider’s billing record.

**Owner action required.** Confirm the workspace settings and explicitly authorize only the two requests above, with a reservation of **$0.03767575**. Then initialize the live ledger, run `uv run komembench preview --pilot`, and verify the exact requests and current prices. Submission needs `--allow-paid`, the current `--prices-checked` date and the interactive batch-specific `PAY …` phrase. If the preview changes, reauthorize the updated batch. Retrieve the ended batch, reconcile usage, and obtain human review before authorizing another wave. [Execution checklist](generation.md#execute-one-approved-wave) · [Budget and recovery](budget.md)

## Full-generation decision

**NO-GO.** Live dialogue quality, contradictions, approval rates, regeneration counts, and differences between models remain unmeasured. The pilot must establish accepted dialogue and evidence, independent answerability and evidence checks, a median naturalness of at least 4/5, at least 90% first-pass agreement, and a measured regeneration rate. The full-dataset forecast must use real usage and accepted-message cost and fit within remaining project headroom with a retry margin. The present offline estimate supports one authorization checkpoint. The 10,000-message forecast remains unavailable until observed results exist.
