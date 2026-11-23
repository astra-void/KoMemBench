# Memory-system adapter

`komembench memory-run` compares memory architectures under identical information constraints. It never contacts a provider. Systems that call hosted models do so in their own process under their own authorization.

```bash
uv run komembench memory-run --dataset datasets/examples --system bm25 --k 10 --output results/memory/bm25
uv run komembench memory-run --dataset datasets/dev --provisional-dev --system hybrid --output .komembench/memory/hybrid
uv run komembench memory-run --dataset datasets/examples --output results/memory/engine \
  --system-command python path/to/engine_bridge.py
```

`--system-command` consumes the rest of the command line, so put it last. Dev and Test runs include per-question rows and retrieval scores derived from hidden evidence, so the CLI writes them only under `private/` or `.komembench/`. `summary.json` embeds a redacted evaluation.

## What every system receives

| Constraint | Enforcement |
|---|---|
| Scope | One fresh state per `(scenario, perspective)`. A world question uses every audience. A character question uses only turns with that character in `audience`. |
| Time | Turns stream in increasing `turn` order. Each question is answered when the stream reaches its cutoff and before any later turn is ingested. |
| Fields | Public message fields plus `speaker_name`. Questions carry only public fields: no answer, category, answerability or evidence. |
| Isolation | Answers, scores and other questions are never sent back. The harness reports any retrieved ID that the scope has not yet ingested as a protocol violation. |
| Equivalence | Full-context, BM25, hybrid and external engines see the same stream for the same scope. No-memory sees nothing. |

The harness cannot see inside an external engine. An engine that writes question-time state, or reads data from outside the stream, breaks the protocol even if its outputs look valid. Declare such behavior in the run metadata.

## Built-in systems

| System | Retrieval | Notes |
|---|---|---|
| `no-memory` | none | Lower bound. The lexical reader abstains. |
| `full-context` | every ingested turn, in order | No ranking, so Recall@K and MRR are not reported. |
| `bm25` | BM25 over character bigrams with speaker names | Dependency-free. Tokens tolerate particles and spacing. |
| `hybrid` | BM25 plus character-trigram TF-IDF cosine, fused by reciprocal rank | A lexical stand-in for a dense model. No embedding model is bundled. |

The default reader is the offline extractive baseline. `--reader-runner "python reader.py"` sends each retrieved context to a stateless command that uses the `dev-baseline --runner` stdin contract. The reader's input size is recorded as an estimate.

## External engine protocol

The bridge process reads one JSON object per line on stdin and writes one JSON object per line on stdout. Each reply must contain `error` only on failure.

| Request | Reply |
|---|---|
| `{"op":"describe"}` | `{"name","version","model","provider",...}` declares the system. |
| `{"op":"reset","scope":{"scenario_id","perspective","speakers"}}` | `{"ok":true}` starts an empty state. |
| `{"op":"ingest","message":{...}}` | `{"ok":true,"usage":{"input_tokens","output_tokens","calls"}}` |
| `{"op":"query","question":{...},"k":K}` | `{"submission":{...},"retrieved_message_ids":[...],"ranked":true,"usage":{"retrieval":{...},"answer":{...}},"timing_ms":{"answer":ms}}` |
| `{"op":"stats"}` | `{"footprint_bytes":N}` reports the persistent state size. |
| `{"op":"close"}` | any reply, then exit |

`submission` follows `schema/submission.schema.json`. Without `timing_ms.answer`, the harness cannot separate retrieval latency from answer latency and records `retrieval_answer_timing_split: false`. `tests/fixtures/echo_memory.py` is a complete minimal bridge.

## Recorded measurements

`summary.json` contains the following.

- The system description and run manifest, including dataset hashes, versions, git state and `--run-metadata`
- Retrieval MRR, Recall@1/5/K and all-evidence@K on answerable questions with required evidence, for ranked systems only
- Retrieval and answer latency p50 and p95 in milliseconds
- Ingestion count, seconds and messages per second
- Storage footprint per scope, as maximum and total
- Input and output tokens and calls for ingestion, retrieval and answering, plus the estimated reader context size
- Estimated cost when `--price-input` and `--price-output` are given in USD per million tokens
- A redacted evaluation

`evaluation.json` keeps per-question rows for private analysis. `retrieval.jsonl` lists the retrieved IDs and latency for each question.

Token counts that a system does not report are estimated from UTF-8 bytes and marked `tokens_estimated`. Do not compare an estimated count with provider-reported usage. Built-in footprints serialize only the stored turns and exclude index structures. Engines should report their real persistent size. Latency comes from wall-clock time in one process and depends on the machine, so compare latencies only within one run environment.

## afterstate

No integration contract for afterstate was available while this harness was written, and the harness does not assume a client API. An afterstate integration needs a bridge that implements the protocol above.

- `reset`: create or select an isolated store for the scope.
- `ingest`: write one turn while preserving `id`, `turn`, `timestamp`, `speaker_id` and `audience`.
- `query`: retrieve from the scope's store without writing, then answer.
- `stats`: report the persisted size.

The bridge should report ingestion and query token usage from the engine or provider rather than estimates. It should declare the model, provider and configuration through `describe` and `--run-metadata`. Run every compared system with the same `--k`, reader and recent-context policy.
