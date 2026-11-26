"""System-neutral harness for memory engines and retrieval baselines.

Every system sees the same information under the same constraints:

* one chronological ingestion stream per scope ``(scenario, perspective)``, filtered by
  the scope's audience, with public message fields only;
* each question is answered when the stream reaches its cutoff turn, before any later
  turn is ingested, so no system can see the future;
* questions, answers and scores are never fed back into a system.

Ingestion, retrieval and answer generation are timed and costed separately. The
harness never contacts a provider. An external engine (for example afterstate) plugs in
through :class:`SubprocessMemory`, a documented JSON-lines protocol, instead of an
assumed client API.
"""

import contextlib
import json
import math
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from komembench.evaluation.baselines import lexical_answer, run_adapter
from komembench.evaluation.retrieval import BM25, TrigramCosine, reciprocal_rank_fusion
from komembench.io import canonical
from komembench.models import Conversation, Message, Question, QuestionCandidate, Submission
from komembench.validation.dataset import Dataset

HARNESS_VERSION = "memory-harness-1"
TOKEN_ESTIMATOR = "utf8-bytes/3 (estimate; replace with provider-reported usage)"


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text.encode("utf-8")) / 3)


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    estimated: bool = True

    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.calls += other.calls
        self.estimated = self.estimated or other.estimated

    @classmethod
    def parse(cls, value: Any, fallback_text: str = "") -> "Usage":
        """Read engine-reported usage; estimate from exchanged text when none is reported."""
        if not isinstance(value, dict):
            return cls(estimate_tokens(fallback_text) if fallback_text else 0, 0, 0, True)
        return cls(
            int(value.get("input_tokens", 0)),
            int(value.get("output_tokens", 0)),
            int(value.get("calls", 0)),
            bool(value.get("estimated", False)),
        )


@dataclass
class Retrieved:
    message_ids: list[str]
    ranked: bool
    usage: Usage = field(default_factory=Usage)


class MemorySystem(Protocol):
    """The contract every compared system implements."""

    def describe(self) -> dict[str, Any]: ...

    def reset(self, scope: dict[str, Any]) -> None: ...

    def ingest(self, message: dict[str, Any]) -> Usage: ...

    def retrieve(self, question: dict[str, Any], k: int) -> Retrieved: ...

    def footprint_bytes(self) -> int | None: ...


class Answerer(Protocol):
    def __call__(
        self, question: Question, messages: list[Message], speakers: list[dict[str, Any]]
    ) -> tuple[Submission, Usage]: ...


class StoredMemory:
    """Shared storage for the built-in systems: the text they were given, nothing more."""

    name = "stored"
    ranked = True

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    def describe(self) -> dict[str, Any]:
        return {"system": self.name, "version": HARNESS_VERSION, "external_models": []}

    def reset(self, scope: dict[str, Any]) -> None:
        self.messages = []

    def ingest(self, message: dict[str, Any]) -> Usage:
        self.messages.append(message)
        return Usage(estimated=False)

    def footprint_bytes(self) -> int | None:
        return len(canonical(self.messages).encode("utf-8"))

    def retrieve(self, question: dict[str, Any], k: int) -> Retrieved:
        raise NotImplementedError


class NoMemory(StoredMemory):
    name = "no-memory"

    def ingest(self, message: dict[str, Any]) -> Usage:
        return Usage(estimated=False)

    def retrieve(self, question: dict[str, Any], k: int) -> Retrieved:
        return Retrieved([], ranked=False)


class FullContext(StoredMemory):
    name = "full-context"

    def retrieve(self, question: dict[str, Any], k: int) -> Retrieved:
        return Retrieved([m["id"] for m in self.messages], ranked=False)


class RecentContext(StoredMemory):
    """A fixed recent-window control, using the same eligible chronological stream."""

    name = "recent-context"

    def retrieve(self, question: dict[str, Any], k: int) -> Retrieved:
        return Retrieved([m["id"] for m in self.messages[-k:]] if k > 0 else [], ranked=False)


def document(message: dict[str, Any]) -> str:
    return f"{message.get('speaker_name', '')} {message['text']}"


class BM25Memory(StoredMemory):
    name = "bm25"

    def reset(self, scope: dict[str, Any]) -> None:
        super().reset(scope)
        self.index = BM25()

    def ingest(self, message: dict[str, Any]) -> Usage:
        super().ingest(message)
        self.index.add(message["id"], document(message))
        return Usage(estimated=False)

    def retrieve(self, question: dict[str, Any], k: int) -> Retrieved:
        return Retrieved([mid for mid, _ in self.index.search(question["question"], k)], True)


class HybridMemory(BM25Memory):
    """BM25 fused with trigram TF-IDF cosine by reciprocal rank fusion."""

    name = "hybrid"

    def reset(self, scope: dict[str, Any]) -> None:
        super().reset(scope)
        self.dense = TrigramCosine()

    def ingest(self, message: dict[str, Any]) -> Usage:
        usage = super().ingest(message)
        self.dense.add(message["id"], document(message))
        return usage

    def retrieve(self, question: dict[str, Any], k: int) -> Retrieved:
        depth = max(k * 5, 50)
        fused = reciprocal_rank_fusion(
            [
                self.index.search(question["question"], depth),
                self.dense.search(question["question"], depth),
            ],
            k,
        )
        return Retrieved([mid for mid, _ in fused], True)


BUILT_IN: dict[str, Callable[[], StoredMemory]] = {
    "no-memory": NoMemory,
    "full-context": FullContext,
    "recent-context": RecentContext,
    "bm25": BM25Memory,
    "hybrid": HybridMemory,
}


class SubprocessMemory:
    """JSON-lines bridge to an external memory engine. See docs/memory-systems.md."""

    def __init__(self, command: Sequence[str], timeout: float = 300.0) -> None:
        self.command = list(command)
        self.timeout = timeout
        self.process = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        self.info = self.call({"op": "describe"})
        self.pending_answer: dict[str, Any] | None = None

    def call(self, payload: dict[str, Any]) -> dict[str, Any]:
        assert self.process.stdin is not None and self.process.stdout is not None
        self.process.stdin.write(canonical(payload) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise ValueError(f"memory engine exited during {payload['op']}")
        reply = json.loads(line)
        if not isinstance(reply, dict) or reply.get("error"):
            raise ValueError(f"memory engine error during {payload['op']}: {reply}")
        return reply

    def describe(self) -> dict[str, Any]:
        return {"system": "external", "command": self.command[:1], **self.info}

    def reset(self, scope: dict[str, Any]) -> None:
        self.call({"op": "reset", "scope": scope})

    def ingest(self, message: dict[str, Any]) -> Usage:
        reply = self.call({"op": "ingest", "message": message})
        return Usage.parse(reply.get("usage"), message["text"])

    def retrieve(self, question: dict[str, Any], k: int) -> Retrieved:
        reply = self.call({"op": "query", "question": question, "k": k})
        usage = reply.get("usage") or {}
        self.pending_answer = reply
        return Retrieved(
            [str(mid) for mid in reply.get("retrieved_message_ids", [])],
            ranked=bool(reply.get("ranked", True)),
            usage=Usage.parse(usage.get("retrieval"), question["question"]),
        )

    def footprint_bytes(self) -> int | None:
        value = self.call({"op": "stats"}).get("footprint_bytes")
        return int(value) if isinstance(value, int) else None

    def close(self) -> None:
        with contextlib.suppress(ValueError):
            self.call({"op": "close"})
        if self.process.stdin:
            self.process.stdin.close()
        self.process.wait(timeout=self.timeout)


def lexical_reader(
    question: Question, messages: list[Message], speakers: list[dict[str, Any]]
) -> tuple[Submission, Usage]:
    return lexical_answer(question, messages), Usage(estimated=False)


def runner_reader(command: Sequence[str]) -> Answerer:
    def read(
        question: Question, messages: list[Message], speakers: list[dict[str, Any]]
    ) -> tuple[Submission, Usage]:
        payload = {
            "question": question.model_dump(mode="json"),
            "messages": [m.model_dump(mode="json") for m in messages],
            "speakers": speakers,
        }
        prediction = run_adapter(command, payload, question)
        text = canonical(payload)
        return prediction, Usage(estimate_tokens(text), 0, 1, estimated=True)

    return read


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def public_message(message: Message, names: dict[str, str]) -> dict[str, Any]:
    return {**message.model_dump(mode="json"), "speaker_name": names.get(message.speaker_id)}


@dataclass
class QuestionRun:
    submission: Submission
    retrieved: list[str]
    ranked: bool
    retrieval_ms: float
    answer_ms: float
    retrieval_usage: Usage
    answer_usage: Usage
    context_messages: int
    context_tokens: int
    unseen_ids: list[str]
    timing_split: bool


def run_scope(
    system: MemorySystem,
    conversation: Conversation,
    perspective: str | None,
    questions: list[Question],
    answer: Answerer,
    k: int,
    stats: dict[str, Any],
) -> dict[str, QuestionRun]:
    names = {s.id: s.name for s in conversation.speakers}
    stream = [m for m in conversation.messages if perspective is None or perspective in m.audience]
    roster = [s.model_dump(mode="json") for s in conversation.speakers]
    scope = {
        "scenario_id": conversation.scenario_id,
        "perspective": perspective,
        "speakers": roster,
    }
    system.reset(scope)
    by_id = {m.id: m for m in stream}
    seen: list[Message] = []
    results: dict[str, QuestionRun] = {}
    position = 0
    for question in sorted(questions, key=lambda q: (q.evaluation_turn, q.question_id)):
        while position < len(stream) and stream[position].turn <= question.evaluation_turn:
            message = stream[position]
            started = time.perf_counter()
            usage = system.ingest(public_message(message, names))
            stats["ingest_seconds"] += time.perf_counter() - started
            stats["ingested_messages"] += 1
            stats["ingestion_usage"].add(usage)
            seen.append(message)
            position += 1
        public = question.model_dump(mode="json")
        started = time.perf_counter()
        retrieved = system.retrieve(public, k)
        retrieval_ms = 1000 * (time.perf_counter() - started)
        visible = {m.id for m in seen}
        unseen = [mid for mid in retrieved.message_ids if mid not in visible]
        context = [by_id[mid] for mid in retrieved.message_ids if mid in visible]
        if not retrieved.ranked:
            context.sort(key=lambda m: m.turn)
        speakers = [s for s in roster if s["id"] in {m.speaker_id for m in seen}]
        started = time.perf_counter()
        timing_split = True
        if isinstance(system, SubprocessMemory) and system.pending_answer is not None:
            reply = system.pending_answer
            system.pending_answer = None
            submission = Submission.model_validate(reply["submission"])
            answer_usage = Usage.parse(
                (reply.get("usage") or {}).get("answer"),
                " ".join(m.text for m in context) + " " + question.question,
            )
            timing = reply.get("timing_ms") or {}
            if isinstance(timing.get("answer"), int | float):
                answer_ms = float(timing["answer"])
                retrieval_ms = max(retrieval_ms - answer_ms, 0.0)
            else:
                answer_ms, timing_split = 0.0, False
        else:
            submission, answer_usage = answer(question, context, speakers)
            answer_ms = 1000 * (time.perf_counter() - started)
        if submission.question_id != question.question_id:
            raise ValueError(f"{question.question_id}: system answered a different question")
        results[question.question_id] = QuestionRun(
            submission,
            retrieved.message_ids,
            retrieved.ranked,
            retrieval_ms,
            answer_ms,
            retrieved.usage,
            answer_usage,
            len(context),
            sum(estimate_tokens(m.text) for m in context),
            unseen,
            timing_split,
        )
    # Footprint is the state after the scope's last cutoff; later turns are never needed.
    stats["footprints"].append(system.footprint_bytes())
    return results


def retrieval_scores(
    run: QuestionRun, gold: QuestionCandidate | None, ks: Sequence[int]
) -> dict[str, Any]:
    if gold is None or not gold.answerable or not gold.required_evidence_ids or not run.ranked:
        return {}
    required = set(gold.required_evidence_ids)
    rank = next((i for i, mid in enumerate(run.retrieved, 1) if mid in required), None)
    scores: dict[str, Any] = {"reciprocal_rank": 1 / rank if rank else 0.0}
    for k in ks:
        top = set(run.retrieved[:k])
        scores[f"recall@{k}"] = len(top & required) / len(required)
        scores[f"all_evidence@{k}"] = required <= top
    return scores


def run_memory_benchmark(
    data: Dataset,
    system: MemorySystem,
    *,
    answer: Answerer = lexical_reader,
    k: int = 10,
    references: list[QuestionCandidate] | None = None,
    prices: dict[str, float] | None = None,
) -> dict[str, Any]:
    conversations = {c.scenario_id: c for c in data.conversations}
    scopes: dict[tuple[str, str | None], list[Question]] = {}
    for question in data.questions:
        scopes.setdefault((question.scenario_id, question.perspective), []).append(question)
    stats: dict[str, Any] = {
        "ingest_seconds": 0.0,
        "ingested_messages": 0,
        "ingestion_usage": Usage(estimated=False),
        "footprints": [],
    }
    runs: dict[str, QuestionRun] = {}
    for (scenario, perspective), questions in sorted(
        scopes.items(), key=lambda item: (item[0][0], item[0][1] or "")
    ):
        runs.update(
            run_scope(system, conversations[scenario], perspective, questions, answer, k, stats)
        )
    gold = {g.question_id: g for g in references or []}
    ks = sorted({1, 5, k})
    rows = []
    for question in data.questions:
        run = runs[question.question_id]
        rows.append(
            {
                "question_id": question.question_id,
                "retrieved_message_ids": run.retrieved,
                "ranked": run.ranked,
                "context_messages": run.context_messages,
                "context_tokens_estimate": run.context_tokens,
                "retrieval_answer_timing_split": run.timing_split,
                "retrieval_ms": round(run.retrieval_ms, 3),
                "answer_ms": round(run.answer_ms, 3),
                "unseen_retrieved_ids": run.unseen_ids,
                **retrieval_scores(run, gold.get(question.question_id), ks),
            }
        )
    retrieval_usage = Usage(estimated=False)
    answer_usage = Usage(estimated=False)
    for run in runs.values():
        retrieval_usage.add(run.retrieval_usage)
        answer_usage.add(run.answer_usage)
    scored = [row for row in rows if "reciprocal_rank" in row]
    retrieval: dict[str, Any] = {"questions_scored": len(scored)}
    if scored:
        retrieval["mrr"] = sum(r["reciprocal_rank"] for r in scored) / len(scored)
        for key in [f"recall@{n}" for n in ks] + [f"all_evidence@{n}" for n in ks]:
            retrieval[key] = sum(float(r[key]) for r in scored) / len(scored)
    seconds = stats["ingest_seconds"]
    footprints = [f for f in stats["footprints"] if f is not None]
    costs = {}
    for stage, usage in (
        ("ingestion", stats["ingestion_usage"]),
        ("retrieval", retrieval_usage),
        ("answer", answer_usage),
    ):
        costs[stage] = {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "calls": usage.calls,
            "tokens_estimated": usage.estimated,
            "estimated_usd": None
            if prices is None
            else round(
                usage.input_tokens * prices["input_per_mtok"] / 1e6
                + usage.output_tokens * prices["output_per_mtok"] / 1e6,
                6,
            ),
        }
    return {
        "harness_version": HARNESS_VERSION,
        "system": system.describe(),
        "k": k,
        "scopes": len(scopes),
        "isolation": "one chronological stream per (scenario, perspective); "
        "questions answered at cutoff before later turns are ingested",
        "token_estimator": TOKEN_ESTIMATOR,
        "predictions": [runs[q.question_id].submission for q in data.questions],
        "rows": rows,
        "summary": {
            "retrieval": retrieval,
            "retrieval_latency_ms": {
                "p50": percentile([r["retrieval_ms"] for r in rows], 0.5),
                "p95": percentile([r["retrieval_ms"] for r in rows], 0.95),
            },
            "answer_latency_ms": {
                "p50": percentile([r["answer_ms"] for r in rows], 0.5),
                "p95": percentile([r["answer_ms"] for r in rows], 0.95),
            },
            "ingestion": {
                "messages": stats["ingested_messages"],
                "seconds": round(seconds, 6),
                "messages_per_second": stats["ingested_messages"] / seconds if seconds else None,
            },
            "storage_footprint_bytes": {
                "max_scope": max(footprints) if footprints else None,
                "total": sum(footprints) if footprints else None,
                "reported_scopes": len(footprints),
            },
            "costs": costs,
            "answer_context_tokens_estimate": sum(r["context_tokens_estimate"] for r in rows),
            "protocol_violations": {
                "unseen_retrieved_ids": sum(len(r["unseen_retrieved_ids"]) for r in rows)
            },
        },
    }
