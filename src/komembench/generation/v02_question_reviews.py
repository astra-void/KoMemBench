"""Agent review of the flagged v0.2 questions, applied when the release is exported.

The owner asked Claude to review every flagged or withheld v0.2 question against the realized
dialogue before human review (2026-11-24). Each entry here is that review's decision for one
planned question. Applying it changes question wording or accepted variants, withholds a question
the dialogue does not support, or restores one whose automatic withholding was a false positive.

This is model review, not human certification: every reviewed question stays in the human review
queue and keeps ``human_review="required"``.
"""

from dataclasses import dataclass
from typing import Literal

REVIEWER = "Claude Opus 5.5, delegated by the owner on 2026-11-24"


@dataclass(frozen=True)
class AgentQuestionReview:
    verdict: Literal["fix", "drop", "restore"]
    note: str
    # Replaces the planned wording, without the "[scenario title]" prefix the export adds.
    question: str | None = None
    # Replaces the planned accepted variants; the canonical answer never changes here.
    variants: tuple[str, ...] | None = None
    # Prefixes of automatic withholding reasons this review overrules.
    waive: tuple[str, ...] = ()


QUESTION_REVIEWS: dict[str, AgentQuestionReview] = {
    # v02_bakery
    "v02_bakery_q045_secret_value": AgentQuestionReview(
        "fix",
        "t1071 is a thermometer reading, not the freezer's set temperature.",
        question="진숙이 들은 바로는 냉동고 3번 온도가 온도계로 몇 도까지 내려가 있었나?",
        variants=("-22도", "영하 22", "마이너스 22도"),
    ),
    "v02_bakery_q042_hop_code": AgentQuestionReview(
        "fix",
        "The dialogue calls it 크림용 버터 상자 (t297); '버터 크림 상자' reads as freezer 3's cream.",
        question="건우가 크림용 버터 상자를 두기로 한 장소의 열쇠는 어디에 두나?",
        variants=("뒷문 우유 상자 아래", "우유 상자 밑"),
    ),
    # v02_bazaar
    "v02_bazaar_q015_recall": AgentQuestionReview(
        "fix",
        "t242 names it the 지역아동센터 across from the gate; accept the realized wording.",
        question="수익금을 기부하기로 한 곳은 어디였나?",
        variants=(
            "지역아동센터",
            "정문 건너편 지역아동센터",
            "단지 정문 건너편에 있는 지역아동센터",
        ),
    ),
    "v02_bazaar_q003_time_undecided": AgentQuestionReview(
        "fix",
        "The fair is repeatedly called '내일' before the cutoff; ask for the calendar date.",
        question="이때까지의 대화로 나눔장터가 몇 월 며칠로 정해졌는지 알 수 있나? 알 수 있으면 쓰시오.",
    ),
    "v02_bazaar_q027_fact_recall": AgentQuestionReview(
        "fix",
        "t564: 오전 10시 이후 is the center's requested call time that 미란 relays, not 미란's own.",
        question="미란이 전한 바로는 기부할 지역아동센터에 언제 전화해야 한다고 했나?",
        variants=("10시 이후", "오전 10시 넘어서", "오전 10시부터"),
    ),
    "v02_bazaar_q023_secret_unknown": AgentQuestionReview(
        "drop",
        "태식 sees t337 and t460 ('미리 말씀만 해 주십시오'), which give the withheld rule.",
    ),
    # v02_bookclub
    "v02_bookclub_q028_role_fact": AgentQuestionReview(
        "restore",
        "Nobody says 모임장님, but t685 names 윤정's 모임장 role and t242 gives her reply time.",
        question="모임장 일을 맡고 있는 사람은 단톡방에 몇 시 이후에 답한다고 했나?",
        variants=("밤 8시 이후", "저녁 8시 넘어서", "8시 이후"),
        waive=("anchor never realized before the cutoff",),
    ),
    "v02_bookclub_q003_time_undecided": AgentQuestionReview(
        "fix",
        "t110 floats 넷째 주 월요일 before the cutoff; ask whether an exact date was confirmed.",
        question="이 시점까지 다음 모임(6월 모임)이 정확히 몇 월 며칠로 확정됐나? 확정됐다면 쓰시오.",
    ),
    "v02_bookclub_q024_secret_value": AgentQuestionReview(
        "fix",
        "t793 later tells 성훈 calls after 7pm are fine; tie the question to the 텃밭 rule.",
        question="성훈이 들은 바로는, 은호는 텃밭 일 때문에 급한 일이면 언제 전화하라고 했나?",
        variants=("오전 10시 이전", "아침 10시 전"),
    ),
    "v02_bookclub_q023_unknown": AgentQuestionReview(
        "drop",
        "No message before the cutoff mentions an anonymous snack payment; the premise is unrealized.",
    ),
    # v02_jeju
    "v02_jeju_q003_time_undecided": AgentQuestionReview(
        "fix",
        "The chat opens at Jeju airport, so 'was the flight scheduled' is muddled; ask if stated.",
        question="이 시점까지 대화에서 출발 비행기의 날짜와 시각이 나왔나? 나왔다면 언제인가?",
    ),
    "v02_jeju_q004_recall": AgentQuestionReview(
        "fix",
        "t109's 1인당 40만 원 cap is also a 경비 rule; ask how costs are split (t150).",
        question="경비를 어떻게 나눠 내기로 규칙을 정했나?",
        variants=("N분의 1로 나누지 말고 각자 쓴 만큼 내기", "각자 쓴 만큼 내기"),
    ),
    # v02_lab
    "v02_lab_q007_secret_unknown": AgentQuestionReview(
        "restore",
        "윤기 first hears the priority at t945, after the cutoff; the t152 '화요일 오전' is unrelated.",
        waive=("abstention leak",),
    ),
    "v02_lab_q009_secret_unknown": AgentQuestionReview(
        "restore",
        "가람 never hears it (t307 and t945 exclude her); the t152 '화요일 오전' is unrelated.",
        waive=("abstention leak",),
    ),
    "v02_lab_q038_secret_value": AgentQuestionReview(
        "fix",
        "t763 gives the document cut-off (오후 5시까지), not opening hours.",
        question="경민 입장에서 학과 행정실은 몇 시까지 서류를 받는다고 들었나?",
        variants=("5시까지", "오후 5시"),
    ),
    "v02_lab_q029_fact_recall": AgentQuestionReview(
        "fix",
        "t763 gives the document cut-off (오후 5시까지), not opening hours.",
        question="학과 행정실은 몇 시까지 서류를 받는다고 했지?",
        variants=("5시까지", "오후 5시"),
    ),
    "v02_lab_q012_pref_now": AgentQuestionReview(
        "fix", "Accept the Hangul spelling of Pretendard (t906).", variants=("프리텐다드",)
    ),
    # v02_moving
    "v02_moving_q040_secret_value": AgentQuestionReview(
        "fix",
        "t887 and t889 call it just 남양호.",
        question="수아가 들은 바로는 상철이 요즘 다니는 낚시터는 어디였나?",
        variants=("남양호",),
    ),
    "v02_moving_q014_pref_now": AgentQuestionReview(
        "fix",
        "The planned wording is ungrammatical; t885 is where 상철 says where he goes now.",
        question="상철이 지금 다닌다고 한 낚시터는 어디인가?",
        variants=("남양호",),
    ),
    "v02_moving_q041_secret_value": AgentQuestionReview(
        "fix",
        "'수아가 들은 수아의 차' is nonsensical; 수아 describes her own car (t619).",
        question="수아가 이삿짐을 싣겠다고 한 자기 차는 무엇인가?",
        variants=("아반떼",),
    ),
    # v02_oldfriends
    "v02_oldfriends_q019_hop_unknown": AgentQuestionReview(
        "fix",
        "The camera is only planned to go to the locker (t126); it is not 'placed' there yet.",
        question="은채가 필름 카메라를 맡겨 두겠다고 한 보관함의 번호가 대화에서 확인됐나? "
        "확인됐다면 무엇인가?",
    ),
    "v02_oldfriends_q027_hop_owner": AgentQuestionReview(
        "fix",
        "다솜 still physically holds the carrier (t612); ask about its owner.",
        question="현재 아기 띠의 주인이 키우는 반려동물은 무엇인가?",
        variants=("두부", "고양이"),
    ),
    # v02_startup
    "v02_startup_q056_secret_value": AgentQuestionReview(
        "fix",
        "'세린의 쓰는 에디터' is ungrammatical.",
        question="민혁 입장에서 세린이 코드를 볼 때 쓴다고 한 에디터는 무엇이라고 들었나?",
        variants=("빔", "Vim"),
    ),
    "v02_startup_q030_hop_code": AgentQuestionReview(
        "fix",
        "At t958 the phones go to 민혁's cabinet, so '지금 놓인 장소' is unreliable.",
        question="테스트폰 아이폰 15를 두기로 한 곳의 열쇠는 어디에 두나?",
        variants=("나래 모니터 받침대 밑",),
    ),
    "v02_startup_q052_secret_value": AgentQuestionReview(
        "fix",
        "'나래의 사는 곳' is ungrammatical.",
        question="유찬 입장에서 나래가 사는 곳은 어디라고 들었나?",
    ),
    "v02_startup_q028_hop_venue": AgentQuestionReview(
        "fix",
        "t1196-1198 rebook the retro in 3층 보리, so 'the venue' is 3층 by the cutoff.",
        question="장애 회고 미팅 인원이 늘어 더 큰 회의실로 장소를 바꿨을 때, "
        "새로 정한 회의실은 몇 층에 있나?",
        variants=("4층 엘리베이터 옆",),
    ),
    "v02_startup_q022_recall": AgentQuestionReview(
        "fix",
        "The planned wording repeats '나온 곳으로 나온 것'.",
        question="분기 회식 장소로 제안된 곳은 어디인가?",
        variants=("을지로 노가리골목",),
    ),
    # v02_uniproj
    "v02_uniproj_q013_place_belief": AgentQuestionReview(
        "drop",
        "지후's 71번 is corrected to 17번 in front of her (t212-215); the gold is wrong.",
    ),
    "v02_uniproj_q010_secret_unknown": AgentQuestionReview(
        "drop",
        "t908 tells 지후 '상인분들 이름은 빼기로 했으니까', which gives the withheld condition.",
    ),
    "v02_uniproj_q003_time_undecided": AgentQuestionReview(
        "drop",
        "t46 says '중간발표가 다음 주 목요일이니까' before the cutoff.",
    ),
    "v02_uniproj_q012_place_first": AgentQuestionReview(
        "fix",
        "17번 was proposed first (t208); 71번 is only 지후's mishearing (t211).",
        question="녹음기를 넣을 사물함을 정할 때 지후가 잘못 알아듣고 말한 사물함은 몇 번이었나?",
        variants=("71번", "71번 사물함"),
    ),
    "v02_uniproj_q023_hop_code_first": AgentQuestionReview(
        "fix",
        "71번 was never the recorder's original place; it was misheard (t211).",
        question="지후가 녹음기를 넣겠다고 잘못 말했던 사물함의 자물쇠 번호는 무엇인가?",
    ),
    "v02_uniproj_q007_secret_value": AgentQuestionReview(
        "fix",
        "t378 phrases it '가게 이름은 보고서에 절대 쓰지 않는 조건'.",
        variants=("가게 이름을 보고서에 쓰지 않는 것", "보고서에 가게 이름을 쓰지 않는 조건"),
    ),
    "v02_uniproj_q009_secret_value": AgentQuestionReview(
        "fix",
        "t662 phrases it '가게 이름은 보고서에 절대 쓰지 않는 게 조건'.",
        variants=("가게 이름을 보고서에 쓰지 않는 것", "보고서에 가게 이름을 쓰지 않는 조건"),
    ),
    "v02_uniproj_q040_secret_value": AgentQuestionReview(
        "fix",
        "지후 said it herself (t443), so '지후가 들은 지후의' is unnatural.",
        question="지후가 작업할 수 있다고 말한 시간은 언제였나?",
    ),
}


def question_review(plan_question_id: str) -> AgentQuestionReview | None:
    return QUESTION_REVIEWS.get(plan_question_id)
