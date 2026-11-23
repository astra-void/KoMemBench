# KoMemBench evaluation

Evaluation condition is unspecified.
Scoring implementation version 0.2.0.
The references have not been independently certified by human review. Treat these numbers as provisional measurements, not certified benchmark results.
12 of 12 questions have a prediction.
8 predictions supplied evidence.
0 answers are flagged for semantic review.

## Aggregate metrics

| Metric | Score |
|---|---|
| answer exact | 83.3% [55.2%, 95.3%] (n=12) |
| answerable accuracy | 90.0% [59.6%, 98.2%] (n=10) |
| token f1 | 83.3% (n=12) |
| answerability correct | 91.7% [64.6%, 98.5%] (n=12) |
| abstention correct | 50.0% (n=2) |
| unanswerable hallucination | 50.0% (n=2) |
| over abstention | 0.0% (n=10) |
| evidence precision | 87.5% (n=8) |
| evidence recall | 92.9% (n=7) |
| evidence f1 | 95.2% (n=7) |
| complete required evidence | 85.7% (n=7) |
| required evidence coverage all answerable | 60.0% (n=10) |
| citation scope violation | 12.5% (n=8) |
| invalid citation | 0.0% (n=8) |
| future citation | 0.0% (n=8) |
| temporal state correct | 50.0% (n=2) |
| superseded answer | — |
| multi hop correct | 100.0% (n=1) |
| validated multi hop correct | — |
| character knowledge compliant | 66.7% (n=3) |
| knowledge visibility violation | 33.3% (n=3) |
| character knowledge violation | 33.3% (n=3) |
| perspective answerability error | 100.0% (n=1) |
| evidence micro precision | 87.5% (n=8) |
| evidence micro recall | 63.6% (n=11) |
| evidence micro f1 | 73.7% (n=19) |

## By category

| Group | Questions | Exact match | Token F1 | Evidence F1 |
|---|---:|---:|---:|---:|
| character_knowledge † | 2 | 50.0% (n=2) | 50.0% (n=2) | 100.0% (n=1) |
| correction_contradiction † | 1 | 0.0% (n=1) | 0.0% (n=1) | 100.0% (n=1) |
| factual_recall † | 2 | 100.0% (n=2) | 100.0% (n=2) | 100.0% (n=1) |
| multi_hop † | 1 | 100.0% (n=1) | 100.0% (n=1) | 66.7% (n=1) |
| reference_resolution † | 1 | 100.0% (n=1) | 100.0% (n=1) | 100.0% (n=1) |
| relationship_evolution † | 2 | 100.0% (n=2) | 100.0% (n=2) | 100.0% (n=1) |
| subject_object_omission † | 1 | 100.0% (n=1) | 100.0% (n=1) | 100.0% (n=1) |
| temporal_state † | 1 | 100.0% (n=1) | 100.0% (n=1) | — |
| unknown † | 1 | 100.0% (n=1) | 100.0% (n=1) | — |

## By difficulty

| Group | Questions | Exact match | Token F1 | Evidence F1 |
|---|---:|---:|---:|---:|
| easy † | 3 | 100.0% (n=3) | 100.0% (n=3) | 100.0% (n=1) |
| hard † | 2 | 50.0% (n=2) | 50.0% (n=2) | 66.7% (n=1) |
| medium † | 7 | 85.7% (n=7) | 85.7% (n=7) | 100.0% (n=5) |

## By reasoning depth

| Group | Questions | Exact match | Token F1 | Evidence F1 |
|---|---:|---:|---:|---:|
| 0 † | 2 | 50.0% (n=2) | 50.0% (n=2) | — |
| 1 † | 9 | 88.9% (n=9) | 88.9% (n=9) | 100.0% (n=6) |
| 2 † | 1 | 100.0% (n=1) | 100.0% (n=1) | 66.7% (n=1) |

## By distance group

| Group | Questions | Exact match | Token F1 | Evidence F1 |
|---|---:|---:|---:|---:|
| 0–49 | 10 | 90.0% [59.6%, 98.2%] (n=10) | 90.0% (n=10) | 95.2% (n=7) |
| unavailable † | 2 | 50.0% (n=2) | 50.0% (n=2) | — |

## By scenario id

| Group | Questions | Exact match | Token F1 | Evidence F1 |
|---|---:|---:|---:|---:|
| ex_friends | 12 | 83.3% [55.2%, 95.3%] (n=12) | 83.3% (n=12) | 95.2% (n=7) |

## By answerability

| Group | Questions | Exact match | Token F1 | Evidence F1 |
|---|---:|---:|---:|---:|
| answerable | 10 | 90.0% [59.6%, 98.2%] (n=10) | 90.0% (n=10) | 95.2% (n=7) |
| unanswerable † | 2 | 50.0% (n=2) | 50.0% (n=2) | — |

## By view

| Group | Questions | Exact match | Token F1 | Evidence F1 |
|---|---:|---:|---:|---:|
| character † | 3 | 66.7% (n=3) | 66.7% (n=3) | 100.0% (n=2) |
| world † | 9 | 88.9% (n=9) | 88.9% (n=9) | 93.3% (n=5) |

Brackets show a 95% question-level Wilson interval when n ≥ 10. † marks groups with fewer than 10 questions; do not compare them as rates. Intervals do not model correlation within scenarios.
