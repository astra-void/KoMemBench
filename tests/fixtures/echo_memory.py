"""Minimal external memory engine speaking the KoMemBench JSON-lines protocol."""

import json
import sys

stored: list[dict] = []
for line in sys.stdin:
    request = json.loads(line)
    op = request["op"]
    if op == "describe":
        reply = {"name": "echo-memory", "version": "0", "model": None}
    elif op == "reset":
        stored = []
        reply = {"ok": True}
    elif op == "ingest":
        stored.append(request["message"])
        reply = {"ok": True, "usage": {"input_tokens": 1, "calls": 1}}
    elif op == "query":
        ids = [m["id"] for m in stored[-request["k"] :]][::-1]
        reply = {
            "submission": {
                "question_id": request["question"]["question_id"],
                "abstained": True,
                "evidence_message_ids": ids[:1],
            },
            "retrieved_message_ids": ids,
            "usage": {"retrieval": {"calls": 1}, "answer": {"input_tokens": 5, "output_tokens": 2}},
            "timing_ms": {"answer": 0.5},
        }
    elif op == "stats":
        reply = {"footprint_bytes": sum(len(m["text"].encode()) for m in stored)}
    else:
        reply = {"ok": True}
    print(json.dumps(reply, ensure_ascii=False), flush=True)
    if op == "close":
        break
