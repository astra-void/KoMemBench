# KoMemBench v0.2 expansion: plan, cost and execution

v0.2 keeps the v0.1 release unchanged and adds ten independent scenarios. Claude Sonnet 5.5 generates all new dialogue. The release has 20 scenarios and 20,000 messages. It retains every v0.1 question and adds the new questions that pass automatic QA.

**Status:** Implemented and validated offline. **No paid request has been submitted.** The owner must authorize the run interactively; see [Execution](#execution).

## What is preserved

- `datasets/dev`, `datasets/test`, their private identities and provisional references, and `.komembench/production-v01/` are read and never written by v0.2.
- The scope hash includes a digest of the v0.1 release. If any v0.1 file changes, the recorded v0.2 authorization stops matching and the run refuses to continue. The export recomputes the digest before and after writing.
- The v0.1 `run-production` command behaves as before. `--version` defaults to `v0.1`.

## New scenarios

Each scenario is a set of independent storylines, called threads. Scenes from all threads are interleaved by timestamp into one conversation. Generation runs thread by thread, so each scene sees the preceding dialogue of its own storyline.

| Scenario | Title | Split | Genre | Speakers | Days | Scenes | Threads | Messages | Candidate questions |
|---|---|---|---|---:|---:|---:|---:|---:|---:|
| `v02_uniproj` | 도시재생 수업 4조 | dev | school | 4 | 35 | 31 | 6 | 950 | 43 |
| `v02_moving` | 망원동 이사 준비 | dev | family | 5 | 49 | 36 | 7 | 1,100 | 43 |
| `v02_bookclub` | 연희동 목요 독서모임 | dev | friendship | 4 | 150 | 21 | 4 | 800 | 35 |
| `v02_startup` | 핀치랩 모바일팀 | test | workplace | 5 | 56 | 43 | 8 | 1,350 | 60 |
| `v02_bakery` | 소금빵집 '밀물' | test | workplace | 4 | 70 | 35 | 6 | 1,250 | 53 |
| `v02_oldfriends` | 열여덟 해 친구 | test | friendship | 2 (+3 mentioned) | 180 | 23 | 4 | 700 | 28 |
| `v02_jeju` | 제주 3박 4일 | test | friendship | 3 | 42 | 27 | 5 | 950 | 35 |
| `v02_webtoon` | 웹툰 '달빛 세탁소' 제작팀 | test | workplace | 3 | 49 | 15 | 3 | 600 | 26 |
| `v02_lab` | 해양미생물 연구실 | test | school | 4 | 63 | 29 | 5 | 1,200 | 43 |
| `v02_bazaar` | 푸른마을 3단지 나눔장터 | test | mystery | 5 | 42 | 29 | 5 | 1,100 | 41 |
| **Total** | | 3 dev / 7 test | | | | **289** | **53** | **10,000** | **407** |

After the run, Dev has 7 scenarios and 5,250 messages, and Test has 13 scenarios and 14,750 messages.

The new scenarios vary along these axes:

- **People:** 2 to 5 speakers, plus people who are only mentioned.
- **Relationships:** family, class team, startup team, a bakery owner and part-timers, a professor and students, neighbours, and a one-to-one friendship.
- **Timespan:** 6 weeks to 6 months.
- **Medium:** group chats, one-to-one messages, calls and in-person scenes.

All 42 cast names are new: none appears in v0.1, the pilots, or the example split. A test enforces this.

Each person's profile sets their 반말 or 존댓말 by addressee, their address terms and their quirks. The planned events include:

- 말 놓기 (switching to 반말)
- changes of 호칭 (address term)
- nicknames
- role titles such as 사장님, 교수님 and PM님
- secrets shared with only some characters
- corrections and reschedules
- ownership handovers
- unknowns that stay unknown

Scene directions add small talk, absent people, a varied medium and a varied way of revealing facts.

## Question design

The deterministic World State replay derives every answer. Planning fails if a replayed answer contradicts the planned answerability, or if a question's text contains its own answer.

| Bucket | Skills | v0.2 candidates | Planning share | Target |
|---|---|---:|---:|---:|
| temporal / corrections | B, D | 72 | 17.7% | 20% |
| multi-hop | C | 99 | 24.3% | 20% |
| Korean context | F (+C for alias chains) | 63 | 15.5% | 15% |
| long-range | A, H (twins) | 51 | 12.5% | 15% |
| character knowledge | E | 71 | 17.4% | 15% |
| abstention | G | 51 | 12.5% | 15% |

The targets are planning targets, not quotas. Combined with the 184 retained v0.1 questions, the planned shares are:

| Bucket | Share |
|---|---:|
| temporal / corrections | 20.6% |
| multi-hop | 19.5% |
| Korean context | 14.2% |
| long-range | 17.6% |
| character knowledge | 16.6% |
| abstention | 11.5% |

The v0.1 multi-hop labels audit as depth 1; see the [reliability report](RELIABILITY_REPORT.md).

Each bucket is built to avoid a specific shortcut:

- **Multi-hop:** Every hop must come from a different storyline, so no single scene states the whole chain. The export withholds a multi-hop question if any visible message mentions both the anchor and the answer.
- **Korean context:** Questions name a person only by nickname, changed 호칭 or role title. The anchor must be realized in dialogue before the cutoff.
- **Long-range:** Automatic picks use only facts from the first 60% of the timeline, asked at the end.
- **Abstention:** These questions cover values that are unknown in the world, values the person asked about never heard, and values that were not yet decided at the cutoff.
- **Phrasing:** Each question kind has four phrasings. Dev uses phrasings 1–2 and Test uses 3–4, so no question text is shared across splits.

Difficulty is private. A score combines:

- the number of hops
- corrections in the chain
- perspective binding
- distractors
- the distance between the last evidence and the cutoff

The score is written only to private QA records and private gold. The bucket, skills, planned hops and unanswerable reason are also private, in `private_question_metadata`.

## Generation and automated checks

**Generation.** Every generation request goes to `claude-sonnet-5-5` through the Message Batches API with these settings:

- `thinking: between_tools`, effort `low`, `inference_geo: global`
- structured output with one numbered slot per turn
- speaker and event enums

The prompt version is `scene-v3-production-v02` on top of the shared `scene-v2` base. It adds:

- the storyline's earlier scene summaries
- realism rules: small talk, repairs, omissions, indirect requests and implicit references
- a ban on exposition aimed at an evaluator

Each request records its request hash, prompt hash, plan fingerprint and context hash in the shared ledger.

**Local checks, before any assessment.** A failure here is retried with the failure as feedback.

- exact turn count
- speaker and audience validity
- event order
- the designated actor
- required evidence terms
- leaks of planned values or nicknames before their event
- exposition phrases such as 정리하자면, 기억해 둬 and 정답은

**Assessment** (`production-assessment-v02`, Sonnet). Every scene that passes the local checks is assessed. The schema returns:

- critical issues, with turn citations
- naturalness from 1 to 5
- whether speech levels and address terms are consistent
- whether there is benchmark-style exposition

Sonnet assessing Sonnet output is an automated filter, not independent review. Assessment cannot accept a scene that failed the local checks.

**Scene decisions:**

| Condition | Result |
|---|---|
| Critical issue, naturalness ≤ 2, or exposition | Reject and regenerate (at most 5 attempts) |
| Naturalness 3, or speech levels may drift | Accept with the `review` status for human review |
| Otherwise | Accept (`accepted`, auto-validated only) |

A scene still rejected after 5 attempts blocks the rest of its storyline. That scenario is then reported as incomplete; it is never padded. Every attempt is kept: the ledger and journal hold the raw output, and `validation/` holds each attempt's local decision.

**Question QA in the export:**

| Check | On failure |
|---|---|
| Realized support: cited evidence lies inside the cutoff and the perspective's audience, and covers every structured fact | withhold |
| Answer stated in the question | withhold |
| Multi-hop shortcut in one message | withhold |
| Abstention leak: a hidden literal value visible before the cutoff | withhold |
| Korean-context anchor (nickname, 호칭, title) never realized | withhold |
| Exact duplicate text within a scenario | withhold |
| Answer not verbatim in the evidence | flag for review |
| Non-Korean-context anchor not realized | flag for review |
| Near-duplicate wording | flag for review |
| Long-range distance under 120 turns | flag for review |
| Any abstention | flag for review |

**Release-level checks:**

- `validate_dataset` on each cumulative split: turn order, timestamps, audiences, no question text in any message, and speaker identities unique across scenarios
- `validate_splits` across Dev, Test and the examples: no shared scenario, world, entity, message or question, and a flag on paraphrases across splits
- a check that no v0.2 speaker name reuses a v0.1 name

## Data labels

| Label | Meaning | Count after a full run |
|---|---|---|
| generated | Dialogue produced by Sonnet 5.5 | 10,000 messages |
| auto-validated | Passed local checks, Sonnet assessment and question QA | retained v0.2 questions |
| human-certified | Signed off by an independent native reviewer | **0**. Nothing in v0.2 is certified until review |

v0.1 data keeps its own label: provisional, awaiting human review.

## Cost

Rates come from `generation/pricing.py`: Sonnet 5.5 Batch costs $1 per million input tokens and $5 per million output tokens.

The retry rate is measured from v0.1: 154 Sonnet generation requests produced 95 scenes, 1.62 attempts per scene. The v0.1 assessments used about 6.3k input and 0.6k output tokens.

| Item | USD |
|---|---:|
| First pass, generation, 289 scenes | 5.96 |
| First pass, assessment | 2.69 |
| **Expected, at 1.62 attempts per scene** | **14.01** |
| Pessimistic, at 2.4 attempts per scene | 20.76 |
| Largest reservation for one first-pass wave (≤ 53 requests) | about 3 |
| **Worst-case commitment: the hard v0.2 cap, enforced before every Batch** | **19.50** |
| Project spend so far | 6.14 |
| Remaining under the $30 project ceiling | 23.86 |

The cap and the $30 project ceiling are both checked against actual plus pending spend before each submission. If the pessimistic case occurs, the run stops at the cap with some scenes unfinished, and the export reports them as blockers. No limit is raised automatically. The code refuses any authorization above $19.50 or above the remaining project budget.

## Execution

Prerequisites:

1. An interactive terminal and `ANTHROPIC_API_KEY`.
2. The run day's prices checked against the [Anthropic pricing page](https://platform.claude.com/docs/en/about-claude/pricing).

Install dependencies, then preview the run. The preview is free and makes no network call.

```bash
uv sync --locked --extra anthropic
```

```bash
uv run komembench run-production --version v0.2
```

Start the paid run. This command prompts for the phrase `PAY V02 <scope> UP TO 19.50`. It records the authorization once in `.komembench/production-v02/authorization.json` and then runs to completion.

```bash
uv run komembench run-production --version v0.2 --allow-paid --prices-checked "$(date +%F)" --cap 19.50
```

To resume after an interruption, rerun the same command. It waits for pending Batches, resubmits nothing that already has a result, and never asks again.

```bash
uv run komembench run-production --version v0.2 --allow-paid --prices-checked "$(date +%F)"
```

Choose a lower `--cap` to spend less. The run then stops earlier and reports the scenes it could not finish.

### Outputs

If all 20 scenarios and 20,000 messages are present, the release is written to:

- `datasets/v0.2/{dev,test}/`: public conversations and questions, plus a private `identities.jsonl` in each
- `datasets/v0.2/dev/private/provisional-gold.jsonl`: v0.1 Dev gold unchanged, plus new Dev references
- `datasets/v0.2/MANIFEST.json`: totals, provenance and certification counts, the v0.1 digest, and SHA-256 hashes of the public files

The private records are in `.komembench/production-v02/`:

- `private/test-provisional-references.jsonl`
- `private/question-qa.jsonl`
- `private/review-queue.jsonl`: every new question, withheld and flagged ones first
- `private/provenance.json`: alignments, scene decisions, plan hashes and private metadata
- `scene-status.json`, `checkpoint.json` and `summary.json`: the quality and cost report
- `validation/`: one local decision per attempt

If the run is incomplete, the same files go to `.komembench/production-v02/partial/` instead. `summary.json` then has the status `blocked_partial` and lists the blockers.

### Human review (required for Gold)

Work through `review-queue.jsonl` with the existing Korean review guide. Only records signed off by a reviewer may be described as human-certified. Until then, describe v0.2 results as auto-validated provisional references.

## Offline verification

The test suite drives the whole pipeline with a mock Batch transport (`tests/fixtures/v02_mock.py`). The mock covers:

- Sonnet-only requests
- retry feedback
- review routing
- resume without new requests
- the cap stop
- rejection after 5 attempts
- export with preserved v0.1 counts
- public files without labels or private paths in the manifest

A full mock of all 289 scenes completed in about 35 seconds:

- 20 scenarios and 20,000 messages
- 398 of 407 new questions auto-validated
- 8 Korean-context questions withheld because the synthetic text never used the title
- 1 abstention question withheld for a value collision

Synthetic text says nothing about real dialogue quality. These numbers only show that the checks run end to end.

## Dialogue quality baseline (v0.1)

`audit-quality` now also reports Korean realism indicators. The export compares v0.1 and v0.2 automatically in `summary.json → dialogue_quality`.

| Release | Polite endings | Address terms | Reference forms | Emotive markers | Short turns | Exposition | Near-repeat |
|---|---:|---:|---:|---:|---:|---:|---:|
| v0.1 Dev (2,400 messages) | 44.8% | 8.3% | 17.0% | 1.3% | 4.9% | 0.0% | 0.13% |
| v0.1 Test (7,600 messages) | 59.2% | 7.1% | 14.4% | 0.6% | 2.2% | 0.0% | 0.01% |

Each column counts messages that contain:

- **Polite endings:** a polite ending such as -요 or -니다
- **Address terms:** an address term such as 님, 선배 or 누나
- **Reference forms:** a demonstrative such as 그거 or 거기
- **Emotive markers:** a marker such as ㅋㅋ or ㅠㅠ
- **Short turns:** at most 6 characters

v0.2 should raise reference forms, emotive markers and short turns, keep exposition at 0, and show speakers switching register by addressee.

## Known limitations

- Sonnet both writes and assesses the dialogue, so the assessment is not independent. Human review is the safeguard.
- Event evidence must contain fixed terms, which biases evidence toward explicit statements. Questions flagged "answer not verbatim" and abstention items need careful human review.
- Storylines in one scenario do not share dialogue context. A fact from one storyline appears in another only through the multi-hop questions, not through characters spontaneously recalling it.
- If more than 91 new questions fail QA on real dialogue, the cumulative total can fall short of 500. The export then reports the shortfall as a blocker and adds no filler.
