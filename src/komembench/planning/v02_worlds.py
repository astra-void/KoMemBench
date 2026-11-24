"""Ten independently authored KoMemBench v0.2 worlds.

The worlds differ in cast size (2-5 speakers), relationship structure, speech levels,
medium (group chat, direct messages, calls, face-to-face), cadence (days to months),
scene length and information density. Each recipe mixes a different subset of the
storyline library so that facts are revealed, changed and corrected in different ways.
"""

from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from komembench.models import AnswerType, Genre, Split
from komembench.planning.v02 import Person, Phrasing, Story, V02World, WorldSpec
from komembench.planning.world import EventKind

KST = timezone(timedelta(hours=9))


def at(year: int, month: int, day: int) -> datetime:
    return datetime(year, month, day, 9, tzinfo=KST)


# ---------------------------------------------------------------------------
# Dev 1: university group project (4 speakers, 5 weeks, mostly group chat)


def uniproj(phrasing: Phrasing = "v0.2") -> V02World:
    spec = WorldSpec(
        phrasing=phrasing,
        key="uniproj",
        title="도시재생 수업 4조",
        premise="대학 '도시재생과 공동체' 수업 4조가 망원시장 상인 인터뷰를 바탕으로 중간발표와 최종 보고서를 준비한다. 대부분 조 단톡방에서 이야기하고 가끔 개인톡이나 도서관에서 만난다.",
        genre=Genre.SCHOOL,
        split=Split.DEV,
        cast=(
            Person(
                "서진",
                "4조 조장, 3학년. 동기 하람과 후배 지후에게 반말을 쓴다. 복학생 태오에게는 처음에 존댓말을 쓴다. 공지를 길게 쓰다가 스스로 줄인다.",
                title="조장",
            ),
            Person(
                "하람",
                "3학년, 서진의 동기. 자료조사 담당. 반말을 쓰고 느긋하며 '아 맞다'를 자주 말한다. 태오에게는 '형'이라고 부른다.",
            ),
            Person(
                "지후",
                "2학년 후배. 디자인과 PPT 담당. 선배들에게 해요체를 쓰고 '선배'라고 부른다. 'ㅠㅠ'를 자주 쓴다.",
            ),
            Person(
                "태오",
                "4학년 복학생. 후배들에게 어색하게 존댓말과 반말을 섞는다. 상인 인터뷰 섭외를 맡는다. 단답 뒤에 긴 설명을 덧붙이곤 한다.",
            ),
        ),
        places=(
            ("중앙도서관 4층 세미나실", "예약제 그룹 스터디룸."),
            ("학생회관 2층 과방", "학과 학생들이 쓰는 방."),
            ("정문 앞 스터디카페 '모퉁이'", "24시간 스터디카페."),
            ("공대 7호관 프린터실", "학생증으로 출력하는 곳."),
            ("과방 사물함 17번", "4조가 같이 쓰는 사물함."),
            ("과방 사물함 71번", "옆 조가 쓰는 사물함."),
            ("망원시장 상인회 사무실", "인터뷰 대상 상인회 사무실."),
        ),
        items=(
            ("인터뷰 녹음기", "학과에서 빌린 소형 녹음기."),
            ("모형 재료 박스", "폼보드와 칼이 든 상자."),
            ("설문지 원본 묶음", "현장 설문 종이 원본."),
            ("발표용 레이저 포인터", "태오가 가져온 포인터."),
            ("조별 외장하드", "하람의 1테라 외장하드."),
            ("모형 재료 봉투", "남은 재료를 담은 비닐봉투."),
        ),
        tasks=(
            ("중간발표", "수업 중간발표."),
            ("상인 인터뷰", "망원시장 상인 인터뷰."),
            ("최종 보고서 편집", "최종 보고서 취합과 편집."),
            ("조 회식", "중간발표 뒤 회식."),
        ),
        smalltalk=(
            "학식 메뉴가 또 돈가스임",
            "다른 수업 과제 마감",
            "도서관 자리 맡기 경쟁",
            "알바 스케줄",
            "교수님 출석 체크 방식",
            "축제 라인업 루머",
            "버스 막차 시간",
            "비 오는데 우산을 안 가져옴",
        ),
        media=("조 단톡방", "조 단톡방", "도서관 세미나실에서 대면", "개인톡", "전화 통화"),
        ambience=(
            "시험 기간이라 다들 피곤하다",
            "벚꽃이 다 져서 아쉬운 분위기",
            "과제가 몰린 주라 정신없다",
        ),
        start=at(2026, 3, 30),
        span_days=35,
        messages=950,
        lengths=(14, 40),
    )
    s = Story(spec)
    mid = s.thread("midterm", [0, 1, 2, 3], 5)
    s.reschedule(
        mid,
        0,
        ("4월 15일 수요일", "4월 17일 금요일"),
        (0, 2),
        (1, 3),
        asks=("then", "now", "undecided"),
    )
    s.recall(
        mid,
        s.task(3),
        "proposer",
        "",
        4,
        1,
        "하람이 중간발표 끝나면 조 회식을 하자고 처음 꺼낸다.",
        "조 회식",
        who=True,
        term="회식",
    )

    interview = s.thread("interview", [0, 3, 1], 6, (0.05, 0.9))
    lead = s.lead(interview, 1, (3, 1), (0, 3))
    venue = s.trait(
        interview,
        s.task(1),
        "venue",
        s.loc(6),
        1,
        3,
        "태오가 인터뷰는 망원시장 상인회 사무실에서 하기로 섭외했다고 알린다.",
        ref=True,
    )
    s.secret(
        interview,
        "상인회장님이 내건 인터뷰 조건",
        s.task(1),
        "condition",
        "가게 이름 비공개",
        3,
        0,
        1,
        (2, 4),
        summary="태오가 서진에게만 상인회장님이 가게 이름을 보고서에 쓰지 않는 조건으로 인터뷰를 허락했다고 말한다.",
        term="가게 이름",
        never=2,
    )

    gear = s.thread("gear", [1, 2, 0], 6)
    s.only(gear, 3, [1, 0])
    rec_first, rec_now = s.move(
        gear,
        0,
        5,
        4,
        (1, 3),
        (2, 1),
        fix_audience=[1, 0],
        asks=("now", "first"),
        absent=2,
        misheard=True,
    )
    s.twin(gear, (5, 1), (1, 0), 4, 2)

    people = s.thread("people", [0, 1, 2], 5, (0.0, 0.7))
    free = s.trait(
        people, s.p(1), "free_day", "목요일", 0, 1, "하람이 이번 학기 공강은 목요일이라고 말한다."
    )
    code17 = s.trait(
        people,
        s.loc(4),
        "lock_code",
        "0917",
        1,
        0,
        "서진이 17번 사물함 자물쇠 번호를 0917로 바꿨다고 알려 준다.",
    )
    code71 = s.trait(
        people,
        s.loc(5),
        "lock_code",
        "7101",
        2,
        1,
        "하람이 71번 사물함은 옆 조 거라 번호가 7101이라고 들었다고 한다.",
    )
    class_free = s.trait(
        people,
        s.p(2),
        "class_free",
        "화요일 오후",
        3,
        2,
        "지후가 화요일 오후는 수업이 없어서 작업할 수 있다고 한다.",
    )
    commute = s.trait(
        people,
        s.p(0),
        "commute",
        "버스로 한 시간",
        4,
        0,
        "서진이 집에서 학교까지 버스로 한 시간 걸린다고 투덜거린다.",
    )

    report = s.thread("report", [0, 1, 2, 3], 5, (0.3, 1.0))
    hdd = s.handover(
        report, 4, (1, 0), (0, 2), why=("졸업하면 쓸 일 없다며 아예 준다",), asks=("now",)
    )
    s.speech(
        report,
        0,
        3,
        "서로 존댓말",
        "서로 반말",
        3,
        3,
        "태오가 서진에게 이제 말 편하게 하자고 하고 서진도 좋다며 말을 놓는다.",
        "말 편하게",
    )
    s.nicknamed(
        report,
        3,
        2,
        "PPT 장인",
        1,
        "태오가 발표 자료를 순식간에 만든 지후를 'PPT 장인'이라고 부르기 시작한다.",
        class_free,
        "작업 가능한 시간",
    )
    s.nicknamed(
        report,
        2,
        1,
        "자료왕",
        4,
        "지후가 출처를 다 찾아 온 하람을 '자료왕'이라고 부른다.",
        free,
        "공강 요일",
    )
    pointer = s.place(report, 3, 3, 1, 3)
    printer = s.unknown(
        report,
        "lostfound",
        s.loc(3),
        "lost_found_hours",
        "프린터실 분실물 보관 시간은 아무도 확인하지 않는다. 시간을 지어내지 않는다.",
    )
    s.mystery(
        report,
        "board",
        s.loc(1),
        "board_writer",
        "과방 칠판에 '4조 화이팅'을 적은 사람",
        "과방 칠판에 '4조 화이팅'을 누가 적었는지는 끝까지 모른다. 추측만 한다.",
    )

    seminar = s.trait(
        mid,
        s.loc(0),
        "booking",
        "목요일 저녁 6시부터 9시",
        1,
        2,
        "지후가 세미나실은 목요일 저녁 6시부터 9시까지 예약했다고 알린다.",
    )
    s.hop(
        "hop_venue",
        [
            venue,
            s.trait(
                people,
                s.loc(6),
                "open_hours",
                "평일 오후 2시 이후",
                2,
                0,
                "서진이 상인회 사무실은 평일 오후 2시 이후에만 문을 연다고 확인해 왔다.",
            ),
        ],
        prop="여는 시간",
        anchor="상인 인터뷰",
        task="상인 인터뷰",
    )
    s.hop("hop_lead", [lead[-1], free], prop="공강 요일", anchor="상인 인터뷰", task="상인 인터뷰")
    s.hop(
        "hop_code",
        [rec_now, code17],
        prop="자물쇠 번호",
        anchor="인터뷰 녹음기",
        item="인터뷰 녹음기",
        distractors=["7101"],
    )
    s.hop(
        "hop_code_first",
        [rec_first, code71],
        prop="자물쇠 번호",
        anchor="인터뷰 녹음기",
        current=False,
        item="인터뷰 녹음기",
    )
    s.hop(
        "hop_owner",
        [hdd[-1], commute],
        prop="통학 시간",
        anchor="조별 외장하드",
        item="조별 외장하드",
    )
    s.hop(
        "hop_code",
        [f"{s.base}_gear_f_place1", seminar],
        prop="예약 시간",
        anchor="모형 재료 박스",
        item="모형 재료 박스",
    )
    s.hop(
        "hop_unknown",
        [pointer, printer],
        prop="분실물 보관 시간",
        anchor="발표용 레이저 포인터",
        item="발표용 레이저 포인터",
    )
    s.known(code17, 3, "17번 사물함 자물쇠 번호")
    s.known(free, 2, "하람의 공강 요일")

    s.thread("casual", [1, 2, 3], 4)
    s.trait(
        interview,
        s.p(3),
        "weekend",
        "주말 카페 알바",
        5,
        3,
        "태오가 주말엔 카페 알바가 있어서 못 나온다고 한다.",
    )
    s.trait(
        mid,
        s.p(2),
        "curfew",
        "밤 11시",
        2,
        2,
        "지후가 기숙사 통금이 밤 11시라서 그 전에 들어가야 한다고 한다.",
    )
    s.trait(
        interview,
        s.p(1),
        "hometown",
        "전주",
        4,
        1,
        "하람이 이번 주말엔 고향 전주에 내려간다고 한다.",
    )
    s.trait(
        mid,
        s.loc(1),
        "door_rule",
        "학생증 태그",
        4,
        0,
        "서진이 과방 문은 이제 학생증을 태그해야 열린다고 공지한다.",
    )
    s.place(report, 2, 1, 2, 0)
    s.label("weekend", "주말 일정")
    s.label("curfew", "기숙사 통금 시간")
    s.label("hometown", "고향")
    s.label("door_rule", "여는 방법")
    s.trait(
        mid,
        s.p(3),
        "major",
        "건축학과",
        0,
        3,
        "태오가 원래 전공은 건축학과라 모형은 자기가 잡아 보겠다고 한다.",
    )
    s.trait(
        mid,
        s.p(0),
        "part_time",
        "편의점 야간",
        1,
        0,
        "서진이 화요일엔 편의점 야간 알바라 밤엔 답이 늦다고 한다.",
    )
    s.label("major", "원래 전공")
    s.label("part_time", "하는 알바")
    s.auto(multi_hop=5, knowledge=4, korean=2, long_range=5, roles=1)
    return s.build()


# ---------------------------------------------------------------------------
# Dev 2: a family moving house (5 speakers, 7 weeks, family group chat and calls)


def moving(phrasing: Phrasing = "v0.2") -> V02World:
    spec = WorldSpec(
        phrasing=phrasing,
        key="moving",
        title="망원동 이사 준비",
        premise="부모님이 30년 산 연남동 집에서 망원동 아파트로 이사한다. 세 남매가 가족 단톡방 '우리집'과 개인 통화로 짐 정리, 날짜, 물건 나누기를 의논한다.",
        genre=Genre.FAMILY,
        split=Split.DEV,
        cast=(
            Person(
                "미경",
                "엄마, 60대 초반. 자식들에게 반말, 남편은 '여보'라 부른다. 문자를 길게 보내고 맞춤법을 꼼꼼히 지킨다. 큰딸은 '큰애'라고 부를 때가 많다.",
            ),
            Person(
                "상철",
                "아빠, 60대 중반. 말수가 적고 단톡에서는 '응', 'ㅇㅋ'처럼 짧게 답한다. 낚시 얘기만 나오면 길어진다.",
            ),
            Person(
                "수아",
                "첫째 딸, 30대 중반 직장인. 부모에게 반말, 동생들에게 반말. 일정을 표로 정리하려 한다.",
            ),
            Person(
                "민호",
                "둘째 아들, 30대 초반. 엄마에게 반말, 아빠에게는 존댓말. 누나를 '누나', 동생은 이름으로 부른다. 무거운 짐 담당.",
            ),
            Person(
                "다인",
                "막내딸, 20대 중반 대학원생. 가족 모두에게 반말, 애교 섞인 말투. 언니, 오빠라고 부른다.",
            ),
        ),
        places=(
            ("새집 작은방", "이사 갈 망원동 아파트 작은방."),
            ("옛집 베란다 창고", "지금 집 베란다 수납장."),
            ("민호 오피스텔", "민호가 혼자 사는 합정 오피스텔."),
            ("외할머니 댁 다락", "외할머니 댁 2층 다락."),
            ("셀프스토리지 12번 칸", "동네 셀프스토리지의 작은 칸."),
            ("셀프스토리지 21번 칸", "같은 건물의 다른 칸."),
            ("새집 관리사무소", "새 아파트 단지 관리사무소."),
        ),
        items=(
            ("할머니 재봉틀", "외할머니가 쓰던 발틀 재봉틀."),
            ("가족사진 앨범 상자", "옛 앨범이 든 상자."),
            ("아빠 낚시 가방", "상철의 낚싯대 가방."),
            ("김치냉장고", "작은 뚜껑형 김치냉장고."),
            ("겨울 이불 압축팩", "겨울 이불을 압축해 넣은 팩."),
            ("여름 이불 압축팩", "여름 이불을 압축해 넣은 팩."),
        ),
        tasks=(
            ("이삿날", "포장이사 업체가 오는 날."),
            ("입주 청소", "새집 입주 청소."),
            ("집들이", "가족 집들이."),
            ("인터넷 이전 신청", "인터넷과 TV 이전 신청."),
        ),
        smalltalk=(
            "외할머니 무릎 수술 경과",
            "다인의 논문 심사",
            "민호 회사 야근",
            "수아네 고양이 예방접종",
            "동네 단골 반찬가게 폐업 소식",
            "아빠의 주말 낚시 조과",
            "명절에 누가 운전할지",
            "새집 근처 맛집",
        ),
        media=(
            "가족 단톡방 '우리집'",
            "가족 단톡방 '우리집'",
            "옛집 거실에서 대면",
            "개인톡",
            "전화 통화",
        ),
        ambience=(
            "장마가 시작돼 눅눅하다",
            "주말 저녁이라 다들 여유가 있다",
            "평일 밤이라 답이 느리다",
        ),
        start=at(2026, 5, 10),
        span_days=49,
        messages=1100,
        lengths=(12, 44),
        hours=(7, 23),
    )
    s = Story(spec)
    date = s.thread("date", [0, 1, 2, 3, 4], 6)
    s.reschedule(
        date,
        0,
        ("6월 13일 토요일", "6월 20일 토요일", "6월 19일 금요일"),
        (0, 2, 1),
        (1, 3, 5),
        asks=("now", "middle", "undecided"),
    )
    s.mystery(
        date,
        "deposit",
        s.task(0),
        "deposit_returned_by",
        "옛집 전세금 일부를 먼저 보내 준 사람",
        "옛집 집주인이 전세금 일부를 누구 통해 먼저 보냈는지는 끝까지 확인되지 않는다.",
    )

    sewing = s.thread("sewing", [0, 2, 4], 5)
    owner = s.handover(
        sewing,
        0,
        (0, 2, 4),
        (0, 2, 4),
        why=("결혼 선물 겸 수아에게 아예 준다", "수아가 쓸 일이 없어 다인에게 아예 넘긴다"),
        asks=("now", "then"),
    )

    storage = s.thread("storage", [3, 2, 0], 5)
    s.only(storage, 3, [2, 0])
    _album_first, album_now = s.move(
        storage,
        1,
        5,
        4,
        (0, 3),
        (3, 2),
        fix_audience=[2, 0],
        asks=("now",),
        absent=3,
        misheard=True,
    )
    s.twin(storage, (4, 5), (0, 3), 1, 0)

    codes = s.thread("codes", [2, 0, 4], 5)
    door = s.secret(
        codes,
        "셀프스토리지 출입 비밀번호",
        s.loc(4),
        "door_code",
        "2580",
        2,
        0,
        4,
        (0, 3),
        summary="수아가 엄마에게만 셀프스토리지 출입 비밀번호가 2580이라고 알려 준다.",
        never=1,
    )

    people = s.thread("people", [2, 3, 4, 1], 6)
    leave = s.trait(
        people,
        s.p(2),
        "leave_day",
        "6월 19일",
        0,
        2,
        "수아가 회사에 6월 19일 연차를 냈다고 말한다.",
    )
    free = s.trait(
        people,
        s.p(3),
        "free_time",
        "평일 저녁 8시 이후",
        1,
        3,
        "민호가 평일엔 저녁 8시 이후에만 통화가 된다고 한다.",
    )
    lab = s.trait(
        people,
        s.p(4),
        "lab_day",
        "월요일과 수요일",
        2,
        4,
        "다인이 월요일과 수요일은 연구실에 하루 종일 있어야 한다고 한다.",
    )
    _spot_old, spot_new = s.prefer(
        people,
        1,
        "fishing_spot",
        "요즘 다니는 낚시터",
        ("충주호", "평택 남양호"),
        (1, 4),
        (
            "아빠가 요즘은 충주호로 낚시를 다닌다고 한다.",
            "아빠가 충주호는 멀어서 이제 평택 남양호로 다닌다고 한다.",
        ),
    )
    s.nicknamed(
        people,
        3,
        2,
        "총사령관",
        3,
        "민호가 일정을 표로 정리하는 수아를 '총사령관'이라고 부르기 시작한다.",
        leave,
        "연차 날짜",
    )
    s.nicknamed(
        people,
        4,
        1,
        "강태공",
        5,
        "다인이 주말마다 낚시 가는 아빠를 '강태공'이라고 부른다.",
        spot_new,
        "요즘 다니는 낚시터",
    )

    internet = s.thread("internet", [3, 4, 0], 5)
    net = s.lead(internet, 3, (4, 3), (0, 2), asks=("now",))
    bag = s.place(internet, 2, 3, 1, 0)
    attic_key = s.trait(
        people,
        s.loc(3),
        "key_spot",
        "외삼촌 댁",
        5,
        3,
        "민호가 외할머니 댁 다락 열쇠는 외삼촌 댁에 맡겨 뒀다고 한다.",
    )
    fridge = s.place(internet, 3, 2, 3, 3)
    office = s.unknown(
        internet,
        "officecode",
        s.loc(2),
        "door_code",
        "민호는 오피스텔 비밀번호를 가족에게도 말하지 않는다. 숫자를 지어내지 않는다.",
    )
    room = s.trait(
        date,
        s.loc(0),
        "room_user",
        s.p(4),
        3,
        0,
        "엄마가 새집 작은방은 다인이 쓰기로 정한다.",
        ref=True,
    )
    s.nicknamed(
        internet,
        0,
        2,
        "큰애",
        4,
        "엄마가 수아를 '큰애'라고 부르며 인터넷 신청 확인을 부탁한다.",
        leave,
        "연차 날짜",
    )

    s.hop(
        "hop_code",
        [album_now, door],
        prop="출입 비밀번호",
        anchor="가족사진 앨범 상자",
        item="가족사진 앨범 상자",
    )
    s.hop(
        "hop_owner",
        [owner[-1], lab],
        prop="연구실 가는 요일",
        anchor="할머니 재봉틀",
        item="할머니 재봉틀",
    )
    s.hop(
        "hop_lead",
        [net[-1], free],
        prop="통화되는 시간",
        anchor="인터넷 이전 신청",
        task="인터넷 이전 신청",
    )
    s.hop(
        "hop_code",
        [bag, attic_key],
        prop="열쇠 맡겨 둔 곳",
        anchor="아빠 낚시 가방",
        item="아빠 낚시 가방",
    )
    s.hop(
        "hop_unknown",
        [fridge, office],
        prop="현관 비밀번호",
        anchor="김치냉장고",
        item="김치냉장고",
    )
    s.hop(
        "hop_keeper",
        [f"{s.base}_storage_f_place4", room, lab],
        prop="연구실 가는 요일",
        anchor="겨울 이불 압축팩",
        item="겨울 이불 압축팩",
    )
    s.known(door, 3, "셀프스토리지 출입 비밀번호")
    s.known(leave, 0, "수아의 연차 날짜")
    s.known(lab, 1, "다인이 연구실 가는 요일")
    s.thread("chatter", [0, 1, 4], 4)
    s.trait(
        sewing,
        s.p(0),
        "church_day",
        "일요일 오전",
        1,
        0,
        "엄마가 일요일 오전엔 성당에 가니까 그때는 전화를 못 받는다고 한다.",
    )
    s.trait(
        date,
        s.p(1),
        "fishing_day",
        "토요일 새벽",
        2,
        1,
        "아빠가 토요일 새벽엔 낚시를 간다고 짧게 말한다.",
    )
    s.trait(
        storage,
        s.p(2),
        "car",
        "회색 아반떼",
        2,
        2,
        "수아가 짐은 자기 회색 아반떼에 실으면 된다고 한다.",
    )
    s.label("church_day", "전화 못 받는 시간")
    s.label("fishing_day", "낚시 가는 때")
    s.label("car", "차")
    s.trait(
        date,
        s.p(4),
        "school",
        "서강대",
        0,
        4,
        "다인이 학교가 서강대라 망원동이면 통학이 더 편하다고 한다.",
    )
    s.label("school", "다니는 학교")
    s.auto(multi_hop=5, knowledge=4, korean=2, long_range=5)
    return s.build()


# ---------------------------------------------------------------------------
# Dev 3: neighborhood book club (4 speakers, five months, monthly cadence)


def bookclub(phrasing: Phrasing = "v0.2") -> V02World:
    spec = WorldSpec(
        phrasing=phrasing,
        key="bookclub",
        title="연희동 목요 독서모임",
        premise="연희동 주민 넷이 한 달에 한 번 모이는 독서모임. 모임 사이에는 단톡방에서 드문드문 이야기한다. 나이 차이가 커서 말투가 서로 다르다.",
        genre=Genre.FRIENDSHIP,
        split=Split.DEV,
        cast=(
            Person(
                "윤정",
                "모임장, 50대. 모두에게 존댓말을 쓰고 '~님'을 붙인다. 공지를 정중하게 쓰고 책 구절을 자주 인용한다.",
                title="모임장님",
            ),
            Person(
                "성훈",
                "30대 회사원. 해요체. 모임에 늦게 합류해 아직 조심스럽다. 답장이 늦고 '죄송해요'로 시작하곤 한다.",
            ),
            Person(
                "소연",
                "20대 후반 대학원생. 해요체지만 친해지면 장난을 친다. 은호를 '선생님'이라고 부른다.",
            ),
            Person(
                "은호",
                "은퇴한 국어 교사, 70대 초반. 모두에게 존댓말을 쓰지만 소연에게는 가끔 '소연 학생'이라 부른다. 문자를 띄어쓰기 없이 길게 보낸다.",
            ),
        ),
        places=(
            ("망원 작은책방", "모임 장소로 자주 쓰는 동네 책방."),
            ("구립도서관 3층 열람실", "조용한 열람실. 대화는 로비에서만 된다."),
            ("윤정 씨 댁 거실", "윤정의 집 거실."),
            ("카페 '오후세시'", "연희동 골목 카페."),
            ("책방 계산대 옆 책장", "책방 주인이 모임 책을 맡아 두는 책장."),
            ("책방 창가 책장", "판매용 책을 두는 창가 책장."),
        ),
        items=(
            ("돌려 읽는 『겨울 정원의 지도』", "회원들이 돌려 읽는 소설책."),
            ("모임 회비 봉투", "현금 회비를 넣어 두는 봉투."),
            ("낭독회용 보면대", "은호가 집에서 가져온 보면대."),
            ("밑줄 친 『바다로 가는 버스』", "소연이 밑줄을 잔뜩 그은 책."),
            ("밑줄 친 『바다로 가는 열차』", "성훈이 사 온, 제목이 비슷한 다른 책."),
        ),
        tasks=(
            ("다음 달 발제", "다음 모임의 발제 담당."),
            ("연말 낭독회", "12월에 여는 낭독회."),
            ("6월 모임", "6월 정기 모임."),
        ),
        smalltalk=(
            "요즘 읽는 다른 책",
            "책방 고양이",
            "연희동 공사 소음",
            "은호의 텃밭",
            "소연의 논문 마감",
            "성훈의 이직 고민",
            "장마철 책 곰팡이",
            "독립영화 상영회",
        ),
        media=("독서모임 단톡방", "독서모임 단톡방", "모임 자리에서 대면", "개인톡", "전화 통화"),
        ambience=(
            "모임 직후라 다들 들떠 있다",
            "한 달 만에 연락하는 터라 인사가 길다",
            "비 오는 저녁",
        ),
        start=at(2026, 3, 5),
        span_days=150,
        messages=800,
        lengths=(16, 48),
    )
    s = Story(spec)
    june = s.thread("june", [0, 1, 2, 3], 5, (0.15, 0.6))
    s.reschedule(
        june,
        2,
        ("6월 11일 목요일", "6월 18일 목요일"),
        (0, 3),
        (0, 2),
        asks=("then", "now", "undecided"),
    )
    venue1 = s.trait(
        june,
        s.task(1),
        "venue",
        s.loc(3),
        3,
        0,
        "윤정이 연말 낭독회는 카페 '오후세시'에서 하자고 제안한다.",
        ref=True,
    )
    venue2 = s.trait(
        june,
        s.task(1),
        "venue",
        s.loc(0),
        4,
        2,
        "소연이 오후세시는 연말 대관이 안 된다고 해서 낭독회를 망원 작은책방으로 바꾼다.",
        kind=EventKind.CORRECTION,
        replaces=venue1,
        ref=True,
    )

    book = s.thread("book", [0, 1, 2, 3], 6)
    owners = s.handover(
        book,
        0,
        (3, 2, 1),
        (0, 2, 4),
        why=("다 읽었다며 소연에게 아예 준다", "논문 때문에 못 읽겠다며 성훈에게 아예 넘긴다"),
    )
    s.twin(book, (4, 3), (5, 4), 1, 2)
    s.rename(
        book,
        2,
        3,
        ("선생님", "은호 쌤"),
        (1, 5),
        (
            "소연이 은호를 '선생님'이라고 부르며 책 이야기를 묻는다.",
            "친해진 소연이 은호에게 이제 '은호 쌤'이라고 불러도 되냐고 하고 그렇게 부르기 시작한다.",
        ),
    )

    money = s.thread("money", [0, 1, 3], 5)
    keeper1 = s.lead(money, 0, (0, 1), (0, 3), asks=("now", "first"))
    envelope = s.place(money, 1, 4, 1, 0)
    s.secret(
        money,
        "책방 사장님이 깎아 준 대관료",
        s.task(1),
        "rent_fee",
        30000,
        0,
        3,
        1,
        (2, 4),
        summary="윤정이 은호에게만 책방 사장님이 낭독회 대관료를 3만 원으로 깎아 주셨다고 말한다.",
        term="3만",
        answer_type=AnswerType.INTEGER,
    )

    people = s.thread("people", [0, 1, 2, 3], 5, (0.0, 0.8))
    night = s.trait(
        people,
        s.p(1),
        "available",
        "목요일 저녁 7시 이후",
        0,
        1,
        "성훈이 회사 때문에 목요일 저녁 7시 이후에만 올 수 있다고 한다.",
    )
    shelf = s.trait(
        people,
        s.loc(4),
        "keeper",
        s.p(3),
        1,
        3,
        "은호가 계산대 옆 책장은 자기가 책방 사장님 대신 정리한다고 한다.",
        ref=True,
    )
    phone = s.trait(
        people,
        s.p(3),
        "call_time",
        "오전 10시 전",
        2,
        3,
        "은호가 텃밭 때문에 오전 10시 전에만 전화를 받는다고 한다.",
    )
    hours = s.trait(
        people,
        s.loc(0),
        "open_hours",
        "화요일 휴무",
        3,
        0,
        "윤정이 망원 작은책방은 화요일에 쉰다고 알려 준다.",
    )
    hours3 = s.trait(
        people,
        s.loc(3),
        "open_hours",
        "월요일 휴무",
        4,
        2,
        "소연이 오후세시는 월요일마다 쉰다고 한다.",
    )
    s.nicknamed(
        people,
        2,
        1,
        "지각 대장",
        3,
        "소연이 매번 늦는 성훈을 '지각 대장'이라고 놀린다.",
        night,
        "올 수 있는 시간",
    )
    s.speech(
        people,
        1,
        2,
        "서로 존댓말",
        "서로 반말",
        4,
        2,
        "소연과 성훈이 동갑인 걸 알고 이제 말을 놓기로 한다.",
        "말 놓",
    )
    s.recall(
        people,
        s.task(0),
        "first_book",
        "『겨울 정원의 지도』",
        0,
        0,
        "윤정이 첫 모임 책으로 『겨울 정원의 지도』를 정했다고 알린다.",
        "첫 모임 책",
        term="겨울 정원의 지도",
    )

    s.hop(
        "hop_owner",
        [owners[-1], night],
        prop="올 수 있는 시간",
        anchor="돌려 읽는 『겨울 정원의 지도』",
        item="돌려 읽는 『겨울 정원의 지도』",
    )
    s.hop(
        "hop_keeper",
        [envelope, shelf, phone],
        prop="전화 받는 시간",
        anchor="모임 회비 봉투",
        item="모임 회비 봉투",
    )
    s.hop(
        "hop_venue",
        [venue2, hours],
        prop="쉬는 날",
        anchor="연말 낭독회",
        task="연말 낭독회",
        distractors=["월요일 휴무"],
    )
    s.hop(
        "hop_venue_first",
        [venue1, hours3],
        prop="쉬는 날",
        anchor="연말 낭독회",
        current=False,
        task="연말 낭독회",
    )
    s.hop(
        "hop_lead",
        [keeper1[-1], night],
        prop="올 수 있는 시간",
        anchor="다음 달 발제",
        task="다음 달 발제",
    )
    s.mystery(
        money,
        "donor",
        s.task(1),
        "anonymous_donor",
        "낭독회 간식비를 익명으로 보낸 사람",
        "낭독회 간식비를 익명으로 계좌에 보낸 사람은 끝까지 밝혀지지 않는다.",
    )
    s.known(phone, 1, "은호가 전화 받는 시간")
    s.trait(
        money,
        s.p(1),
        "company_area",
        "여의도",
        4,
        1,
        "성훈이 회사가 여의도라 목요일엔 늘 빠듯하다고 한다.",
    )
    s.trait(
        june,
        s.p(0),
        "reply_time",
        "저녁 8시 이후",
        1,
        0,
        "윤정이 낮에는 일 때문에 저녁 8시 이후에 답한다고 한다.",
    )
    s.place(june, 2, 2, 2, 3)
    s.trait(
        book,
        s.loc(2),
        "parking",
        "골목 공영주차장",
        3,
        0,
        "윤정이 자기 집에 오려면 골목 공영주차장에 대면 된다고 한다.",
    )
    s.label("company_area", "회사 위치")
    s.label("reply_time", "답장하는 시간")
    s.trait(
        book,
        s.p(2),
        "thesis",
        "근대 소설 속 하숙집",
        0,
        2,
        "소연이 논문 주제가 근대 소설 속 하숙집이라고 소개한다.",
        term="하숙집",
    )
    s.label("thesis", "논문 주제")
    s.auto(multi_hop=4, knowledge=3, korean=2, long_range=5, roles=1)
    return s.build()


# ---------------------------------------------------------------------------
# Test 1: software startup team (5 speakers, eight weeks, Slack-like channels)


def startup(phrasing: Phrasing = "v0.2") -> V02World:
    spec = WorldSpec(
        phrasing=phrasing,
        key="startup",
        title="핀치랩 모바일팀",
        premise="핀치랩 모바일팀 다섯 명이 결제 화면 개편 릴리즈를 준비하며 장비, 온콜, 회고를 챙긴다. 팀 채널, DM, 허들 통화, 사무실 대면이 섞인다.",
        genre=Genre.WORKPLACE,
        split=Split.TEST,
        cast=(
            Person(
                "민혁",
                "CTO, 40대 초반. 팀원에게 '~님'을 붙이고 해요체를 쓰지만 입사 동기인 세린과 둘이 있을 땐 반말한다. 결정이 빠르고 이모지를 거의 안 쓴다.",
                title="CTO님",
            ),
            Person(
                "세린",
                "백엔드 시니어, 30대 중반. 민혁과는 둘이 있을 때 반말, 다른 팀원에게는 해요체. 말이 짧고 링크부터 던진다.",
            ),
            Person(
                "유찬",
                "iOS 개발자, 20대 후반. 해요체에 'ㅋㅋ'와 '헉'을 자주 쓴다. 공적으로는 세린을 '세린님'이라 부른다.",
            ),
            Person(
                "나래",
                "QA 담당, 계약직 3개월차. 모두에게 존댓말. 재현 절차를 번호 매겨 말하는 습관이 있다.",
            ),
            Person(
                "도영",
                "PM, 30대 초반. 해요체. 일정 이야기를 할 때 '일단'과 '혹시'를 자주 붙인다. 회의 잡는 일을 도맡는다.",
                title="PM님",
            ),
        ),
        places=(
            ("3층 서버랙", "번호키가 달린 작은 랙실."),
            ("회의실 '보리'", "3층 창가 쪽 6인 회의실."),
            ("회의실 '귀리'", "엘리베이터 옆 10인 회의실."),
            ("QA 서랍장 맨 아래 칸", "QA 자리 옆 공용 서랍장의 맨 아래 칸."),
            ("QA 서랍장 둘째 칸", "같은 서랍장의 위에서 둘째 칸."),
            ("민혁 자리 옆 잠금 캐비닛", "열쇠로 잠그는 회색 캐비닛."),
            ("1층 무인 택배함", "건물 로비의 무인 택배 보관함."),
        ),
        items=(
            ("테스트폰 갤럭시", "QA용 안드로이드 테스트 기기."),
            ("테스트폰 아이폰 15", "최신 iOS 테스트 기기."),
            ("테스트폰 아이폰 13", "구형 iOS 테스트 기기."),
            ("YubiKey 보안키", "배포 서버 접속용 하드웨어 키."),
            ("배포용 맥미니", "iOS 빌드를 돌리는 맥미니."),
            ("팀 법인카드", "회식과 장비 결제용 카드."),
        ),
        tasks=(
            ("v3.2 릴리즈", "결제 화면 개편 업데이트."),
            ("이번 달 온콜", "야간 장애 대응 당번."),
            ("장애 회고 미팅", "지난주 결제 장애 회고."),
            ("앱스토어 심사 대응", "심사 반려 시 답변과 재제출."),
            ("분기 회식", "분기 마감 회식."),
        ),
        smalltalk=(
            "판교역 근처 새 국밥집",
            "주말 야구 경기",
            "사무실 에어컨이 너무 셈",
            "탕비실 간식 실종 사건",
            "신분당선 지연",
            "회사 근처 헬스장 등록",
            "고양이 사진 자랑",
            "연차 계획",
        ),
        media=("팀 채널 #mobile", "팀 채널 #mobile", "사무실 자리에서 대면", "DM", "허들 통화"),
        ambience=(
            "배포 전날이라 다들 예민하다",
            "금요일 오후라 느슨하다",
            "점심 직후라 졸린 분위기",
        ),
        start=at(2026, 5, 4),
        span_days=56,
        messages=1350,
        lengths=(18, 50),
    )
    s = Story(spec)
    release = s.thread("release", [0, 1, 2, 4], 6)
    s.reschedule(release, 0, ("5월 19일", "5월 26일", "5월 28일"), (4, 0, 1), (1, 3, 5))
    review = s.lead(release, 3, (2, 4), (1, 3))

    devices = s.thread("devices", [3, 2, 1], 6)
    s.only(devices, 3, [2, 1])
    phone_first, phone_now = s.move(
        devices, 0, 3, 5, (0, 3), (3, 2), fix_audience=[2, 1], asks=("now", "first"), absent=3
    )
    s.twin(devices, (2, 1), (3, 4), 1, 3)

    rack = s.thread("rack", [0, 1, 4], 5)
    code = s.secret(
        rack,
        "서버랙 출입 비밀번호",
        s.loc(0),
        "door_code",
        "0412",
        0,
        1,
        4,
        (0, 3),
        summary="민혁이 세린에게만 서버랙 번호키 비밀번호가 0412로 바뀌었다고 알려 준다.",
        never=3,
    )

    infra = s.thread("infra", [0, 1, 2], 5)
    mac = s.place(infra, 4, 0, 0, 1)
    key = s.place(infra, 3, 6, 2, 0)
    locker = s.unknown(
        infra,
        "lockercode",
        s.loc(6),
        "locker_code",
        "1층 무인 택배함 비밀번호는 문자로만 오고 대화에서는 끝까지 숫자를 말하지 않는다.",
    )
    keeper = s.trait(
        infra,
        s.loc(5),
        "keeper",
        s.p(1),
        3,
        0,
        "민혁이 자기 자리 옆 잠금 캐비닛 열쇠는 이제 세린이 관리한다고 정한다.",
        ref=True,
    )
    oncall = s.lead(infra, 1, (1, 2), (1, 4), asks=("now",))
    floor2 = s.trait(
        infra, s.loc(2), "floor", "4층", 2, 1, "세린이 '귀리'는 4층 엘리베이터 옆이라고 알려 준다."
    )
    floor1 = s.trait(
        infra, s.loc(1), "floor", "3층", 4, 2, "유찬이 '보리'는 3층 창가 쪽이라고 말한다."
    )

    people = s.thread("people", [1, 2, 3], 6)
    reach = s.trait(
        people,
        s.p(2),
        "oncall_reach",
        "밤 11시 전까지",
        0,
        2,
        "유찬이 온콜이어도 밤 11시 전까지만 바로 답할 수 있다고 말한다.",
    )
    arrive = s.trait(
        people,
        s.p(3),
        "arrival",
        "10시 반",
        1,
        3,
        "나래가 요즘 병원 때문에 10시 반에 출근한다고 말한다.",
    )
    wfh = s.trait(
        people,
        s.p(1),
        "wfh_day",
        "수요일",
        2,
        1,
        "세린이 이번 분기부터 수요일마다 재택한다고 알린다.",
    )
    s.rename(
        people,
        2,
        1,
        ("세린님", "누나"),
        (0, 4),
        (
            "유찬이 세린을 '세린님'이라 부르며 리뷰를 부탁한다.",
            "회식 뒤 친해진 유찬이 이제 세린을 '누나'라고 부르고 세린도 그러라고 한다.",
        ),
    )
    s.nicknamed(
        infra,
        1,
        2,
        "빌드 요정",
        3,
        "세린이 빌드를 금방 고쳐 낸 유찬을 '빌드 요정'이라고 부른다.",
        reach,
        "바로 연락되는 시간",
    )

    card = s.thread("card", [0, 3, 4], 5)
    c1 = s.trait(
        card,
        s.item(5),
        "holder",
        s.p(4),
        0,
        4,
        "도영이 팀 법인카드를 자기가 들고 있겠다고 한다.",
        ref=True,
    )
    c2 = s.trait(
        card,
        s.item(5),
        "holder",
        s.p(3),
        2,
        4,
        "도영이 장비 결제 때문에 법인카드를 나래에게 넘기고 이제 나래가 들고 있기로 한다.",
        kind=EventKind.PROMISE,
        replaces=c1,
        ref=True,
    )
    vacation = s.trait(
        card, s.p(4), "vacation", "6월 첫째 주", 1, 4, "도영이 6월 첫째 주에 휴가를 낸다고 말한다."
    )
    key4 = s.trait(
        card,
        s.loc(4),
        "key_spot",
        "모니터 받침대 밑",
        4,
        3,
        "나래가 서랍장 둘째 칸 열쇠는 모니터 받침대 밑에 붙여 뒀다고 알려 준다.",
    )
    key3 = s.trait(
        card,
        s.loc(3),
        "key_spot",
        "나래 책상 첫째 서랍",
        3,
        3,
        "나래가 서랍장 맨 아래 칸 열쇠는 자기 책상 첫째 서랍에 있다고 말한다.",
    )
    s.nicknamed(
        card,
        4,
        3,
        "버그 사냥꾼",
        3,
        "도영이 재현 절차를 꼼꼼히 정리하는 나래를 '버그 사냥꾼'이라고 부르기 시작한다.",
        arrive,
        "출근 시간",
    )

    retro = s.thread("retro", [0, 1, 2, 3, 4], 6)
    v1 = s.trait(
        retro,
        s.task(2),
        "venue",
        s.loc(1),
        0,
        4,
        "도영이 장애 회고 미팅을 회의실 '보리'에서 하자고 잡는다.",
        ref=True,
    )
    v2 = s.trait(
        retro,
        s.task(2),
        "venue",
        s.loc(2),
        2,
        0,
        "인원이 늘어 민혁이 회고 장소를 '귀리'로 바꾼다.",
        kind=EventKind.CORRECTION,
        replaces=v1,
        ref=True,
    )
    s.mystery(
        retro,
        "anon",
        s.task(2),
        "anonymous_commenter",
        "회고 문서에 익명 댓글을 단 사람",
        "회고 문서에 달린 익명 댓글의 작성자는 끝까지 밝혀지지 않는다. 추측만 할 뿐 확정하지 않는다.",
    )
    s.speech(
        retro,
        2,
        3,
        "서로 존댓말",
        "서로 반말",
        4,
        2,
        "동갑인 걸 알게 된 유찬이 나래에게 이제 서로 말 놓자고 하고 나래도 그러자고 한다.",
        "말 놓",
    )

    social = s.thread("social", [1, 2, 3, 4], 4)
    s.recall(
        social,
        s.task(4),
        "proposed_place",
        "을지로 노가리 골목",
        0,
        2,
        "유찬이 분기 회식은 을지로 노가리 골목으로 가자고 제안한다.",
        "분기 회식 장소로 나온 곳",
        term="을지로",
    )

    s.hop(
        "hop_code", [mac, code], prop="출입 비밀번호", anchor="배포용 맥미니", item="배포용 맥미니"
    )
    s.hop(
        "hop_lead",
        [review[-1], vacation],
        prop="휴가 기간",
        anchor="앱스토어 심사 대응",
        task="앱스토어 심사 대응",
    )
    s.hop(
        "hop_lead",
        [oncall[-1], reach],
        prop="바로 연락되는 시간",
        anchor="이번 달 온콜",
        task="이번 달 온콜",
    )
    s.hop("hop_owner", [c2, arrive], prop="출근 시간", anchor="팀 법인카드", item="팀 법인카드")
    s.hop(
        "hop_keeper",
        [phone_now, keeper, wfh],
        prop="재택 요일",
        anchor="테스트폰 갤럭시",
        item="테스트폰 갤럭시",
    )
    s.hop(
        "hop_venue",
        [v2, floor2],
        prop="층",
        anchor="장애 회고 미팅",
        task="장애 회고 미팅",
        distractors=["3층"],
    )
    s.hop(
        "hop_venue_first",
        [v1, floor1],
        prop="층",
        anchor="장애 회고 미팅",
        current=False,
        task="장애 회고 미팅",
    )
    s.hop(
        "hop_code",
        [f"{s.base}_devices_f_place1", key4],
        prop="열쇠 두는 곳",
        anchor="테스트폰 아이폰 15",
        item="테스트폰 아이폰 15",
        distractors=["나래 책상 첫째 서랍"],
    )
    s.hop(
        "hop_code_first",
        [phone_first, key3],
        prop="열쇠 두는 곳",
        anchor="테스트폰 갤럭시",
        current=False,
        item="테스트폰 갤럭시",
    )
    s.hop(
        "hop_unknown",
        [key, locker],
        prop="보관함 비밀번호",
        anchor="YubiKey 보안키",
        item="YubiKey 보안키",
    )
    s.known(wfh, 3, "세린의 재택 요일")
    s.known(keeper, 2, "잠금 캐비닛 열쇠 관리자", answer_type=AnswerType.ENTITY)
    s.known(floor2, 0, "회의실 '귀리'가 있는 층")
    s.known(key4, 1, "서랍장 둘째 칸 열쇠 위치")
    s.known(c2, 1, "법인카드를 지금 들고 있는 사람", answer_type=AnswerType.ENTITY)
    s.trait(
        devices,
        s.p(3),
        "seat",
        "창가 끝자리",
        4,
        3,
        "나래가 이번에 자리를 창가 끝자리로 옮겼다고 한다.",
    )
    s.trait(
        release,
        s.p(2),
        "commute_line",
        "신분당선",
        2,
        2,
        "유찬이 신분당선이 또 지연돼서 늦는다고 한다.",
    )
    s.trait(
        rack,
        s.p(0),
        "meeting_free",
        "목요일 오후",
        1,
        0,
        "민혁이 목요일 오후는 회의를 안 잡는 시간이라고 한다.",
    )
    s.trait(
        social,
        s.p(4),
        "lunch_rule",
        "샐러드만",
        2,
        4,
        "도영이 이번 달 점심은 샐러드만 먹기로 했다고 한다.",
    )
    s.label("seat", "자리")
    s.label("commute_line", "출근길 노선")
    s.label("meeting_free", "회의 안 잡는 시간")
    s.label("lunch_rule", "이번 달 점심 원칙")
    s.trait(
        release,
        s.p(1),
        "editor_tool",
        "vim",
        0,
        1,
        "세린이 자기는 아직도 vim으로만 코드를 본다고 한다.",
    )
    s.trait(people, s.p(3), "home_area", "수원", 0, 3, "나래가 집이 수원이라 출근길이 길다고 한다.")
    s.label("editor_tool", "쓰는 에디터")
    s.label("home_area", "사는 곳")
    s.auto(multi_hop=7, knowledge=6, korean=3, long_range=6, roles=2)
    return s.build()


# ---------------------------------------------------------------------------
# Test 2: small bakery (4 speakers, ten weeks, owner and part-timers)


def bakery(phrasing: Phrasing = "v0.2") -> V02World:
    spec = WorldSpec(
        phrasing=phrasing,
        key="bakery",
        title="소금빵집 '밀물'",
        premise="망원동 소금빵집 '밀물'의 사장과 매니저, 아르바이트생 둘이 가게 단톡방과 매장 대화로 근무, 재고, 단체 주문을 챙긴다. 시장 근처에 작은 2호점을 내는 중이다.",
        genre=Genre.WORKPLACE,
        split=Split.TEST,
        cast=(
            Person(
                "진숙",
                "사장, 50대 후반. 직원들에게 반말이지만 다정하다. 문자에 '~했니?'를 자주 쓰고 오타를 잘 안 고친다.",
                title="사장님",
            ),
            Person(
                "재원",
                "매니저, 30대 중반. 사장에게 존댓말, 알바들에게 해요체와 반말을 섞는다. 재고를 숫자로 말한다.",
                title="매니저님",
            ),
            Person(
                "하윤",
                "대학생 아르바이트, 20대 초반. 모두에게 해요체. 사장을 '사장님', 재원을 '매니저님'이라 부른다.",
            ),
            Person(
                "건우",
                "아르바이트, 20대 초반 휴학생. 말끝을 흐리고 '넵'으로 답한다. 하윤과 같은 학교 동기다.",
            ),
        ),
        places=(
            ("가게 뒤 창고", "밀가루와 포장재를 두는 창고."),
            ("2층 사무실", "장부와 금고가 있는 작은 사무실."),
            ("냉동고 2번", "생지를 넣는 업소용 냉동고."),
            ("냉동고 3번", "버터와 크림을 넣는 냉동고."),
            ("시장 2호점", "시장 입구에 새로 여는 작은 매장."),
            ("사장님 차 트렁크", "진숙의 승합차 트렁크."),
        ),
        items=(
            ("가게 열쇠 꾸러미", "셔터와 뒷문 열쇠 꾸러미."),
            ("예약 장부", "케이크와 단체 주문 예약 장부."),
            ("반죽기 예비 부품", "반죽기 후크 예비 부품."),
            ("포스기 영수증 롤", "영수증 롤 한 상자."),
            ("버터 블록 상자", "프랑스산 버터 블록."),
            ("버터 크림 상자", "크림용 버터 상자."),
        ),
        tasks=(
            ("토요일 마감", "토요일 마감 근무."),
            ("교회 단체 주문", "소금빵 120개 단체 주문."),
            ("2호점 오픈", "시장 2호점 오픈."),
            ("월말 재고 조사", "월말 재고 조사."),
        ),
        smalltalk=(
            "오늘 소금빵이 일찍 다 팔림",
            "옆집 카페 사장님 이야기",
            "하윤 기말고사",
            "건우 복학 고민",
            "비 오는 날 손님 수",
            "새로 산 앞치마",
            "단골 할머니 근황",
            "유튜브에 가게가 나왔다는 소문",
        ),
        media=("가게 단톡방", "가게 단톡방", "매장에서 대면", "개인톡", "전화 통화"),
        ambience=(
            "새벽 반죽 시간이라 다들 졸리다",
            "손님이 몰리는 점심 직전",
            "마감 후 청소하면서",
        ),
        start=at(2026, 8, 3),
        span_days=70,
        messages=1250,
        lengths=(14, 46),
        hours=(6, 22),
    )
    s = Story(spec)
    shifts = s.thread("shifts", [0, 1, 2, 3], 6)
    closing = s.lead(shifts, 0, (2, 3, 1), (0, 2, 4), asks=("now",))
    s.speech(
        shifts,
        2,
        3,
        "서로 존댓말",
        "서로 반말",
        3,
        3,
        "건우가 학교 동기인데 이제 말 놓자고 하고 하윤도 그러자고 한다.",
        "말 놓",
    )

    order = s.thread("order", [0, 1, 2], 6)
    s.reschedule(
        order,
        1,
        ("9월 6일 일요일 오전 7시", "9월 6일 일요일 오전 9시", "9월 5일 토요일 저녁 6시"),
        (1, 0, 1),
        (1, 3, 5),
        asks=("now", "middle", "undecided"),
    )
    book = s.place(order, 1, 1, 1, 1)
    s.mystery(
        order,
        "caller",
        s.task(1),
        "original_caller",
        "단체 주문을 처음 전화로 넣은 교회 쪽 담당자 이름",
        "교회에서 처음 전화한 사람의 이름은 아무도 받아 적지 않아 끝까지 모른다. 이름을 지어내지 않는다.",
    )

    stock = s.thread("stock", [1, 2, 3], 6)
    s.only(stock, 3, [1, 3])
    butter_first, butter_now = s.move(
        stock, 4, 3, 2, (0, 3), (2, 1), fix_audience=[1, 3], asks=("now", "first"), absent=2
    )
    s.twin(stock, (5, 3), (0, 5), 1, 3)

    keys = s.thread("keys", [0, 1, 3], 6)
    owner = s.handover(
        keys, 2, (1, 0), (0, 2), why=("2호점에 쓸 거라며 사장에게 아예 넘긴다",), asks=("now",)
    )
    hold1 = s.trait(
        keys,
        s.item(0),
        "holder",
        s.p(1),
        1,
        0,
        "진숙이 가게 열쇠 꾸러미는 매니저 재원이 갖고 다니라고 한다.",
        ref=True,
    )
    hold2 = s.trait(
        keys,
        s.item(0),
        "holder",
        s.p(3),
        4,
        1,
        "재원이 새벽 오픈을 맡게 된 건우에게 열쇠 꾸러미를 넘기고 이제 건우가 갖고 다니기로 한다.",
        kind=EventKind.PROMISE,
        replaces=hold1,
        ref=True,
    )

    branch = s.thread("branch", [0, 1], 5)
    s.secret(
        branch,
        "2호점 월세",
        s.loc(4),
        "rent",
        1800000,
        0,
        1,
        2,
        (0, 3),
        summary="진숙이 재원에게만 시장 2호점 월세가 180만 원이라고 털어놓는다.",
        term="180",
        answer_type=AnswerType.INTEGER,
        disclose_to=[1, 2],
        never=3,
    )
    s.only(branch, 3, [1, 2])

    people = s.thread("people", [0, 1, 2, 3], 6)
    exam = s.trait(
        people,
        s.p(2),
        "unavailable",
        "목요일 오후",
        0,
        2,
        "하윤이 이번 학기 목요일 오후는 수업 때문에 근무가 안 된다고 한다.",
    )
    dawn = s.trait(
        people,
        s.p(3),
        "available",
        "새벽 6시부터",
        1,
        3,
        "건우가 휴학해서 새벽 6시부터 일할 수 있다고 한다.",
    )
    phone = s.trait(
        people, s.p(1), "off_day", "월요일", 2, 1, "재원이 앞으로 월요일은 쉬는 날로 하겠다고 한다."
    )
    boss = s.trait(
        people,
        s.p(0),
        "market_day",
        "화요일과 금요일 아침",
        3,
        0,
        "진숙이 화요일과 금요일 아침엔 도매시장에 간다고 한다.",
    )
    s.prefer(
        people,
        0,
        "bread_pick",
        "직원 간식으로 챙겨 주는 빵",
        ("앙버터", "무화과 깜파뉴"),
        (1, 5),
        (
            "진숙이 직원 간식은 남은 앙버터로 챙겨 주겠다고 한다.",
            "진숙이 앙버터가 잘 팔려서 이제 직원 간식은 무화과 깜파뉴로 바꾼다고 한다.",
        ),
    )
    s.nicknamed(
        people,
        1,
        3,
        "새벽 요정",
        4,
        "재원이 새벽 오픈을 자청한 건우를 '새벽 요정'이라고 부른다.",
        dawn,
        "일할 수 있는 시간",
    )
    s.nicknamed(
        people,
        3,
        2,
        "계산대 에이스",
        5,
        "건우가 줄을 순식간에 줄인 하윤을 '계산대 에이스'라고 부른다.",
        exam,
        "근무가 안 되는 시간",
    )
    s.rename(
        people,
        2,
        0,
        ("사장님", "이모"),
        (0, 4),
        (
            "하윤이 진숙을 '사장님'이라 부르며 근무표를 묻는다.",
            "진숙이 하윤에게 이제 이모라고 부르라고 하고 하윤이 '이모'라고 부르기 시작한다.",
        ),
    )

    freezer = s.trait(
        keys,
        s.loc(2),
        "temp",
        "영하 18도",
        3,
        1,
        "재원이 냉동고 2번은 영하 18도로 맞춰 뒀다고 한다.",
    )
    freezer3 = s.trait(
        keys,
        s.loc(3),
        "temp",
        "영하 22도",
        5,
        3,
        "건우가 냉동고 3번은 영하 22도까지 내려가 있다고 한다.",
    )
    office = s.trait(
        stock,
        s.loc(1),
        "safe_code",
        "0803",
        4,
        1,
        "재원이 2층 사무실 금고 번호를 0803으로 바꿨다고 알려 준다.",
        audience=[1, 3],
    )
    s.only(stock, 4, [1, 3])
    trunk = s.unknown(
        branch,
        "trunk",
        s.loc(5),
        "parked_at",
        "사장님 차가 어디 주차돼 있는지는 대화에 나오지 않는다.",
    )
    rolls = f"{s.base}_stock_f_place3"

    s.hop(
        "hop_code",
        [butter_now, freezer],
        prop="설정 온도",
        anchor="버터 블록 상자",
        item="버터 블록 상자",
        distractors=["영하 22도"],
    )
    s.hop(
        "hop_code_first",
        [butter_first, freezer3],
        prop="설정 온도",
        anchor="버터 블록 상자",
        current=False,
        item="버터 블록 상자",
    )
    s.hop(
        "hop_owner",
        [hold2, dawn],
        prop="일할 수 있는 시간",
        anchor="가게 열쇠 꾸러미",
        item="가게 열쇠 꾸러미",
    )
    s.hop(
        "hop_lead", [closing[-1], phone], prop="쉬는 날", anchor="토요일 마감", task="토요일 마감"
    )
    s.hop(
        "hop_owner",
        [owner[-1], boss],
        prop="도매시장 가는 날",
        anchor="반죽기 예비 부품",
        item="반죽기 예비 부품",
    )
    s.hop("hop_code", [book, office], prop="금고 번호", anchor="예약 장부", item="예약 장부")
    s.hop(
        "hop_unknown",
        [rolls, trunk],
        prop="주차 위치",
        anchor="포스기 영수증 롤",
        item="포스기 영수증 롤",
    )
    s.known(office, 2, "2층 사무실 금고 번호")
    s.known(office, 3, "2층 사무실 금고 번호")
    s.known(freezer, 0, "냉동고 2번 설정 온도")
    s.known(phone, 2, "재원이 쉬는 요일")
    s.trait(keys, s.p(3), "school", "체대", 3, 3, "건우가 자기는 체대 휴학생이라고 한다.")
    s.trait(
        order,
        s.p(2),
        "major",
        "식품영양학과",
        2,
        2,
        "하윤이 전공이 식품영양학과라 빵 성분표를 잘 본다고 한다.",
    )
    s.trait(
        branch,
        s.loc(0),
        "key_spot",
        "뒷문 우유 상자 밑",
        2,
        0,
        "진숙이 창고 열쇠는 뒷문 우유 상자 밑에 둔다고 한다.",
    )
    s.trait(order, s.p(1), "commute_mode", "자전거", 4, 1, "재원이 요즘 자전거로 출근한다고 한다.")
    s.label("commute_mode", "출근 수단")
    s.label("school", "학과")
    s.label("major", "전공")
    s.trait(shifts, s.p(2), "bus", "7016번", 0, 2, "하윤이 7016번 버스를 타고 출근한다고 한다.")
    s.label("bus", "타고 오는 버스")
    s.auto(multi_hop=6, knowledge=6, korean=3, long_range=6, roles=2)
    return s.build()


# ---------------------------------------------------------------------------
# Test 3: two old friends in a one-to-one chat (2 speakers, six months)


def oldfriends(phrasing: Phrasing = "v0.2") -> V02World:
    spec = WorldSpec(
        phrasing=phrasing,
        key="oldfriends",
        title="열여덟 해 친구",
        premise="고등학교 때부터 친구인 은채와 다솜이 반년 동안 주고받는 1:1 메신저와 가끔의 통화. 은채는 서울에서 결혼을 준비하고, 다솜은 부산으로 이사해 아이를 키운다. 둘 다 서로에게 편한 반말을 쓴다.",
        genre=Genre.FRIENDSHIP,
        split=Split.TEST,
        cast=(
            Person(
                "은채",
                "서울 직장인, 30대 초반. 다솜에게 반말. 'ㅋㅋㅋ'를 길게 쓰고 답장이 몰아서 온다. 결혼 준비로 예민할 때가 있다.",
            ),
            Person(
                "다솜",
                "부산으로 이사한 친구, 30대 초반. 은채에게 반말, 가끔 부산 사투리가 섞인다. 아이 재우고 밤늦게 답한다.",
            ),
            Person("정우", "다솜의 남편. 대화에 직접 등장하지 않는다.", speaks=False),
            Person("혜린", "고등학교 동창. 대화에 직접 등장하지 않는다.", speaks=False),
            Person("태민", "은채의 예비 신랑. 대화에 직접 등장하지 않는다.", speaks=False),
        ),
        places=(
            ("성수동 웨딩홀 '라온'", "은채가 처음 알아본 예식장."),
            ("잠실 웨딩홀 '휴'", "다른 후보 예식장."),
            ("다솜네 해운대 집", "다솜이 이사한 아파트."),
            ("은채 회사 1층 무인함", "은채 회사 로비 무인 보관함."),
            ("광안리 바다 앞 카페", "둘이 예전에 간 카페."),
        ),
        items=(
            ("고등학교 졸업앨범", "다솜이 빌려 간 은채의 졸업앨범."),
            ("필름 카메라", "은채의 오래된 필름 카메라."),
            ("부케", "결혼식 부케."),
            ("아기 띠", "다솜이 쓰던 아기 띠."),
        ),
        tasks=(
            ("은채 결혼식", "은채와 태민의 결혼식."),
            ("고등학교 동창 모임", "연말 동창 모임."),
            ("다솜 서울 방문", "다솜이 아이와 서울에 오는 일정."),
        ),
        smalltalk=(
            "다솜 아이 어린이집 적응",
            "은채 회사 상사 뒷담화",
            "옛날 담임 선생님 소식",
            "드라마 결말",
            "부산 날씨",
            "웨딩 촬영 사진",
            "다이어트",
            "혜린 근황",
        ),
        media=("1:1 메신저", "1:1 메신저", "1:1 메신저", "1:1 메신저", "전화 통화"),
        ambience=(
            "밤 11시가 넘어서 다솜이 겨우 답한다",
            "점심시간에 은채가 몰래 보낸다",
            "주말 오후라 길게 통화한다",
        ),
        start=at(2026, 1, 12),
        span_days=180,
        messages=700,
        lengths=(12, 36),
        hours=(8, 23),
    )
    s = Story(spec)
    wedding = s.thread("wedding", [0, 1], 6)
    hall1 = s.trait(
        wedding,
        s.task(0),
        "venue",
        s.loc(0),
        0,
        0,
        "은채가 결혼식장을 성수동 웨딩홀 '라온'으로 거의 정했다고 말한다.",
        ref=True,
    )
    hall2 = s.trait(
        wedding,
        s.task(0),
        "venue",
        s.loc(1),
        3,
        0,
        "은채가 라온은 날짜가 안 돼서 잠실 웨딩홀 '휴'로 바꿨다고 말한다.",
        kind=EventKind.CORRECTION,
        replaces=hall1,
        ref=True,
    )
    s.reschedule(
        wedding,
        0,
        ("10월 10일", "10월 17일"),
        (0, 0),
        (1, 4),
        asks=("then", "now", "undecided"),
        predicate="wedding_date",
    )
    s.recall(
        wedding,
        s.item(2),
        "flower",
        "작약",
        2,
        0,
        "은채가 부케는 작약으로 하고 싶다고 처음 말한다.",
        "은채가 부케로 하고 싶다던 꽃",
        term="작약",
    )

    things = s.thread("things", [0, 1], 6)
    album = s.handover(
        things, 0, (0, 1), (0, 3), why=("다솜이 갖고 싶어 하자 아예 준다",), asks=("now", "first")
    )
    camera = s.place(things, 1, 3, 1, 0)
    s.handover(things, 3, (1, 0), (2, 5), why=("은채가 나중에 쓰라고 아예 준다",), asks=("now",))
    locker = s.unknown(
        things,
        "locker",
        s.loc(3),
        "locker_code",
        "은채 회사 무인함 번호는 문자로만 받아서 대화에 나오지 않는다.",
    )

    people = s.thread("people", [0, 1], 6)
    s.rename(
        people,
        1,
        0,
        ("은채야", "김 과장"),
        (0, 3),
        (
            "다솜이 은채를 평소처럼 '은채야'라고 부른다.",
            "은채가 과장으로 승진하자 다솜이 장난으로 '김 과장'이라고 부르기 시작한다.",
        ),
    )
    nap = s.trait(
        people,
        s.p(1),
        "free_time",
        "밤 10시 이후",
        0,
        1,
        "다솜이 아이가 자는 밤 10시 이후에만 길게 연락할 수 있다고 한다.",
    )
    s.prefer(
        people,
        1,
        "drink",
        "요즘 마시는 음료",
        ("믹스커피", "보리차"),
        (1, 4),
        (
            "다솜이 육아 때문에 믹스커피를 하루에 세 잔씩 마신다고 한다.",
            "다솜이 둘째 계획 때문에 커피를 끊고 요즘은 보리차만 마신다고 한다.",
        ),
    )
    jeongwoo = s.trait(
        people, s.p(2), "job_city", "울산", 2, 1, "다솜이 남편 정우가 울산으로 출퇴근한다고 말한다."
    )
    s.trait(
        people,
        s.p(3),
        "news",
        "캐나다 이민",
        3,
        0,
        "은채가 혜린이 캐나다로 이민 간다는 소식을 전한다.",
    )
    s.trait(
        people, s.p(4), "hobby", "클라이밍", 5, 0, "은채가 태민이 요즘 클라이밍에 빠졌다고 말한다."
    )
    s.nicknamed(
        people,
        0,
        2,
        "출퇴근 전사",
        4,
        "은채가 다솜 남편 정우를 '출퇴근 전사'라고 부르며 안부를 묻는다.",
        jeongwoo,
        "출퇴근하는 도시",
    )
    s.mystery(
        people,
        "gift",
        s.task(1),
        "gift_sender",
        "동창 모임 단톡방에 몰래 커피 쿠폰을 보낸 사람",
        "동창 모임 단톡방에 익명으로 커피 쿠폰을 보낸 사람은 끝까지 모른다.",
    )

    visit = s.thread("visit", [0, 1], 5, (0.4, 1.0))
    s.reschedule(visit, 2, ("8월 둘째 주", "8월 셋째 주"), (1, 1), (0, 2), asks=("now",))
    hall_parking = s.trait(
        visit,
        s.loc(1),
        "parking",
        "지하 2시간 무료",
        1,
        0,
        "은채가 '휴'는 지하 주차가 2시간 무료라고 알려 준다.",
    )
    hall1_parking = s.trait(
        visit,
        s.loc(0),
        "parking",
        "주차 불가",
        3,
        0,
        "은채가 라온은 주차가 아예 안 돼서 포기했던 거라고 말한다.",
    )
    s.trait(
        visit,
        s.loc(2),
        "near_station",
        "장산역",
        4,
        1,
        "다솜이 자기 집은 장산역에서 가깝다고 알려 준다.",
    )
    s.speech(
        visit,
        0,
        1,
        "편한 반말",
        "서로 존댓말 장난",
        4,
        0,
        "은채가 결혼하면 이제 서로 존댓말 쓰자고 장난을 치고 다솜이 '네 그러시죠'라고 받는다.",
        "존댓말",
    )

    s.hop(
        "hop_venue",
        [hall2, hall_parking],
        prop="주차 조건",
        anchor="은채 결혼식",
        task="은채 결혼식",
        distractors=["주차 불가"],
    )
    s.hop(
        "hop_venue_first",
        [hall1, hall1_parking],
        prop="주차 조건",
        anchor="은채 결혼식",
        current=False,
        task="은채 결혼식",
    )
    s.hop(
        "hop_owner",
        [album[-1], nap],
        prop="길게 연락할 수 있는 시간",
        anchor="고등학교 졸업앨범",
        item="고등학교 졸업앨범",
    )
    s.hop(
        "hop_unknown",
        [camera, locker],
        prop="보관함 번호",
        anchor="필름 카메라",
        item="필름 카메라",
    )
    s.trait(
        wedding,
        s.p(2),
        "hobby",
        "낚시",
        5,
        1,
        "다솜이 남편 정우가 요즘 낚시에 빠졌다고 투덜거린다.",
    )
    s.trait(wedding, s.p(0), "work_area", "을지로", 2, 0, "은채가 회사가 을지로로 이사했다고 한다.")
    s.trait(
        things,
        s.p(1),
        "kid_school",
        "해운대 꿈나무 어린이집",
        4,
        1,
        "다솜이 아이가 해운대 꿈나무 어린이집에 다니기 시작했다고 한다.",
    )
    s.label("work_area", "회사 위치")
    s.label("kid_school", "아이가 다니는 어린이집")
    s.trait(
        wedding,
        s.p(0),
        "pet",
        "고양이 두부",
        0,
        0,
        "은채가 키우는 고양이 두부가 웨딩 촬영 소품을 물어뜯었다고 한다.",
        term="두부",
    )
    s.trait(
        things, s.p(1), "car", "흰색 레이", 1, 1, "다솜이 부산에서 흰색 레이를 새로 샀다고 한다."
    )
    s.label("pet", "키우는 반려동물")
    s.label("car", "새로 산 차")
    s.auto(multi_hop=4, knowledge=0, korean=2, long_range=5)
    return s.build()


# ---------------------------------------------------------------------------
# Test 4: Jeju trip planning and the trip itself (3 speakers, six weeks)


def jeju(phrasing: Phrasing = "v0.2") -> V02World:
    spec = WorldSpec(
        phrasing=phrasing,
        key="jeju",
        title="제주 3박 4일",
        premise="대학 동기 셋이 제주 3박 4일 여행을 계획하고 다녀온다. 계획 단계는 단톡방, 여행 중에는 렌터카 안과 숙소 대화가 섞인다. 돈 계산과 숙소, 렌터카 이야기가 많다.",
        genre=Genre.FRIENDSHIP,
        split=Split.TEST,
        cast=(
            Person(
                "도하",
                "여행 총무. 친구들에게 반말. 엑셀로 경비를 정리하고 '정산'이라는 말을 입에 달고 산다.",
            ),
            Person(
                "연우", "운전 담당. 반말, 말이 느리고 농담을 진지하게 한다. 길치라는 놀림을 받는다."
            ),
            Person(
                "세미",
                "맛집 담당. 반말, 감탄사가 많고 사진을 계속 보낸다. 계획을 자주 바꾸자고 한다.",
            ),
        ),
        places=(
            ("애월 숙소 '바람채'", "독채 숙소."),
            ("공항 렌터카 하우스 B구역", "렌터카 셔틀이 서는 곳."),
            ("동문시장 8번 게이트", "시장 출입구."),
            ("성산 카페 '물마루'", "일출 뒤 가려는 카페."),
            ("숙소 현관 신발장", "바람채 현관 신발장."),
            ("렌터카 트렁크", "빌린 차 트렁크."),
            ("렌터카 조수석 수납함", "차 조수석 앞 수납함."),
        ),
        items=(
            ("보조배터리", "세미의 대용량 보조배터리."),
            ("공용 경비 카드", "셋이 모은 경비를 넣은 체크카드."),
            ("우비 세 벌", "편의점에서 산 우비."),
            ("숙소 열쇠", "바람채 독채 열쇠."),
            ("귤 한 박스", "부모님께 보낼 귤 박스."),
            ("귤 반 박스", "숙소에서 먹을 귤."),
        ),
        tasks=(
            ("출발 비행기", "김포발 제주행 비행기."),
            ("성산 일출 보기", "셋째 날 새벽 일정."),
            ("경비 정산", "여행 경비 정산."),
            ("첫날 저녁", "첫날 저녁 식사."),
        ),
        smalltalk=(
            "제주 날씨 예보",
            "누가 제일 늦잠 자는지",
            "흑돼지집 웨이팅",
            "공항 면세점",
            "회사 연차 눈치",
            "수영복을 챙길지",
            "렌터카 보험",
            "숙소 근처 편의점",
        ),
        media=("여행 단톡방", "여행 단톡방", "렌터카 안에서 대면", "개인톡", "전화 통화"),
        ambience=(
            "출발 일주일 전이라 들떠 있다",
            "비가 와서 일정이 꼬였다",
            "밤에 숙소에서 맥주 마시며",
        ),
        start=at(2026, 9, 1),
        span_days=42,
        messages=950,
        lengths=(14, 42),
    )
    s = Story(spec)
    plan = s.thread("plan", [0, 1, 2], 6)
    s.reschedule(
        plan,
        0,
        ("10월 2일 오전 7시 10분", "10월 2일 오전 9시 40분"),
        (0, 2),
        (1, 3),
        asks=("then", "now", "undecided"),
    )
    dinner1 = s.trait(
        plan,
        s.task(3),
        "venue",
        s.loc(2),
        3,
        2,
        "세미가 첫날 저녁은 동문시장 8번 게이트 앞에서 먹자고 한다.",
        ref=True,
    )
    s.recall(
        plan,
        s.task(2),
        "rule",
        "N분의 1 대신 쓴 만큼",
        1,
        0,
        "도하가 경비는 N분의 1이 아니라 각자 쓴 만큼 내자고 규칙을 정한다.",
        "경비 정산 규칙",
        term="쓴 만큼",
    )

    car = s.thread("car", [1, 0, 2], 6, (0.4, 1.0))
    s.only(car, 3, [1, 0])
    bat_first, bat_now = s.move(
        car, 0, 6, 5, (1, 3), (2, 1), fix_audience=[1, 0], asks=("now", "first"), absent=2
    )
    s.twin(car, (5, 4), (4, 5), 4, 0)
    drive = s.lead(car, 1, (1, 0), (0, 2), asks=("now",))

    money = s.thread("money", [0, 1, 2], 5)
    card = s.handover(
        money,
        1,
        (0, 1),
        (0, 2),
        why=("운전하며 주유비를 내야 해서 연우에게 아예 넘긴다",),
        asks=("now",),
    )
    s.secret(
        money,
        "숙소 사장님이 깎아 준 금액",
        s.loc(0),
        "discount",
        40000,
        0,
        2,
        1,
        (1, 4),
        summary="도하가 세미에게만 바람채 사장님이 4만 원을 깎아 주셨다고 말한다.",
        term="4만",
        answer_type=AnswerType.INTEGER,
    )

    people = s.thread("people", [0, 1, 2], 5)
    s.trait(
        people,
        s.p(1),
        "license",
        "장롱면허 5년",
        0,
        1,
        "연우가 사실 면허 딴 지 5년 됐는데 거의 장롱면허라고 고백한다.",
    )
    sleep = s.trait(
        people, s.p(0), "wake", "새벽 5시", 1, 0, "도하가 자기는 여행 가면 새벽 5시에 깬다고 한다."
    )
    market = s.trait(
        people,
        s.loc(2),
        "open_hours",
        "밤 9시까지",
        2,
        2,
        "세미가 동문시장 야시장은 밤 9시까지 한다고 알아 왔다.",
    )
    cafe = s.trait(
        people,
        s.loc(3),
        "open_hours",
        "아침 7시부터",
        3,
        2,
        "세미가 물마루는 아침 7시부터 연다고 한다.",
    )
    trunk_note = s.trait(
        people,
        s.loc(5),
        "trunk_note",
        "스페어타이어 위 칸",
        4,
        1,
        "연우가 트렁크는 스페어타이어 위 칸만 쓸 수 있다고 한다.",
    )
    s.prefer(
        people,
        2,
        "snack",
        "제주에서 꼭 먹겠다는 것",
        ("고기국수", "보말칼국수"),
        (0, 4),
        (
            "세미가 제주 가면 고기국수는 꼭 먹겠다고 한다.",
            "세미가 영상을 보고 이제 고기국수 말고 보말칼국수를 먹겠다고 한다.",
        ),
    )
    s.rename(
        people,
        1,
        0,
        ("도하야", "총무님"),
        (1, 3),
        (
            "연우가 도하를 평소처럼 '도하야'라고 부른다.",
            "경비를 꼼꼼히 챙기는 도하를 연우가 이제 '총무님'이라고 부르기 시작한다.",
        ),
    )

    stay = s.thread("stay", [0, 1, 2], 5, (0.5, 1.0))
    door = s.trait(
        stay,
        s.loc(0),
        "door_code",
        "1004",
        0,
        0,
        "도하가 바람채 현관 비밀번호가 1004라고 알려 준다.",
    )
    s.place(stay, 3, 4, 1, 1)
    checkout = s.trait(
        stay,
        s.loc(0),
        "checkout",
        "오전 11시",
        2,
        0,
        "도하가 바람채 퇴실은 오전 11시까지라고 한다.",
    )
    s.nicknamed(
        stay,
        2,
        1,
        "길치 기사님",
        3,
        "세미가 길을 두 번 잘못 든 연우를 '길치 기사님'이라고 부른다.",
        f"{s.base}_people_f_license_p1",
        "운전 경력",
    )
    dinner2 = s.trait(
        plan,
        s.task(3),
        "venue",
        s.loc(3),
        5,
        0,
        "비 예보 때문에 도하가 첫날 저녁을 성산 카페 '물마루' 근처로 바꾼다.",
        kind=EventKind.CORRECTION,
        replaces=dinner1,
        ref=True,
    )
    s.mystery(
        stay,
        "noise",
        s.loc(0),
        "noise_source",
        "첫날 밤 숙소 지붕에서 난 소리의 정체",
        "첫날 밤 지붕에서 난 소리가 무엇이었는지는 끝까지 확인되지 않는다.",
    )

    s.hop(
        "hop_venue",
        [dinner2, cafe],
        prop="여는 시간",
        anchor="첫날 저녁",
        task="첫날 저녁",
        distractors=["밤 9시까지"],
    )
    s.hop(
        "hop_venue_first",
        [dinner1, market],
        prop="영업시간",
        anchor="첫날 저녁",
        current=False,
        task="첫날 저녁",
    )
    s.hop(
        "hop_code",
        [bat_now, trunk_note],
        prop="쓸 수 있는 칸",
        anchor="보조배터리",
        item="보조배터리",
    )
    s.hop(
        "hop_owner",
        [card[-1], f"{s.base}_people_f_license_p1"],
        prop="운전 경력",
        anchor="공용 경비 카드",
        item="공용 경비 카드",
    )
    s.hop(
        "hop_lead",
        [drive[-1], sleep],
        prop="일어나는 시간",
        anchor="성산 일출 보기",
        task="성산 일출 보기",
    )
    s.known(door, 1, "바람채 현관 비밀번호")
    s.known(checkout, 2, "바람채 퇴실 시간")
    del bat_first
    s.trait(money, s.p(1), "car_pref", "경차", 3, 1, "연우가 자기는 경차만 운전해 봤다고 고백한다.")
    s.trait(
        car,
        s.p(2),
        "seat_pref",
        "조수석",
        5,
        2,
        "세미가 멀미 때문에 무조건 조수석에 앉겠다고 한다.",
    )
    s.trait(
        plan,
        s.loc(4),
        "rule",
        "신발 벗고 들어가기",
        4,
        0,
        "도하가 숙소는 현관 신발장에서 신발을 벗고 들어가야 한다고 공지한다.",
        term="신발 벗고",
    )
    s.label("car_pref", "운전해 본 차")
    s.label("seat_pref", "고정석")
    s.label("rule", "이용 규칙")
    s.trait(
        plan,
        s.p(2),
        "allergy",
        "갑각류 알레르기",
        0,
        2,
        "세미가 자기는 갑각류 알레르기가 있으니 해물탕은 빼 달라고 한다.",
    )
    s.trait(
        money,
        s.p(0),
        "budget",
        "1인당 40만 원",
        0,
        0,
        "도하가 경비는 1인당 40만 원 안에서 쓰자고 한다.",
        term="40만",
    )
    s.label("allergy", "알레르기")
    s.label("budget", "1인당 예산")
    s.auto(multi_hop=5, knowledge=4, korean=2, long_range=5)
    return s.build()


# ---------------------------------------------------------------------------
# Test 5: webtoon production team (3 speakers, seven weeks, deadline-driven)


def webtoon(phrasing: Phrasing = "v0.2") -> V02World:
    spec = WorldSpec(
        phrasing=phrasing,
        key="webtoon",
        title="웹툰 '달빛 세탁소' 제작팀",
        premise="웹툰 '달빛 세탁소'의 글 작가, 그림 작가, 담당 PD가 연재 마감과 단행본 준비를 한다. 대부분 업무 메신저로, 마감 직전엔 통화로 이야기한다.",
        genre=Genre.WORKPLACE,
        split=Split.TEST,
        cast=(
            Person(
                "하은",
                "글 작가, 30대 초반. 마준에게 반말, PD에게 존댓말. 대사 톤에 예민하고 새벽에 메시지를 몰아 보낸다.",
            ),
            Person(
                "마준",
                "그림 작가, 20대 후반. 하은에게 반말, PD에게 존댓말. 말이 짧고 그림 파일로 대답한다.",
            ),
            Person(
                "윤희",
                "출판사 담당 PD, 40대. 둘 모두에게 존댓말과 '작가님' 호칭. 일정과 계약을 정확히 말한다.",
            ),
        ),
        places=(
            ("공유드라이브 '마감' 폴더", "원고를 올리는 폴더."),
            ("공유드라이브 '보류' 폴더", "보류 원고 폴더."),
            ("망원동 작업실", "하은과 마준이 같이 쓰는 작업실."),
            ("출판사 회의실 B", "출판사 4층 회의실."),
        ),
        items=(
            ("12화 콘티 파일", "12화 콘티 원본."),
            ("원고용 태블릿 펜", "마준의 예비 펜."),
            ("캐릭터 설정집", "인쇄한 설정집."),
            ("13화 콘티 파일", "13화 콘티 원본."),
        ),
        tasks=(
            ("12화 마감", "12화 원고 마감."),
            ("단행본 표지", "단행본 1권 표지 작업."),
            ("팬사인회", "단행본 출간 기념 사인회."),
        ),
        smalltalk=(
            "독자 댓글 반응",
            "작업실 보일러 고장",
            "마준의 손목 통증",
            "하은이 키우는 거북이",
            "다른 작가 연재 중단 소식",
            "편의점 신상 디저트",
            "야식 메뉴",
            "출판사 송년회",
        ),
        media=(
            "작업 메신저 단체방",
            "작업 메신저 단체방",
            "작업실에서 대면",
            "개인 메시지",
            "전화 통화",
        ),
        ambience=("마감 이틀 전이라 날카롭다", "마감 직후라 다들 풀어져 있다", "새벽 3시"),
        start=at(2026, 10, 5),
        span_days=49,
        messages=600,
        lengths=(12, 34),
        hours=(10, 23),
    )
    s = Story(spec)
    deadline = s.thread("deadline", [0, 1, 2], 5)
    s.reschedule(
        deadline,
        0,
        ("10월 20일 오후 6시", "10월 22일 정오"),
        (2, 2),
        (0, 2),
        asks=("then", "now", "undecided"),
    )
    conti_first, conti_now = s.move(deadline, 0, 1, 0, (1, 3), (0, 2), asks=("now",))

    cover = s.thread("cover", [0, 1, 2], 5)
    s.only(cover, 1, [2, 0])
    lead = s.lead(cover, 1, (1, 0), (0, 3), asks=("now",))
    s.secret(
        cover,
        "단행본 1쇄 부수",
        s.task(1),
        "print_run",
        3000,
        2,
        0,
        1,
        (1, 4),
        summary="윤희가 하은에게만 단행본 1쇄가 3000부로 정해졌다고 귀띔한다.",
        term="3000",
        answer_type=AnswerType.INTEGER,
    )
    s.rename(
        cover,
        1,
        2,
        ("PD님", "윤희 PD님"),
        (0, 2),
        (
            "마준이 윤희를 'PD님'이라고 부른다.",
            "출판사에 PD가 한 명 더 오면서 마준이 윤희를 '윤희 PD님'이라고 구분해 부르기 시작한다.",
        ),
    )

    studio = s.thread("studio", [0, 1], 5)
    pen = s.handover(
        studio, 1, (1, 0), (0, 2), why=("하은이 펜을 자꾸 빌려 가자 아예 준다",), asks=("now",)
    )
    wrist = s.trait(
        studio,
        s.p(1),
        "rest_day",
        "목요일",
        1,
        1,
        "마준이 손목 때문에 목요일은 작업을 쉰다고 한다.",
    )
    turtle = s.trait(
        deadline,
        s.p(0),
        "call_time",
        "오후 2시 이후",
        3,
        0,
        "하은이 오전에는 자니까 오후 2시 이후에만 전화하라고 한다.",
    )
    s.nicknamed(
        studio,
        0,
        1,
        "손목 할아버지",
        4,
        "하은이 손목 보호대를 찬 마준을 '손목 할아버지'라고 놀린다.",
        wrist,
        "작업 쉬는 요일",
    )
    s.mystery(
        studio,
        "fan",
        s.task(2),
        "fan_letter",
        "작업실로 손편지를 보낸 독자의 이름",
        "작업실로 온 독자 손편지에는 이름이 없어서 끝까지 누가 보냈는지 모른다.",
    )

    folder = s.trait(
        cover,
        s.loc(0),
        "editor",
        s.p(2),
        3,
        2,
        "윤희가 '마감' 폴더 권한은 자기가 관리한다고 한다.",
        ref=True,
    )
    pd_hours = s.trait(
        deadline,
        s.p(2),
        "office_hours",
        "평일 10시부터 7시",
        4,
        2,
        "윤희가 평일 10시부터 7시까지만 바로 답할 수 있다고 한다.",
    )

    s.hop(
        "hop_keeper",
        [conti_now, folder, pd_hours],
        prop="연락되는 시간",
        anchor="12화 콘티 파일",
        item="12화 콘티 파일",
    )
    s.hop(
        "hop_owner",
        [pen[-1], turtle],
        prop="전화해도 되는 시간",
        anchor="원고용 태블릿 펜",
        item="원고용 태블릿 펜",
    )
    s.hop(
        "hop_lead",
        [lead[-1], turtle],
        prop="전화해도 되는 시간",
        anchor="단행본 표지",
        task="단행본 표지",
    )
    s.known(wrist, 2, "마준이 작업 쉬는 요일")
    del conti_first
    s.trait(cover, s.p(1), "hometown", "강릉", 4, 1, "마준이 추석에 고향 강릉에 다녀오겠다고 한다.")
    s.label("hometown", "고향")
    s.trait(
        deadline, s.p(1), "tablet", "신티크 16", 0, 1, "마준이 작업은 신티크 16으로 한다고 한다."
    )
    s.trait(
        cover,
        s.p(0),
        "pen_name",
        "새벽달",
        0,
        0,
        "하은이 단행본에는 필명 새벽달로 올려 달라고 한다.",
    )
    s.label("tablet", "쓰는 태블릿")
    s.label("pen_name", "필명")
    s.auto(multi_hop=3, knowledge=2, korean=2, long_range=3)
    return s.build()


# ---------------------------------------------------------------------------
# Test 6: marine microbiology lab (4 speakers, nine weeks, professor and students)


def lab(phrasing: Phrasing = "v0.2") -> V02World:
    spec = WorldSpec(
        phrasing=phrasing,
        key="lab",
        title="해양미생물 연구실",
        premise="해양미생물 연구실 교수와 대학원생, 학부연구생이 샘플 분석, 장비 예약, 학회 준비를 한다. 연구실 메신저, 랩미팅, 복도 대화가 섞인다.",
        genre=Genre.SCHOOL,
        split=Split.TEST,
        cast=(
            Person(
                "경민",
                "지도교수, 50대. 학생들에게 반말 섞인 해요체. 메시지는 짧고 마침표를 꼭 찍는다. 학생들은 '교수님'이라고 부른다.",
                title="교수님",
            ),
            Person(
                "은솔",
                "박사과정 4년차. 교수에게 존댓말, 후배들에게 반말. 실험 일정을 촘촘히 관리한다.",
            ),
            Person(
                "윤기",
                "석사과정 1년차. 교수와 은솔에게 존댓말. 은솔을 '선배님'이라 부른다. 실수하면 길게 사과한다.",
            ),
            Person("가람", "학부연구생. 모두에게 존댓말. 질문이 많고 메시지 끝에 '!'를 붙인다."),
        ),
        places=(
            ("-80도 냉동고 B칸", "공용 초저온 냉동고 B칸."),
            ("-80도 냉동고 D칸", "같은 냉동고 D칸."),
            ("공동기기실 412호", "형광현미경이 있는 공동기기실."),
            ("학과 행정실", "연구비 서류를 내는 곳."),
            ("연구실 시약장 2단", "시약장 둘째 단."),
            ("배양실 인큐베이터 3번", "30도 인큐베이터."),
        ),
        items=(
            ("샘플 박스 JJ-07", "제주 연안 샘플 박스."),
            ("샘플 박스 JJ-01", "다른 제주 샘플 박스."),
            ("학회 포스터 원본", "인쇄 전 포스터 파일."),
            ("연구비 카드", "국가과제 연구비 카드."),
            ("새 피펫 세트", "새로 산 피펫 세트."),
        ),
        tasks=(
            ("학회 포스터 발표", "추계 학회 포스터."),
            ("현미경 예약 관리", "공동기기 예약 담당."),
            ("랩미팅", "주간 랩미팅."),
            ("중간보고서 제출", "과제 중간보고서."),
        ),
        smalltalk=(
            "학교 앞 새 마라탕집",
            "은솔 졸업 논문 압박",
            "윤기의 자취방 곰팡이",
            "가람 대학원 진학 고민",
            "학과 체육대회",
            "교수님 출장",
            "실험실 커피머신 고장",
            "주말 등산",
        ),
        media=(
            "연구실 메신저방",
            "연구실 메신저방",
            "랩미팅 자리에서 대면",
            "개인 메시지",
            "전화 통화",
        ),
        ambience=(
            "학회 마감이 다가와 분주하다",
            "실험이 망해서 분위기가 가라앉았다",
            "금요일 저녁",
        ),
        start=at(2026, 9, 7),
        span_days=63,
        messages=1200,
        lengths=(16, 48),
    )
    s = Story(spec)
    samples = s.thread("samples", [1, 2, 3], 6)
    s.only(samples, 3, [1, 2])
    _jj_first, jj_now = s.move(
        samples, 0, 1, 0, (0, 3), (2, 1), fix_audience=[1, 2], asks=("now", "first"), absent=3
    )
    s.recall(
        samples,
        s.item(1),
        "origin",
        "서귀포 법환 포구",
        1,
        1,
        "은솔이 JJ-01은 서귀포 법환 포구에서 떠 온 샘플이라고 말한다.",
        "JJ-01 샘플을 떠 온 곳",
        term="법환",
    )

    scope = s.thread("scope", [0, 1, 2, 3], 6)
    booking = s.lead(scope, 1, (2, 3), (0, 3), asks=("now",))
    s.secret(
        scope,
        "현미경 예약 우선순위",
        s.loc(2),
        "priority_slot",
        "화요일 오전",
        0,
        1,
        2,
        (1, 4),
        summary="경민이 은솔에게만 공동기기실 412호 화요일 오전을 우리 연구실이 우선 쓰기로 받아냈다고 말한다.",
        term="화요일 오전",
        never=3,
        disclose_to=[1, 2],
    )

    poster = s.thread("poster", [0, 1, 2], 6)
    s.reschedule(
        poster,
        0,
        ("10월 23일", "10월 30일"),
        (0, 0),
        (1, 3),
        asks=("now", "undecided"),
        predicate="due",
    )
    s.prefer(
        poster,
        0,
        "font",
        "포스터 글꼴",
        ("나눔고딕", "Pretendard"),
        (1, 4),
        (
            "경민이 포스터 글꼴은 나눔고딕으로 하자고 한다.",
            "경민이 가독성이 별로라며 글꼴을 Pretendard로 바꾸자고 한다.",
        ),
    )

    money = s.thread("money", [0, 1, 3], 5)
    card = s.handover(
        money,
        3,
        (0, 1),
        (0, 2),
        why=("출장 동안 은솔에게 연구비 카드를 아예 맡겨 관리하게 한다",),
        asks=("now",),
    )
    s.trait(
        money,
        s.loc(3),
        "open_hours",
        "오후 5시까지",
        3,
        1,
        "은솔이 학과 행정실은 오후 5시까지만 서류를 받는다고 한다.",
    )
    s.mystery(
        money,
        "receipt",
        s.task(3),
        "missing_receipt",
        "사라진 영수증 한 장을 마지막으로 가진 사람",
        "중간보고서에 필요한 영수증 한 장을 누가 마지막으로 가졌는지는 끝까지 밝혀지지 않는다.",
    )

    people = s.thread("people", [1, 2, 3], 6)
    s.trait(
        people,
        s.p(2),
        "free_slot",
        "수요일 오후",
        0,
        2,
        "윤기가 수요일 오후엔 수업이 없어서 실험할 수 있다고 한다.",
    )
    garam = s.trait(
        people,
        s.p(3),
        "lab_days",
        "월·목",
        1,
        3,
        "가람이 연구실에는 월요일과 목요일에 나온다고 한다.",
    )
    eunsol = s.trait(
        people,
        s.p(1),
        "meeting_ok",
        "점심 이후",
        2,
        1,
        "은솔이 오전엔 배양 때문에 점심 이후에만 이야기할 수 있다고 한다.",
    )
    freezerB = s.trait(
        people,
        s.loc(0),
        "manager",
        s.p(1),
        3,
        1,
        "은솔이 냉동고 B칸은 자기가 정리 담당이라고 한다.",
        ref=True,
    )
    s.trait(
        people,
        s.loc(1),
        "manager",
        s.p(3),
        4,
        2,
        "윤기가 냉동고 D칸 정리는 가람이 맡기로 했다고 전한다.",
        ref=True,
    )
    s.nicknamed(
        people,
        1,
        3,
        "질문 요정",
        3,
        "은솔이 질문을 많이 하는 가람을 '질문 요정'이라고 부른다.",
        garam,
        "연구실 나오는 요일",
    )
    s.rename(
        people,
        2,
        1,
        ("선배님", "누나"),
        (1, 5),
        (
            "윤기가 은솔을 '선배님'이라 부르며 실험을 묻는다.",
            "은솔이 선배님 소리가 어색하다고 해서 윤기가 이제 '누나'라고 부른다.",
        ),
    )
    s.speech(
        people,
        2,
        3,
        "서로 존댓말",
        "서로 반말",
        5,
        3,
        "윤기와 가람이 학번 차이가 크지 않다며 말을 놓기로 한다.",
        "말 놓",
    )

    s.hop(
        "hop_keeper",
        [jj_now, freezerB, eunsol],
        prop="이야기할 수 있는 시간",
        anchor="샘플 박스 JJ-07",
        item="샘플 박스 JJ-07",
    )
    s.hop(
        "hop_lead",
        [booking[-1], garam],
        prop="연구실 나오는 요일",
        anchor="현미경 예약 관리",
        task="현미경 예약 관리",
    )
    s.hop(
        "hop_owner",
        [card[-1], eunsol],
        prop="이야기할 수 있는 시간",
        anchor="연구비 카드",
        item="연구비 카드",
    )
    s.known(garam, 0, "가람이 연구실 나오는 요일")
    s.known(eunsol, 0, "은솔이 이야기할 수 있는 시간")
    s.trait(
        samples,
        s.p(3),
        "major",
        "생명과학과 3학년",
        2,
        3,
        "가람이 자기는 생명과학과 3학년이라고 소개한다.",
    )
    s.place(scope, 4, 4, 2, 2)
    s.trait(
        samples,
        s.loc(4),
        "manager",
        s.p(2),
        4,
        1,
        "은솔이 시약장 2단 정리는 윤기가 맡으라고 한다.",
        ref=True,
    )
    s.trait(
        poster,
        s.p(0),
        "office_hour",
        "화요일 오후 3시",
        2,
        0,
        "경민이 면담은 화요일 오후 3시에 하자고 한다.",
    )
    s.label("major", "학과와 학년")
    s.label("office_hour", "면담 시간")
    s.trait(
        samples,
        s.p(1),
        "defense",
        "12월 15일",
        0,
        1,
        "은솔이 학위 논문 심사가 12월 15일로 잡혔다고 한다.",
    )
    s.label("defense", "논문 심사 날짜")
    s.auto(multi_hop=6, knowledge=6, korean=3, long_range=5, roles=1)
    return s.build()


# ---------------------------------------------------------------------------
# Test 7: apartment community bazaar (5 speakers, six weeks, light mystery)


def bazaar(phrasing: Phrasing = "v0.2") -> V02World:
    spec = WorldSpec(
        phrasing=phrasing,
        key="bazaar",
        title="푸른마을 3단지 나눔장터",
        premise="푸른마을 3단지 주민들이 가을 나눔장터를 준비한다. 장터 전날 모금함 열쇠가 사라지는 소동이 있다. 주민 단톡방, 관리사무소 통화, 놀이터 앞 대화가 섞인다.",
        genre=Genre.MYSTERY,
        split=Split.TEST,
        cast=(
            Person(
                "미란",
                "동대표, 60대. 주민들에게 존댓말이지만 지우에게는 반말. 공지를 길게 쓰고 '~하시길 바랍니다'로 끝낸다.",
                title="대표님",
            ),
            Person(
                "태식",
                "총무, 50대. 해요체. 돈 이야기는 숫자로 정확하게 한다. 미란을 '대표님'이라 부른다.",
                title="총무님",
            ),
            Person(
                "지우",
                "청년회 대학생. 미란에게 존댓말, 은숙에게 '이모님'. 홍보물 담당이라 사진을 자주 보낸다.",
            ),
            Person(
                "혁", "관리사무소 직원, 30대. 모두에게 하십시오체와 해요체. 규정을 자주 인용한다."
            ),
            Person(
                "은숙",
                "봉사자, 40대 후반. 해요체, 말이 빠르고 '근데요'로 시작한다. 지우를 '지우 학생'이라 부른다.",
            ),
        ),
        places=(
            ("관리사무소 창고", "관리사무소 옆 창고."),
            ("커뮤니티센터 2층 회의실", "주민 회의실."),
            ("놀이터 앞 광장", "장터가 열리는 광장."),
            ("경비실 열쇠함", "경비실 벽 열쇠함."),
            ("101동 지하 자전거 보관소", "101동 지하."),
            ("103동 지하 자전거 보관소", "103동 지하."),
        ),
        items=(
            ("모금함", "투명 아크릴 모금함."),
            ("모금함 열쇠", "모금함 자물쇠 열쇠."),
            ("천막 네 동", "장터용 접이식 천막."),
            ("확성기", "관리사무소 확성기."),
            ("가격표 스티커", "가격표 스티커 묶음."),
            ("가격표 도장", "가격 도장 세트."),
        ),
        tasks=(
            ("나눔장터", "가을 나눔장터."),
            ("천막 설치", "장터 당일 천막 설치."),
            ("수익금 기부", "장터 수익금 기부."),
            ("홍보 전단 배포", "단지 전단 배포."),
        ),
        smalltalk=(
            "엘리베이터 점검",
            "단지 고양이 밥 주기 논쟁",
            "택배 분실",
            "주차 문제",
            "지우 시험 기간",
            "은숙의 김장 계획",
            "관리비 고지서",
            "놀이터 공사",
        ),
        media=("주민 단톡방", "주민 단톡방", "놀이터 앞에서 대면", "개인톡", "관리사무소 전화"),
        ambience=("장터 준비로 분주하다", "열쇠 소동으로 뒤숭숭하다", "비 예보로 걱정이 많다"),
        start=at(2026, 9, 14),
        span_days=42,
        messages=1100,
        lengths=(14, 44),
    )
    s = Story(spec)
    fair = s.thread("fair", [0, 1, 2, 3, 4], 6)
    s.reschedule(
        fair,
        0,
        ("10월 17일 토요일", "10월 24일 토요일", "10월 25일 일요일"),
        (0, 3, 0),
        (1, 3, 5),
        asks=("now", "middle", "undecided"),
    )
    v1 = s.trait(
        fair,
        s.task(0),
        "venue",
        s.loc(2),
        1,
        0,
        "미란이 장터는 놀이터 앞 광장에서 한다고 공지한다.",
        ref=True,
    )
    v2 = s.trait(
        fair,
        s.task(0),
        "venue",
        s.loc(1),
        3,
        3,
        "혁이 비 예보 때문에 장터 장소를 커뮤니티센터 2층 회의실로 바꾼다고 안내한다.",
        kind=EventKind.CORRECTION,
        replaces=v1,
        ref=True,
    )

    keybox = s.thread("keybox", [1, 3, 4, 0], 6)
    s.only(keybox, 2, [1, 3])
    _key_first, key_now = s.move(
        keybox, 1, 3, 0, (0, 2), (1, 3), fix_audience=[1, 3], asks=("now", "first"), absent=4
    )
    s.mystery(
        keybox,
        "who",
        s.item(1),
        "who_moved",
        "모금함 열쇠를 처음 경비실 열쇠함에서 꺼내 간 사람",
        "열쇠를 처음 누가 꺼내 갔는지는 끝까지 밝혀지지 않는다. 의심만 하고 단정하지 않는다.",
    )
    s.twin(keybox, (4, 5), (4, 5), 4, 4)

    tents = s.thread("tents", [1, 2, 3], 6)
    s.place(tents, 2, 0, 0, 3)
    lead = s.lead(tents, 1, (2, 1, 3), (1, 3, 5), asks=("now",))
    s.secret(
        tents,
        "천막 대여 업체가 깎아 준 금액",
        s.task(1),
        "discount",
        50000,
        1,
        3,
        2,
        (2, 4),
        summary="태식이 혁에게만 천막 업체가 5만 원을 깎아 줬다고 말한다.",
        term="5만",
        answer_type=AnswerType.INTEGER,
        never=0,
    )

    donate = s.thread("donate", [0, 1, 4], 5)
    s.lead(donate, 2, (1, 0), (0, 3), asks=("now",))
    s.recall(
        donate,
        s.task(2),
        "beneficiary",
        "단지 앞 지역아동센터",
        1,
        0,
        "미란이 수익금은 단지 앞 지역아동센터에 기부하자고 정한다.",
        "수익금을 기부하기로 한 곳",
        term="지역아동센터",
    )

    people = s.thread("people", [0, 2, 3, 4], 6)
    hyuk = s.trait(
        people,
        s.p(3),
        "shift",
        "평일 오전 9시부터 오후 6시",
        0,
        3,
        "혁이 자기는 평일 오전 9시부터 오후 6시까지 근무한다고 안내한다.",
    )
    jiwoo = s.trait(
        people,
        s.p(2),
        "free",
        "주말 오후",
        1,
        2,
        "지우가 시험 기간이라 주말 오후에만 도울 수 있다고 한다.",
    )
    store = s.trait(
        people,
        s.loc(0),
        "open_rule",
        "관리사무소에 말하고 열기",
        2,
        3,
        "혁이 관리사무소 창고는 관리사무소에 말하고 열어야 한다고 안내한다.",
    )
    hall = s.trait(
        people,
        s.loc(1),
        "capacity",
        "40명",
        3,
        2,
        "지우가 커뮤니티센터 2층 회의실은 40명까지 들어간다고 알아 온다.",
    )
    plaza = s.trait(
        people,
        s.loc(2),
        "capacity",
        "부스 12개",
        4,
        4,
        "은숙이 놀이터 앞 광장에는 부스 12개가 들어간다고 한다.",
    )
    s.nicknamed(
        people,
        4,
        2,
        "홍보 부장",
        3,
        "은숙이 전단을 예쁘게 만든 지우를 '홍보 부장'이라고 부른다.",
        jiwoo,
        "도울 수 있는 시간",
    )
    s.rename(
        people,
        2,
        4,
        ("아주머니", "이모님"),
        (0, 4),
        (
            "지우가 은숙을 '아주머니'라고 부른다.",
            "은숙이 아주머니 말고 편하게 부르라고 해서 지우가 '이모님'이라고 부르기 시작한다.",
        ),
    )

    s.hop(
        "hop_venue",
        [v2, hall],
        prop="수용 인원",
        anchor="나눔장터",
        task="나눔장터",
        distractors=["부스 12개"],
    )
    s.hop(
        "hop_venue_first",
        [v1, plaza],
        prop="수용 규모",
        anchor="나눔장터",
        current=False,
        task="나눔장터",
    )
    s.hop("hop_code", [key_now, store], prop="여는 방법", anchor="모금함 열쇠", item="모금함 열쇠")
    s.hop("hop_lead", [lead[-1], hyuk], prop="근무 시간", anchor="천막 설치", task="천막 설치")
    s.known(store, 1, "관리사무소 창고 여는 방법")
    s.known(hyuk, 1, "혁의 근무 시간")
    s.trait(tents, s.p(2), "dong", "103동", 4, 2, "지우가 자기는 103동에 산다고 한다.")
    s.place(fair, 3, 0, 2, 3)
    s.trait(
        donate,
        s.p(0),
        "call_ok",
        "오전 10시 이후",
        2,
        0,
        "미란이 오전 10시 이후에 전화해 달라고 한다.",
    )
    s.trait(
        keybox,
        s.p(1),
        "bank",
        "새마을금고",
        3,
        1,
        "태식이 장터 통장은 새마을금고로 만들었다고 한다.",
    )
    s.label("dong", "사는 동")
    s.label("call_ok", "전화해도 되는 시간")
    s.label("bank", "통장 만든 곳")
    s.trait(
        fair, s.p(4), "volunteer_years", "5년째", 0, 4, "은숙이 단지 봉사는 벌써 5년째라고 한다."
    )
    s.trait(
        tents,
        s.p(3),
        "extension",
        "내선 204",
        0,
        3,
        "혁이 관리사무소로 전화하면 내선 204를 누르라고 한다.",
        term="204",
    )
    s.label("volunteer_years", "봉사한 기간")
    s.label("extension", "내선 번호")
    s.auto(multi_hop=6, knowledge=5, korean=3, long_range=5, roles=2)
    return s.build()


WORLD_BUILDERS: tuple[Callable[[], V02World], ...] = (
    uniproj,
    moving,
    bookclub,
    startup,
    bakery,
    oldfriends,
    jeju,
    webtoon,
    lab,
    bazaar,
)
