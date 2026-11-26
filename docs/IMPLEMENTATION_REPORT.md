# Phase 0 and 1 implementation report

This report records the Phase 1 checkout. See the Phase 2 report for the current workflow, forecast, and authorization checkpoint. [Phase 2 report](PHASE2_REPORT.md)

## Delivered

KoMemBench is a locally initialized, installable Python package. It includes deterministic world replay, versioned facts, speaker-specific knowledge, structured Korean scene generation with review-gated Batch scheduling, durable budget reservations and reconciliation, public and private JSONL artifacts, split auditing, and system-neutral evaluation with JSON and Markdown reports.

The example has **1 scenario, 3 scenes, 30 messages, 9 aligned events and 12 questions**. Ten questions are answerable and two require abstention. The example submission scored 10/12 on normalized exact match. It intentionally includes an outdated answer with correct evidence, an inaccessible citation, and a correct multi-hop answer with incomplete evidence.

## Verification

| Command or check | Result |
|---|---|
| `uv sync --python 3.12 --extra anthropic` | Installed with Python 3.12.9 and Anthropic SDK 1.17.0 |
| `.venv/bin/pytest -q` | 38 passed, including Anthropic SDK HTTP mocks, concurrent reservations, recovery, and hard cap failures |
| `.venv/bin/ruff check .` | Passed |
| `.venv/bin/ruff format --check .` | Passed |
| `.venv/bin/mypy` | Passed for 20 source modules |
| `uv build --offline` | Built the wheel and source distribution |
| Offline install of the built wheel in a clean environment | Sample validation and pilot forecast passed |
| `komembench schemas` and Draft 2020-12 artifact tests | Generated schemas matched the checked-in versions and validated all sample records |
| `komembench validate datasets/examples` | 177 automatic checks passed, zero errors or review flags |
| Offline CLI smoke workflow | Rebuilt the sample, planned the world and pilot, audited splits, bundled and exported public files, generated a perspective view, and reproduced the example evaluation and report byte for byte |

## Pilot forecast

The pilot plans **300 messages and 12 questions**, with 120 Sonnet and 180 Haiku messages across ten requests and five waves. The offline forecast is **$0.07482355 estimated** and **$0.19111260 reserved** at the reviewed reference rates. The estimate uses serialized UTF-8 bytes as a token proxy. The reservation assumes up to 5,012 output tokens per scene and a conservative input bound, including continuity allowance for staged requests. Recalculate each live wave using the real preceding dialogue. The numbers exclude additional attempts and use Batch rates with global routing and no caching. The implementation spent **$0.00** on Anthropic. [Pilot forecast](../results/pilot-forecast.json) · [Pricing and assumptions](budget.md)

The pilot workflow is ready for separately authorized live submission and native Korean review. Runtime acceptance on the provider and billing behavior remain unverified. The package keeps failed or ambiguous submissions reserved until matching final usage is recovered.

## Remaining quality work

Native Korean naturalness, semantic alignment, cross-scene consistency, and bias across both models need measurement on the paid pilot. Automatic checks flag some repetition, ambiguity, superseded claims, visibility problems, and cross-split lexical duplicates. They cannot establish semantic equivalence, certify dialogue quality, or detect every contradiction. No independent human review has been performed on the example. The Phase 0/1 delivery includes neither a realized paid pilot nor the first generation run or the held-out test split. Semantic LLM judging is omitted. Dataset release licensing remains subject to review of provider terms and distribution rights.

## File inventory

Brace notation enumerates files in the named directory.

- Root files **.env.example**, **.gitignore**, **LICENSE**, **README.md**, **README.ko.md**, **pyproject.toml**, **uv.lock**.
- **datasets/** contains `dev/README.md`, `test/README.md`, `examples/{conversations.jsonl,questions.jsonl}`, and `examples/private/{gold.jsonl,identities.jsonl,provenance.json}`.
- **generation/** contains `blueprints/{friendship,pilot-mystery,pilot-workplace}.yaml` and `prompts/README.md`.
- **schema/** contains `{conversation,question,submission,gold}.schema.json`.
- **src/komembench/** contains `{__init__,cli,io,models}.py`, `planning/{__init__,world,questions}.py`, `generation/{__init__,batch,budget,pipeline,pricing,prompts}.py`, `generation/templates/scene-v1.txt`, `validation/{__init__,alignment,dataset}.py`, `evaluation/{__init__,metrics}.py`, and `reporting/{__init__,markdown}.py`.
- **tests/** contains `{test_world,test_generation,test_evaluation}.py` and `fixtures/{build_example.py,friendship-dialogue.yaml}`.
- **docs/** contains `{budget,dataset-card,evaluation,generation,methodology,IMPLEMENTATION_REPORT}.md`.
- **results/** contains `example-submission.jsonl`, `example-evaluation.json`, `example-report.md`, and `pilot-forecast.json`. Generated local artifacts include `pilot-dry-run/{forecast,wave-01,wave-02,wave-03,wave-04,wave-05}.json`.
- **dist/** contains the ignored build outputs `komembench-0.1.0.tar.gz` and `komembench-0.1.0-py3-none-any.whl`.
