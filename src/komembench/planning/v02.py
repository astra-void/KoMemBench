"""Deterministic KoMemBench v0.2 world plans built from a varied storyline library.

Each world is authored separately (see ``v02_worlds``) as a set of independent storylines
("threads") over a shared cast. A storyline is generated sequentially; storylines run in
parallel and interleave by timestamp in the released conversation. Multi-hop chains join
facts that are established in *different* storylines, so no single generated scene knows
both links. Every answer is replayed from the world state; nothing here is a gold label
until the realized dialogue has been checked and independently reviewed.
"""

import itertools
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from random import Random
from typing import Literal

from komembench.io import digest
from komembench.models import AnswerType, AnswerValue, Category, Genre, Record, Split
from komembench.planning.world import (
    Blueprint,
    Entity,
    Event,
    EventKind,
    Fact,
    Plan,
    QuestionSpec,
    Scene,
    answer_at,
    choose_ambience,
    timeline,
)

SPECIFICATION = "v0.2-production-1"
SEED = 2026
TARGET_NEW_MESSAGES = 10_000
TARGET_TOTAL_MESSAGES = 20_000
TARGET_TOTAL_QUESTIONS = 500
TARGET_TOTAL_SCENARIOS = 20
MIN_SCENE, MAX_SCENE = 12, 50

Bucket = Literal[
    "temporal_correction",
    "multi_hop",
    "korean_context",
    "long_range",
    "character_knowledge",
    "abstention",
]
BUCKETS: tuple[Bucket, ...] = (
    "temporal_correction",
    "multi_hop",
    "korean_context",
    "long_range",
    "character_knowledge",
    "abstention",
)
TARGET_SHARE: dict[Bucket, float] = {
    "temporal_correction": 0.20,
    "multi_hop": 0.20,
    "korean_context": 0.15,
    "long_range": 0.15,
    "character_knowledge": 0.15,
    "abstention": 0.15,
}
# The v0.1 category labels map onto the v0.2 planning buckets. Unanswerable items are
# abstention regardless of their original category.
V01_CATEGORY_BUCKET: dict[str, Bucket] = {
    Category.TEMPORAL: "temporal_correction",
    Category.CORRECTION: "temporal_correction",
    Category.RELATIONSHIP: "temporal_correction",
    Category.MULTIHOP: "multi_hop",
    Category.OMISSION: "korean_context",
    Category.REFERENCE: "korean_context",
    Category.ALIAS: "korean_context",
    Category.FACT: "long_range",
    Category.ATTRIBUTION: "long_range",
    Category.DISTRACTOR: "long_range",
    Category.VISIBILITY: "character_knowledge",
}
Skill = Literal[
    "A_long_range",
    "B_temporal",
    "C_multi_hop",
    "D_correction",
    "E_character_knowledge",
    "F_korean_context",
    "G_abstention",
    "H_distractor",
]


class QuestionMeta(Record):
    """Private planning labels. Never written to public question files."""

    question_id: str
    bucket: Bucket
    skills: list[Skill]
    kind: str
    temporal_dependency: Literal["current", "historical", "pre_event", "none"]
    planned_hops: int
    planned_evidence_events: int
    corrections_in_chain: int
    perspective_bound: bool
    distractor_entities: list[str]
    anchor_names: list[str]
    unanswerable_reason: (
        Literal["unknown_in_world", "outside_perspective", "not_yet_happened", "chain_unknown"]
        | None
    ) = None


# ---------------------------------------------------------------------------
# Korean particles


_JOSA = {
    "은": ("은", "는"),
    "는": ("은", "는"),
    "이": ("이", "가"),
    "가": ("이", "가"),
    "을": ("을", "를"),
    "를": ("을", "를"),
    "과": ("과", "와"),
    "와": ("과", "와"),
    "이랑": ("이랑", "랑"),
    "랑": ("이랑", "랑"),
    "으로": ("으로", "로"),
    "로": ("으로", "로"),
    "이라고": ("이라고", "라고"),
    "라고": ("이라고", "라고"),
    "아": ("아", "야"),
    "야": ("아", "야"),
    "이나": ("이나", "나"),
    "나": ("이나", "나"),
    "이었": ("이었", "였"),
    "였": ("이었", "였"),
    "의": ("의", "의"),
    "에": ("에", "에"),
    "에서": ("에서", "에서"),
    "에게": ("에게", "에게"),
    "에게서": ("에게서", "에게서"),
    "도": ("도", "도"),
}
_DIGIT_FINAL = {"0": 21, "1": 8, "2": 0, "3": 16, "4": 0, "5": 0, "6": 1, "7": 8, "8": 8, "9": 0}


def final_consonant(word: str) -> int:
    """Return the jongseong index (0 for none) of the last pronounced syllable."""
    stripped = re.sub(r"[\s'’\"”)\]』」>]+$", "", word)
    if not stripped:
        return 0
    last = stripped[-1]
    if "가" <= last <= "힣":
        return (ord(last) - 0xAC00) % 28
    if last.isdigit():
        return _DIGIT_FINAL[last]
    return 0


def josa(word: str, particle: str) -> str:
    with_final, without = _JOSA[particle]
    final = final_consonant(word)
    if with_final == "으로":
        return word + ("으로" if final and final != 8 else "로")
    return word + (with_final if final else without)


def fill(template: str, **values: str) -> str:
    def replace(match: re.Match[str]) -> str:
        value = values[match.group(1)]
        return josa(value, match.group(2)) if match.group(2) else value

    return re.sub(r"\{(\w+)(?:\|(\w+))?\}", replace, template)


# ---------------------------------------------------------------------------
# Question phrasing. Each kind has four phrasings: Dev worlds draw from the first two and
# test worlds from the last two, so no question template is shared across splits.

TEMPLATES: dict[str, tuple[str, str, str, str]] = {
    "place_now": (
        "지금 {item|은} 어디에 두기로 돼 있어?",
        "{item|을} 찾으려면 지금 어디로 가야 하나?",
        "현재 {item|이} 있어야 할 장소는 어디인가?",
        "{item} 보관 장소로 지금 정해져 있는 곳은?",
    ),
    "place_then": (
        "이 시점에 {item|은} 어디에 놓기로 한 상태였나?",
        "그때까지 정해진 대로라면 {item|은} 어디 있어야 했나?",
        "이 무렵 {item|을} 어디에 두기로 했었나?",
        "이때 기준으로 {item|이} 갈 곳은 어디였나?",
    ),
    "place_first": (
        "{item|을} 맨 처음에 어디에 두려고 했었나?",
        "{item} 보관 장소로 처음 나왔던 곳은 어디였나?",
        "바뀌기 전, {item|은} 원래 어디에 두기로 했었나?",
        "{item|을} 처음 정리할 때 말한 장소는?",
    ),
    "place_belief": (
        "{who|은} 들은 대로라면 {item|을} 어디서 찾으려 하겠나?",
        "{who|이} 마지막으로 들은 {item|의} 위치는 어디였나?",
        "{who} 입장에서 알고 있는 {item} 자리는 어디인가?",
        "{who|이} 알고 있는 대로면 {item|은} 어디에 있나?",
    ),
    "place_undecided": (
        "이 시점까지 {item|을} 어디에 둘지 정해졌나? 정해졌다면 장소를 쓰시오.",
        "이때 이미 {item} 둘 곳이 나왔었나? 나왔다면 어디인가?",
        "이 시점에 {item} 보관 장소가 확정돼 있었나? 확정됐다면 어디인가?",
        "이때까지 나온 대화로 {item|이} 놓일 곳을 알 수 있나? 알 수 있으면 쓰시오.",
    ),
    "owner_now": (
        "지금 {item|은} 누구 거야?",
        "{item|을} 현재 갖고 있는 주인은 누구인가?",
        "현재 {item|의} 주인은 누구인가?",
        "이제 {item|은} 누구의 소유인가?",
    ),
    "owner_then": (
        "이 시점에 {item|은} 누구 물건이었나?",
        "그 무렵 {item|을} 가진 사람은 누구였나?",
        "이때 기준으로 {item|의} 주인은 누구였나?",
        "이 시점에서 {item|을} 소유하고 있던 사람은?",
    ),
    "owner_first": (
        "{item|은} 원래 누구 물건이었나?",
        "{item|을} 처음 갖고 있던 사람은 누구였나?",
        "넘어가기 전에 {item|을} 갖고 있던 원래 주인은?",
        "{item|의} 최초 주인은 누구였나?",
    ),
    "secret_value": (
        "{who} 기준으로 {topic|은} 무엇이라고 알고 있나?",
        "{who|이} 들은 {topic|은} 무엇이었나?",
        "{who|이} 알고 있는 {topic|은} 무엇인가?",
        "{who} 입장에서 {topic|은} 무엇이라고 들었나?",
    ),
    "role_fact": (
        "{title|이라고} 불리는 사람의 {topic|은} 뭐야?",
        "다들 {title|이라고} 부르는 사람의 {topic|은} 무엇인가?",
        "{title} 호칭으로 불리는 사람의 {topic|은} 무엇인가?",
        "대화에서 {title|이라고} 불리는 사람의 {topic|은}?",
    ),
    "secret_who": (
        "{who} 기준으로 {topic|은} 누구라고 알고 있나?",
        "{who|이} 들은 바로는 {topic|이} 누구인가?",
        "{who|이} 알고 있는 {topic|은} 누구인가?",
        "{who} 입장에서 {topic|은} 누구라고 들었나?",
    ),
    "secret_unknown": (
        "이 시점에 {who|은} {topic|을} 알 수 있었나? 알 수 있었다면 쓰시오.",
        "{who|이} 이때까지 들은 것만으로 {topic|을} 답할 수 있나? 가능하면 쓰시오.",
        "이때 {who|은} {topic|을} 알고 있었나? 알았다면 무엇인가?",
        "{who|이} 이 시점까지 본 대화로 {topic|을} 확인할 수 있나? 가능하면 쓰시오.",
    ),
    "time_now": (
        "{task|은} 결국 언제로 잡혔어?",
        "지금 정해진 {task} 일정은 언제인가?",
        "현재 기준으로 {task|은} 언제 하기로 되어 있나?",
        "{task} 일정으로 최종 확정된 것은 언제인가?",
    ),
    "time_then": (
        "이 시점에 {task|은} 언제 하기로 돼 있었나?",
        "이때까지 잡혀 있던 {task} 날짜는 언제였나?",
        "이 무렵 {task|은} 언제로 정해져 있었나?",
        "이때 기준 {task} 일정은 언제였나?",
    ),
    "time_middle": (
        "{task} 일정이 처음 바뀌었을 때 옮겨 간 날은 언제였나?",
        "{task|을} 처음 미뤘을 때 새로 잡은 일정은?",
        "{task} 일정이 첫 번째로 변경됐을 때 정한 날짜는?",
        "처음 일정을 바꾸면서 {task|을} 언제로 옮겼었나?",
    ),
    "time_undecided": (
        "이 시점까지 {task} 날짜가 정해졌나? 정해졌다면 언제인가?",
        "이때 이미 {task} 일정이 나와 있었나? 나왔다면 언제인가?",
        "이 시점에 {task} 일정이 잡혀 있었나? 잡혔다면 언제인가?",
        "이때까지의 대화로 {task} 날짜를 알 수 있나? 알 수 있으면 쓰시오.",
    ),
    "lead_now": (
        "지금 {task|은} 누가 맡고 있어?",
        "{task} 담당은 현재 누구인가?",
        "현재 {task|을} 책임지는 사람은 누구인가?",
        "이제 {task|을} 맡은 사람은 누구인가?",
    ),
    "lead_first": (
        "{task|을} 처음에 맡기로 했던 사람은 누구였나?",
        "{task} 담당이 바뀌기 전 원래 담당자는?",
        "처음 {task|을} 맡았던 사람은 누구였나?",
        "{task} 담당으로 맨 처음 정해진 사람은?",
    ),
    "pref_now": (
        "요즘 {who|은} {topic|으로} 뭘 찾아?",
        "지금 {who|이} 고른 {topic|은} 무엇인가?",
        "현재 {who|의} {topic|은} 무엇인가?",
        "이제 {who|이} 정한 {topic|은} 무엇인가?",
    ),
    "pref_before": (
        "바뀌기 전에 {who|의} {topic|은} 뭐였어?",
        "{who|이} 원래 말했던 {topic|은} 무엇이었나?",
        "예전에 {who|이} 밝힌 {topic|은} 무엇이었나?",
        "{who|의} {topic|은} 처음에 무엇이었나?",
    ),
    "alias_fact": (
        "{nick|라고} 불리는 사람의 {topic|은} 뭐야?",
        "다들 {nick|라고} 부르는 사람의 {topic|은} 무엇인가?",
        "{nick|라고} 불리게 된 사람의 {topic|은} 무엇인가?",
        "{nick} 소리를 듣는 사람의 {topic|은} 무엇인가?",
    ),
    "alias_now": (
        "요즘 {a|은} {b|을} 뭐라고 불러?",
        "{a|이} {b|을} 부를 때 새로 쓰는 호칭은?",
        "현재 {a|이} {b|을} 부르는 호칭은 무엇인가?",
        "{a|이} {b|에게} 붙인 새 호칭은 무엇인가?",
    ),
    "alias_first": (
        "{a|이} {b|을} 처음에 뭐라고 불렀어?",
        "호칭이 바뀌기 전 {a|이} {b|을} 부르던 말은?",
        "{a|이} {b|을} 원래 부르던 호칭은 무엇이었나?",
        "{a|이} 처음 {b|에게} 쓰던 호칭은 무엇이었나?",
    ),
    "speech_now": (
        "지금 {a|과} {b|은} 서로 어떻게 말하기로 했어?",
        "{a|과} {b} 사이 말투는 이제 어떻게 정해졌나?",
        "현재 {a|과} {b|은} 서로 어떤 말투를 쓰기로 했나?",
        "{a|과} {b|은} 이제 서로 어떤 말을 쓰는 사이인가?",
    ),
    "recall": (
        "{topic|은} 뭐였어?",
        "{topic|으로} 정해진 것은 무엇이었나?",
        "{topic|은} 무엇이었나?",
        "{topic|으로} 나온 것은 무엇인가?",
    ),
    "fact_recall": (
        "{topic|은} 뭐라고 했었어?",
        "앞서 나온 {topic|은} 무엇이었나?",
        "{topic|은} 뭐라고 했지?",
        "대화에서 언급된 {topic|은} 무엇인가?",
    ),
    "recall_who": (
        "{topic|을} 처음 꺼낸 사람은 누구였어?",
        "{topic|을} 제안한 사람은 누구인가?",
        "{topic|을} 맨 먼저 말한 사람은 누구였나?",
        "{topic} 이야기를 처음 꺼낸 사람은?",
    ),
    "unknown": (
        "{topic|은} 밝혀졌나? 밝혀졌다면 쓰시오.",
        "대화에서 {topic|이} 나왔나? 나왔다면 무엇인가?",
        "{topic|을} 대화만으로 알 수 있나? 알 수 있으면 쓰시오.",
        "{topic|이} 확인됐나? 확인됐다면 무엇인가?",
    ),
    "hop_code": (
        "{item|이} 있는 곳의 {prop|은} 뭐야?",
        "{item|을} 꺼내러 가려면 알아야 할 {prop|은} 무엇인가?",
        "{item|이} 지금 놓인 장소의 {prop|은} 무엇인가?",
        "{item|을} 두기로 한 곳의 {prop|은} 무엇인가?",
    ),
    "hop_code_first": (
        "{item|을} 처음 두려던 곳의 {prop|은} 뭐였어?",
        "{item} 원래 자리였던 곳의 {prop|은} 무엇인가?",
        "{item|을} 원래 두려던 장소의 {prop|은} 무엇인가?",
        "바뀌기 전 {item} 보관 장소의 {prop|은}?",
    ),
    "hop_owner": (
        "{item|을} 지금 가진 사람의 {prop|은} 뭐야?",
        "{item|을} 현재 갖고 있는 사람의 {prop|은}?",
        "{item|을} 지금 들고 있는 사람의 {prop|은} 무엇인가?",
        "현재 {item|을} 가진 사람의 {prop|은} 무엇인가?",
    ),
    "hop_lead": (
        "{task|을} 지금 맡은 사람의 {prop|은} 뭐야?",
        "{task} 담당자의 {prop|은} 무엇인가?",
        "현재 {task|을} 책임지는 사람의 {prop|은} 무엇인가?",
        "{task|을} 맡고 있는 사람의 {prop|은}?",
    ),
    "hop_owner_first": (
        "{item|을} 원래 갖고 있던 사람의 {prop|은} 뭐야?",
        "{item|을} 처음 가졌던 사람의 {prop|은}?",
        "{item|이} 넘어가기 전 주인의 {prop|은} 무엇인가?",
        "{item|을} 원래 들고 있던 사람의 {prop|은} 무엇인가?",
    ),
    "hop_lead_first": (
        "{task|을} 처음 맡았던 사람의 {prop|은} 뭐야?",
        "{task} 원래 담당자의 {prop|은}?",
        "담당이 바뀌기 전 {task|을} 맡았던 사람의 {prop|은} 무엇인가?",
        "{task|을} 맨 처음 맡은 사람의 {prop|은} 무엇인가?",
    ),
    "hop_keeper": (
        "{item|이} 있는 곳을 맡은 사람의 {prop|은} 뭐야?",
        "{item|이} 보관된 장소 담당자의 {prop|은} 무엇인가?",
        "{item|이} 놓인 곳을 관리하는 사람의 {prop|은} 무엇인가?",
        "{item} 보관 장소 관리인의 {prop|은}?",
    ),
    "hop_venue": (
        "{task|을} 하는 곳의 {prop|은} 뭐야?",
        "{task} 장소로 정해진 곳의 {prop|은} 무엇인가?",
        "{task|이} 열리는 장소의 {prop|은} 무엇인가?",
        "{task|을} 하기로 한 곳의 {prop|은}?",
    ),
    "hop_venue_first": (
        "{task|을} 처음 하려던 곳의 {prop|은} 뭐였어?",
        "{task} 장소가 바뀌기 전 원래 장소의 {prop|은}?",
        "{task|을} 원래 하기로 했던 장소의 {prop|은} 무엇인가?",
        "처음 잡았던 {task} 장소의 {prop|은}?",
    ),
    "hop_unknown": (
        "{item|이} 있는 곳의 {prop|은} 대화에 나왔어? 나왔다면 뭐야?",
        "{item|을} 둔 장소의 {prop|을} 알 수 있나? 알면 쓰시오.",
        "{item|이} 놓인 장소의 {prop|이} 확인됐나? 확인됐다면 무엇인가?",
        "{item} 보관 장소의 {prop|을} 대화만으로 알 수 있나? 가능하면 쓰시오.",
    ),
    "twin": (
        "{item|은} 어디에 두기로 했어? {other|이랑} 헷갈리지 말고.",
        "{other} 말고 {item|은} 어디로 가기로 했나?",
        "{item|은} 어디에 두기로 했나? ({other|과} 구분)",
        "{other|이} 아니라 {item|이} 놓이기로 한 곳은?",
    ),
}


def template(kind: str, split: Split, rng: Random) -> str:
    options = TEMPLATES[kind]
    pool = options[:2] if split == Split.DEV else options[2:]
    return rng.choice(pool)


# ---------------------------------------------------------------------------
# Revised phrasing. The v0.2 release was generated and paid for with TEMPLATES as they are,
# and question wording is part of each plan's fingerprint, so the ten v0.2 worlds keep
# Phrasing "v0.2". Later worlds default to "revised", which fixes what the v0.2 review found:
# - "X의 [clause]" ("사람의 사는 곳", "창고의 여는 방법") is not Korean; a clause label takes
#   the particle its verb needs (ATTACH).
# - "다들 ~라고 부르는" overclaims an alias that may be used once.
# - "있는 곳/놓인 장소/들고 있는" asserts where a thing physically is; the plan only knows
#   where it was decided to go and who owns it.
# - "X가 들은 X의 Y" asks people what they heard about themselves.

Phrasing = Literal["v0.2", "revised"]

REVISED_TEMPLATES: dict[str, tuple[str, str, str, str]] = {
    **TEMPLATES,
    "role_fact": (
        "{title|이라고} 불리는 사람의 {topic|은} 뭐야?",
        "{title|으로} 통하는 사람의 {topic|은} 무엇인가?",
        "{title} 호칭으로 불리는 사람의 {topic|은} 무엇인가?",
        "대화에서 {title|이라고} 불리는 사람의 {topic|은}?",
    ),
    "alias_fact": (
        "{nick|라고} 불리는 사람의 {topic|은} 뭐야?",
        "{nick} 별명이 붙은 사람의 {topic|은} 무엇인가?",
        "{nick|라고} 불리게 된 사람의 {topic|은} 무엇인가?",
        "{nick} 소리를 듣는 사람의 {topic|은} 무엇인가?",
    ),
    "recall": (
        "{topic|은} 뭐였어?",
        "{topic|으로} 정해진 것은 무엇이었나?",
        "{topic|은} 무엇이었나?",
        "{topic|은} 어떤 것이었나?",
    ),
    # A modifier before a clause topic ("앞서 나온 미경이 …") would modify the person.
    "fact_recall": (
        "{topic|은} 뭐라고 했었어?",
        "앞서 {topic|은} 무엇이라고 했었나?",
        "{topic|은} 뭐라고 했지?",
        "대화에서 {topic|은} 무엇이라고 했나?",
    ),
    "secret_value": (
        "{who} 기준으로 {topic|은} 무엇이라고 알고 있나?",
        "{who|이} 들은 바로는 {topic|이} 무엇이었나?",
        "{who|이} 알기로는 {topic|이} 무엇인가?",
        "{who} 입장에서 {topic|은} 무엇이라고 들었나?",
    ),
    "hop_code": (
        "{item|을} 두기로 한 곳의 {prop|은} 뭐야?",
        "{item|을} 꺼내러 가려면 알아야 할 {prop|은} 무엇인가?",
        "{item|을} 지금 두기로 되어 있는 곳의 {prop|은} 무엇인가?",
        "{item} 보관 장소로 정한 곳의 {prop|은} 무엇인가?",
    ),
    "hop_owner": (
        "{item|을} 지금 가진 사람의 {prop|은} 뭐야?",
        "{item|의} 지금 주인의 {prop|은}?",
        "{item|의} 현재 주인의 {prop|은} 무엇인가?",
        "현재 {item|을} 가진 사람의 {prop|은} 무엇인가?",
    ),
    "hop_owner_first": (
        "{item|을} 원래 갖고 있던 사람의 {prop|은} 뭐야?",
        "{item|을} 처음 가졌던 사람의 {prop|은}?",
        "{item|이} 넘어가기 전 주인의 {prop|은} 무엇인가?",
        "{item|의} 원래 주인의 {prop|은} 무엇인가?",
    ),
    "hop_keeper": (
        "{item|을} 두기로 한 곳을 맡은 사람의 {prop|은} 뭐야?",
        "{item|이} 보관된 장소 담당자의 {prop|은} 무엇인가?",
        "{item|을} 두기로 한 곳을 관리하는 사람의 {prop|은} 무엇인가?",
        "{item} 보관 장소 관리인의 {prop|은}?",
    ),
    "hop_unknown": (
        "{item|을} 두기로 한 곳의 {prop|은} 대화에 나왔어? 나왔다면 뭐야?",
        "{item|을} 둔 장소의 {prop|을} 알 수 있나? 알면 쓰시오.",
        "{item|을} 두기로 한 장소의 {prop|이} 확인됐나? 확인됐다면 무엇인가?",
        "{item} 보관 장소의 {prop|을} 대화만으로 알 수 있나? 가능하면 쓰시오.",
    ),
    # A secret about the asker themselves: they said it, they did not hear it.
    "secret_self": (
        "{who|이} 직접 밝힌 {topic|은} 무엇이었나?",
        "{who|이} 스스로 말한 {topic|은} 무엇인가?",
        "{who|이} 직접 말한 {topic|은} 무엇이었나?",
        "{who} 본인이 밝힌 {topic|은} 무엇인가?",
    ),
}

# The particle a clause label takes from the word before it. A label not listed is a noun
# phrase and keeps 의 ("사람의 고향", "창고의 출입 비밀번호").
ATTACH: dict[str, str] = {
    **dict.fromkeys(
        (
            "사는 곳",
            "사는 동",
            "쓰는 에디터",
            "쓰는 태블릿",
            "하는 알바",
            "다니는 학교",
            "키우는 반려동물",
            "답장하는 시간",
            "통장 만든 곳",
            "타고 오는 버스",
            "새로 산 차",
            "운전해 본 차",
            "봉사한 기간",
            "깎아 준 금액",
            "낚시 가는 때",
            "회의 안 잡는 시간",
            "전화 못 받는 시간",
            "전화 받는 시간",
            "바로 연락되는 시간",
            "연락되는 시간",
            "통화되는 시간",
            "작업 가능한 시간",
            "연락 가능한 시간",
            "실험 가능한 시간",
            "일할 수 있는 시간",
            "올 수 있는 시간",
            "도울 수 있는 시간",
            "이야기할 수 있는 시간",
            "길게 연락할 수 있는 시간",
            "근무가 안 되는 시간",
            "일어나는 시간",
            "연구실 가는 요일",
            "연구실 나오는 요일",
            "작업 쉬는 요일",
            "쉬는 날",
            "도매시장 가는 날",
            "출퇴근하는 도시",
            "요즘 다니는 낚시터",
            "요즘 빠진 취미",
            "여는 시간",
        ),
        "이",
    ),
    **dict.fromkeys(("여는 방법", "관리하는 사람", "쓰는 사람"), "을"),
    **dict.fromkeys(("쓸 수 있는 칸", "가까운 역"), "에서"),
    "전화해도 되는 시간": "에게",
}


def attach(text: str) -> str:
    """Give each clause label in a filled question the particle its verb needs."""
    for label in sorted(ATTACH, key=len, reverse=True):
        pattern = re.compile(rf"(\S+)의 {re.escape(label)}")
        while match := pattern.search(text):
            fixed = f"{josa(match.group(1), ATTACH[label])} {label}"
            text = text[: match.start()] + fixed + text[match.end() :]
    return text


def phrase(kind: str, values: dict[str, str], split: Split, rng: Random, phrasing: Phrasing) -> str:
    """Fill one question. Both phrasings draw the same random choice, so cutoffs match."""
    pool = [0, 1] if split == Split.DEV else [2, 3]
    index = rng.choice(pool)
    if phrasing == "v0.2":
        return fill(TEMPLATES[kind][index], **values)
    who, topic = values.get("who"), values.get("topic", "")
    if kind == "secret_value" and who and topic.startswith(f"{who}의 "):
        label = topic[len(who) + 2 :]
        topic = label if label in ATTACH else f"자기 {label}"
        return fill(REVISED_TEMPLATES["secret_self"][index], **{**values, "topic": topic})
    return attach(fill(REVISED_TEMPLATES[kind][index], **values))


# ---------------------------------------------------------------------------
# World specification


@dataclass(frozen=True)
class Person:
    name: str
    profile: str
    speaks: bool = True
    title: str | None = None


@dataclass(frozen=True)
class WorldSpec:
    key: str
    title: str
    premise: str
    genre: Genre
    split: Split
    cast: tuple[Person, ...]
    places: tuple[tuple[str, str], ...]
    items: tuple[tuple[str, str], ...]
    tasks: tuple[tuple[str, str], ...]
    smalltalk: tuple[str, ...]
    media: tuple[str, ...]
    ambience: tuple[str, ...]
    start: datetime
    span_days: int
    messages: int
    lengths: tuple[int, int]
    hours: tuple[int, int] = (9, 23)
    phrasing: Phrasing = "revised"


LABELS: dict[str, str] = {
    "door_code": "출입 비밀번호",
    "lock_code": "자물쇠 번호",
    "locker_code": "보관함 비밀번호",
    "safe_code": "금고 번호",
    "key_spot": "열쇠 두는 곳",
    "floor": "층",
    "open_hours": "여는 시간",
    "booking": "예약 시간",
    "keeper": "관리하는 사람",
    "manager": "정리 담당",
    "room_user": "쓰는 사람",
    "editor": "권한 관리자",
    "temp": "설정 온도",
    "capacity": "수용 규모",
    "open_rule": "여는 방법",
    "parking": "주차 조건",
    "near_station": "가까운 역",
    "checkout": "퇴실 시간",
    "trunk_note": "쓸 수 있는 칸",
    "priority_slot": "우선 사용 시간",
    "rent": "월세",
    "discount": "깎아 준 금액",
    "rent_fee": "대관료",
    "print_run": "1쇄 부수",
    "condition": "인터뷰 조건",
    "free_day": "공강 요일",
    "class_free": "작업 가능한 시간",
    "commute": "통학 시간",
    "leave_day": "연차 날짜",
    "free_time": "연락 가능한 시간",
    "lab_day": "연구실 가는 요일",
    "fishing_spot": "요즘 다니는 낚시터",
    "available": "일할 수 있는 시간",
    "call_time": "전화 받는 시간",
    "oncall_reach": "바로 연락되는 시간",
    "arrival": "출근 시간",
    "wfh_day": "재택 요일",
    "vacation": "휴가 기간",
    "unavailable": "근무가 안 되는 시간",
    "off_day": "쉬는 날",
    "market_day": "도매시장 가는 날",
    "job_city": "출퇴근하는 도시",
    "news": "근황",
    "hobby": "요즘 빠진 취미",
    "license": "운전 경력",
    "wake": "일어나는 시간",
    "rest_day": "작업 쉬는 요일",
    "office_hours": "연락되는 시간",
    "free_slot": "실험 가능한 시간",
    "lab_days": "연구실 나오는 요일",
    "meeting_ok": "이야기할 수 있는 시간",
    "shift": "근무 시간",
    "free": "도울 수 있는 시간",
    "origin": "채취 장소",
}


REVEAL_STYLES = (
    "다른 이야기를 하던 중에 지나가듯 꺼낸다.",
    "누군가 묻자 짧게 답하는 식으로 나온다.",
    "처음엔 애매하게 말했다가 상대가 되묻자 정확히 말한다.",
    "투덜거림이나 농담 사이에 섞여 나온다.",
    "부탁하는 말 속에 자연스럽게 드러난다.",
    "메시지를 몇 번 나눠 보내다가 그중 한 번에 확정한다.",
    "상대가 잘못 알고 있던 부분을 바로잡으면서 나온다.",
    "장면 후반, 다른 일을 정리하다가 확정한다.",
    "확인 질문에 맞장구치며 덧붙이는 식으로 나온다.",
)


@dataclass
class Pending:
    """A question whose cutoff is resolved after scene times are assigned."""

    kind: str
    values: dict[str, str]
    facts: list[str]
    bucket: Bucket
    category: Category
    answer_type: AnswerType
    cutoff: tuple[str, tuple[str, ...]]
    perspective: str | None = None
    current: bool = True
    links: list[str] | None = None
    operation: Literal["value", "follow"] = "value"
    skills: tuple[Skill, ...] = ()
    temporal: Literal["current", "historical", "pre_event", "none"] = "current"
    unanswerable: (
        Literal["unknown_in_world", "outside_perspective", "not_yet_happened", "chain_unknown"]
        | None
    ) = None
    variants: list[AnswerValue] = field(default_factory=list)
    anchors: list[str] = field(default_factory=list)
    distractors: list[str] = field(default_factory=list)


@dataclass
class Thread:
    key: str
    cast: list[str]
    scenes: int
    window: tuple[float, float]
    events: dict[int, list[Event]] = field(default_factory=dict)
    participants: dict[int, list[str]] = field(default_factory=dict)
    notes: dict[int, list[str]] = field(default_factory=dict)
    rules: list[str] = field(default_factory=list)
    initial: list[Fact] = field(default_factory=list)

    def present(self, stage: int) -> list[str]:
        return self.participants.get(stage, self.cast)


@dataclass
class V02World:
    spec: WorldSpec
    plan: Plan
    threads: list[Plan]
    meta: dict[str, QuestionMeta]


class Story:
    """Imperative builder used by the authored world recipes."""

    def __init__(self, spec: WorldSpec) -> None:
        self.spec = spec
        self.base = f"v02_{spec.key}"
        self.rng = Random(f"{SEED}:{spec.key}")
        self.threads: list[Thread] = []
        self.pending: list[Pending] = []
        self.facts: dict[str, Fact] = {}
        self.proof: dict[str, str] = {}
        self.event_thread: dict[str, tuple[Thread, int]] = {}
        self.events: dict[str, Event] = {}
        self.labels: dict[str, str] = dict(LABELS)
        self.used: Counter[str] = Counter()
        self.entities: list[Entity] = []
        for i, person in enumerate(spec.cast):
            self.entities.append(
                Entity(id=self.p(i), kind="person", name=person.name, profile=person.profile)
            )
        for i, (name, profile) in enumerate(spec.places):
            self.entities.append(
                Entity(id=self.loc(i), kind="location", name=name, profile=profile)
            )
        for i, (name, profile) in enumerate(spec.items):
            self.entities.append(Entity(id=self.item(i), kind="object", name=name, profile=profile))
        for i, (name, profile) in enumerate(spec.tasks):
            self.entities.append(Entity(id=self.task(i), kind="group", name=name, profile=profile))
        self.names = {e.id: e.name for e in self.entities}

    # identifiers -----------------------------------------------------------
    def p(self, i: int) -> str:
        return f"{self.base}_p{i}"

    def loc(self, i: int) -> str:
        return f"{self.base}_loc{i}"

    def item(self, i: int) -> str:
        return f"{self.base}_item{i}"

    def task(self, i: int) -> str:
        return f"{self.base}_task{i}"

    def n(self, entity: str) -> str:
        return self.names[entity]

    # structure -------------------------------------------------------------
    def thread(
        self,
        key: str,
        cast: list[int],
        scenes: int,
        window: tuple[float, float] = (0.0, 1.0),
    ) -> Thread:
        thread = Thread(key=key, cast=[self.p(i) for i in cast], scenes=scenes, window=window)
        self.threads.append(thread)
        return thread

    def only(self, thread: Thread, stage: int, people: list[int]) -> None:
        thread.participants[stage] = [self.p(i) for i in people]

    def note(self, thread: Thread, stage: int, text: str) -> None:
        thread.notes.setdefault(stage, []).append(text)

    def event(
        self,
        thread: Thread,
        stage: int,
        name: str,
        kind: EventKind,
        actor: int,
        summary: str,
        terms: list[str],
        *,
        subject: str,
        predicate: str,
        value: AnswerValue | None = None,
        ref: bool = False,
        audience: list[int] | None = None,
        replaces: str | None = None,
        shares: str | None = None,
        counterparty: str | None = None,
        transfer_exception: str | None = None,
    ) -> str:
        if not 0 <= stage < thread.scenes:
            raise ValueError(f"{thread.key}: stage {stage} outside the storyline")
        tag = f"{self.base}_{thread.key}"
        eid, fid = f"{tag}_e_{name}", f"{tag}_f_{name}"
        recipients = (
            [self.p(i) for i in audience] if audience is not None else thread.present(stage)
        )
        fact = (
            None
            if shares
            else Fact(
                id=fid,
                subject=subject,
                predicate=predicate,
                value=value,
                entity_ref=ref,
                counterparty=counterparty,
                known_by=recipients,
            )
        )
        dependency = shares or replaces
        if dependency in self.proof and self.event_thread[self.proof[dependency]][0] is not thread:
            raise ValueError(f"{name}: corrections and disclosures stay within one storyline")
        if (
            dependency
            and dependency not in self.proof
            and not any(f.id == dependency for f in thread.initial)
        ):
            raise ValueError(f"{name}: unknown or out-of-storyline dependency {dependency}")
        depends = [self.proof[dependency]] if dependency in self.proof else []
        thread.events.setdefault(stage, []).append(
            Event(
                id=eid,
                kind=kind,
                summary=summary,
                actor=self.p(actor),
                audience=recipients,
                writes=fact,
                shares=shares,
                replaces=replaces,
                evidence_terms=terms,
                depends_on=depends,
                transfer_exception=transfer_exception,
            )
        )
        self.event_thread[eid] = (thread, stage)
        self.events[eid] = thread.events[stage][-1]
        key = shares or fid
        if fact is not None:
            self.facts[fid] = fact
        if not shares:
            self.proof[fid] = eid
        return key

    def unknown(self, thread: Thread, name: str, subject: str, predicate: str, rule: str) -> str:
        fid = f"{self.base}_{thread.key}_u_{name}"
        fact = Fact(id=fid, subject=subject, predicate=predicate, value=None)
        thread.initial.append(fact)
        thread.rules.append(rule)
        self.facts[fid] = fact
        return fid

    # question registration ---------------------------------------------------
    def ask(
        self,
        kind: str,
        facts: list[str],
        bucket: Bucket,
        category: Category,
        cutoff: tuple[str, tuple[str, ...]],
        *,
        answer_type: AnswerType = AnswerType.TEXT,
        perspective: int | None = None,
        current: bool = True,
        links: list[str] | None = None,
        skills: tuple[Skill, ...] = (),
        temporal: Literal["current", "historical", "pre_event", "none"] = "current",
        unanswerable: (
            Literal["unknown_in_world", "outside_perspective", "not_yet_happened", "chain_unknown"]
            | None
        ) = None,
        anchors: list[str] | None = None,
        distractors: list[str] | None = None,
        variants: list[AnswerValue] | None = None,
        fields: dict[str, str] | None = None,
        **values: str,
    ) -> None:
        self.used.update(facts)
        self.pending.append(
            Pending(
                kind=kind,
                values={**(fields or {}), **values},
                facts=facts,
                bucket=bucket,
                category=category,
                answer_type=answer_type,
                cutoff=cutoff,
                perspective=self.p(perspective) if perspective is not None else None,
                current=current,
                links=links,
                operation="follow" if len(facts) > 1 else "value",
                skills=skills,
                temporal=temporal,
                unanswerable=unanswerable,
                anchors=anchors or [],
                distractors=distractors or [],
                variants=variants or [],
            )
        )

    @staticmethod
    def late(*facts: str) -> tuple[str, tuple[str, ...]]:
        """Cut off at the final scene of the world, after the named facts."""
        return ("late", facts)

    @staticmethod
    def soon(*facts: str) -> tuple[str, tuple[str, ...]]:
        """Cut off at the first scene that ends after all named facts."""
        return ("soon", facts)

    @staticmethod
    def mid(*facts: str) -> tuple[str, tuple[str, ...]]:
        """Cut off roughly halfway between the facts and the end of the world."""
        return ("mid", facts)

    @staticmethod
    def before(after: str, before: str) -> tuple[str, tuple[str, ...]]:
        """Cut off at the latest scene after ``after`` and before ``before`` occurs."""
        return ("between", (after, before))

    @staticmethod
    def prior(fact: str) -> tuple[str, tuple[str, ...]]:
        """Cut off at a scene shortly before ``fact`` is established."""
        return ("prior", (fact,))

    # storyline library ---------------------------------------------------------
    def move(
        self,
        thread: Thread,
        item: int,
        place_old: int,
        place_new: int,
        stages: tuple[int, int],
        actors: tuple[int, int],
        *,
        fix_audience: list[int] | None = None,
        asks: tuple[str, ...] = ("then", "now", "first"),
        absent: int | None = None,
        undecided_for: int | None = None,
        misheard: bool = False,
    ) -> tuple[str, str]:
        it, old, new = self.item(item), self.loc(place_old), self.loc(place_new)
        a, b = actors
        an, bn = self.spec.cast[a].name, self.spec.cast[b].name
        first = self.event(
            thread,
            stages[0],
            f"place{item}",
            EventKind.INTRODUCE,
            a,
            (
                fill(
                    "{a|이} {item|을} {old|에} 두는 걸로 잘못 알아듣고 그렇게 말한다.",
                    a=an,
                    item=self.n(it),
                    old=self.n(old),
                )
                if misheard
                else fill(
                    "{a|이} {item|을} {old|에} 두기로 정한다.",
                    a=an,
                    item=self.n(it),
                    old=self.n(old),
                )
            ),
            [self.n(old)],
            subject=it,
            predicate="stored_at",
            value=old,
            ref=True,
        )
        second = self.event(
            thread,
            stages[1],
            f"move{item}",
            EventKind.CORRECTION,
            b,
            fill(
                "{b|이} {item|은} {old|이} 아니라 {new|에} 두기로 바로잡는다.",
                b=bn,
                item=self.n(it),
                old=self.n(old),
                new=self.n(new),
            ),
            [self.n(new)],
            subject=it,
            predicate="stored_at",
            value=new,
            ref=True,
            audience=fix_audience,
            replaces=first,
        )
        values = {"item": self.n(it)}
        for ask in asks:
            if ask == "then":
                self.ask(
                    "place_then",
                    [first],
                    "temporal_correction",
                    Category.TEMPORAL,
                    self.before(first, second),
                    answer_type=AnswerType.ENTITY,
                    skills=("B_temporal",),
                    anchors=[self.n(it)],
                    fields=values,
                )
            elif ask == "now":
                self.ask(
                    "place_now",
                    [second],
                    "temporal_correction",
                    Category.CORRECTION,
                    self.late(second),
                    answer_type=AnswerType.ENTITY,
                    skills=("D_correction", "A_long_range"),
                    anchors=[self.n(it)],
                    distractors=[self.n(old)],
                    fields=values,
                )
            elif ask == "first":
                self.ask(
                    "place_first",
                    [first],
                    "temporal_correction",
                    Category.TEMPORAL,
                    self.late(second),
                    answer_type=AnswerType.ENTITY,
                    current=False,
                    skills=("B_temporal", "D_correction"),
                    temporal="historical",
                    anchors=[self.n(it)],
                    fields=values,
                )
        if absent is not None:
            self.ask(
                "place_belief",
                [first],
                "character_knowledge",
                Category.VISIBILITY,
                self.late(second),
                answer_type=AnswerType.ENTITY,
                perspective=absent,
                current=False,
                skills=("E_character_knowledge", "D_correction"),
                temporal="historical",
                anchors=[self.n(it)],
                who=self.spec.cast[absent].name,
                fields=values,
            )
        if undecided_for is not None:
            self.ask(
                "place_undecided",
                [first],
                "abstention",
                Category.UNKNOWN,
                self.prior(first),
                answer_type=AnswerType.ENTITY,
                skills=("G_abstention", "B_temporal"),
                temporal="pre_event",
                unanswerable="not_yet_happened",
                anchors=[self.n(it)],
                fields=values,
            )
        return first, second

    def place(
        self, thread: Thread, item: int, place: int, stage: int, actor: int, *, ask: bool = False
    ) -> str:
        it, at = self.item(item), self.loc(place)
        fid = self.event(
            thread,
            stage,
            f"place{item}",
            EventKind.INTRODUCE,
            actor,
            fill(
                "{a|이} {item|을} {at|에} 두기로 한다.",
                a=self.spec.cast[actor].name,
                item=self.n(it),
                at=self.n(at),
            ),
            [self.n(at)],
            subject=it,
            predicate="stored_at",
            value=at,
            ref=True,
        )
        if ask:
            self.ask(
                "place_now",
                [fid],
                "long_range",
                Category.FACT,
                self.late(fid),
                answer_type=AnswerType.ENTITY,
                skills=("A_long_range",),
                anchors=[self.n(it)],
                item=self.n(it),
            )
        return fid

    def handover(
        self,
        thread: Thread,
        item: int,
        owners: tuple[int, ...],
        stages: tuple[int, ...],
        *,
        why: tuple[str, ...] = (),
        asks: tuple[str, ...] = ("now", "then", "first"),
    ) -> list[str]:
        it = self.item(item)
        names = [self.spec.cast[o].name for o in owners]
        facts = [
            self.event(
                thread,
                stages[0],
                f"own{item}",
                EventKind.INTRODUCE,
                owners[0],
                fill("{a|이} {item|은} 원래 자기 것이라고 밝힌다.", a=names[0], item=self.n(it)),
                [self.n(it)],
                subject=it,
                predicate="owner",
                value=self.p(owners[0]),
                ref=True,
            )
        ]
        for step, (giver, taker) in enumerate(itertools_pairwise(owners), 1):
            reason = why[step - 1] if step - 1 < len(why) else "아예 넘겨준다"
            facts.append(
                self.event(
                    thread,
                    stages[step],
                    f"give{item}_{step}",
                    EventKind.TRANSFER,
                    giver,
                    fill(
                        "{a|이} {item|을} {b|에게} {why}. 빌려주는 것이 아니라 영구히 넘긴다.",
                        a=self.spec.cast[giver].name,
                        item=self.n(it),
                        b=self.spec.cast[taker].name,
                        why=reason,
                    ),
                    [self.spec.cast[taker].name],
                    subject=it,
                    predicate="owner",
                    value=self.p(taker),
                    ref=True,
                    replaces=facts[-1],
                )
            )
        values = {"item": self.n(it)}
        if "now" in asks:
            self.ask(
                "owner_now",
                [facts[-1]],
                "temporal_correction",
                Category.TEMPORAL,
                self.late(facts[-1]),
                answer_type=AnswerType.ENTITY,
                skills=("B_temporal",),
                anchors=[self.n(it)],
                fields=values,
            )
        if "then" in asks and len(facts) >= 3:
            self.ask(
                "owner_then",
                [facts[1]],
                "temporal_correction",
                Category.TEMPORAL,
                self.before(facts[1], facts[2]),
                answer_type=AnswerType.ENTITY,
                skills=("B_temporal",),
                anchors=[self.n(it)],
                fields=values,
            )
        if "first" in asks:
            self.ask(
                "owner_first",
                [facts[0]],
                "temporal_correction",
                Category.TEMPORAL,
                self.late(facts[-1]),
                answer_type=AnswerType.ENTITY,
                current=False,
                skills=("B_temporal", "A_long_range"),
                temporal="historical",
                anchors=[self.n(it)],
                fields=values,
            )
        return facts

    def secret(
        self,
        thread: Thread,
        topic: str,
        subject: str,
        predicate: str,
        value: AnswerValue,
        teller: int,
        confidant: int,
        outsider: int,
        stages: tuple[int, int],
        *,
        term: str | None = None,
        summary: str,
        never: int | None = None,
        answer_type: AnswerType = AnswerType.TEXT,
        disclose_to: list[int] | None = None,
    ) -> str:
        self.only(thread, stages[0], [teller, confidant])
        fid = self.event(
            thread,
            stages[0],
            f"secret_{predicate}",
            EventKind.DISCOVER,
            teller,
            summary,
            [term or str(value)],
            subject=subject,
            predicate=predicate,
            value=value,
            audience=[teller, confidant],
        )
        thread.rules.append(
            fill(
                "{topic|은} {a|과} {b} 둘만 아는 내용으로 시작한다. 공개 장면 전에는 다른 사람이 듣거나 짐작하지 못한다.",
                topic=topic,
                a=self.spec.cast[teller].name,
                b=self.spec.cast[confidant].name,
            )
        )
        hearers = disclose_to if disclose_to is not None else [confidant, outsider]
        if confidant not in hearers:
            hearers = [confidant, *hearers]
        if stages[1] not in thread.participants:
            self.only(thread, stages[1], hearers)
        self.event(
            thread,
            stages[1],
            f"tell_{predicate}",
            EventKind.DISCLOSURE,
            confidant,
            fill(
                "{b|이} {a|에게서} 들은 {topic|을} {c|에게} 처음 전한다.",
                a=self.spec.cast[teller].name,
                b=self.spec.cast[confidant].name,
                topic=topic,
                c=self.spec.cast[outsider].name,
            ),
            [term or str(value)],
            subject=subject,
            predicate=predicate,
            audience=hearers,
            shares=fid,
        )
        tell = f"{self.base}_{thread.key}_e_tell_{predicate}"
        cname = self.spec.cast[confidant].name
        oname = self.spec.cast[outsider].name
        self.ask(
            "secret_value",
            [fid],
            "character_knowledge",
            Category.VISIBILITY,
            self.before(fid, tell),
            answer_type=answer_type,
            perspective=confidant,
            skills=("E_character_knowledge",),
            who=cname,
            topic=topic,
            anchors=[topic],
        )
        self.ask(
            "secret_unknown",
            [fid],
            "abstention",
            Category.VISIBILITY,
            self.before(fid, tell),
            answer_type=answer_type,
            perspective=outsider,
            skills=("E_character_knowledge", "G_abstention"),
            unanswerable="outside_perspective",
            who=oname,
            topic=topic,
            anchors=[topic],
        )
        self.ask(
            "secret_value",
            [fid],
            "character_knowledge",
            Category.ATTRIBUTION,
            self.late(fid),
            answer_type=answer_type,
            perspective=outsider,
            links=[tell],
            skills=("E_character_knowledge", "A_long_range"),
            who=oname,
            topic=topic,
            anchors=[topic],
        )
        if never is not None:
            self.ask(
                "secret_unknown",
                [fid],
                "abstention",
                Category.VISIBILITY,
                self.late(fid),
                answer_type=answer_type,
                perspective=never,
                skills=("E_character_knowledge", "G_abstention"),
                unanswerable="outside_perspective",
                who=self.spec.cast[never].name,
                topic=topic,
                anchors=[topic],
            )
        return fid

    def reschedule(
        self,
        thread: Thread,
        task: int,
        values: tuple[str, ...],
        actors: tuple[int, ...],
        stages: tuple[int, ...],
        *,
        asks: tuple[str, ...] = ("then", "now", "middle", "undecided"),
        predicate: str = "scheduled_for",
    ) -> list[str]:
        tk = self.task(task)
        facts = [
            self.event(
                thread,
                stages[0],
                f"{predicate}{task}",
                EventKind.PROMISE,
                actors[0],
                fill(
                    "{a|이} {task|을} {v|으로} 하자고 정한다.",
                    a=self.spec.cast[actors[0]].name,
                    task=self.n(tk),
                    v=values[0],
                ),
                [values[0]],
                subject=tk,
                predicate=predicate,
                value=values[0],
            )
        ]
        for step in range(1, len(values)):
            facts.append(
                self.event(
                    thread,
                    stages[step],
                    f"{predicate}{task}_{step}",
                    EventKind.CORRECTION,
                    actors[step],
                    fill(
                        "{a|이} 사정이 생겨 {task|을} {old|에서} {new|으로} 옮긴다.",
                        a=self.spec.cast[actors[step]].name,
                        task=self.n(tk),
                        old=values[step - 1],
                        new=values[step],
                    ),
                    [values[step]],
                    subject=tk,
                    predicate=predicate,
                    value=values[step],
                    replaces=facts[-1],
                )
            )
        v = {"task": self.n(tk)}
        if "then" in asks:
            self.ask(
                "time_then",
                [facts[0]],
                "temporal_correction",
                Category.TEMPORAL,
                self.before(facts[0], facts[1]),
                skills=("B_temporal",),
                anchors=[self.n(tk)],
                fields=v,
            )
        if "now" in asks:
            self.ask(
                "time_now",
                [facts[-1]],
                "temporal_correction",
                Category.CORRECTION,
                self.late(facts[-1]),
                skills=("B_temporal", "D_correction"),
                anchors=[self.n(tk)],
                distractors=list(values[:-1]),
                fields=v,
            )
        if "middle" in asks and len(facts) >= 3:
            self.ask(
                "time_middle",
                [facts[1]],
                "temporal_correction",
                Category.TEMPORAL,
                self.late(facts[-1]),
                current=False,
                skills=("B_temporal", "D_correction"),
                temporal="historical",
                anchors=[self.n(tk)],
                fields=v,
            )
        if "undecided" in asks:
            self.ask(
                "time_undecided",
                [facts[0]],
                "abstention",
                Category.UNKNOWN,
                self.prior(facts[0]),
                skills=("G_abstention", "B_temporal"),
                temporal="pre_event",
                unanswerable="not_yet_happened",
                anchors=[self.n(tk)],
                fields=v,
            )
        return facts

    def lead(
        self,
        thread: Thread,
        task: int,
        leads: tuple[int, ...],
        stages: tuple[int, ...],
        *,
        asks: tuple[str, ...] = ("now", "first"),
    ) -> list[str]:
        tk = self.task(task)
        facts = [
            self.event(
                thread,
                stages[0],
                f"lead{task}",
                EventKind.INTRODUCE,
                leads[0],
                fill(
                    "{a|이} {task|을} 자기가 맡겠다고 한다.",
                    a=self.spec.cast[leads[0]].name,
                    task=self.n(tk),
                ),
                [self.n(tk)],
                subject=tk,
                predicate="in_charge",
                value=self.p(leads[0]),
                ref=True,
            )
        ]
        for step in range(1, len(leads)):
            facts.append(
                self.event(
                    thread,
                    stages[step],
                    f"lead{task}_{step}",
                    EventKind.PROMISE,
                    leads[step],
                    fill(
                        "{b|이} {a} 대신 {task|을} 이제 자기가 맡겠다고 확정한다.",
                        a=self.spec.cast[leads[step - 1]].name,
                        b=self.spec.cast[leads[step]].name,
                        task=self.n(tk),
                    ),
                    [self.n(tk)],
                    subject=tk,
                    predicate="in_charge",
                    value=self.p(leads[step]),
                    ref=True,
                    replaces=facts[-1],
                )
            )
        v = {"task": self.n(tk)}
        if "now" in asks:
            self.ask(
                "lead_now",
                [facts[-1]],
                "temporal_correction",
                Category.RELATIONSHIP,
                self.late(facts[-1]),
                answer_type=AnswerType.ENTITY,
                skills=("B_temporal",),
                anchors=[self.n(tk)],
                fields=v,
            )
        if "first" in asks and len(facts) > 1:
            self.ask(
                "lead_first",
                [facts[0]],
                "temporal_correction",
                Category.TEMPORAL,
                self.late(facts[-1]),
                answer_type=AnswerType.ENTITY,
                current=False,
                skills=("B_temporal", "A_long_range"),
                temporal="historical",
                anchors=[self.n(tk)],
                fields=v,
            )
        return facts

    def trait(
        self,
        thread: Thread,
        subject: str,
        predicate: str,
        value: AnswerValue,
        stage: int,
        actor: int,
        summary: str,
        *,
        term: str | None = None,
        kind: EventKind = EventKind.INTRODUCE,
        replaces: str | None = None,
        audience: list[int] | None = None,
        ref: bool = False,
    ) -> str:
        return self.event(
            thread,
            stage,
            f"{predicate}_{subject.rsplit('_', 1)[-1]}" + ("_new" if replaces else ""),
            kind,
            actor,
            summary,
            [term or (self.n(str(value)) if ref else str(value))],
            subject=subject,
            predicate=predicate,
            value=value,
            replaces=replaces,
            audience=audience,
            ref=ref,
        )

    def alias(
        self,
        thread: Thread,
        coiner: int,
        target: int,
        nickname: str,
        stage: int,
        summary: str,
        *,
        predicate: str = "nickname",
        replaces: str | None = None,
    ) -> str:
        return self.event(
            thread,
            stage,
            f"{predicate}_{target}" + ("_new" if replaces else ""),
            EventKind.ALIAS,
            coiner,
            summary,
            [nickname],
            subject=self.p(target),
            predicate=predicate,
            value=nickname,
            replaces=replaces,
        )

    # composite question helpers --------------------------------------------------
    def hop(
        self,
        kind: str,
        chain: list[str],
        *,
        prop: str,
        anchor: str,
        cutoff: tuple[str, tuple[str, ...]] | None = None,
        current: bool = True,
        answer_type: AnswerType = AnswerType.TEXT,
        distractors: list[str] | None = None,
        fields: dict[str, str] | None = None,
        **values: str,
    ) -> None:
        """A chained question whose links are established in different storylines."""
        unknown = any(self.facts[f].value is None for f in chain)
        threads = {self.event_thread[self.proof[f]][0].key for f in chain if f in self.proof}
        if not unknown and len(threads) < 2:
            raise ValueError(f"{self.base}: multi-hop links must come from different storylines")
        skills: tuple[Skill, ...] = ("C_multi_hop",)
        if not current:
            skills += ("B_temporal", "D_correction")
        if unknown:
            skills += ("G_abstention",)
        self.ask(
            kind,
            chain,
            "abstention" if unknown else "multi_hop",
            Category.UNKNOWN if unknown else Category.MULTIHOP,
            cutoff or self.late(*[f for f in chain if f in self.proof]),
            answer_type=answer_type,
            current=current,
            skills=skills,
            temporal="historical" if not current else "current",
            unanswerable="chain_unknown" if unknown else None,
            anchors=[anchor],
            distractors=distractors,
            prop=prop,
            fields={**(fields or {}), **values},
        )

    def nicknamed(
        self,
        thread: Thread,
        coiner: int,
        target: int,
        nickname: str,
        stage: int,
        summary: str,
        fact: str,
        topic: str,
    ) -> str:
        """Ask about a person only through the nickname another character gave them."""
        nick = self.alias(
            thread, coiner, target, nickname, stage, summary, predicate=f"nickname_by_{coiner}"
        )
        self.ask(
            "alias_fact",
            [fact],
            "korean_context",
            Category.ALIAS,
            self.late(nick, fact),
            links=[self.proof[nick], self.proof[fact]],
            skills=("F_korean_context", "C_multi_hop"),
            anchors=[nickname],
            nick=f"‘{nickname}’",
            topic=topic,
        )
        return nick

    def rename(
        self,
        thread: Thread,
        caller: int,
        target: int,
        names: tuple[str, str],
        stages: tuple[int, int],
        summaries: tuple[str, str],
    ) -> tuple[str, str]:
        """A form of address that changes over time (e.g. 선배님 → 언니)."""
        predicate = f"called_by_{caller}"
        first = self.alias(
            thread, caller, target, names[0], stages[0], summaries[0], predicate=predicate
        )
        second = self.alias(
            thread,
            caller,
            target,
            names[1],
            stages[1],
            summaries[1],
            predicate=predicate,
            replaces=first,
        )
        v = {"a": self.spec.cast[caller].name, "b": self.spec.cast[target].name}
        self.ask(
            "alias_now",
            [second],
            "korean_context",
            Category.ALIAS,
            self.late(second),
            skills=("F_korean_context", "B_temporal"),
            anchors=[v["b"]],
            fields=v,
        )
        self.ask(
            "alias_first",
            [first],
            "korean_context",
            Category.ALIAS,
            self.late(second),
            current=False,
            skills=("F_korean_context", "B_temporal"),
            temporal="historical",
            anchors=[v["b"]],
            fields=v,
        )
        return first, second

    def speech(
        self,
        thread: Thread,
        a: int,
        b: int,
        before: str,
        after: str,
        stage: int,
        actor: int,
        summary: str,
        term: str,
    ) -> str:
        """Two characters renegotiate their speech level (존댓말 ↔ 반말)."""
        initial = Fact(
            id=f"{self.base}_{thread.key}_i_speech_{a}_{b}",
            subject=self.p(a),
            counterparty=self.p(b),
            predicate="relationship",
            value=before,
            known_by=[self.p(a), self.p(b)],
        )
        thread.initial.append(initial)
        self.facts[initial.id] = initial
        fid = self.event(
            thread,
            stage,
            f"speech_{a}_{b}",
            EventKind.RELATIONSHIP,
            actor,
            summary,
            [term],
            subject=self.p(a),
            counterparty=self.p(b),
            predicate="relationship",
            value=after,
            replaces=initial.id,
        )
        self.ask(
            "speech_now",
            [fid],
            "korean_context",
            Category.RELATIONSHIP,
            self.late(fid),
            skills=("F_korean_context", "B_temporal"),
            a=self.spec.cast[a].name,
            b=self.spec.cast[b].name,
            anchors=[term],
            variants=[term] if term != after else [],
        )
        return fid

    def prefer(
        self,
        thread: Thread,
        who: int,
        predicate: str,
        topic: str,
        values: tuple[str, str],
        stages: tuple[int, int],
        summaries: tuple[str, str],
        *,
        actors: tuple[int, int] | None = None,
    ) -> tuple[str, str]:
        subject = self.p(who)
        a0, a1 = actors or (who, who)
        first = self.trait(thread, subject, predicate, values[0], stages[0], a0, summaries[0])
        second = self.trait(
            thread,
            subject,
            predicate,
            values[1],
            stages[1],
            a1,
            summaries[1],
            kind=EventKind.DISCOVER,
            replaces=first,
        )
        v = {"who": self.spec.cast[who].name, "topic": topic}
        self.ask(
            "pref_now",
            [second],
            "temporal_correction",
            Category.TEMPORAL,
            self.late(second),
            skills=("B_temporal",),
            anchors=[topic],
            distractors=[values[0]],
            fields=v,
        )
        self.ask(
            "pref_before",
            [first],
            "temporal_correction",
            Category.TEMPORAL,
            self.late(second),
            current=False,
            skills=("B_temporal", "A_long_range"),
            temporal="historical",
            anchors=[topic],
            fields=v,
        )
        return first, second

    def recall(
        self,
        thread: Thread,
        subject: str,
        predicate: str,
        value: str,
        stage: int,
        actor: int,
        summary: str,
        topic: str,
        *,
        who: bool = False,
        term: str | None = None,
        category: Category = Category.FACT,
    ) -> str:
        """A fact established once early and asked at the end of the world."""
        if who:
            fid = self.trait(
                thread,
                subject,
                predicate,
                self.p(actor),
                stage,
                actor,
                summary,
                term=term or value,
                ref=True,
            )
            self.ask(
                "recall_who",
                [fid],
                "long_range",
                Category.ATTRIBUTION,
                self.late(fid),
                answer_type=AnswerType.ENTITY,
                skills=("A_long_range",),
                anchors=[topic],
                topic=topic,
                temporal="none",
            )
            return fid
        fid = self.trait(thread, subject, predicate, value, stage, actor, summary, term=term)
        self.ask(
            "recall",
            [fid],
            "long_range",
            category,
            self.late(fid),
            skills=("A_long_range",),
            anchors=[topic],
            topic=topic,
            temporal="none",
        )
        return fid

    def mystery(
        self, thread: Thread, name: str, subject: str, predicate: str, topic: str, rule: str
    ) -> str:
        fid = self.unknown(thread, name, subject, predicate, rule)
        self.ask(
            "unknown",
            [fid],
            "abstention",
            Category.UNKNOWN,
            self.late(),
            skills=("G_abstention",),
            temporal="none",
            unanswerable="unknown_in_world",
            anchors=[topic],
            topic=topic,
        )
        return fid

    def twin(
        self,
        thread: Thread,
        items: tuple[int, int],
        places: tuple[int, int],
        stage: int,
        actor: int,
    ) -> tuple[str, str]:
        """Two similarly named objects put away in different places in one exchange."""
        first = self.place(thread, items[0], places[0], stage, actor)
        second = self.place(thread, items[1], places[1], stage, actor)
        target, other = self.n(self.item(items[1])), self.n(self.item(items[0]))
        self.ask(
            "twin",
            [second],
            "long_range",
            Category.DISTRACTOR,
            self.late(second),
            answer_type=AnswerType.ENTITY,
            skills=("A_long_range", "H_distractor"),
            anchors=[target],
            distractors=[other, self.n(self.loc(places[0]))],
            item=target,
            other=other,
        )
        return first, second

    def known(
        self,
        fact: str,
        who: int,
        topic: str,
        *,
        answer_type: AnswerType = AnswerType.TEXT,
        cutoff: tuple[str, tuple[str, ...]] | None = None,
    ) -> None:
        """Ask what one character can know about a fact, answerable or not."""
        person = self.p(who)
        knows = person in self._knowers(fact)
        name = self.spec.cast[who].name
        if self.facts[fact].value == person:
            raise ValueError(f"{fact}: a character cannot be asked to identify themselves")
        links = None
        if knows and person not in self.facts[fact].known_by:
            links = [
                eid
                for eid, event in self.events.items()
                if event.shares == fact and person in event.audience
            ][:1]
        if knows:
            self.ask(
                "secret_who" if answer_type == AnswerType.ENTITY else "secret_value",
                [fact],
                "character_knowledge",
                Category.VISIBILITY,
                cutoff or self.late(fact),
                answer_type=answer_type,
                perspective=who,
                links=links,
                skills=("E_character_knowledge", "A_long_range"),
                who=name,
                topic=topic,
                anchors=[topic],
            )
        else:
            self.ask(
                "secret_unknown",
                [fact],
                "abstention",
                Category.VISIBILITY,
                cutoff or self.late(fact),
                answer_type=answer_type,
                perspective=who,
                skills=("E_character_knowledge", "G_abstention"),
                unanswerable="outside_perspective",
                who=name,
                topic=topic,
                anchors=[topic],
            )

    # automatic question selection ------------------------------------------------
    def label(self, predicate: str, text: str) -> None:
        self.labels[predicate] = text

    def _topic(self, fact: Fact) -> str:
        """Name a labelled fact, with the possessive particle only for people."""
        owner = self.n(fact.subject)
        joint = "의 " if fact.subject.startswith(f"{self.base}_p") else " "
        return f"{owner}{joint}{self.labels[fact.predicate]}"

    def _thread_of(self, fid: str) -> str | None:
        event = self.proof.get(fid)
        return self.event_thread[event][0].key if event else None

    def _superseded(self) -> set[str]:
        return {e.replaces for e in self.events.values() if e.replaces}

    def _knowers(self, fid: str) -> set[str]:
        fact = self.facts[fid]
        known = set(fact.known_by)
        for event in self.events.values():
            if event.shares == fid:
                known.update(event.audience)
        return known

    def _speakers(self) -> list[int]:
        return [i for i, person in enumerate(self.spec.cast) if person.speaks]

    def _answer_type(self, fact: Fact) -> AnswerType:
        if fact.entity_ref:
            return AnswerType.ENTITY
        if type(fact.value) is int:
            return AnswerType.INTEGER
        return AnswerType.TEXT

    def auto(
        self,
        *,
        multi_hop: int = 0,
        knowledge: int = 0,
        korean: int = 0,
        long_range: int = 0,
        abstention: int = 0,
        roles: int = 0,
    ) -> None:
        """Add questions chosen from every valid chain or boundary in the authored world.

        Candidates prefer facts that no question uses yet, so the same fact is not
        tested repeatedly. Every chain still replays through the world state.
        """
        rng = Random(f"{SEED}:{self.spec.key}:auto")
        superseded = self._superseded()
        written = [f for f in self.facts.values() if f.id in self.proof]
        labelled = [
            f
            for f in written
            if f.id not in superseded
            and f.value is not None
            and f.predicate in self.labels
            and not f.predicate.startswith(("nickname", "called_by"))
        ]

        def position(fact: Fact) -> float:
            thread, stage = self.event_thread[self.proof[fact.id]]
            low, high = thread.window
            return low + (high - low) * stage / thread.scenes

        early = sorted(
            (
                f
                for f in labelled
                if not f.entity_ref and self.used[f.id] == 0 and position(f) <= 0.6
            ),
            key=position,
        )
        for fact in early[:long_range]:
            self.ask(
                "fact_recall",
                [fact.id],
                "long_range",
                Category.FACT,
                self.late(fact.id),
                answer_type=self._answer_type(fact),
                skills=("A_long_range",),
                anchors=[self.n(fact.subject)],
                topic=self._topic(fact),
                temporal="none",
            )
        titled = [
            (i, fact)
            for i, person in enumerate(self.spec.cast)
            if person.title
            for fact in labelled
            if fact.subject == self.p(i) and not fact.entity_ref
        ]
        rng.shuffle(titled)
        titled.sort(key=lambda pair: self.used[pair[1].id])
        for i, fact in titled[:roles]:
            title = self.spec.cast[i].title
            assert title is not None
            self.ask(
                "role_fact",
                [fact.id],
                "korean_context",
                Category.REFERENCE,
                self.late(fact.id),
                answer_type=self._answer_type(fact),
                skills=("F_korean_context",),
                anchors=[title],
                title=title,
                topic=self.labels[fact.predicate],
            )
        by_subject: dict[str, list[Fact]] = {}
        for fact in written:
            by_subject.setdefault(fact.subject, []).append(fact)
        current = {f.id for f in written if f.id not in superseded}
        ref_kinds = {
            "stored_at": ("hop_code", "hop_code_first", "item"),
            "owner": ("hop_owner", "hop_owner_first", "item"),
            "holder": ("hop_owner", "hop_owner_first", "item"),
            "in_charge": ("hop_lead", "hop_lead_first", "task"),
            "venue": ("hop_venue", "hop_venue_first", "task"),
        }
        hops: list[tuple[str, list[str], bool]] = []
        for first in written:
            if not first.entity_ref or first.predicate not in ref_kinds:
                continue
            for second in by_subject.get(str(first.value), []):
                if second.id in superseded or self._thread_of(second.id) == self._thread_of(
                    first.id
                ):
                    continue
                if second.predicate in self.labels and not second.entity_ref:
                    hops.append((first.predicate, [first.id, second.id], first.id in current))
                if second.entity_ref and second.predicate in {
                    "keeper",
                    "manager",
                    "room_user",
                    "editor",
                }:
                    for third in by_subject.get(str(second.value), []):
                        if (
                            third.id not in superseded
                            and not third.entity_ref
                            and third.predicate in self.labels
                            and first.id in current
                            and first.predicate == "stored_at"
                        ):
                            hops.append(("keeper", [first.id, second.id, third.id], True))
        asked_chains = {tuple(p.facts) for p in self.pending}
        rng.shuffle(hops)
        hops.sort(key=lambda h: sum(self.used[f] for f in h[1]))
        added = 0
        for predicate, chain, is_current in hops:
            if added >= multi_hop:
                break
            if tuple(chain) in asked_chains:
                continue
            first = self.facts[chain[0]]
            final = self.facts[chain[-1]]
            if predicate == "keeper":
                kind, key = "hop_keeper", "item"
            else:
                now_kind, then_kind, key = ref_kinds[predicate]
                kind = now_kind if is_current else then_kind
            subject = self.n(first.subject)
            self.hop(
                kind,
                chain,
                prop=self.labels[final.predicate],
                anchor=subject,
                current=is_current,
                answer_type=self._answer_type(final),
                fields={key: subject},
            )
            asked_chains.add(tuple(chain))
            added += 1
        speakers = self._speakers()
        cand = [
            f
            for f in written
            if f.id in current
            and f.value is not None
            and f.predicate in self.labels
            and not f.predicate.startswith(("nickname", "called_by"))
        ]
        rng.shuffle(cand)
        cand.sort(key=lambda f: self.used[f.id])
        added_k = added_a = 0
        for fact in cand:
            if added_k >= knowledge and added_a >= abstention:
                break
            knowers = self._knowers(fact.id)
            if len(speakers) < 3:
                break
            inside = [i for i in speakers if self.p(i) in knowers and self.p(i) != fact.value]
            outside = [i for i in speakers if self.p(i) not in knowers and self.p(i) != fact.value]
            topic = self._topic(fact)
            if inside and outside and added_k < knowledge:
                self.known(fact.id, rng.choice(inside), topic, answer_type=self._answer_type(fact))
                added_k += 1
            if outside and added_a < abstention:
                self.known(fact.id, rng.choice(outside), topic, answer_type=self._answer_type(fact))
                added_a += 1
        nicknames = [f for f in written if f.predicate.startswith("nickname_by_")]
        pairs = [
            (nick, trait)
            for nick in nicknames
            for trait in by_subject.get(nick.subject, [])
            if trait.id in current
            and not trait.entity_ref
            and trait.predicate in self.labels
            and self._thread_of(trait.id) != self._thread_of(nick.id)
        ]
        asked_alias = {
            (p.links[0] if p.links else "", p.facts[0])
            for p in self.pending
            if p.kind == "alias_fact"
        }
        rng.shuffle(pairs)
        pairs.sort(key=lambda pair: self.used[pair[1].id])
        added = 0
        for nick, trait in pairs:
            if added >= korean:
                break
            if (self.proof[nick.id], trait.id) in asked_alias:
                continue
            self.ask(
                "alias_fact",
                [trait.id],
                "korean_context",
                Category.ALIAS,
                self.late(nick.id, trait.id),
                links=[self.proof[nick.id], self.proof[trait.id]],
                skills=("F_korean_context", "C_multi_hop"),
                anchors=[str(nick.value)],
                nick=f"‘{nick.value}’",
                topic=self.labels[trait.predicate],
            )
            asked_alias.add((self.proof[nick.id], trait.id))
            added += 1

    def build(self) -> V02World:
        return finalize(self)


def itertools_pairwise(values: tuple[int, ...]) -> list[tuple[int, int]]:
    return list(itertools.pairwise(values))


# ---------------------------------------------------------------------------
# Finalization


def scene_lengths(
    rng: Random, count: int, total: int, bounds: tuple[int, int], heavy: list[bool]
) -> list[int]:
    low, high = bounds
    lengths = [
        min(high, max(low, int(rng.triangular(low, high, (low + high) / 2 + (6 if h else -2)))))
        for h in heavy
    ]
    # Exact total within the global and world bounds; widen to the global bounds if needed.
    for limit_low, limit_high in ((low, high), (MIN_SCENE, MAX_SCENE)):
        guard = 0
        while sum(lengths) != total and guard < 100_000:
            guard += 1
            index = rng.randrange(count)
            if sum(lengths) < total and lengths[index] < limit_high:
                lengths[index] += 1
            elif sum(lengths) > total and lengths[index] > limit_low:
                lengths[index] -= 1
        if sum(lengths) == total:
            return lengths
    raise ValueError("cannot meet the exact message total within scene bounds")


def finalize(story: Story) -> V02World:
    spec = story.spec
    rng = Random(f"{SEED}:{spec.key}:layout")
    total_scenes = sum(t.scenes for t in story.threads)
    heavy = [bool(t.events.get(s)) for t in story.threads for s in range(t.scenes)]
    lengths = scene_lengths(rng, total_scenes, spec.messages, spec.lengths, heavy)
    stamps: dict[tuple[str, int], datetime] = {}
    used: set[datetime] = set()
    low_hour, high_hour = spec.hours
    for t_index, thread in enumerate(story.threads):
        start = spec.span_days * thread.window[0]
        end = spec.span_days * thread.window[1]
        step = (end - start) / max(1, thread.scenes)
        for stage in range(thread.scenes):
            day = start + step * stage + rng.uniform(0.05, 0.85) * step
            stamp = spec.start + timedelta(days=int(day))
            stamp = stamp.replace(
                hour=rng.randint(low_hour, high_hour), minute=(7 * t_index + 3 * stage) % 60
            )
            if stage:
                stamp = max(stamp, stamps[thread.key, stage - 1] + timedelta(hours=3))
            while stamp in used or any(abs((stamp - u).total_seconds()) < 120 for u in used):
                stamp += timedelta(minutes=3)
            used.add(stamp)
            stamps[thread.key, stage] = stamp
    scenes_by_thread: dict[str, list[Scene]] = {}
    cursor = 0
    for thread in story.threads:
        scenes = []
        for stage in range(thread.scenes):
            participants = thread.present(stage)
            absent = [p for p in thread.cast if p not in participants]
            events = thread.events.get(stage, [])
            direction = [
                f"매체: {rng.choice(spec.media) if len(participants) > 2 else rng.choice(spec.media[-2:])}."
            ]
            if absent:
                direction.append(
                    "이번 장면에 없는 사람: "
                    + ", ".join(story.n(p) for p in absent)
                    + ". 이들은 이 장면 내용을 듣지 못한다."
                )
            direction.append(f"곁가지 이야기: {rng.choice(spec.smalltalk)}")
            for event in events:
                direction.append(f"{event.id} 드러내는 방식: {rng.choice(REVEAL_STYLES)}")
            if not events:
                direction.append(
                    "이번 장면에는 새로 정해지는 사실이 없다. 이미 정해진 사항을 일부러 다시 정리하거나 반복하지 않는다."
                )
            direction.extend(thread.notes.get(stage, []))
            direction.extend(thread.rules)
            scenes.append(
                Scene(
                    id=f"{story.base}_{thread.key}_s{stage}",
                    timestamp=stamps[thread.key, stage],
                    participants=participants,
                    target_messages=lengths[cursor],
                    complexity="complex" if len(events) >= 1 else "ordinary",
                    directions=" ".join(direction),
                    events=events,
                )
            )
            cursor += 1
        scenes_by_thread[thread.key] = scenes
    all_scenes = sorted(
        (s for ss in scenes_by_thread.values() for s in ss), key=lambda s: s.timestamp
    )
    order = {s.id: i for i, s in enumerate(all_scenes)}
    event_scene = {e.id: s.id for s in all_scenes for e in s.events}
    fact_scene = {
        (e.writes.id if e.writes else e.shares): s.id
        for s in all_scenes
        for e in s.events
        if e.writes
    }

    def scene_of(ref: str) -> int:
        if ref in event_scene:
            return order[event_scene[ref]]
        return order[fact_scene[ref]]

    def resolve(cutoff: tuple[str, tuple[str, ...]], qrng: Random) -> str:
        mode, refs = cutoff
        if mode == "late":
            return all_scenes[-1].id
        if mode == "soon":
            return all_scenes[max(scene_of(r) for r in refs)].id
        if mode == "mid":
            first = max(scene_of(r) for r in refs)
            return all_scenes[(first + len(all_scenes) - 1) // 2].id
        if mode == "between":
            after, before = (scene_of(r) for r in refs)
            if before <= after:
                raise ValueError(f"{spec.key}: empty interval for {refs}")
            return all_scenes[qrng.randint(after, before - 1)].id
        if mode == "prior":
            at = scene_of(refs[0])
            if at == 0:
                raise ValueError(f"{spec.key}: no scene before {refs}")
            return all_scenes[qrng.randint(max(0, at - 4), at - 1)].id
        raise ValueError(mode)

    questions: list[QuestionSpec] = []
    meta: dict[str, QuestionMeta] = {}
    qrng = Random(f"{SEED}:{spec.key}:questions")
    for number, pending in enumerate(story.pending, 1):
        text = phrase(pending.kind, pending.values, spec.split, qrng, spec.phrasing)
        qid = f"{story.base}_q{number:03d}_{pending.kind}"
        evidence = (
            []
            if pending.unanswerable
            else list(pending.links)
            if pending.links
            else [story.proof[f] for f in pending.facts]
        )
        questions.append(
            QuestionSpec(
                id=qid,
                scene_id=resolve(pending.cutoff, qrng),
                text=text,
                perspective=pending.perspective,
                category=pending.category,
                difficulty="hard"
                if pending.bucket in ("multi_hop", "abstention", "character_knowledge")
                or len(pending.facts) > 1
                else "medium",
                answer_type=pending.answer_type,
                operation=pending.operation,
                facts=pending.facts,
                current=pending.current,
                evidence_events=evidence,
                variants=pending.variants,
            )
        )
        replaced = sum(
            1
            for f in pending.facts
            for s in all_scenes
            for e in s.events
            if e.replaces
            and story.facts.get(f)
            and e.writes
            and e.writes.slot == story.facts[f].slot
        )
        skills = list(dict.fromkeys(pending.skills))
        meta[qid] = QuestionMeta(
            question_id=qid,
            bucket=pending.bucket,
            skills=skills,
            kind=pending.kind,
            temporal_dependency=pending.temporal,
            planned_hops=len(pending.facts),
            planned_evidence_events=len(evidence),
            corrections_in_chain=replaced,
            perspective_bound=pending.perspective is not None,
            distractor_entities=pending.distractors,
            anchor_names=pending.anchors,
            unanswerable_reason=pending.unanswerable,
        )
    entities = story.entities
    premise = spec.premise
    whole = Blueprint(
        scenario_id=story.base,
        world_id=f"{story.base}_world",
        split=spec.split,
        genre=spec.genre,
        specification_version=SPECIFICATION,
        premise=premise,
        entities=entities,
        initial_facts=[f for t in story.threads for f in t.initial],
        scenes=all_scenes,
        questions=questions,
        ambience=list(spec.ambience),
    )
    world = make_plan(whole)
    check_answers(world, meta)
    threads = [
        make_plan(
            Blueprint(
                scenario_id=story.base,
                world_id=f"{story.base}_world",
                split=spec.split,
                genre=spec.genre,
                specification_version=SPECIFICATION,
                premise=premise,
                entities=entities,
                initial_facts=thread.initial,
                scenes=scenes_by_thread[thread.key],
                questions=[],
                ambience=list(spec.ambience),
            )
        )
        for thread in story.threads
    ]
    return V02World(spec=spec, plan=world, threads=threads, meta=meta)


def make_plan(blueprint: Blueprint) -> Plan:
    base = {
        "blueprint": blueprint.model_dump(mode="json"),
        "seed": SEED,
        "ambience_by_scene": choose_ambience(blueprint, SEED),
    }
    return Plan.model_validate({**base, "fingerprint": digest(base)})


def check_answers(world: Plan, meta: dict[str, QuestionMeta]) -> None:
    blueprint = world.blueprint
    states = timeline(blueprint)
    entities = {e.id: e for e in blueprint.entities}
    for question in blueprint.questions:
        answer = answer_at(question, states[question.scene_id], entities)
        planned = meta[question.id]
        if (answer is None) != (planned.bucket == "abstention"):
            raise ValueError(
                f"{question.id}: planned bucket {planned.bucket} but replayed answer {answer!r}"
            )
        if answer is not None and isinstance(answer, str) and answer in question.text:
            raise ValueError(f"{question.id}: the question text states its own answer")


def bucket_counts(worlds: list[V02World]) -> Counter[str]:
    return Counter(m.bucket for w in worlds for m in w.meta.values())
