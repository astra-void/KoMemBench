"""Versioned KoMemBench v0.1 world and question plan."""

# These local builders run solely within their current thread iteration.
# ruff: noqa: B023

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from random import Random

from komembench.io import digest
from komembench.models import AnswerType, Category, Genre, Split
from komembench.planning.world import (
    Blueprint,
    Entity,
    Event,
    EventKind,
    Fact,
    Plan,
    QuestionSpec,
    Scene,
    choose_ambience,
)

WAVES = 5
THREADS = 6
TARGET_MESSAGES = 10_000
TARGET_QUESTIONS = 200
NEW_SONNET_MESSAGES = 3_820


@dataclass(frozen=True)
class World:
    key: str
    title: str
    premise: str
    genre: Genre
    names: tuple[str, str, str]
    profiles: tuple[str, str, str]
    objects: tuple[str, str, str, str, str, str]
    places: tuple[str, str, str]
    labels: tuple[str, str, str, str]
    measurement: int
    messages: int


WORLDS = (
    World(
        "market",
        "달고개 장날",
        "재개장하는 달고개 공설시장에서 상인 셋이 공동 작업대와 물품을 정리한다.",
        Genre.WORKPLACE,
        ("소담", "기택", "은비"),
        (
            "반찬 가게를 맡아 결정이 빠르다. 기택에게는 존댓말을 쓰고 은비에게는 편하게 말한다.",
            "시장 설비를 오래 수리했다. 짧은 농담 뒤에는 확인할 항목을 꼭 짚는다.",
            "이번 달에 합류한 빵집 직원. 일을 배울 때 한 번 더 확인하고 친해지면 말이 빨라진다.",
        ),
        ("접이식 계산대", "빵집 저울", "장바구니 수레", "원산지 게시판", "천막 끈", "수리 공구함"),
        ("남쪽 적재실", "연두색 창고", "우물 옆 작업대"),
        ("바퀴부터", "아침 장부", "매듭 선생", "달 모양 표찰"),
        87,
        1000,
    ),
    World(
        "dorm",
        "기숙사 영화밤",
        "산등성이 예술고 기숙사에서 학생들이 작은 영화 상영회를 준비한다.",
        Genre.SCHOOL,
        ("여울", "민재", "선오"),
        (
            "2학년 방송부. 같은 학년 민재와는 반말을 쓴다. 준비물을 잘게 쪼개 확인한다.",
            "옆방 동급생. 말수가 적고 친구가 부탁하면 먼저 손을 움직인다.",
            "방송부 3학년. 후배에게 부드러운 반말을 쓰며 질문을 재촉하지 않는다.",
        ),
        (
            "검은 스피커 받침",
            "초소형 영사기",
            "상영표 상자",
            "자막 노트",
            "케이블 타이",
            "렌즈 파우치",
        ),
        ("급식동 옆 창고", "별관 소강당", "경비실 앞 벤치"),
        ("불부터 끄기", "자막 마지막 줄", "선 정리왕", "보라 깃발"),
        136,
        1100,
    ),
    World(
        "family",
        "솔재의 빈집",
        "솔재에 모인 사촌들과 이모가 할머니 댁을 주말 모임에 쓸 수 있게 정리한다.",
        Genre.FAMILY,
        ("지현", "도윤", "인숙"),
        (
            "큰사촌. 도윤에게 반말을 쓰고 인숙 이모에게는 존댓말을 쓴다.",
            "작은사촌. 낡은 물건을 쉽게 버리지 못하고 가끔 이모 말투를 따라 한다.",
            "두 사람의 이모. 구체적으로 부탁하고 상대가 힘들면 말을 부드럽게 고친다.",
        ),
        ("툇마루 신발장", "할머니 손전등", "이불 보관함", "찬장 목록", "잼 병 뚜껑", "아궁이 집게"),
        ("대문 옆 다락", "뒷마당 헛간", "우물가 긴 의자"),
        ("밑칸 비우기", "찬장 셋째 칸", "뚜껑 의원", "흰 매실 그림"),
        73,
        1150,
    ),
    World(
        "trail",
        "윤슬 산책모임",
        "주말 산책 모임 친구들이 동네 걷기 코스를 정비하고 소규모 안내 책자를 만든다.",
        Genre.FRIENDSHIP,
        ("나겸", "해솔", "우리"),
        (
            "친구들 사이에서 일정을 챙긴다. 급할수록 부탁을 짧게 한다.",
            "오랜 친구. 어른을 만날 때만 존댓말을 쓰고 평소엔 말끝을 낮춘다.",
            "최근에 합류했다. 친근한 해요체를 쓰다가 동의한 뒤에는 편하게 말한다.",
        ),
        (
            "비탈길 표지판",
            "접이식 쌍안경",
            "산책 지도통",
            "경사 기록판",
            "스티커 묶음",
            "휴대용 나침반",
        ),
        ("상수리 쉼터", "약수터 보관대", "돌다리 초입"),
        ("비 오면 접기", "오르막 먼저", "딱지 반장", "세잎풀 도장"),
        142,
        1200,
    ),
    World(
        "archive",
        "해묵은 편지함",
        "동네 구술 기록실 세 사람이 수장고에서 잘못 분류된 편지와 장부를 추적한다.",
        Genre.MYSTERY,
        ("정원", "희준", "다래"),
        (
            "기록실 책임자. 둘에게 존댓말을 쓰고 성급한 단정을 피한다.",
            "자원 보존가. 물건의 흠집과 위치를 빠르게 구분하며 해요체를 유지한다.",
            "자료 기증자의 조카. 질문을 먼저 던지고 누가 사실을 알았는지 확인한다.",
        ),
        ("목제 편지 선반", "확대경", "서류 장부 상자", "기증 목록", "종이 파일 탭", "봉인 인주"),
        ("안뜰 철제 선반", "두 번째 수장고", "채광실 긴 탁자"),
        ("봉인 먼저", "잉크 번짐 표시", "탭 수선공", "반달 봉인"),
        94,
        1250,
    ),
    World(
        "rescue",
        "비늘섬 등대조",
        "등대 관리 시뮬레이션에서 세 참가자가 보급과 기록 업무를 역할극으로 진행한다.",
        Genre.ROLEPLAY,
        ("아람", "도겸", "미소"),
        (
            "보급관 역할. 동료를 역할명과 이름으로 섞어 부른다. 역할 밖에서는 편한 해요체다.",
            "등대지기 역할. 상황극에서도 안전과 장비 상태는 차분히 확인한다.",
            "기록원 역할. 소품을 움직일 때 대사로 알려 주며 상황극 농담을 즐긴다.",
        ),
        (
            "모형 선착장 난간",
            "유리 신호등",
            "보급 상자",
            "교대 일지",
            "매듭 연습줄",
            "황동 열쇠꾸러미",
        ),
        ("북쪽 물자칸", "푸른 문 보급실", "등탑 계단참"),
        ("점등 전에 접기", "두 번째 교대", "밧줄 장군", "물결 번호표"),
        158,
        1275,
    ),
    World(
        "kitchen",
        "서녘 공동부엌",
        "공동부엌 운영진 셋이 정기 식사 모임과 음식 나눔 준비를 한다.",
        Genre.WORKPLACE,
        ("하진", "명우", "채록"),
        (
            "조리 담당. 익숙한 명우에게는 반말, 신입 채록에게는 해요체를 쓴다.",
            "봉사팀 물품 담당. 의견이 엇갈리면 수첩을 꺼내 구체적으로 묻는다.",
            "신입 운영진. 말수가 적고 존댓말을 쓰며 필요한 수치를 먼저 메모한다.",
        ),
        (
            "보온통 받침대",
            "씨앗 분쇄기",
            "나눔 식기 상자",
            "교대 명단",
            "종이컵 홀더",
            "알레르기 표지함",
        ),
        ("꽃담 보관실", "동백 준비실", "세척대 옆 통로"),
        ("손잡이 안쪽", "저녁 당번 표시", "컵 설계자", "국자 그림"),
        116,
        1325,
    ),
    World(
        "garden",
        "칠월 옥상밭",
        "오래된 아파트 옥상 텃밭에서 세 이웃이 작물을 나누고 폭염 대비를 한다.",
        Genre.FRIENDSHIP,
        ("예린", "준모", "청아"),
        (
            "옥상밭 일을 처음 시작했다. 준모에게는 반말을 쓰고 청아에게는 마지막까지 존댓말을 쓴다.",
            "옆동 친구. 말은 툭툭 하지만 부탁에 빠르게 반응하고 실수를 인정한다.",
            "아래층 이웃. 셋 중 가장 경험이 많고 조용히 근거를 설명한다.",
        ),
        (
            "빗물통 받침",
            "아날로그 온도계",
            "모종 운반함",
            "물주기 달력",
            "햇빛 가리개 끈",
            "채종 봉투",
        ),
        ("북서쪽 모종칸", "옥상 문 옆 선반", "벽돌 화분대"),
        ("해 질 때 본다", "물 덜 주는 날", "그늘 기사", "갈색 잎 그림"),
        102,
        1400,
    ),
)

STAGE_CUES = (
    (
        "비닐 포장이 안 벗겨짐",
        "손을 씻을 곳을 물어봄",
        "접힌 종이를 펴다가 모서리가 찢어짐",
        "햇빛이 움직여 자리를 바꿈",
        "가져온 병을 열기 힘듦",
        "찾으려던 펜이 주머니에 있음",
    ),
    (
        "뒤집힌 장갑을 발견함",
        "잠깐 쉬자며 의자를 움직임",
        "목이 말라 물을 권함",
        "잠깐 들어온 바람에 종이가 날림",
        "가벼운 착각을 금방 정정함",
        "낡은 손잡이를 잡아 봄",
    ),
    (
        "구겨진 봉투를 새것으로 바꿈",
        "손이 모자라 잠시 잡아 달라고 함",
        "먼저 할 일을 둘로 나눔",
        "처음 들은 소식을 누가 들었는지 확인함",
        "늘 있던 물건이 다른 쪽에 있음",
        "충전이 끝났는지 물어봄",
    ),
    (
        "뒤늦게 지난 약속을 떠올림",
        "잠깐 닫아 둔 문을 다시 열어 줌",
        "바쁜 이유를 짧게 설명함",
        "점심을 어디서 먹을지 가볍게 의논함",
        "가져갈 물건을 나눠 챙김",
        "늘 보던 표식을 다시 발견함",
    ),
    (
        "정리하다 이전 대화 중 한 가지를 자연스럽게 떠올림",
        "뒤로 물러나 놓인 물건을 확인함",
        "끝난 일을 다시 반복하지 않기로 함",
        "일정이 밀리지 않도록 서로 한번 확인함",
        "은근한 농담으로 마무리함",
        "다음에 모일 장소를 약속함",
    ),
)


def make_plan(blueprint: Blueprint) -> Plan:
    base = {
        "blueprint": blueprint.model_dump(mode="json"),
        "seed": 42,
        "ambience_by_scene": choose_ambience(blueprint, 42),
    }
    return Plan.model_validate({**base, "fingerprint": digest(base)})


def build_story(world: World, number: int) -> tuple[Plan, list[Plan]]:
    base = f"v01_{world.key}"
    people = [f"{base}_p{i}" for i in range(3)]
    a, b, c = people
    entities = [
        Entity(id=identity, name=name, kind="person", profile=profile)
        for identity, name, profile in zip(people, world.names, world.profiles, strict=True)
    ]
    locations = [f"{base}_loc{i}" for i in range(3)]
    entities += [
        Entity(id=identity, name=name, kind="location", profile="실제 작업 동선에 포함되는 장소.")
        for identity, name in zip(locations, world.places, strict=True)
    ]
    lengths = [world.messages // (WAVES * THREADS)] * (WAVES * THREADS)
    for i in range(world.messages % len(lengths)):
        lengths[i] += 1
    # Preserve total and provide shorter and longer scenes within each world.
    for i in range(0, len(lengths), 2):
        lengths[i] -= min(5, 50 - lengths[i + 1])
        lengths[i + 1] += min(5, 50 - lengths[i + 1])
    rng = Random(f"{base}:lengths")
    rng.shuffle(lengths)
    split = Split.DEV if number in (0, 1) else Split.TEST
    threads = []
    all_scenes = []
    all_questions = []
    all_initial = []
    start = datetime(2026, 3, 2 + number, 10, tzinfo=timezone(timedelta(hours=9)))

    for lane, obj in enumerate(world.objects):
        tag = f"{base}_{lane}"
        subject = f"{tag}_item"
        obj_entity = Entity(
            id=subject, kind="object", name=obj, profile="이 이야기에서 계속 다루는 물건."
        )
        scenes: list[Scene] = []
        scheduled: dict[int, list[Event]] = {}
        questions: list[QuestionSpec] = []
        initial: list[Fact] = []
        proof: dict[str, str] = {}

        def event(
            stage: int,
            name: str,
            kind: EventKind,
            actor: str,
            summary: str,
            terms: list[str],
            *,
            value: str | int | None = None,
            predicate: str = "",
            item: str = subject,
            ref: bool = False,
            recipients: list[str] = people,
            replaces: str | None = None,
            shares: str | None = None,
            counterparty: str | None = None,
        ) -> str:
            eid, fid = f"{tag}_e_{name}", f"{tag}_f_{name}"
            fact = (
                None
                if shares
                else Fact(
                    id=fid,
                    subject=item,
                    predicate=predicate,
                    value=value,
                    entity_ref=ref,
                    counterparty=counterparty,
                    known_by=recipients,
                )
            )
            dependency = shares or replaces
            scheduled.setdefault(stage, []).append(
                Event(
                    id=eid,
                    kind=kind,
                    summary=summary,
                    actor=actor,
                    audience=recipients,
                    writes=fact,
                    shares=shares,
                    replaces=replaces,
                    evidence_terms=terms,
                    depends_on=[proof[dependency]] if dependency else [],
                )
            )
            proof[shares or fid] = eid
            return shares or fid

        def ask(
            stage: int,
            name: str,
            text: str,
            facts: list[str],
            *,
            category: Category = Category.FACT,
            answer_type: AnswerType = AnswerType.TEXT,
            perspective: str | None = None,
            unknown: bool = False,
            current: bool = True,
            links: list[str] | None = None,
        ) -> None:
            questions.append(
                QuestionSpec(
                    id=f"{tag}_q_{name}",
                    scene_id=f"{tag}_s{stage}",
                    text=text,
                    perspective=perspective,
                    category=category,
                    answer_type=answer_type,
                    difficulty="hard" if unknown or len(facts) > 1 else "medium",
                    operation="follow" if len(facts) > 1 else "value",
                    facts=facts,
                    current=current,
                    evidence_events=[] if unknown else links or [proof[fid] for fid in facts],
                )
            )

        an, bn, cn = world.names
        p0, p1, p2 = world.places
        instructions = ""
        if lane == 0:
            size = f"{world.measurement}cm"
            fid = event(
                0,
                "measure",
                EventKind.DISCOVER,
                a,
                f"{an}가 {obj}의 확인된 유효 폭 {size}를 {bn}에게만 알려 준다.",
                [obj, size],
                value=world.measurement,
                predicate="usable_width_cm",
                recipients=[a, b],
            )
            discovered = proof[fid]
            event(
                2,
                "reveal",
                EventKind.DISCLOSURE,
                b,
                f"{bn}가 {an}에게서 들은 {obj}의 유효 폭 {size}를 {cn}도 듣게 처음 전달한다.",
                [obj, size],
                shares=fid,
            )
            marker = event(
                4,
                "rule",
                EventKind.PROMISE,
                a,
                f"{an}가 {obj}를 정리할 때 ‘{world.labels[0]}’라는 약속을 확정한다.",
                [world.labels[0]],
                value=world.labels[0],
                predicate="handling_rule",
            )
            instructions = f"첫 측정값을 알리는 대화는 반드시 둘만 듣는다. {cn}은 공개 장면 전에는 그 값을 보거나 듣거나 짐작하지 못한다."
            ask(
                1,
                "private",
                f"{obj} 폭을 따로 전해 들은 {bn}가 적어 둘 수치는 몇 cm인가?",
                [fid],
                perspective=b,
                category=Category.VISIBILITY,
                answer_type=AnswerType.INTEGER,
                links=[discovered],
            )
            ask(
                1,
                "hidden",
                f"{cn}가 첫 점검 뒤에 {obj}의 유효 폭을 물으면, 그때 들은 정보만으로 정확한 값을 답할 수 있는가? 가능하면 값을 쓰시오.",
                [fid],
                perspective=c,
                category=Category.VISIBILITY,
                answer_type=AnswerType.INTEGER,
                unknown=True,
            )
            ask(
                3,
                "public",
                f"이제 {cn}도 함께 들었다. {bn}가 알려 준 {obj} 폭의 수치는 얼마였나?",
                [fid],
                perspective=c,
                category=Category.ATTRIBUTION,
                answer_type=AnswerType.INTEGER,
            )
            ask(4, "rule", f"마지막에 {an}가 정한 {obj} 정리 약속의 이름은 무엇인가?", [marker])
        elif lane == 1:
            owner = event(
                0,
                "owner",
                EventKind.INTRODUCE,
                b,
                f"{bn}가 {obj}는 자신이 개인적으로 소유한다고 밝힌다.",
                [obj],
                value=b,
                predicate="owner",
                ref=True,
            )
            memo = event(
                1,
                "note",
                EventKind.INTRODUCE,
                a,
                f"{an}가 {obj} 점검 메모를 ‘{world.labels[1]}’로 제목 붙인다.",
                [world.labels[1]],
                value=world.labels[1],
                predicate="memo_title",
            )
            successor = event(
                2,
                "gift",
                EventKind.TRANSFER,
                b,
                f"{bn}가 {obj}를 {cn}에게 아예 선물하며 돌려줄 필요가 없다고 말한다.",
                [obj, cn, "선물"],
                value=c,
                predicate="owner",
                ref=True,
                replaces=owner,
            )
            storage = event(
                4,
                "storage",
                EventKind.INTRODUCE,
                c,
                f"새 주인 {cn}가 {obj}를 {p2}에 보관한다고 확정한다.",
                [obj, p2],
                value=locations[2],
                predicate="stored_at",
                ref=True,
            )
            instructions = "선물은 영구적인 양도다. 대여, 잠깐 쓰기, 반환 약속으로 바꾸지 않는다."
            ask(
                0,
                "old",
                f"{obj}가 처음 등장했을 때 자기 것이라고 밝힌 사람은?",
                [owner],
                category=Category.TEMPORAL,
                answer_type=AnswerType.ENTITY,
            )
            ask(
                4,
                "new",
                f"빌려주는 이야기가 끝난 뒤, 이제 {obj}는 누구의 소유인가?",
                [successor],
                category=Category.OMISSION,
                answer_type=AnswerType.ENTITY,
            )
            ask(
                4,
                "where",
                f"{cn}가 {obj}를 두겠다고 한 장소를 찾아 적으시오.",
                [storage],
                category=Category.REFERENCE,
                answer_type=AnswerType.ENTITY,
            )
            ask(3, "memo", f"{obj}를 챙길 때 {an}가 붙인 점검 메모 제목을 기억해 보시오.", [memo])
        elif lane == 2:
            old = event(
                0,
                "old",
                EventKind.INTRODUCE,
                a,
                f"{an}가 {obj}의 보관 장소를 {p0}로 처음 공지한다.",
                [obj, p0],
                value=locations[0],
                predicate="stored_at",
                ref=True,
            )
            new = event(
                2,
                "new",
                EventKind.CORRECTION,
                a,
                f"{an}가 {obj}의 옛 장소 {p0}를 취소하고 {p1}로 올바르게 고친다.",
                [obj, p0, p1],
                value=locations[1],
                predicate="stored_at",
                ref=True,
                replaces=old,
            )
            feature = event(
                4,
                "feature",
                EventKind.INTRODUCE,
                b,
                f"{bn}가 {p1} 안에 ‘{world.labels[3]}’이 있다는 단서를 알려 준다.",
                [p1, world.labels[3]],
                value=world.labels[3],
                predicate="marker",
                item=locations[1],
            )
            unknown = f"{tag}_unknown"
            initial.append(
                Fact(id=unknown, subject=subject, predicate="original_maker", value=None)
            )
            instructions = f"장소를 바꾸는 발화는 현재 결정이다. {obj}의 처음 제작자는 누구도 알지 못하며 이름을 새로 정하지 않는다."
            ask(
                1,
                "old",
                f"정정 소식을 듣기 전의 공지에 따르면 {obj}는 어디로 가야 했나?",
                [old],
                category=Category.TEMPORAL,
                answer_type=AnswerType.ENTITY,
            )
            ask(
                3,
                "new",
                f"{an}의 새 공지를 따르면 {obj}를 다시 찾으러 어디로 가면 되나?",
                [new],
                category=Category.CORRECTION,
                answer_type=AnswerType.ENTITY,
                perspective=c,
            )
            ask(
                4,
                "marker",
                f"{obj}의 바뀐 보관 장소에 가면 어떤 표시를 찾을 수 있나?",
                [new, feature],
                category=Category.MULTIHOP,
            )
            ask(
                4,
                "maker",
                f"이 대화만으로 {obj}를 맨 처음 만든 사람을 알아낼 수 있는가? 알면 이름을 쓰시오.",
                [unknown],
                category=Category.UNKNOWN,
                answer_type=AnswerType.ENTITY,
                unknown=True,
            )
        elif lane == 3:
            role_early = f"{obj} 공동 담당"
            role_late = f"{obj} 교대 담당"
            early = event(
                0,
                "joint",
                EventKind.RELATIONSHIP,
                a,
                f"{an}와 {bn}가 ‘{role_early}’으로 함께 일하기로 확정한다.",
                [obj, bn, "공동 담당"],
                item=a,
                counterparty=b,
                value=role_early,
                predicate="relationship",
            )
            deadline = event(
                1,
                "deadline",
                EventKind.PROMISE,
                c,
                f"{cn}가 {obj}의 작성분을 ‘일요일 저녁’까지 보내기로 약속한다.",
                [obj, "일요일 저녁"],
                value="일요일 저녁",
                predicate="due",
            )
            late = event(
                2,
                "rotation",
                EventKind.RELATIONSHIP,
                b,
                f"{bn}와 {an}가 공동 담당을 그만하고 ‘{role_late}’으로 하나씩 맡기로 확정한다.",
                [obj, an, "교대 담당"],
                item=a,
                counterparty=b,
                value=role_late,
                predicate="relationship",
                replaces=early,
            )
            end = event(
                4,
                "archive",
                EventKind.INTRODUCE,
                a,
                f"{an}가 {obj}의 마지막 사본을 {p0}에 남겨 두겠다고 확정한다.",
                [obj, p0],
                value=locations[0],
                predicate="archive_at",
                ref=True,
            )
            instructions = "공동 담당에서 교대 담당으로 바뀌는 관계를 명확히 말하되, 둘 사이의 개인적 관계는 함부로 단정하지 않는다."
            ask(
                0,
                "joint",
                f"처음 {an}과 {bn}가 {obj} 일을 어떤 담당 방식으로 시작했나?",
                [early],
                category=Category.RELATIONSHIP,
            )
            ask(
                3,
                "changed",
                f"짝을 해체한 뒤 {an}과 {bn} 사이에 {obj} 담당은 어떻게 나뉘나?",
                [late],
                category=Category.RELATIONSHIP,
                perspective=b,
            )
            ask(
                3,
                "deadline",
                f"{cn}가 앞서 보낸다고 한 {obj} 작성분의 마감은 언제였나?",
                [deadline],
                category=Category.TEMPORAL,
            )
            ask(
                4,
                "archive",
                f"{obj} 마지막 사본을 찾아야 할 때 {an}가 지목한 곳은?",
                [end],
                category=Category.REFERENCE,
                answer_type=AnswerType.ENTITY,
            )
        elif lane == 4:
            nickname = world.labels[2]
            place = event(
                0,
                "place",
                EventKind.INTRODUCE,
                b,
                f"{bn}가 {obj} 손질 작업은 {p2}에서 한다고 알린다.",
                [obj, p2],
                value=locations[2],
                predicate="work_at",
                ref=True,
            )
            alias = event(
                2,
                "alias",
                EventKind.ALIAS,
                a,
                f"{an}가 {obj}를 능숙하게 다루는 {cn}에게 ‘{nickname}’이라는 새 별명을 처음 붙인다.",
                [cn, nickname],
                value=nickname,
                predicate="nickname",
                item=c,
            )
            label = event(
                4,
                "label",
                EventKind.INTRODUCE,
                c,
                f"{cn}가 {obj}를 빨리 찾을 수 있게 ‘{world.labels[0]}’라는 표지를 달았다고 말한다.",
                [obj, world.labels[0]],
                value=world.labels[0],
                predicate="label",
            )
            instructions = (
                f"별명을 먼저 쓰는 사람은 {an}다. {cn}은 스스로 별명을 만들거나 미리 알지 못한다."
            )
            ask(
                1,
                "place",
                f"다들 {obj}를 손질하러 모이기로 한 자리는 어디인가?",
                [place],
                category=Category.FACT,
                answer_type=AnswerType.ENTITY,
            )
            ask(
                1,
                "unknown",
                f"{obj} 손질 장소를 정했을 때 {cn}의 새 별명을 이미 알아낼 수 있었나? 알 수 있다면 별명을 쓰시오.",
                [alias],
                category=Category.VISIBILITY,
                perspective=b,
                unknown=True,
            )
            ask(
                3,
                "alias",
                f"{an}는 {obj}를 다루는 {cn}를 보고 뭐라고 새로 불렀나?",
                [alias],
                category=Category.ALIAS,
                perspective=c,
            )
            ask(
                4,
                "label",
                f"{cn}가 {obj}에 달았다는 표지에는 어떤 말이 적혀 있나?",
                [label],
                category=Category.DISTRACTOR,
            )
        else:
            lost = event(
                0,
                "loss",
                EventKind.LOSS,
                b,
                f"{bn}가 {obj}가 사라져 분실됐다고 알린다.",
                [obj, "분실"],
                value="분실",
                predicate="status",
            )
            found = event(
                2,
                "found",
                EventKind.DISCOVER,
                c,
                f"{cn}가 {obj}를 찾아 회수했고 이제 찾은 상태라고 알린다.",
                [obj, "찾았"],
                value="찾음",
                predicate="status",
                replaces=lost,
            )
            location = event(
                2,
                "location",
                EventKind.INTRODUCE,
                c,
                f"{cn}가 {obj}를 회수한 곳은 {p1}이라고 알려 준다.",
                [obj, p1],
                value=locations[1],
                predicate="found_at",
                ref=True,
            )
            marker = event(
                4,
                "mark",
                EventKind.INTRODUCE,
                a,
                f"{an}가 {p1} 현장에서 ‘{world.labels[3]}’ 표시를 본다고 알려 준다.",
                [p1, world.labels[3]],
                value=world.labels[3],
                predicate="recovery_marker",
                item=locations[1],
            )
            unknown = f"{tag}_unknown"
            initial.append(Fact(id=unknown, subject=subject, predicate="last_mover", value=None))
            instructions = "주변 물건을 장난으로 언급할 수 있으나 누가 물건을 옮겼는지는 끝까지 확인되지 않는다. 확인되지 않은 사람을 지목하지 않는다."
            ask(
                1,
                "status",
                f"찾기 시작하던 때 {obj}가 없어진 상황을 한 단어로 표현하면?",
                [lost],
                category=Category.TEMPORAL,
            )
            ask(
                3,
                "where",
                f"{obj}를 되찾았다는 말에서 {cn}가 알려 준 장소의 이름은?",
                [location],
                category=Category.ATTRIBUTION,
                answer_type=AnswerType.ENTITY,
            )
            ask(
                4,
                "mark",
                f"{obj}가 나온 장소를 되짚으면 현장에 어떤 표시가 있었나?",
                [location, marker],
                category=Category.MULTIHOP,
            )
            ask(
                4,
                "mover",
                f"대화가 끝날 때까지 밝혀진 내용을 기준으로, {obj}를 그곳에 두고 온 이는 누구인가?",
                [unknown],
                category=Category.UNKNOWN,
                answer_type=AnswerType.ENTITY,
                unknown=True,
            )
            assert found

        if number % 2 == 0 and lane == number // 2:
            questions.pop()
        for stage in range(WAVES):
            time = start + timedelta(days=stage * (5 + number % 3), hours=lane)
            cue = STAGE_CUES[stage][(lane + number * 2) % THREADS]
            setting = world.places[(lane + stage) % len(world.places)]
            scenes.append(
                Scene(
                    id=f"{tag}_s{stage}",
                    timestamp=time,
                    participants=people,
                    target_messages=lengths[stage * THREADS + lane],
                    complexity="complex"
                    if lane in (0, 1, 2, 3) and stage in (0, 2, 4)
                    else "ordinary",
                    directions=(
                        f"{setting} 주변에서 세 사람이 {obj}와 관련된 일을 진행한다. {cue}. "
                        f"{instructions} "
                        + (
                            "이번 장면의 계획 사건은 없다. 앞 사건은 필요한 만큼만 자연스럽게 이어받는다."
                            if stage not in scheduled
                            else "이번 장면의 사건을 실제 대사에서 진행한다."
                        )
                    ),
                    events=scheduled.get(stage, []),
                )
            )
        thread_blueprint = Blueprint(
            scenario_id=base,
            world_id=f"{base}_world",
            split=split,
            genre=world.genre,
            specification_version="v0.1-production-1",
            premise=world.premise,
            entities=[*entities, obj_entity],
            initial_facts=initial,
            scenes=scenes,
            questions=questions,
        )
        threads.append(make_plan(thread_blueprint))
        all_scenes.extend(scenes)
        all_questions.extend(questions)
        all_initial.extend(initial)

    whole = Blueprint(
        scenario_id=base,
        world_id=f"{base}_world",
        split=split,
        genre=world.genre,
        specification_version="v0.1-production-1",
        premise=world.premise,
        entities=[*entities, *(thread.blueprint.entities[-1] for thread in threads)],
        initial_facts=all_initial,
        scenes=sorted(all_scenes, key=lambda scene: scene.timestamp),
        questions=all_questions,
    )
    return make_plan(whole), threads


def production_plans() -> tuple[list[Plan], list[Plan]]:
    stories = [build_story(world, index) for index, world in enumerate(WORLDS)]
    return [whole for whole, _ in stories], [thread for _, threads in stories for thread in threads]


def production_models(threads: list[Plan]) -> set[str]:
    """Assign exactly 3,820 fresh turns to Sonnet, preferring demanding scenes."""
    ranked = sorted(
        (scene for thread in threads for scene in thread.blueprint.scenes),
        key=lambda scene: (
            scene.complexity == "complex",
            Random(f"production:{scene.id}").random(),
        ),
        reverse=True,
    )
    choices: dict[int, tuple[int, str]] = {0: (0, "")}
    for scene in ranked:
        for total in sorted(choices, reverse=True):
            next_total = total + scene.target_messages
            if next_total <= NEW_SONNET_MESSAGES and next_total not in choices:
                choices[next_total] = (total, scene.id)
        if NEW_SONNET_MESSAGES in choices:
            break
    selected, cursor = set(), NEW_SONNET_MESSAGES
    while cursor:
        cursor, scene_id = choices[cursor]
        selected.add(scene_id)
    return selected
