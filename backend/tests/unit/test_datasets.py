"""The evaluation data is well formed. Whether the labels are right is for people to judge."""

import re
from collections import Counter
from pathlib import Path

import yaml

from app.knowledge.acts import ACTS
from app.knowledge.keywords import language_of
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


def test_the_search_questions_are_complete_and_name_articles_of_our_acts() -> None:
    cases = yaml.safe_load((FOLDER / "retrieval.yaml").read_text(encoding="utf-8"))
    assert len(cases) >= 30
    assert len({case["id"] for case in cases}) == len(cases)
    acts = {act.act_id for act in ACTS}
    for case in cases:
        assert case.keys() == {"id", "articles", *Language}, case["id"]
        assert [language_of(case[language]) for language in Language] == list(Language), case["id"]
        for reference in case["articles"]:
            act_id, number = reference.split(":")
            assert act_id in acts, case["id"]
            assert re.fullmatch(r"\d+(-\d+)*", number), case["id"]
    named = {reference.split(":")[0] for case in cases for reference in case["articles"]}
    assert len(named) >= 10  # not only the Labour Code
