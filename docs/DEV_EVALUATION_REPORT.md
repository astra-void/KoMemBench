# KoMemBench Dev evaluation (first-run questions)

This report covers the 55 Dev questions of the first generation run, which were the whole Dev split at the time. The current Dev split has 168.

Anthropic Claude Sonnet 5.5 returned valid full-context predictions for **55/55** Dev questions. It earned **46/55 exact matches (83.6%)** against provisional references, answered **34/43** answerable questions exactly, and abstained on **12/12** unanswerable questions. Independent human gold approval remains pending.

| Baseline | Exact match | Answerable accuracy | Abstention accuracy | Unanswerable hallucination | Full evidence coverage |
|---|---:|---:|---:|---:|---:|
| No memory | 12/55 | 0/43 | 12/12 | 0/12 | 0/43 |
| Full-context lexical | 8/55 | 5/43 | 3/12 | 9/12 | 15/43 |
| Full-context Sonnet 5.5 | 46/55 | 34/43 | 12/12 | 0/12 | 34/43 |

Sonnet’s micro evidence precision was **56/107**, recall **56/67**, and F1 **112/174**. It had **0/18** character knowledge violations, **7/10** temporal and correction exact matches, and **2/4** multi-hop exact matches. The later reasoning audit bounds all four multi-hop questions at depth 1, so the multi-hop figure does not measure chained reasoning. [Reliability report](RELIABILITY_REPORT.md) The comparison gives the denominators, subgroup results, and interpretation across all three baselines. [Baseline comparison](../results/dev-baselines/comparison.md)

All nine text mismatches included the expected core answer. The assistant found supported wording or extra detail in eight and marked one answer’s added power gloss for independent review. The exact scores remain based on the frozen strings and curated variants. Citation omissions were the clearest failure beyond answer form. Extra citations sometimes supported the answer through alternate turns, so precision measures agreement with the provisional citation sets. The lexical baseline had both retrieval and extraction failures. The run produced no evidence of input truncation, wrong abstention, or a wrong temporal state in the reviewed Sonnet answers. [Prediction and diagnostic summary](../results/dev-baselines/llm-full-context-summary.json)

## Dev review

The audit checked each submitted request against its actual permitted dialogue, independently recomputed future and audience exclusions, and verified that every required evidence ID was in scope. The assistant reviewed all 55 candidate answers, evidence sets, temporal anchors, reasoning and Korean wording, including all 12 abstention cases and four labeled multi-hop cases. All four multi-hop questions have a uniquely phrased answer-bearing turn that can reveal the answer without explicitly recovering the other link.

Two Dev evidence sets were corrected. The pilot gallery nickname now requires the recipient’s confirmation. The market inspection-memo title now requires the turn establishing that the exchange is about the memo’s title. The private packet prioritizes 13 questions for adjudication, including alternate evidence, multi-hop shortcuts, subtle wording, and ambiguities from repeated scenes. It includes a separate 55-row audit. [Private Dev review packet](../.komembench/production-v01/validation-audit/corrections/v1/dev-review-packet.md)

## Scene quality dispositions

| Item | Impact | Disposition |
|---|---|---|
| Family lid-task audience, `v01_family_4_s0` | Speaker knowledge | Corrected five audience lists using direct address and corroborating adjacent replies. Additional listeners without corroboration remain for review. Affected question views and required evidence were revalidated after every change. |
| Family container continuity, `v01_family_2_s4` | Potential question correctness | Retain the spoken correction and the separately described locations as recorded. The affected questions are anchored to specific reports. The actual movement history remains for human review. |
| Rooftop garden role continuity, `v01_garden_3_s3` | Potential temporal correctness | Retain the first transition agreement and the later discussion as separate speech events. The affected question uses the first agreement. The later schedule remains for human review. |
| Family repeated dialogue | Linguistic naturalness | Retain the repeated exchanges. Required evidence avoids the repeated lines. Human review remains open for naturalness and any further audience interpretation. |
| Community kitchen repeated dialogue | Linguistic naturalness and search-scene flow | Retain the dialogue and its repeated lunch exchanges. The reviewed work location and retrieval report have independent evidence outside the repetition. Human review remains open for naturalness and coherence. |

The correction record preserves the original files and identifies every audience and Dev evidence change with its support, affected question checks, and before-and-after hashes. Published counts remain 10,000 messages, 10 scenarios, 55 Dev questions and 129 Test questions. Test gold stays in the organizer’s private audit directory. [Private correction record](../.komembench/production-v01/validation-audit/corrections/v1/manifest.json)

## Provider run and spending

On November 22, 2026 KST, one Anthropic Message Batch ran model `claude-sonnet-5-5` at standard Batch rates of $1 input and $5 output per million tokens. Each request carried one Korean question and its entire eligible, chronological dialogue. The compact prompt preserved message IDs, text, timestamps, turns, speakers and audiences. Requests used structured JSON output, high effort, `between_tools`, global routing and a 512-token output cap. Sonnet 5.5’s API rejects temperature and top-p settings. The requests used a fixed configuration, and exact reproducibility of sampling is unavailable. [Anthropic model specifications](https://platform.claude.com/docs/en/models/sonnet-5-5/overview) · [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing)

Anthropic counted **2,114,412** input tokens across 55 requests, ranging from **2,997 to 76,352** per request. The account reported a 1,000,000-token input limit. Input truncation, context overflow, unsupported context limits, output truncation and missing predictions were each **0/55**. The reconciled usage was **2,114,412 input** and **3,159 output tokens**, with zero cache tokens.

The approved experiment ceiling was **$3.00**. The estimate was **$2.149612** and the ledger reserved **$2.586479**, including the full output cap and a margin on counted input. Actual cost calculated from reconciled provider usage was **$2.130207**, with zero retries. Project spending moved from **$4.01143260** to **$6.14163960**, leaving **$23.85836040** and no pending reservation. Batch ID `msgbatch_01BUh6J2KhmNcnS2kgCiUjjY` identifies the provider run. [Raw predictions and provider responses](../results/dev-baselines/llm-full-context.jsonl)

## Reproduction and validation

The private preflight contains the provider counts and per-question request hashes. The checkout ledger retains the submitted requests, provider responses, and settled charges. The optional diagnostic review binds each manual finding to the exact stored prediction by hash. Rebuild the JSON results offline from the settled ledger with the same scored references and diagnostic review.

```bash
uv run komembench dev-baseline \
  --llm-batch .komembench/dev-baseline/preflight-v1.json \
  --diagnostic-review .komembench/dev-baseline/response-review-v1.json
```

The full offline test suite, Ruff, mypy and dataset validation passed. Public Test and the split audit flagged the known family and kitchen repetition. The neutral memory ingestion, question-time and submission protocol is ready for an independent system. The memory condition remains unexecuted. [Evaluation contract](evaluation.md)
