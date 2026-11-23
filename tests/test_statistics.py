"""Uncertainty and comparisons stay descriptive and guard small samples."""

import json

import pytest
from fixtures.build_example import ROOT

from komembench.evaluation.metrics import evaluate
from komembench.evaluation.statistics import (
    add_intervals,
    bootstrap,
    mcnemar_exact,
    paired_comparison,
    regression_report,
)
from komembench.io import read_jsonl
from komembench.models import Submission
from komembench.reproducibility import dataset_fingerprint
from komembench.validation.dataset import load_dataset

EXAMPLE = ROOT / "datasets/examples"


@pytest.fixture
def reports():
    data = load_dataset(EXAMPLE)
    good = read_jsonl(ROOT / "results/example-submission.jsonl", Submission)
    empty = [Submission(question_id=q.question_id, abstained=True) for q in data.questions]
    return evaluate(data, good), evaluate(data, empty)


def test_bootstrap_is_seeded_and_cluster_aware():
    values = [1.0, 0.0] * 20
    assert bootstrap(values, seed=3) == bootstrap(values, seed=3)
    low, high = bootstrap(values, seed=3)
    assert low < 0.5 < high
    assert bootstrap(values, clusters=["a", "b"] * 20) is None  # fewer than 5 scenarios
    clusters = [str(i % 6) for i in range(40)]
    assert bootstrap(values, clusters=clusters, seed=1) is not None
    assert bootstrap([]) is None


def test_intervals_and_small_samples(reports):
    good, _ = reports
    add_intervals(good, seed=7)
    exact = good["aggregate"]["answer_exact"]
    assert exact["bootstrap_95"][0] <= exact["value"] <= exact["bootstrap_95"][1]
    assert exact["scenario_cluster_bootstrap_95"] is None
    assert exact["scenarios"] == 1
    assert good["statistics"]["seed"] == 7


def test_paired_comparison_refuses_to_overclaim(reports):
    good, empty = reports
    comparison = paired_comparison(empty, good)
    assert comparison["paired_questions"] == 12
    # Abstaining everywhere is right on the unanswerable early_private question only.
    assert comparison["discordant"] == {"baseline_only_correct": 1, "candidate_only_correct": 9}
    assert comparison["mean_difference"] == pytest.approx(8 / 12)
    assert comparison["assessment"].startswith("insufficient data")
    assert "significan" not in json.dumps(comparison)
    assert comparison["groups"]["category"]["multi_hop"]["small_sample"] is True
    assert comparison["mcnemar_exact_p"] == pytest.approx(2 * 11 / 1024)
    assert mcnemar_exact(0, 8) == pytest.approx(2 / 256)
    assert mcnemar_exact(0, 0) == 1.0


def test_regression_compares_shared_questions_only(reports):
    good, empty = reports
    trimmed = json.loads(json.dumps(good))
    trimmed["questions"] = trimmed["questions"][:6]
    trimmed["scoring_version"] = "0.1.0"
    report = regression_report(trimmed, empty)
    assert report["shared_questions"] == 6
    assert report["added_questions"] == 6
    assert report["regressed_question_ids"]
    assert any("scoring_version" in issue for issue in report["compatibility_issues"])


def test_dataset_fingerprint_separates_public_and_private():
    fingerprint = dataset_fingerprint(EXAMPLE)
    assert set(fingerprint["public_sha256"]) == {"conversations.jsonl", "questions.jsonl"}
    assert "gold.jsonl" in fingerprint["private_sha256"]
    assert fingerprint == dataset_fingerprint(EXAMPLE)


def test_cli_evaluate_records_manifest_and_compare(tmp_path, monkeypatch, capsys):
    from komembench.cli import main

    metadata = tmp_path / "run.json"
    metadata.write_text(json.dumps({"model": "none", "seed": 1, "sampling": {}}))
    private = tmp_path / "private"
    for name, predictions in (
        ("a", ROOT / "results/example-submission.jsonl"),
        ("b", ROOT / "results/example-submission.jsonl"),
    ):
        monkeypatch.setattr(
            "sys.argv",
            [
                "komembench",
                "evaluate",
                "--dataset",
                str(EXAMPLE),
                "--predictions",
                str(predictions),
                "--run-metadata",
                str(metadata),
                "--output",
                str(private / f"{name}.json"),
            ],
        )
        assert main() == 0
    scored = json.loads((private / "a.json").read_text())
    assert scored["manifest"]["declared_external_metadata"]["seed"] == 1
    assert scored["aggregate"]["answer_exact"]["bootstrap_95"]
    assert scored["reference_certification"] == "not_human_reviewed"
    monkeypatch.setattr(
        "sys.argv",
        [
            "komembench",
            "compare",
            "--baseline",
            str(private / "a.json"),
            "--candidate",
            str(private / "b.json"),
            "--output",
            str(tmp_path / "public.json"),
        ],
    )
    assert main() == 2
    capsys.readouterr()
    monkeypatch.setattr(
        "sys.argv",
        [
            "komembench",
            "compare",
            "--baseline",
            str(private / "a.json"),
            "--candidate",
            str(private / "b.json"),
            "--output",
            str(private / "cmp.json"),
        ],
    )
    assert main() == 0
    assert json.loads((private / "cmp.json").read_text())["mean_difference"] == 0
