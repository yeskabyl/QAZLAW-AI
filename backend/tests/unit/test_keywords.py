"""Search by words: endings, rare words and languages. All sentences are invented."""

import numpy as np
import pytest

from app.knowledge.keywords import KeywordIndex, language_of, parts_of
from app.schemas.base import Language

TEXTS = [
    "Работник имеет право на ежегодный отпуск.",
    "Работник имеет право на своевременную оплату.",
    "Работник имеет право на безопасные условия.",
    "Коносамент выдаётся перевозчиком. Коносамент подписывается.",
]


def best(query: str, texts: list[str] = TEXTS) -> int:
    return int(np.argmax(KeywordIndex(texts).scores(query)))


def test_a_word_is_found_in_another_form() -> None:
    assert best("отпусками") == 0
    assert best("оплатой") == 1
    kazakh = ["Қызметкердің демалысқа құқығы бар.", "Қызметкердің жалақыға құқығы бар."]
    assert best("демалыстарынан", kazakh) == 0
    assert best("жалақысын", kazakh) == 1


def test_a_word_that_all_texts_have_says_little() -> None:
    assert best("право работника на отпуск") == 0
    scores = KeywordIndex(TEXTS).scores("работник коносамент")
    assert scores[3] > scores[0]


def test_the_exact_word_beats_a_word_that_only_looks_like_it() -> None:
    assert best("коносамент", ["коносаменты и другие бумаги", "коносамент и другие бумаги"]) == 1


def test_other_words_with_the_same_groups_of_letters_are_not_the_same_word() -> None:
    assert best("залог", ["залоговый каталог", "залог и другие бумаги"]) == 1


def test_a_short_rare_word_counts_more_than_a_long_common_one() -> None:
    assert best("работодатель яд", [*["работодатель"] * 9, "яд"]) == 9


def test_a_score_says_how_much_of_the_query_is_covered() -> None:
    scores = KeywordIndex(TEXTS).scores("коносамент")
    assert scores[3] == pytest.approx(1)
    assert scores[0] == 0
    assert KeywordIndex(TEXTS).scores("коносамент и ежегодный отпуск").max() < 0.9  # nobody has both


def test_unknown_words_and_empty_indexes_give_no_score() -> None:
    assert KeywordIndex(TEXTS).scores("qwz").tolist() == [0, 0, 0, 0]
    assert KeywordIndex([]).scores("отпуск").tolist() == []


def test_letters_that_look_the_same_count_as_the_same() -> None:
    assert parts_of("Ёлка") == parts_of("елка")
    assert parts_of("бiлiм") == parts_of("білім")  # Latin and Cyrillic "i"


@pytest.mark.parametrize(
    ("query", "language"),
    [
        ("Сколько дней длится отпуск?", Language.RU),
        ("Сколько дней длится отпуск в городе Қарағанды?", Language.RU),
        ("испытательный срок", Language.RU),
        ("Демалыс неше күнге созылады?", Language.KZ),
        ("Компания жауап бере ме?", Language.KZ),  # without a single Kazakh letter
        ("How long is the leave?", Language.EN),
        ("How long is the leave in Қарағанды?", Language.EN),
        ("2026", Language.EN),
    ],
)
def test_the_language_of_a_question_is_seen_from_its_letters(query: str, language: Language) -> None:
    assert language_of(query) is language
