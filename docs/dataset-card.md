# Dataset card

| Attribute | Phase 0/1 status |
|---|---|
| Example split | One fictional friendship scenario, 30 messages, 12 questions, 2 unanswerable |
| Dev pilot plan | Two fictional worlds, 300 planned messages, 12 question specifications |
| Final test | Reserved for independent future scenarios |
| Inputs | Korean chat dialogue, stable speaker and message identifiers, audiences, question and cutoff |
| Private labels | Typed answers and variants, evidence IDs, answerability, difficulty, category, fact availability, provenance |
| Intended uses | Evaluation of long-range conversational memory systems using neutral JSONL |
| Data origin | Scripted example, future hosted dialogue generated from curated fictional blueprints |

The example was authored for this repository and checked against its deterministic world. It has no independent human certification. It is sized for smoke testing. Example scores are from an intentionally mixed demonstration submission and do not establish benchmark difficulty or model performance.

Fictional Korean can still skew toward particular regions, age groups, speech levels and LLM styles. Scripted relations and timestamped scenes simplify real interactions. Audience membership represents what a character was able to read. Inferences beyond explicit state and unmodeled knowledge are handled by scenario and question review. Split audits catch repeated identities, exact duplicates, and lexical paraphrase candidates. Semantic duplicates and template or position shortcuts require reviewer judgment and diagnostic analysis.

Apache-2.0 covers the code. CC BY 4.0 is proposed for a dataset release. Before publishing, confirm the applicable API terms and account settings, who can license each contribution, attribution requirements, Korean and other applicable copyright and database rights, and whether release terms permit the intended evaluation and redistribution. Review outputs for personal details and recognizable third-party material. Verify the treatment of generated material before attaching license claims. [Apache License](https://www.apache.org/licenses/LICENSE-2.0) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [Anthropic Commercial Terms](https://www.anthropic.com/legal/commercial-terms)
