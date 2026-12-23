"""Personal data is hidden before a contract leaves the platform. All people here are invented."""

import random
from itertools import pairwise
from pathlib import Path

import pytest

from app.documents.masking import Kind, mask, unmask
from app.documents.parser import contract_from
from app.documents.process import ReadLine, ReadText
from app.evaluation.contracts import is_hidden
from app.evaluation.layouts import load_samples, load_sentences

DATASETS = Path(__file__).parents[3] / "datasets"


def masked(*texts: str) -> tuple[str, ...]:
    return mask(texts).texts


def test_nothing_personal_is_left_in_the_invented_contracts() -> None:
    for sample in load_samples(DATASETS / "contracts"):
        paragraphs = [item for column in sample.columns for item in column]
        result = mask([item.text for item in paragraphs])
        for paragraph, hidden in zip(paragraphs, result.hidden, strict=True):
            for item in paragraph.personal:
                assert is_hidden(paragraph, item.start, item.end, hidden), paragraph.text


def test_the_sentences_stay_as_good_as_they_were() -> None:
    """Both sets were new when they were measured first. Now they only show whether a rule got worse."""
    missed = set()
    for name in ("sentences.yaml", "sentences-2.yaml"):
        sentences = load_sentences(DATASETS / "masking" / name)
        result = mask([item.text for item in sentences])
        for sentence, hidden in zip(sentences, result.hidden, strict=True):
            missed |= {
                sentence.text[item.start : item.end]
                for item in sentence.personal
                if not is_hidden(sentence, item.start, item.end, hidden)
            }
            if not sentence.personal:
                assert len(hidden) <= 1, sentence.text
    assert missed == {"Айсулу"}  # a rare first name, alone


def test_every_form_of_a_name_gets_the_same_placeholder() -> None:
    assert masked(
        "Работник Ахметов Данияр Серикович обязан.",
        "Работодатель выдаёт Ахметову Д.С. пропуск.",
        "С Ахметовым проведена беседа, подпись Д.С. Ахметова имеется.",
        "Данияр Серикович согласен.",
    ) == (
        "Работник [PERSON_1] обязан.",
        "Работодатель выдаёт [PERSON_1] пропуск.",
        "С [PERSON_1] проведена беседа, подпись [PERSON_1] имеется.",
        "[PERSON_1] согласен.",
    )


def test_two_people_with_one_surname_stay_two_people() -> None:
    first, second = masked("Ахметов Данияр Серикович и", "Ахметова Алия Муратовна, а также Ахметова А.М.")
    assert first == "[PERSON_1] и"
    assert second == "[PERSON_2], а также [PERSON_2]"


def test_one_number_in_two_spellings_is_one_number() -> None:
    assert masked("ИИН 851399300123", "ИИН: 851399 300123") == ("ИИН [ID_1]", "ИИН: [ID_1]")


def test_a_company_keeps_its_legal_form_and_the_roles_stay_readable() -> None:
    text = "ТОО «Ромашка» («Заказчик») и «Ромашка» без формы, но не «Исполнитель»"
    assert masked(text) == ("ТОО «[COMPANY_1]» («Заказчик») и «[COMPANY_1]» без формы, но не «Исполнитель»",)


def test_a_company_whose_name_begins_like_another_one_is_hidden_completely() -> None:
    assert masked("ТОО «Ромашка» и ТОО «Ромашка Плюс»", "Ромашка Плюс платит, Ромашка поставляет.") == (
        "ТОО «[COMPANY_1]» и ТОО «[COMPANY_2]»",
        "[COMPANY_2] платит, [COMPANY_1] поставляет.",
    )


def test_no_two_places_overlap_however_the_words_are_mixed() -> None:
    """If they do, the text comes out wrong and a part of a name stays readable. Invented words, any order."""
    words = (
        *("ТОО «Ромашка»", "«Ромашка»", "Ромашка", "Ромашка Плюс", "ТОО «Ромашка Плюс»", "«Фонд «Ромашка»"),
        *("Плюс ЖШС", "Romashka Plus LLP", "Ахметов Данияр Серикович", "Ахметов", "Данияр", "Ахметова А.Б."),
        *("А.Б.", "директор", "ул. Ахметова, д. 5", "Ромашка көшесі, 12-үй", "ИИН 851399300123", "1990"),
        *("+7 701 000 00 00", "01.02.1990 г.р.", "паспорт № 12345678", "a.b@example.kz", "«", "»", ",", "\n"),
    )
    maker = random.Random(9)
    for _ in range(3000):
        text = " ".join(maker.choices(words, k=9))
        [hidden] = mask([text]).hidden
        assert all(first.end <= second.start for first, second in pairwise(hidden)), text


def test_the_real_values_come_back_only_through_the_table() -> None:
    result = mask(["Директор Сарсенова Айгерим Маратовна, тел. +7 (000) 123-45-67"])
    assert result.texts == ("Директор [PERSON_1], тел. [PHONE_1]",)
    assert unmask("[PERSON_1] звонит [PHONE_1], [PERSON_9] нет", result.values) == (
        "Сарсенова Айгерим Маратовна звонит +7 (000) 123-45-67, [PERSON_9] нет"
    )


def test_a_placeholder_written_into_a_contract_does_not_bring_out_a_name() -> None:
    """Otherwise a contract could make the report show one person's name in another one's place."""
    result = mask(["Оплату получает [PERSON_1].", "Директор Сарсенова Айгерим Маратовна"])
    assert result.texts[0] == "Оплату получает (PERSON_1)."
    assert unmask(result.texts[0], result.values) == "Оплату получает (PERSON_1)."


@pytest.mark.parametrize(
    "text",
    [
        "Министерство труда Республики Казахстан",
        "Верховный Суд Республики Казахстан",
        "ПРАВА И ОБЯЗАННОСТИ РАБОТНИКА",
        "АРЕНДАТОР ОБЯЗАН ПРИНЯТЬ ПОМЕЩЕНИЕ",
        "Гражданский кодекс Республики Казахстан",
        "Сумма 8 000 000 000 тенге, срок 12 месяцев",
        "Договор от 01.02.2025, площадь 120 кв. м",
        "Жұмыс беруші мен Қызметкер осы шартты жасасты",
    ],
)
def test_words_that_only_look_personal_stay(text: str) -> None:
    assert masked(text) == (text,)


def test_every_kind_is_part_of_the_measurement() -> None:
    marked = {
        item.kind
        for sample in load_samples(DATASETS / "contracts")
        for column in sample.columns
        for paragraph in column
        for item in paragraph.personal
    }
    assert marked == set(Kind)


def test_headings_and_names_of_annexes_are_masked_too() -> None:
    lines = [
        "1. Обязанности Ахметова Данияра Сериковича",
        "1.1. Работать.",
        "1.2. Отдыхать.",
        "1.3. Не опаздывать.",
        "Приложение к договору с Ахметовым Д.С.",
        "1. Список вещей.",
    ]
    found = contract_from("d1", ReadText(lines=tuple(ReadLine(text=line) for line in lines), warnings=()))
    assert "Ахметов" not in found.masked.model_dump_json()
    assert found.masked.masked
    assert "Ахметова Данияра Сериковича" in found.original.model_dump_json()
    assert not found.original.masked
    assert [item.clause_id for item in found.masked.clauses] == [
        item.clause_id for item in found.original.clauses
    ]
