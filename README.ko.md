# KoMemBench

184개 임시 Gold 답안은 `uv run komembench gold-review`로 검토할 수 있습니다. 한국어 화면에서 질문·근거·안전한 문맥·자동 점검을 읽고 승인 / 거절 / 잘 모르겠음을 저장하세요. 중단 후 이어서 검토할 수 있으며 Dev·Test 정답은 비공개로 유지합니다. [처음 검토하는 분을 위한 안내](docs/GOLD_REVIEW_KO.md)

KoMemBench는 장기 한국어 대화 기억을 평가하는 독립 벤치마크입니다. 오래전 발화의 사실을 기억하는지, 바뀐 상태와 정정 내용을 구분하는지, 생략된 성분과 지시 표현을 이해하는지 평가합니다. 답변의 정확도, 근거 인용, 인물이 알 수 있는 정보의 범위를 각각 측정합니다.

[English README](README.md)

## 실행

저장소 루트에서 Python 3.12 이상과 uv로 실행합니다.

```bash
uv sync --locked --extra anthropic
uv run komembench plan --scenario generation/blueprints/friendship.yaml --seed 42
uv run komembench generate --pilot --dry-run
uv run komembench validate datasets/examples
uv run komembench evaluate --dataset datasets/examples --predictions results/example-submission.jsonl --output results/example-evaluation.json
uv run komembench report --input results/example-evaluation.json
```

오프라인 예제에는 창작 대화 30개 발화와 질문 12개가 들어 있습니다. 예제 정답은 재현을 위해 함께 제공합니다. 파일럿 드라이런은 두 시나리오의 발화 300개를 계획하며 다섯 단계의 요청 미리보기와 비용 예측을 `results/pilot-dry-run/`에 기록합니다. 이 명령들은 API 키 없이 실행됩니다.

Dev 데이터가 있는 작업 공간에서 `uv run komembench dev-baseline`을 실행하면 Dev 잠정 문항 168개에 대해 전체 문맥과 무기억 조건을 비교할 수 있습니다. [Dev 기준선 실행 방법과 입력 규격](docs/evaluation.md#provisional-dev-baselines)

## 신뢰도 점검

다음 명령은 모두 오프라인으로 실행됩니다. 정답 정보가 들어 있는 결과는 `private/`나 `.komembench/` 아래에만 저장합니다.

- `komembench audit-reasoning`: 문항에 표시된 다중 추론 단계가 세계 상태와 실제 대화에서도 필요한지 확인합니다.
- `komembench audit-quality`: 반복, 질문 속 정답 노출, 어휘 지름길, 시간 거리, 범주 균형을 수치로 측정합니다.
- `komembench memory-run`: 무기억, 전체 문맥, BM25, 하이브리드, 외부 기억 시스템에 시점과 청자 조건이 같은 발화를 순서대로 전달합니다. Recall@K, MRR, 지연 시간, 저장 용량, 단계별 비용을 기록합니다. [기억 시스템 어댑터](docs/memory-systems.md)
- `komembench compare`: 짝지은 비교와 버전 간 회귀를 보고하며 유의성은 주장하지 않습니다.
- `evaluate --public`: 공개하기 전에 문항별 결과를 제외합니다.

정답은 아직 잠정본이며 어떤 점수도 독립 인증을 받지 않았습니다. 점검 결과 다중 추론으로 표시된 109문항 중 92문항이 한 단계 검색으로 풀려, 지금은 `factual_recall`로 분류합니다. [신뢰도 보고서(영문)](docs/RELIABILITY_REPORT.md)

## 제출 형식

질문마다 JSONL 한 줄을 제출합니다. 근거를 제출할 수 있으면 `evidence_message_ids`를 넣습니다. 답변을 보류할 때는 `"abstained":true`를 사용합니다.

```json
{"question_id":"ex_q_owner_before","answer":"미라의 것"}
{"question_id":"ex_q_donor","abstained":true}
```

`uv run komembench view --dataset datasets/examples --question-id ex_q_early_private`로 해당 문항의 평가 시점과 인물에게 공개된 발화를 확인할 수 있습니다.

[연구 방법](docs/methodology.md), [평가 규약](docs/evaluation.md), [생성 및 파일럿 계획](docs/generation.md), [예산과 복구](docs/budget.md), [데이터셋 카드](docs/dataset-card.md), [한국어 검토 안내](docs/REVIEW_GUIDE_KO.md), [2단계 결과](docs/PHASE2_REPORT.md)를 참고하세요.
