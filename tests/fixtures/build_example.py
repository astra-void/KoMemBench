"""Rebuild the checked-in hand-written example through the production pipeline."""

import argparse
from pathlib import Path

import yaml

from komembench.generation.pipeline import QuestionReview, artifact_hash, assembled, write_dataset
from komembench.planning.world import Plan, plan_blueprint
from komembench.validation.alignment import Draft, DraftMessage, SceneReview, draft_hash

ROOT = Path(__file__).resolve().parents[2]


def fixture() -> tuple[Plan, dict[str, Draft], dict[str, SceneReview]]:
    plan = plan_blueprint(ROOT / "generation/blueprints/friendship.yaml", 42)
    rows = yaml.safe_load(Path(__file__).with_name("friendship-dialogue.yaml").read_text())
    drafts = {}
    reviews = {}
    for scene in plan.blueprint.scenes:
        draft = Draft(
            messages=[
                DraftMessage(
                    speaker_id=speaker,
                    text=text,
                    event_ids=[annotation[0]] if annotation and annotation[0] else [],
                    audience=annotation[1] if len(annotation) == 2 else scene.participants,
                )
                for speaker, text, *annotation in rows[scene.id]
            ]
        )
        drafts[scene.id] = draft
        reviews[scene.id] = SceneReview(
            draft_hash=draft_hash(plan, scene, draft),
            reviewer="repository example fixture author",
            reviewer_kind="fixture_author",
            decision="approved",
            notes="Scripted evidence and audience checked against exact fixture turns.",
        )
    return plan, drafts, reviews


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plan, drafts, reviews = fixture()
    dataset, provenance = assembled(plan, drafts, reviews, source="hand-authored")
    review = QuestionReview(
        artifact_hash=artifact_hash(dataset, provenance),
        reviewer="repository example fixture author",
        reviewer_kind="fixture_author",
        notes="Verified against the scripted evidence and deterministic timeline.",
        approved_question_ids=[q.question_id for q in dataset.questions],
    )
    write_dataset(args.output, dataset, provenance, review)
