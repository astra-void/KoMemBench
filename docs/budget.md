# API budget and recovery

KoMemBench’s project cap is $30.00 USD, with $2.00 allocated to the pilot by default. Initialize the single checkout-local ledger when setting up live generation. Inspect it after initialization with `komembench budget show`.

```bash
uv run komembench budget init
uv run komembench budget show
uv run komembench preview --pilot
```

Use one authoritative checkout and back up `.komembench/ledger.json` and `.komembench/ledger-initialized.json` together. The CLI uses this checkout-local ledger for all models, splits and attempts. The lock protects concurrent writers within that checkout. A missing or corrupt ledger blocks paid commands. Restore a verified copy if either file disappears. Use environment variables for credentials. Ordinary commands leave the existing `.env` file alone.

| Batch model | Input / million | Output / million |
|---|---:|---:|
| Sonnet 5.5 | $1.00 | $5.00 |
| Haiku 5.5 through 100,000 input tokens | $0.05 | $0.25 |
| Haiku 5.5 above 100,000 input tokens | $0.25 | $1.25 |

Input counts combine uncached, cache-read and cache-write tokens when selecting the Haiku tier. Cache writes use 1.25× for five minutes and 2× for one hour. Unknown write duration is charged at 2× in the ledger. Cache reads use 0.05× for Sonnet 5.5 and 0.1× for Haiku 5.5. The default requests use global routing and do not enable caching. The ledger snapshots rates with each reservation. A reviewed rate JSON mapping model IDs to `input`, `output`, `cache_read_factor`, and applicable long-context fields can be supplied with `--rates`. Review prices immediately before paid submission. [Claude API pricing](https://platform.claude.com/docs/en/about-claude/pricing)

The forecast estimates input as approximately one token per three serialized UTF-8 bytes plus 1,024 tokens and expected output as 75 tokens per message plus 128, bounded by `max_tokens`. The reservation allows the full output cap and budgets input as one token per serialized byte plus 2,048 tokens with a further 25% input margin. Placeholder previews add 8,192 bytes of continuity allowance before these calculations. This is a conservative offline estimate. Network submission requires the paid flag and typing the printed authorization phrase for that batch. The local lock checks committed spending again and persists the reservation before the SDK sends the request.

The ledger records model, request and batch IDs, prompt version, input and output estimates, reserved and actual USD, usage including cache fields, and retry reason and attempt. Retrieval reconciles only a complete, matching result set. Incomplete, refused or malformed dialogue can still carry billable usage. Final request failures with no returned usage have zero calculated token cost. Compare local accounting against the provider bill. Provider pricing changes, account settings, in-flight jobs, and differences in reported usage can affect actual billing. The client guard does not impose a provider-level billing limit.

## Interrupted operation

`komembench resume` lists local Batch IDs and their state. For a recorded provider ID, use `status --batch LOCAL_ID --live` and then `retrieve --batch LOCAL_ID --live` once ended. Retrieval saves usage and reconciles in the same journal update. Inspect the saved record with `reconcile --batch LOCAL_ID`.

If a POST times out before its provider ID is known, the reservation remains pending and a second POST is blocked. Find the matching batch in the same Anthropic workspace, wait for it to end, and run `resume --batch LOCAL_ID --live --recover-provider-id PROVIDER_ID`. Recovery matches every result to the original request IDs before accepting the provider ID. If no matching provider batch can be verified, the reservation stays committed pending account-level reconciliation. SDK POST retries are disabled. A failed or human-rejected scene can be retried with a new authorization after its first attempt has been reconciled. [Anthropic Batch processing](https://platform.claude.com/docs/en/build-with-claude/batch-processing)

## Phase 2 pilot cap and definitive rejection

The checkout ledger separately tracks a $2.00 pilot allocation inside the project cap. It includes requests submitted with `--pilot` and built-in `pilot_` scenarios submitted explicitly. Pending reservations and reconciled charges count toward the pilot and project ceilings. The authoritative ledger rechecks both ceilings under its lock before each POST. A change to the pilot cap requires explicit owner approval and the `SET PILOT …` phrase from `budget set-pilot --pilot-ceiling AMOUNT` in an interactive terminal.

The pilot explicitly uses global routing because workspace defaults may differ. The estimated token reserve includes an input margin and the full requested output cap. It remains a local accounting estimate. A definitive Batch POST rejection records a terminal rejected entry and releases the commitment. An ambiguous connection error, timeout, unexpected response, or server error keeps the reservation until a matching provider batch is recovered and reconciled. The SDK performs zero automatic retries. The result journal retains downloaded provider rows and parsed usage privately. A result download interrupted before all rows are verified can be repeated without submitting any new generation. Anthropic keeps Batch results for 29 days after creation. [Data residency](https://platform.claude.com/docs/en/manage-claude/data-residency) · [Batch result retrieval](https://platform.claude.com/docs/en/build-with-claude/batch-processing)
