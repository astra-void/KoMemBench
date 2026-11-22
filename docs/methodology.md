# Methodology

## Ground truth and realization

A YAML blueprint declares a fictional world, people and their speech profiles, entities, initial facts, ordered scenes, and question specifications. Each fact has a stable ID. Its subject, predicate and optional relationship counterparty define the state slot. A replacement names the prior fact and preserves both versions for historical questions. Relationships use an unordered pair as the slot. Ownership changes require the current owner or an explicitly explained exception. Event prerequisites and current-state preconditions are checked against the validated timeline.

A disclosure shares a current fact from someone who already knows it with a specified audience. Knowing one fact version does not give access to revisions or other characters’ messages. The benchmark can ask about a current state, a known historical claim, information revealed later, a fact known to other characters, or an explicitly unknown fact. The evaluation cutoff is the last turn of a scheduled scene. World snapshots retain each speaker’s knowledge and the active fact versions at that cutoff.

The seed selects incidental scene details from the curated blueprint. Planning is deterministic for the same blueprint, seed, and implementation. Reproducing hosted model output is best effort because the provider can change serving behavior. Private provenance includes the blueprint version and plan fingerprint, prompt version and digest, request configuration and model, timestamps, usage, validation, and review decisions.

Scene generation receives a compact state and proposed events. Automatic alignment checks enforce event coverage, ordering, actor, audience, structured IDs, and lexical cues. A reviewer checks that each proposed evidence span supports the event, that speakers use only their available knowledge, and that unscripted turns do not establish conflicting facts. Questions and canonical answers derive from the world, with operators for single values, counts, sets, and linked fact chains. Question approval checks that the realized conversation supplies sufficient evidence and that the wording fits the intended cutoff and perspective.

## Korean phenomena

Blueprints and question writers can target 생략, ambiguous 이/그/저 references, names and 호칭, changes between 반말 and 존댓말, and conversational repairs. A native Korean reviewer checks whether context identifies the referent, speech levels fit the relationship, and the necessary evidence survives indirect wording. Scenes interleave routine exchanges and distractors with events so importance is a property of the question rather than the density of the prose.

The evaluator reports answer correctness, evidence accuracy and coverage, and perspective constraints separately. Lexical scores leave room for native or semantic adjudication of plausible paraphrases. Dialect, age, formality, genre, and voice need explicit coverage auditing after the pilot.
