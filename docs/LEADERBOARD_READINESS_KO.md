# KoMemBench 리더보드 공개 준비

2026-11-25 기준, v0.3.0-rc1 후보의 입력을 고정하고 독립 Gold 검토와
실모델 실험에 필요한 자료를 준비했다. 현재 상태는 **공개 순위 산정 전**이다.
사람 검토, 실제 LLM 기준선, 판정 보정과 데이터 배포 라이선스 확정이 남아 있다.

## 현재 후보

- Dev 168문항, Test 402문항, 대화 20개 시나리오·20,000발화.
- 깊이가 이미 1로 수정된 92문항을 `multi_hop`에서 `factual_recall`로 재분류했다.
  기존 v0.2 배포본은 보존하고, 새 후보에 분류 변경을 반영했다.
- 다중홉 후보는 17문항이다. 세계 구조·허용 대사의 규칙 검사에서 13개가 통과하고,
  4개는 검색 지름길 또는 대체 근거를 추가로 검토해야 한다. 규칙 통과는 사람 인증이 아니다.
- 92문항을 진짜 다중홉 문항으로 다시 만들기 위한 재설계 큐를 별도로 작성했다.
- 후보의 원문·질문·참조 파일과 관련 구현의 SHA-256을 기록했다.
- 두 검토자의 570문항 독립 풀이 양식을 만들었으며, 결정과 검토자 이름은 모두 비어 있다.

전체 준비 자료는 `.komembench/leaderboard-readiness/2026-11-25/private/`에 있다.
후보는 `v0.3.0-rc1/`, 원본 감사는 `{dev,test}-reasoning.json`, 후보 감사는
`{dev,test}-candidate-reasoning.json`이다. 정답과 문항별 판정은 비공개로 유지한다.

## 1. 추론 감사의 입력 정합성

`reasoning-audit-2`는 원래 세계 계획의 `pilot_`, `v01_`, `v02_` 식별자를
현재 릴리스 식별자로 연결한다. 질문 ID는 **변환 전** 시나리오·문항 ID의 해시로
찾는다. 원본 계획과 그 fingerprint는 수정하지 않는다.

- 결과의 `world_tier_questions`와 `gold_only_questions`로 실제 연결 범위를 확인한다.
- 계획을 제공했는데 문항이 연결되지 않으면 CLI는 기본적으로 실패한다.
  부분 감사가 목적일 때만 `--allow-gold-only`를 명시한다.
- 여러 `--provenance`를 병합할 수 있다. 같은 사건의 근거가 충돌하면 실패한다.
- `--references`는 주최자의 비공개 Test 후보 참조도 읽을 수 있는 명시적 입력이다.
  기존 `--provisional-dev`의 Dev 전용 제한은 유지한다. 이 입력으로 승인 Gold를 만들지 않는다.
- 계획상의 경쟁 사실이 허용된 실제 대사에서도 확인되는지 점검한다.
- 검토 후 supporting fact가 바뀐 문항은 과거 계획의 연결을 그대로 강요하지 않는다.
- 이미 깊이 1로 수정한 문항의 과거 계획 결함은 현재 답안 오류와 구분한다.

```bash
plan_args=()
for plan_file in .komembench/production-v01/world-plans/*.json .komembench/production-v02/world-plans/*.json; do
  plan_args+=(--plan "$plan_file")
done
uv run komembench audit-reasoning \
  --dataset datasets/test \
  --references .komembench/production-v02/private/test-provisional-references.jsonl \
  "${plan_args[@]}" \
  --provenance .komembench/production-v01/private/provenance.json \
  --provenance .komembench/production-v02/private/provenance.json \
  --output .komembench/test-audit.json
```

위 명령은 Bash 또는 Zsh에서 Test의 세계 계획을 모두 제공한다. Dev를 감사할 때는
두 파일럿 YAML 계획도 추가한다. 계획 누락 시 실패하는 것이 정상이다.
이번 실행의 전체 명령은 비공개 `audit-commands.json`에 있다.

## 2. 후보 고정과 독립 검토

```bash
uv run komembench prepare-leaderboard \
  --dataset datasets \
  --test-references .komembench/production-v02/private/test-provisional-references.jsonl \
  --dev-audit .komembench/dev-audit.json \
  --test-audit .komembench/test-audit.json \
  --output .komembench/new-candidate
```

이 명령은 감사 버전·입력 해시·전 문항 계획 연결과 split 분리를 확인하고,
새 목적지에 후보를 만든다. 파일이 있는 목적지를 덮어쓰지 않는다.
`freeze.json`에는 참조·입력 해시, 구현 해시와 미인증 상태를 함께 기록한다.

```bash
uv run komembench prepare-blind-review \
  --dataset .komembench/new-candidate/dataset/dev \
  --references .komembench/new-candidate/dataset/dev/private/provisional-gold.jsonl \
  --output .komembench/new-candidate/review/dev
```

검토자에게는 각 split의 `blind/`만 전달한다. `organizer/`에는 후보 정답이 있다.
각 문항에는 cutoff·관점에 맞는 대사만 제공하며, 질문의 범주·난도·제안 답·제안 근거는
제공하지 않는다. 두 사람은 각각 `primary.template.json`, `independent.template.json`을
작성한다. 빈 답을 기권이나 승인으로 처리하지 않는다.

첫 독립 풀이를 저장한 뒤 제안 답과 비교하는 단계로 넘어간다. 불일치, 모호한 문항,
허용할 동의 표현과 대체 근거는 조정한다. 수정된 입력에는 새 artifact로 검토해야 한다.
현재 검토자가 배정되지 않아 1,140개 독립 판정은 모두 대기 상태다.

## 3. 다중홉 문항 재설계

`organizer/regeneration-queue.jsonl`에는 재분류한 92문항의 원래 계획과 부족한 연결이 있다.
과거 유료 계획을 수정하는 대신 새 버전에서 다음 조건을 갖춘 후보를 작성한다.

1. 모든 후속 관계에 서로 다른 답을 가진, 접근 가능한 경쟁 사실이 있어야 한다.
2. 경쟁 사실과 필요한 사실이 모두 대사로 실현될 사건을 가져야 한다.
3. 각 연결은 서로 다른 장면에서 실현돼야 한다.
4. 한 발화가 전체 연결과 답을 재진술하지 않아야 한다.
5. 필요한 근거를 제거해 검사할 때 허용된 다른 근거 경로도 확인해야 한다.

`planning.reasoning_quality.validate_reasoning_design(plan)`은 생성 전 경쟁 사실과
장면 분리를 검사한다. 검사 통과 후 생성한 대사는 다시 `audit-reasoning`과 사람 검토를
거쳐야 한다. 단어 검색이 다른 경로를 찾지 못한 것만으로 필수 추론을 증명하지 않는다.

한국어 특성을 확인하기 위해 별명 표현을 실명으로 바꾼 22개의 짝지은 질문 초안도
준비했다. 문맥·시점·관점·참조는 같게 유지한다. 같은 대상을 묻는지와 문법을
한국어 검토자가 확인한 뒤 실험에 사용한다. 아직 모델 실험을 수행한 자료는 아니다.

## 4. 기준선과 실모델 실험

Dev 168문항에 대해 무기억, 최근 10개 발화, 전체 문맥, BM25, 하이브리드의
5조건으로 840개 질의를 실행했다. 답변기는 기존 오프라인 단어 추출기다.
이 결과는 입력 분리와 하네스 점검용이며 LLM 성능이나 공개 순위로 사용하지 않는다.
하이브리드는 BM25+문자 trigram TF-IDF이며 신경망 임베딩 검색이 아니다.

`evaluation/leaderboard_prompt.py`에 제공사에 공통으로 사용할 한국어 답변 프롬프트를
고정했고, 조건별 입력·출력 스키마·입력 해시를 기록했다. 메모리 비교에서는 같은
답변 모델을 쓰고, 답변 모델을 달리하는 실험은 별도 비교로 보고한다.
전체 문맥은 별도의 참조 트랙으로 다루며, 메모리 트랙은 제공사 토큰 계산에 맞춘
입력 예산과 잘라내기 정책을 먼저 고정해야 한다.

- 전체 Dev × 5조건 × 답변 모델 2종: 1,680요청.
- 먼저 시나리오당 4문항의 진단용 Dev 28문항을 사용할 수 있다: 280요청.
- 진단 표본은 기권 여부를 균형 있게 뽑아 전체 분포를 대표하지 않는다. 순위를 매기지 않는다.
- 입력 토큰은 아직 UTF-8 바이트 기반 추정치다. 제공사별 정확한 토큰 수와 문맥 한도,
  최신 가격, 실험 한도를 확인한 뒤 비용 승인을 받아야 실제 요청을 보낸다.
- 이번 작업에서 원격 추론 요청과 유료 호출은 0개다. Test 모델 추론도 실행하지 않았다.

## 정식 공개 조건

다음이 갖춰지면 외부 제출을 받는 리더보드 공개를 판단한다.

- 독립 검토와 필요한 조정이 완료된 Gold, 해결되지 않은 중대 정답·시점·청중 오류 없음.
- 허용 동의 표현과 여러 충분한 근거 집합에 대한 채점 규칙 검증.
- 고정한 모델·프롬프트·입력 예산 아래 실모델 기준선과 시나리오 단위 신뢰구간.
- 같은 데이터·참조·코드 버전으로 외부 실행자가 재현한 결과.
- 주최자 측 비공개 Test 채점, 제출 횟수·갱신·오염 대응 규칙.
- 코드와 구분되는 데이터 배포 라이선스 및 버전별 변경 기록.

현재 `publishable_leaderboard`는 false이며, 빈 사람 검토 양식을 인증으로 취급하지 않는다.

2026-11-25 후속 작업에서 570문항 전수 감사, 53문항 집중 AI 근거 검토와
동치 판정 규칙 수정을 수행했다. 참조 12문항을 보강한 별도 잠정 후보와 새 독립 검토
양식을 만들었다. [후속 신뢰도 작업 결과](RELIABILITY_PASS_2026_11_25_KO.md)를 참고한다.
