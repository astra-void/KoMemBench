"""Agent review of the new v0.2 questions, applied when the release is exported.

The owner asked Claude to review every new v0.2 question against the realized dialogue before
human review (2026-11-24): round 1 covered the questions automatic QA flagged or withheld, round 2
the ones that raised no flag. Each entry here is a review decision that changes one planned
question; questions the review kept unchanged have no entry. Applying it changes question wording or accepted variants, withholds a question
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

# Round 2: the questions that raised no automatic flag (reviewed 2026-11-24).
QUESTION_REVIEWS |= {
    "v02_bakery_q018_alias_fact": AgentQuestionReview(
        "fix",
        "건우 ('새벽 요정', t878) said he can work from 새벽 6시 (t265, t467, t875), but at t989-993 he agrees to open at 5시 반.",
        question="‘새벽 요정’이라고 불리게 된 사람이 일할 수 있다고 말한 시간은 무엇인가?",
        variants=("6시부터",),
    ),
    "v02_bakery_q023_hop_code_first": AgentQuestionReview(
        "fix",
        "영하 22도 is a thermometer reading for 냉동고 3번 (t1071 '온도계 보니까 영하 22도까지 내려가 있어요'), which 재원 calls abnormal (t1072) and plans to check the thermostat (t...",
        question="바뀌기 전 버터 블록 상자 보관 장소의 온도계에 찍힌 온도는?",
    ),
    "v02_bakery_q024_hop_owner": AgentQuestionReview(
        "fix",
        "Keys now with 건우 (t998).",
        question="현재 가게 열쇠 꾸러미를 가진 사람이 일할 수 있다고 말한 시간은 무엇인가?",
        variants=("6시부터",),
    ),
    "v02_bakery_q040_hop_lead_first": AgentQuestionReview(
        "fix",
        "토요일 마감 changed twice (하윤→건우 t435, 건우→재원 t951), so '담당이 바뀌기 전' could mean 하윤 or 건우;",
        question="토요일 마감을 맨 처음 맡았던 사람의 전공은 무엇인가?",
    ),
    "v02_bakery_q044_hop_lead_first": AgentQuestionReview(
        "fix",
        "Same '담당이 바뀌기 전' wording as q040 but gold targets 건우 (the holder just before 재원, t435→t951).",
        question="재원이 토요일 마감을 맡기 직전에 토요일 마감을 맡았던 사람의 학과는 무엇인가?",
    ),
    "v02_bazaar_q006_place_belief": AgentQuestionReview(
        "drop",
        "은숙 is in the audience when the key's place is updated: she herself asks if it is still in the 창고 (t710).",
    ),
    "v02_bazaar_q016_alias_fact": AgentQuestionReview(
        "fix",
        "홍보 부장 = 지우 (t690).",
        question="‘홍보 부장’이라고 불리게 된 사람이 도울 수 있다고 한 시간은 언제인가?",
    ),
    "v02_bazaar_q018_alias_first": AgentQuestionReview(
        "drop", "지우 already calls 은숙 이모님 at t42, t55 and t74."
    ),
    "v02_bazaar_q019_hop_venue": AgentQuestionReview(
        "drop",
        "After the move to 커뮤니티센터 2층 회의실 (t647), 혁 says the whole bazaar cannot fit and only some booths would move (t665).",
    ),
    "v02_bazaar_q021_hop_code": AgentQuestionReview(
        "fix",
        "The key has two designated spots: 경비실 열쇠함 (t11, with its own 출입 기록 rule at t13) and now 관리사무소 창고 (t494, t714).",
        question="모금함 열쇠를 지금 두기로 되어 있는 곳은 어떻게 열어야 하나?",
    ),
    "v02_bazaar_q025_fact_recall": AgentQuestionReview(
        "fix",
        "5년째 is stated at t41 and repeated by 미란 at t344.",
        question="은숙은 단지 봉사를 한 지 얼마나 됐다고 했나?",
    ),
    "v02_bazaar_q028_fact_recall": AgentQuestionReview(
        "fix",
        "새마을금고 is the only bank mentioned (t721), but it is the 장터 통장 태식 opened, not '태식의 통장'.",
        question="태식은 장터 통장을 어디에서 만들었다고 했지?",
    ),
    "v02_bazaar_q029_role_fact": AgentQuestionReview(
        "drop",
        "At t564 미란 relays the 지역아동센터's rule (the center asked to be called after 오전 10시).",
    ),
    "v02_bazaar_q030_role_fact": AgentQuestionReview(
        "fix",
        "총무 = 태식 (t939).",
        question="대화에서 총무님이라고 불리는 사람은 장터 통장을 어디에서 만들었다고 했나?",
    ),
    "v02_bazaar_q031_hop_lead_first": AgentQuestionReview(
        "fix",
        "t282 shows no one held tent setup before 지우 took it (t286, t291);",
        question="천막 설치를 맨 처음 맡은 사람이 도울 수 있다고 한 시간은 언제인가?",
    ),
    "v02_bazaar_q032_hop_code": AgentQuestionReview(
        "fix",
        "The 확성기 is kept in 관리사무소 창고 until the bazaar (t458), and the 창고 rule is at t529;",
        question="확성기가 지금 놓인 곳은 어떻게 열어야 하나?",
    ),
    "v02_bazaar_q033_hop_code": AgentQuestionReview(
        "fix",
        "The tents go to 관리사무소 창고 (t86), and the 창고 rule is 관리사무소에 말하고 열기 (t529).",
        question="천막 네 동을 두기로 한 곳은 어떻게 열어야 하나?",
    ),
    "v02_bazaar_q034_hop_lead_first": AgentQuestionReview(
        "drop", "The first person to take tent setup was 지우 (t286, t291, t419;"
    ),
    "v02_bazaar_q035_hop_lead_first": AgentQuestionReview(
        "fix",
        "No one held 기부 before 태식 (t166-167), and he took it at t169;",
        question="수익금 기부를 맨 처음 맡은 사람은 장터 통장을 어디에서 만들었다고 했나?",
    ),
    "v02_bazaar_q041_alias_fact": AgentQuestionReview(
        "fix",
        "홍보 부장 = 지우 (t690, t857, t991);",
        question="‘홍보 부장’ 소리를 듣는 사람이 사는 동은 몇 동인가?",
    ),
    "v02_bookclub_q015_alias_fact": AgentQuestionReview(
        "fix",
        "지각 대장 = 성훈 (t540, t646).",
        question="‘지각 대장’이라는 별명이 붙은 사람은 모임에 언제 올 수 있다고 했나?",
        variants=("목요일 7시 이후", "목요일 저녁 7시 넘어서"),
    ),
    "v02_bookclub_q018_hop_owner": AgentQuestionReview(
        "fix",
        "The book went to 성훈 at t721 (confirmed by 은호 at t723), and his availability is at t59.",
        question="돌려 읽는 『겨울 정원의 지도』를 현재 갖고 있는 사람은 모임에 언제 올 수 있다고 했나?",
        variants=("목요일 7시 이후", "목요일 저녁 7시 넘어서"),
    ),
    "v02_bookclub_q019_hop_keeper": AgentQuestionReview(
        "fix",
        "The chain holds: the envelope is at the 계산대 옆 책장 (t285, still there at t675), and 은호 tends it (t317).",
        question="모임 회비 봉투가 보관된 장소를 맡아 정리하는 사람은 급한 일이 있으면 언제 전화하라고 했나?",
    ),
    "v02_bookclub_q022_hop_lead": AgentQuestionReview(
        "fix",
        "발제 goes 윤정 (t110) -> 성훈 (t692), still 성훈 at t763.",
        question="다음 달 발제를 지금 맡은 사람은 모임에 언제 올 수 있다고 했어?",
        variants=("목요일 7시 이후", "목요일 저녁 7시 넘어서"),
    ),
    "v02_bookclub_q026_fact_recall": AgentQuestionReview(
        "fix",
        "윤정 says 저녁 8시 이후 at t242 and t635, but 밤 8시 넘어서/이후 at t424 and t482.",
        question="윤정은 단톡방에 몇 시 이후에 답한다고 했었어?",
        variants=("밤 8시 이후", "밤 8시 넘어서", "8시 이후"),
    ),
    "v02_bookclub_q027_fact_recall": AgentQuestionReview(
        "fix",
        "윤정 says to park at 골목 공영주차장 when coming to her house (t571, t744).",
        question="윤정 씨 댁에 차를 가져가면 어디에 대라고 했나?",
        variants=("공영주차장",),
    ),
    "v02_bookclub_q029_hop_code": AgentQuestionReview(
        "fix",
        "The 보면대 is at 윤정 댁 거실 (t419-420, still there at t623), and parking for her house is 골목 공영주차장 (t571, t744).",
        question="낭독회용 보면대를 둔 집에 차를 가져가면 어디에 대라고 했어?",
        variants=("공영주차장",),
    ),
    "v02_bookclub_q031_hop_owner_first": AgentQuestionReview(
        "fix",
        "The first owner is 은호 (t19).",
        question="돌려 읽는 『겨울 정원의 지도』를 처음 가졌던 사람은 급한 일이 있으면 언제 전화하라고 했나?",
    ),
    "v02_bookclub_q032_hop_lead_first": AgentQuestionReview(
        "fix",
        "The first 발제 holder is 윤정 (t110, t272), and her reply time is at t242 (밤 8시 at t424 and t482).",
        question="다음 달 발제를 처음 맡았던 사람은 단톡방에 몇 시 이후에 답한다고 했어?",
        variants=("밤 8시 이후", "밤 8시 넘어서", "8시 이후"),
    ),
    "v02_jeju_q007_place_belief": AgentQuestionReview(
        "drop",
        "세미 is in the audience of t743-t744 where 연우 says the battery is in the 렌터카 트렁크 ('보조배터리도 거기 있고'), and 세미 replies at t745.",
    ),
    "v02_jeju_q020_hop_venue": AgentQuestionReview(
        "fix",
        "Dinner was moved to somewhere near (근처) 성산 카페 '물마루' (t796, t806), not to the cafe itself.",
        question="첫날 저녁을 그 근처에서 먹기로 한 카페의 여는 시간은 무엇인가?",
    ),
    "v02_jeju_q021_hop_venue_first": AgentQuestionReview(
        "fix",
        "'처음 잡았던 첫날 저녁' is ambiguous: at t15 도하 says first-day dinner was already booked at a 흑돼지 place, and t284 floats another candidate, all before 세미's...",
        question="비 예보 때문에 바꾸기 전에 정해져 있던 첫날 저녁 장소의 영업시간은?",
    ),
    "v02_jeju_q028_fact_recall": AgentQuestionReview(
        "fix",
        "t109 is a group spending cap 도하 proposes ('경비는 1인당 40만 원 안에서 쓰자'), not 도하's own budget, so '도하의 1인당 예산' mislabels it.",
        question="도하가 정한 경비 한도는 얼마인가?",
        variants=("40만 원", "40만원"),
    ),
    "v02_lab_q031_hop_lead_first": AgentQuestionReview(
        "fix",
        "t100 ('지금까지는 내가 했는데') and t102 ('선배님 하시던 방식') show 은솔 handled microscope booking before 윤기 took it, so '맨 처음 맡은 사람' could be read as 은솔.",
        question="가람에게 현미경 예약 관리를 넘겨준 사람의 실험 가능한 시간은 무엇인가?",
    ),
    "v02_moving_q016_alias_fact": AgentQuestionReview(
        "drop",
        "Same problem as q019: after the date moves to 6/19 (t1089), 수아 says '금요일이면 나 연차 내야 하는데' (t1090), which contradicts her already having leave on 6월 19일.",
    ),
    "v02_moving_q017_alias_fact": AgentQuestionReview(
        "fix",
        "'강태공' is used only once, by 다인 (t1063), so '다들 부르는' overstates it, and '사람의 요즘 다니는' is ungrammatical.",
        question="‘강태공’이라고 불리는 사람이 요즘 다니는 낚시터는 어디인가?",
        variants=("남양호",),
    ),
    "v02_moving_q019_alias_fact": AgentQuestionReview(
        "drop",
        "At t1089 the move goes to 6월 19일 금요일, and 수아 replies (t1090, visible to all) '금요일이면 나 연차 내야 하는데', which implies she does not currently have leave o...",
    ),
    "v02_moving_q021_hop_owner": AgentQuestionReview(
        "fix",
        "The current owner is 다인 (t1015), with lab days 월/수 (t419, t660).",
        question="할머니 재봉틀을 지금 가진 사람이 연구실에 하루 종일 있어야 하는 요일은?",
        variants=("월요일이랑 수요일", "월, 수"),
    ),
    "v02_moving_q022_hop_lead": AgentQuestionReview(
        "fix",
        "The current owner is 민호 (t542, confirmed t979-980).",
        question="인터넷 이전 신청 담당자가 통화되는 시간은 언제인가?",
        variants=("평일 저녁 8시 넘어서", "저녁 8시 이후"),
    ),
    "v02_moving_q023_hop_code": AgentQuestionReview(
        "fix",
        "Hop 1: the fishing bag is to go to 외할머니 댁 다락 (t387).",
        question="아빠 낚시 가방을 두기로 한 곳의 열쇠는 어디에 맡겨 뒀나?",
    ),
    "v02_moving_q025_hop_keeper": AgentQuestionReview(
        "fix",
        "Hop 1: the winter pack goes to the 새집 작은방 (t247).",
        question="겨울 이불 압축팩을 두기로 한 방을 쓰게 된 사람이 연구실에 하루 종일 있어야 하는 요일은?",
        variants=("월요일이랑 수요일", "월, 수"),
    ),
    "v02_moving_q029_fact_recall": AgentQuestionReview(
        "fix",
        "'망원동이면 나 서강대 통학 진짜 편해져서' (t154), with no conflicting school.",
        question="다인이 다니는 학교는 어디라고 했었어?",
    ),
    "v02_moving_q031_fact_recall": AgentQuestionReview(
        "fix",
        "상철 says '토요일 새벽엔 낚시 간다' at t442, and nothing overrides it (t681 and t1089 are consistent).",
        question="앞서 상철은 언제 낚시를 간다고 했었나?",
    ),
    "v02_moving_q033_hop_lead_first": AgentQuestionReview(
        "fix",
        "The first owner of the task is 다인 (t178), before 민호 takes it over (t542).",
        question="인터넷 이전 신청을 처음 맡았던 사람이 다니는 학교는 어디야?",
    ),
    "v02_moving_q034_hop_owner_first": AgentQuestionReview(
        "fix",
        "In the dialogue the first owner of the 재봉틀 is 미경 ('원래 내 거야.",
        question="미경이 할머니 재봉틀을 처음 물려준 사람의 차는?",
        variants=("아반떼",),
    ),
    "v02_moving_q036_hop_lead_first": AgentQuestionReview(
        "fix",
        "The original owner is 다인 (t178), and her full lab days are 월/수 (t419, repeated t660 '월요일이랑 수요일').",
        question="인터넷 이전 신청을 원래 맡았던 사람이 연구실에 하루 종일 있어야 하는 요일은?",
        variants=("월요일이랑 수요일", "월, 수"),
    ),
    "v02_moving_q037_hop_owner": AgentQuestionReview(
        "fix",
        "Hop 1: 수아 gives the 재봉틀 to 다인 permanently at t1015.",
        question="할머니 재봉틀을 지금 가진 사람이 다니는 학교는 어디야?",
    ),
    "v02_moving_q042_alias_fact": AgentQuestionReview(
        "fix",
        "'강태공' is used once (t1063, 다인) and 상철 answers it (t1064), so the alias is unambiguous.",
        question="‘강태공’이라고 불리는 사람은 언제 낚시를 간다고 했나?",
    ),
    "v02_oldfriends_q015_speech_now": AgentQuestionReview(
        "drop",
        "The 존댓말 exchange was a one-off joke: 은채 retracts it at t697 ('그냥 장난이었어') and they continue in 반말.",
    ),
    "v02_oldfriends_q023_fact_recall": AgentQuestionReview(
        "fix",
        "'혜린의 근황' has several realized answers before t700: 캐나다 이민 (t325, t532-534), 스타트업 이직 (t411), moved to 대전 for her husband's job (t596, which also cla...",
        question="은채가 처음 전한 혜린의 근황은 뭐였지?",
        variants=("캐나다",),
    ),
    "v02_oldfriends_q026_hop_owner": AgentQuestionReview(
        "fix",
        "Ownership passed to 은채 (t608) but 다솜 still physically holds the carrier: she will hand it over when 은채 visits (t611/t612), which hasn't happened by...",
        question="아기 띠의 지금 주인의 회사 위치는 무엇인가?",
    ),
    "v02_startup_q018_alias_fact": AgentQuestionReview(
        "drop", "Gold '밤 11시 전까지' comes from t212 (asleep after 11)."
    ),
    "v02_startup_q025_hop_lead": AgentQuestionReview(
        "drop",
        "유찬 is the current on-call (t1191/t1194), but in the same exchange he accepts dawn night alerts ('저 새벽형 인간이라', t1193), contradicting the t212 '밤 11시...",
    ),
    "v02_startup_q038_fact_recall": AgentQuestionReview(
        "fix",
        "세린 uses vim (t15), with no other editor mentioned.",
        question="세린이 쓰는 에디터는 뭐라고 했지?",
    ),
    "v02_startup_q039_fact_recall": AgentQuestionReview(
        "fix",
        "나래 says home is 수원 at t232 (reconfirmed t302, t1030);",
        question="대화에서 언급된, 나래가 사는 곳은 어디인가?",
    ),
    "v02_startup_q040_fact_recall": AgentQuestionReview(
        "fix",
        "민혁: 목요일 오후 is meeting-free focus time (t474), not overridden (세린 at t1008 even cites Thursday as meeting-free).",
        question="대화에서 언급된, 민혁이 회의를 안 잡는 시간은 언제인가?",
    ),
    "v02_startup_q046_hop_lead_first": AgentQuestionReview(
        "fix",
        "Chain holds: 세린 took this month's on-call at t441, handed to 유찬 at t1191/t1194;",
        question="담당이 바뀌기 전 이번 달 온콜을 맡았던 사람이 쓰는 에디터는 무엇인가?",
    ),
    "v02_startup_q051_hop_lead_first": AgentQuestionReview(
        "drop",
        "The first hop is fine (유찬 did the review at t286 until 도영 took over at t871), but the second hop's '밤 11시 전까지' is contradicted before the cutoff by...",
    ),
    "v02_startup_q058_alias_fact": AgentQuestionReview(
        "fix",
        "도영 dubs 나래 '버그 사냥꾼' (t902, t908);",
        question="‘버그 사냥꾼’ 소리를 듣는 사람이 사는 곳은 어디인가?",
    ),
    "v02_uniproj_q017_alias_fact": AgentQuestionReview(
        "fix",
        "'PPT 장인' = 지후 (t469, t612).",
        question="‘PPT 장인’이라고 불리는 사람이 작업할 수 있다고 한 시간은 언제야?",
    ),
    "v02_uniproj_q025_hop_code": AgentQuestionReview(
        "drop",
        "The box is placed in the 도서관 세미나실 in the context of a new booking: 서진 says '세미나실 이용 시간이 내일 오후 두 시부터 여섯 시야.",
    ),
    "v02_uniproj_q030_fact_recall": AgentQuestionReview(
        "fix",
        "'화요일엔 편의점 야간 알바' (t254), with no later change (t937 '야간 알바').",
        question="앞서 서진이 한다고 했던 알바는 무엇이었나?",
        variants=("편의점 야간 알바",),
    ),
    "v02_uniproj_q032_role_fact": AgentQuestionReview(
        "fix",
        "서진 is called 조장 (t383, t637), and her job is '화요일엔 편의점 야간 알바' (t254, echoed t937 '야간 알바').",
        question="조장이라고 불리는 사람이 하는 알바는 뭐야?",
        variants=("편의점 야간 알바",),
    ),
    "v02_uniproj_q033_hop_code": AgentQuestionReview(
        "fix",
        "Hop 1: the bag goes to 학생회관 2층 과방 (t749).",
        question="모형 재료 봉투를 둔 곳의 문은 어떻게 열어야 하나?",
    ),
    "v02_uniproj_q034_hop_code": AgentQuestionReview(
        "fix",
        "설문지 원본 묶음 goes to 학생회관 2층 과방 (t632, confirmed t842), and the 과방 door needs 학생증 태그 (t942).",
        question="설문지 원본 묶음을 둔 곳의 문은 어떻게 열어야 하나?",
    ),
    "v02_webtoon_q018_fact_recall": AgentQuestionReview(
        "fix",
        "신티크 16 (t58, t143, t381, t489), never changed.",
        question="마준이 쓰는 태블릿은 뭐라고 했지?",
    ),
    "v02_webtoon_q020_hop_owner_first": AgentQuestionReview(
        "fix",
        "The plan hop is the original owner (마준, t103).",
        question="원고용 태블릿 펜의 원래 주인의 고향은 어디인가?",
    ),
    "v02_webtoon_q021_hop_lead_first": AgentQuestionReview(
        "fix",
        "마준 took the cover first (t23, t25) and later 하은 did (t422);",
        question="단행본 표지를 맨 처음 맡은 사람이 쓰는 태블릿은 무엇인가?",
    ),
    "v02_webtoon_q022_hop_owner_first": AgentQuestionReview(
        "fix",
        "The owner before the transfer is 마준 (t103, t349);",
        question="원고용 태블릿 펜이 넘어가기 전 주인이 쓰는 태블릿은 무엇인가?",
    ),
    "v02_webtoon_q026_alias_fact": AgentQuestionReview(
        "fix",
        "하은 calls 마준 '손목 할아버지' (t533, t555);",
        question="‘손목 할아버지’라고 불리게 된 사람이 쓰는 태블릿은 무엇인가?",
    ),
}


def question_review(plan_question_id: str) -> AgentQuestionReview | None:
    return QUESTION_REVIEWS.get(plan_question_id)
