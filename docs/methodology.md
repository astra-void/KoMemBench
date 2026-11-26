# Methodology

## Ground truth and realization

A YAML blueprint declares a fictional world, people and their speech profiles, entities, initial facts, ordered scenes, and question specifications. Each fact has a stable ID. Its subject, predicate and optional relationship counterparty define the state slot. A replacement names the prior fact and preserves both versions for historical questions. Relationships use an unordered pair as the slot. Ownership changes require the current owner or an explicitly explained exception. Event prerequisites and current-state preconditions are checked against the validated timeline.

A disclosure shares a current fact from someone who already knows it with a specified audience. Knowing one fact version does not give access to revisions or other characters’ messages. The benchmark can ask about a current state, a known historical claim, information revealed later, a fact known to other characters, or an explicitly unknown fact. The evaluation cutoff is the last turn of a scheduled scene. World snapshots retain each speaker’s knowledge and the active fact versions at that cutoff.

The seed selects incidental scene details from the curated blueprint. Planning is deterministic for the same blueprint, seed, and implementation. Reproducing hosted model output is best effort because the provider can change serving behavior. Private provenance includes the blueprint version and plan fingerprint, prompt version and digest, request configuration and model, timestamps, usage, validation, and review decisions.

Scene generation receives a compact state and proposed events. Automatic alignment checks enforce event coverage, ordering, actor, audience, structured IDs, and lexical cues. A reviewer checks that each proposed evidence span supports the event, that speakers use only their available knowledge, and that unscripted turns do not establish conflicting facts. Questions and canonical answers derive from the world, with operators for single values, counts, sets, and linked fact chains. Question approval checks that the realized conversation supplies sufficient evidence and that the wording fits the intended cutoff and perspective.

Questions and canonical answers derive from the world, but a question's declared `reasoning_depth` only counts its structured facts. Set and count operations aggregate facts rather than chain them. A follow chain requires its earlier hop only if the later hop's relation is ambiguous without it. `audit-reasoning` checks this against the world state and the realized dialogue, and reports an empirical depth upper bound beside the declared depth. A chain should join facts realized in distinct turns, with at least one competing fact for each later hop, and with no permitted turn that restates the anchor and answer together. [Validated reasoning depth](evaluation.md#validated-reasoning-depth)

## Storyline world planning

The ten worlds of the second generation run are authored in Python recipes (`planning/v02_worlds.py`) on top of the same World State model. Each world is a set of storylines whose scenes are interleaved by timestamp. Corrections and disclosures stay inside one storyline, while multi-hop questions must join facts from different storylines. Questions are generated from fixed phrasing pools with particle-correct Korean (josa) templates. Dev and Test draw disjoint phrasings. Bucket, skills, planned hops and difficulty stay in private metadata. The export withholds any question that the realized dialogue does not support, as well as:

- multi-hop questions answerable from one message
- abstention questions whose hidden value is visible before the cutoff
- Korean-context questions whose nickname or title never appears

[Production plan](PRODUCTION.md)

## Korean phenomena

Blueprints and question writers can target 생략, ambiguous 이/그/저 references, names and 호칭, changes between 반말 and 존댓말, and conversational repairs. A native Korean reviewer checks whether context identifies the referent, speech levels fit the relationship, and the necessary evidence survives indirect wording. Scenes interleave routine exchanges and distractors with events so importance is a property of the question rather than the density of the prose.

The evaluator reports answer correctness, evidence accuracy and coverage, and perspective constraints separately. Lexical scores leave room for native or semantic adjudication of plausible paraphrases. Dialect, age, formality, genre, and voice need explicit coverage auditing after the pilot.

## Evaluation conditions

Run the two conditions separately using the same question set and typed submission format. The organizer controls the visible dialogue. The system under evaluation receives only its condition’s inputs and writes neutral JSONL predictions for the scorer. [Evaluation contract](evaluation.md)

| Stage | Track A · Long-term memory | Track B · Full-context reference |
|---|---|---|
| Ingestion | Send eligible turns in chronological order with public message IDs, timestamps, speaker IDs, audience and text. Public speaker names may accompany the visible turns. Before the query, the system may write and update persistent state. | No required ingestion stage or persistent state. |
| Question time | Send the public question, scenario, perspective and cutoff, plus a fixed recent window of up to **N** eligible turns. Choose the same **N** across compared runs and announce it before evaluation. The system can use its own pre-cutoff state and retrieve from memory it built during ingestion. The organizer does not resend the full historical transcript. | Present every eligible turn through the cutoff together with the public question and visible speakers. Record the actual context size and any truncation. A truncated run is identified separately. |
| Replays | One chronological ingestion per scenario and visibility scope is preferred. A controlled run may replay per question in a fresh state if it uses the identical ingestion policy. Report replays, storage and compute. Prior questions and answers must never update state available to later questions. | Construct a fresh permitted view for every question. Do not share context or answers from other questions. |

A world question permits all audiences before the cutoff. A character question permits only turns with that character in `audience`. Run separate isolated memories where needed, or enforce equivalent audience and cutoff isolation on retrieval and state updates. Each view uses the original chronological turn numbers. State from later turns, other scenarios, question answers or grading feedback is forbidden. Character knowledge distinguishes objective truth, explicit learning, supported inference from the permitted dialogue, and information still unknown at cutoff. Physical co-presence does not grant access.

Systems may cite stable IDs from their permitted dialogue. Report citation coverage and exact answer scores separately, and declare whether citations were requested. External models are permitted when the run policy names them and limits their inputs to the same allowed data. External search, access to private benchmark artifacts, and unapproved paid evaluation judging are outside the protocol. Publish the comparison’s window, ingestion and query token budgets, model calls and versions, retrieval limits, replay policy, storage, compute, and any measured cost. Keep Track A and Track B results separate even when they use the same evaluator. The scorer has no visibility into what a system stored internally.
