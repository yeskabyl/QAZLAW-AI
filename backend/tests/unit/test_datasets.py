"""The evaluation data is well formed. Whether the labels are right is for people to judge."""

from collections import Counter
from pathlib import Path

import yaml

from app.schemas.base import Language
from app.schemas.plan import TaskType

FOLDER = Path(__file__).parents[3] / "datasets" / "evaluation"


def test_the_routing_requests_cover_every_language_and_kind_of_task() -> None:
    cases = yaml.safe_load((FOLDER / "routing.yaml").read_text(encoding="utf-8"))
    assert len(cases) >= 30
    assert len({case["id"] for case in cases}) == len(cases)
    assert len({case["text"] for case in cases}) == len(cases)
    combinations = Counter((case["language"], case["expected"]) for case in cases)
    assert combinations.keys() == {(language, kind) for language in Language for kind in TaskType}
    for case in cases:
        assert (case["clauses"] > 0) == (case["expected"] == TaskType.CONTRACT_REVIEW), case["id"]
