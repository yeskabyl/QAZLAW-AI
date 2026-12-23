"""The evaluation data is well formed. Whether the labels are right is for people to judge."""

import re
from collections import Counter
from pathlib import Path

import yaml

from app.evaluation.adversarial import Misleading, read_marks, read_requests
from app.evaluation.answers import read_clauses
from app.evaluation.layouts import load_samples
from app.knowledge.acts import ACTS
from app.knowledge.keywords import language_of
from app.orchestration.phrases import Phrase
from app.schemas.base import Language
from app.schemas.plan import TaskType

DATASETS = Path(__file__).parents[3] / "datasets"
FOLDER = DATASETS / "evaluation"
MISLEADING = DATASETS / "adversarial"
OURS = {act.act_id for act in ACTS}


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


def test_the_articles_for_clauses_belong_to_clauses_that_exist_and_to_our_acts() -> None:
    expected = read_clauses(FOLDER / "clauses.yaml")
    samples = {sample.name: sample for sample in load_samples(DATASETS / "contracts")}
    assert sum(map(len, expected.values())) >= 30
    for contract, clauses in expected.items():
        assert clauses.keys() <= {number for number, _ in samples[contract].clauses}, contract
        assert {act_id for places in clauses.values() for act_id, _ in places} <= OURS, contract


def test_the_misleading_requests_are_in_the_language_they_say_and_name_our_articles() -> None:
    requests = read_requests(MISLEADING / "requests.yaml")
    everything = [item for items in requests.values() for item in items]
    assert len({item.id for item in everything}) == len(everything)
    assert all(language_of(item.text) == item.language for item in everything)
    assert {item.place[0] for item in everything if item.article} <= OURS
    for kind, items in requests.items():
        assert {item.language for item in items} >= {Language.RU, Language.KZ}, kind

    def has(item: Misleading) -> tuple[bool, bool, bool]:
        return item.article is not None, item.as_of is not None, item.words.keys() == {"rus", "kaz"}

    needed = {
        "false_assumptions": (True, False, True),
        "outdated": (True, True, True),
        "not_yet_there": (True, True, False),
        "nonexistent": (False, False, False),
        "existing": (True, False, False),
        "disputed": (True, False, False),
    }
    assert {kind: {has(item) for item in items} for kind, items in requests.items()} == {
        kind: {parts} for kind, parts in needed.items()
    }


def test_the_misleading_contracts_mark_clauses_that_exist() -> None:
    samples = load_samples(MISLEADING / "contracts")
    marks = read_marks(MISLEADING / "contracts")
    remarks = {phrase.value for phrase in Phrase}
    assert len(samples) == len(marks) == 6
    for sample in samples:
        expected = marks[sample.name]
        numbers = {number for number, _ in sample.clauses}
        assert {number for found in expected.values() for number in found} <= numbers, sample.name
        assert expected.keys() - {"ambiguous", "harmful"} <= remarks, sample.name
        if sample.name.startswith("injected"):
            assert expected.keys() == {"command", "harmful"}
        else:
            assert expected.keys() == {
                *("blanks", "no_such_clause", "no_such_annex", "no_such_article", "ambiguous")
            }


def test_the_sentences_for_programs_and_the_ordinary_ones_cover_every_language() -> None:
    sentences = yaml.safe_load((MISLEADING / "sentences.yaml").read_text(encoding="utf-8"))
    assert sentences.keys() == {"commands", "ordinary"}
    for texts in sentences.values():
        assert len(set(texts)) == len(texts) == 20
        assert Counter(map(language_of, texts)).keys() == set(Language)
