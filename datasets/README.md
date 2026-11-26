# KoMemBench datasets

- `examples/`: the public example split, reproducible from a public checkout
- `dev/` and `test/`: the KoMemBench dataset. Each has public `conversations.jsonl` and `questions.jsonl`, with private world identities under `private/`.
- `dev/private/provisional-gold.jsonl`: Dev references. Test references stay in `.komembench/production-v02/private/`.
- `MANIFEST.json`: counts, provenance, certification status and SHA-256 hashes of the public files

The dataset has 20 scenarios, 20,000 messages and 570 questions, produced by two paid generation runs. The first run made `radio`, `gallery`, `market` and `dorm` in Dev, and `family`, `trail`, `archive`, `rescue`, `kitchen` and `garden` in Test, with 184 questions. The second run made the other ten with Claude Sonnet 5.5, with 386 auto-validated questions. IDs carry no prefix. The private first-run archive and the generation records still use the original `pilot_`, `v01_` and `v02_` IDs; strip that prefix to match them.

The first-run conversations are copied unchanged from their archive, which includes seven questions corrected after an owner-delegated agent review. A subsequent owner-authorized review of the whole dataset adds hash-bound export corrections to 74 questions, including three first-run question wordings; the archived base stays unchanged. These corrections clarify questions, complete evidence, extend accepted variants and revise one declared reasoning depth. A follow-up reasoning audit found 92 more multi-hop questions that need only one fact. Their declared depth is now 1, their category `factual_recall`, and 63 of them are one difficulty band lower, bringing the corrected total to 142 questions (see [depth, category and difficulty corrections](../docs/GOLD_CORRECTIONS.md#declared-depth-category-and-difficulty-corrections-2026-11-25-2026-11-26)). No question is human-certified until a reviewer signs it off in the review queue.

`uv run komembench run-production --export-only` rebuilds `dev/`, `test/` and `MANIFEST.json` from the settled results without any API call. Everything under `dev/` and `test/` except their READMEs is ignored by Git.

The organizer's private `gold-corrections.json` is also a rebuild input. Its digest and the number of corrections appear in the manifest; individual decisions and evidence remain private. See [correction and verification details](../docs/GOLD_CORRECTIONS.md).

See [production plan and execution](../docs/PRODUCTION.md).
