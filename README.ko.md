# KoMemBench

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

## 제출 형식

질문마다 JSONL 한 줄을 제출합니다. 근거를 제출할 수 있으면 `evidence_message_ids`를 넣습니다. 답변을 보류할 때는 `"abstained":true`를 사용합니다.

```json
{"question_id":"ex_q_owner_before","answer":"미라의 것"}
{"question_id":"ex_q_donor","abstained":true}
```

`uv run komembench view --dataset datasets/examples --question-id ex_q_early_private`로 해당 문항의 평가 시점과 인물에게 공개된 발화를 확인할 수 있습니다.

[연구 방법](docs/methodology.md), [평가 규약](docs/evaluation.md), [생성 및 파일럿 계획](docs/generation.md), [예산과 복구](docs/budget.md), [데이터셋 카드](docs/dataset-card.md), [한국어 검토 안내](docs/REVIEW_GUIDE_KO.md), [2단계 결과](docs/PHASE2_REPORT.md)를 참고하세요.
