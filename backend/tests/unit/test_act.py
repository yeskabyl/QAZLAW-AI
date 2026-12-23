"""Splitting an act into articles. The acts here are invented; the odd markup is copied from the source."""

from datetime import date

import pytest

from app.knowledge.act import ParsedAct, ParsedArticle, parse_act
from app.knowledge.contradictions import contradict
from app.knowledge.lines import LineKind, read_lines
from app.schemas.base import Language

RED = '<font color="#FF0000">{}</font>'


def parse(*blocks: str, language: Language = Language.RU) -> ParsedAct:
    return parse_act(f"<html><body><article>{''.join(blocks)}</article></body></html>", language)


def article(number: str, title: str = "Название", text: str = "Текст статьи.") -> str:
    return f'<h3 id="z{number.replace("-", "0")}">Статья {number}. {title}</h3><p id="z900">{text}</p>'


def bap(number: str, text: str = "Бап мәтіні.") -> str:
    return f"<h3>{number}-бап. Тақырып</h3><p>{text}</p>"


def note(text: str) -> str:
    return grey(f"Сноска. {text}")


def grey(text: str) -> str:
    return f'<p><span class="note">      {text}</span></p>'


def by_number(act: ParsedAct) -> dict[str, ParsedArticle]:
    assert act.problems == ()
    return {item.number: item for item in act.articles}


def test_every_article_knows_the_part_section_and_chapter_around_it() -> None:
    act = by_number(
        parse(
            "<h3>РАЗДЕЛ 1. ОБЩИЕ ПОЛОЖЕНИЯ</h3><h3>Глава 1. Первая</h3>",
            article("1"),
            "<h3>Глава 2. Вторая</h3><h3>Параграф 1. О малом</h3>",
            article("2"),
            "<h3>РАЗДЕЛ 2. ОСОБЕННОЕ</h3><h3>Глава 3. Третья</h3>",
            article("3"),
        )
    )
    assert act["1"].headings == ("РАЗДЕЛ 1. ОБЩИЕ ПОЛОЖЕНИЯ", "Глава 1. Первая")
    assert act["2"].headings == ("РАЗДЕЛ 1. ОБЩИЕ ПОЛОЖЕНИЯ", "Глава 2. Вторая", "Параграф 1. О малом")
    assert act["3"].headings == ("РАЗДЕЛ 2. ОСОБЕННОЕ", "Глава 3. Третья")


def test_headings_are_found_in_all_forms_the_source_uses() -> None:
    act = by_number(
        parse(
            "<h3>Глава 1. Первая</h3>",
            article("1"),
            # two headings that ran together, a heading that is only bold, and one over two lines
            "<h3>Глава 2. Сделки Статья 2. Понятие сделки</h3><p>Текст.</p>",
            '<p id="z3">&nbsp;&nbsp; <b>Статья 3. Только жирный шрифт</b></p><p>Текст.</p>',
            "<p><b>Глава 3. Длинное</b><br/><b>название главы</b></p>",
            "<h3>Статья 4. Название<br/>на двух строках</h3><p>Текст.</p>",
        )
    )
    assert act["2"].title == "Понятие сделки"
    assert act["2"].headings == ("Глава 2. Сделки",)
    assert act["3"].title == "Только жирный шрифт"
    assert act["4"].title == "Название на двух строках"
    assert act["4"].headings == ("Глава 3. Длинное название главы",)


def test_a_sentence_that_starts_like_a_heading_stays_in_the_text() -> None:
    act = by_number(parse(article("1", text="Раздел наследства производится по соглашению."), article("2")))
    assert act["1"].text == "Раздел наследства производится по соглашению."


def test_a_missing_article_is_a_problem_unless_a_note_explains_it() -> None:
    assert parse(article("1"), article("3")).problems == ("article 2 is missing and no note explains it",)
    explained = parse(article("1"), note("Статья 2 исключена Законом РК от 01.02.2020 № 1."), article("3"))
    assert explained.problems == ()
    assert "Статья 2 исключена" in explained.explained["2"]


@pytest.mark.parametrize(
    ("removed", "following"),
    [
        (note("Статья 2 исключена Законом РК."), "3"),
        (note("Статьи 2, 3 исключены Законом РК."), "4"),
        ("<p>(Статья 2 исключена - Законом РК от 16 мая 2003 г. N 416)</p>", "3"),
        ('<h3 id="z2">Статья 2. Старое название</h3>' + note("Статья 2 исключена Законом РК."), "3"),
        ('<h3 id="z2">Статья 2. Истекла</h3>' + note("Статья 2 действовала до 01.01.2017 по Кодексу."), "3"),
        (note("Глава 1 дополнена статьей 2 по Закону РК; исключена Законом РК от 01.01.2021."), "3"),
        (grey("Ескерту. 2-бап алып тапсталды - ҚР Заңымен."), "3"),  # a slip of the pen of the source
    ],
    ids=["note", "two", "in-the-text", "heading-stays", "expired", "added-and-removed", "misspelt"],
)
def test_all_forms_of_removal_are_understood(removed: str, following: str) -> None:
    act = parse(article("1"), removed, article(following))
    assert act.problems == ()
    assert [item.number for item in act.articles] == ["1", following]
    assert "2" in act.explained


def test_an_exception_in_the_law_is_not_taken_for_a_removal() -> None:
    """ "За исключением случаев" begins like "исключена". Eleven paragraphs of real acts got lost this way."""
    exception = "предусмотренные статьей 5 настоящего Закона, за исключением случаев, названных в статье 6."
    act = by_number(parse(article("1", text=f"1. Лицо имеет права, {exception}"), article("2")))
    assert act["1"].text == f"1. Лицо имеет права, {exception}"
    assert act["1"].footnotes == ()


def test_a_gap_in_the_numbers_of_paragraphs_needs_a_note_too() -> None:
    def act(*paragraphs: str, after: str = "") -> ParsedAct:
        text = "</p><p>".join(paragraphs)
        return parse(article("1"), article("2", text=text), after, article("3"))

    assert act("1. Первый.", "3. Третий.").problems == (
        "paragraph 2 of article 2 is missing and no note explains it",
    )
    assert act("2. Второй.").problems == ("paragraph 1 of article 2 is missing and no note explains it",)
    for explained in (
        act("1. Первый.", "3. Третий.", after=grey("2. Исключен Законом РК от 01.02.2020 № 1.")),
        act("1. Первый.", "2. Исключен Законом РК от 01.02.2020 № 1.", "3. Третий."),
        act("1. Первый.", "2. - 6. Исключены Законом РК от 01.02.2020 № 1.", "7. Седьмой."),
        act("1. Первый.", "4. Четвертый.", after=grey("2-3. Алынып тасталды - Заңымен.")),
        act("1. Первый.", "3. Третий.", after=grey("2. 01.01.2025 дейін қолданыста болды.")),
        act("1. Первый.", "3. Третий.", after=f"<p>{RED.format('2. Действовал до 01.01.2025.')}</p>"),
        act("1. Первый.", "1-1. Вставленный.", "2. Второй."),
        act("Без номера.", "Тоже без номера."),
    ):
        assert explained.problems == ()


def test_a_footnote_that_looks_like_the_law_stays_out_of_the_article() -> None:
    footnote = "<p><i>Сноска. Кодекс дополнен главой 2 Законом РК от 02.04.2019 № 241-VI.</i></p>"
    act = by_number(parse(article("1", text="Текст."), footnote, article("2")))
    assert act["1"].text == "Текст."
    assert "дополнен главой 2" in act["1"].footnotes[0]


def test_a_removed_chapter_explains_its_articles() -> None:
    act = parse(
        "<h3>Глава 1. Первая</h3>",
        article("1"),
        note("Глава 2 исключена Законом РК от 28.12.2016 № 34-VI."),
        "<h3>Глава 3. Третья</h3>",
        article("5"),
    )
    assert act.problems == ()
    assert set(act.explained) == {"2", "3", "4", "chapter 2"}


def test_a_lost_chapter_heading_is_a_problem() -> None:
    act = parse("<h3>Глава 1. Первая</h3>", article("1"), "<h3>Глава 3. Третья</h3>", article("2"))
    assert act.problems == ("chapter 2 is missing and no note explains it",)


def test_articles_in_a_wrong_order_or_without_text_are_problems() -> None:
    assert parse(article("1"), article("2"), article("2")).problems == ("article 2 comes after 2",)
    assert parse(article("1"), "<h3>Статья 2. Пустая</h3>", article("3")).problems[0] == (
        "article 2 has no text"
    )


def test_a_heading_we_cannot_read_is_a_problem() -> None:
    act = parse(article("1"), "<p><b>Стaтья 2. С латинской буквой</b></p><p>Текст.</p>")
    assert act.problems == ("unknown heading: Стaтья 2. С латинской буквой",)


def test_a_page_without_articles_is_a_problem() -> None:
    assert parse("<p>Страница на обслуживании</p>").problems == ("no article was found",)
    with pytest.raises(ValueError, match="no <article>"):
        parse_act("<html><body>404</body></html>", Language.RU)


@pytest.mark.parametrize(
    ("russian", "kazakh", "disagree"),
    [
        ("Кроме случая из статьи 52.", "51-бабында көзделген жағдайдан басқа.", True),
        ("Кроме случая из статьи 52.", "52-бабында көзделген жағдайдан басқа.", False),
        ("В течение 10 дней.", "Он күн ішінде.", False),  # one text writes the number as a word
        ("По статьям 925, 928.", "925–928-баптар бойынша.", False),  # a range
        ("По статье 27-1.", "27–1-бап бойынша.", False),  # the same number with another dash
        ("По статье 27-1.", "27-2-бап бойынша.", True),
        ("По статье 27-1.", "27-бап бойынша.", True),  # two articles, and no range
        ("5. Исключен Законом РК от 25.03.2011 № 421-IV.\n6. Срок 3 дня.", "6. Мерзімі 3 күн.", False),
        ("5. Исключен Законом РК от 25.03.2011.\n6. Срок 3 дня.", "6. Мерзімі 3 күн (7-бап).", False),
        ("За исключением отпуска, 10 дней.", "Демалыстан басқа, 12 күн.", True),  # not a note
    ],
)
def test_two_official_texts_disagree_only_if_each_names_a_number_of_its_own(
    russian: str, kazakh: str, disagree: bool
) -> None:
    assert contradict(russian, kazakh) is disagree


def test_kazakh_acts_are_read_by_the_same_rules() -> None:
    act = parse(
        "<h3>1 БӨЛIМ</h3><h3>1-тарау. Жалпы</h3>",  # with a Latin i, as in old texts
        bap("1"),
        "<h3>1-1 бап. Сызықшасыз</h3><p>Мәтін.</p>",
        "<h3>2-4.</h3>",
        '<p class="note">Ескерту. 2-4-баптар алып тасталынды – ҚР Заңымен.</p>',
        "<h3>2-тарау. Екінші</h3>",
        bap("5"),
        language=Language.KZ,
    )
    assert act.problems == ()
    assert [item.number for item in act.articles] == ["1", "1-1", "5"]
    assert set(act.explained) == {"2", "3", "4"}
    assert act.articles[2].headings == ("1 БӨЛIМ", "2-тарау. Екінші")


def test_a_number_in_red_is_part_of_the_law() -> None:
    lines = read_lines(
        f"<article><p>{RED.format('4.')} Төртінші тармақ.</p><p>{RED.format('2)')}</p></article>"
    )
    assert [(line.kind, line.text) for line in lines] == [
        (LineKind.TEXT, "4. Төртінші тармақ."),
        (LineKind.TEXT, "2)"),
    ]


def test_the_signature_is_not_part_of_the_last_article_but_other_tables_are() -> None:
    act = by_number(
        parse(
            article("1"),
            "<table><tr><td>Вид</td><td>Срок</td></tr><tr><td>Первый</td><td>30 дней</td></tr></table>",
            "<table><tr><td>Президент<br/>Республики Казахстан</td><td>И. Фамилия</td></tr></table>",
        )
    )
    assert act["1"].text == "Текст статьи.\nВид | Срок\nПервый | 30 дней"


def test_a_notice_goes_to_the_article_it_names_or_else_to_the_one_it_stands_in() -> None:
    change_to_come = "Пункт 1 предусматривается в редакции Закона РК (вводится в действие с 01.01.2030)."
    act = by_number(
        parse(
            article("1"),
            f"<p>{RED.format('Примечание ИЗПИ!')}<br/>"
            f"{RED.format('Статья 2 вводится в действие после введения в действие другого закона.')}</p>",
            article("2"),
            f"<p>{RED.format('Примечание ИЗПИ!')}<br/>"
            f"{RED.format(change_to_come)}"
            "</p><p>1. Старый пункт.</p>",
        )
    )
    assert act["1"].notices == ()
    condition, change = act["2"].notices
    assert condition.effective_from is None
    assert change.effective_from == date(2030, 1, 1)
    assert act["2"].text == "Текст статьи.\n1. Старый пункт."


def test_court_rulings_need_no_label_and_stay_apart() -> None:
    ruling = (
        "Нормативным постановлением Конституционного Суда РК от 01.02.2026 № {} пункт 1 статьи 1 признан {}."
    )
    act = by_number(
        parse(
            article("1"),
            f"<p>{RED.format(ruling.format(1, 'соответствующим Конституции'))}<br/>"
            f"{RED.format(ruling.format(2, 'не соответствующим Конституции'))}</p>",
        )
    )
    assert [notice.only_information for notice in act["1"].notices] == [True, False]


def test_a_heading_that_is_printed_twice_is_no_problem() -> None:
    chapter = "<h3>Глава 2. Вторая</h3>"
    act = parse(
        "<h3>Глава 1. Первая</h3>", article("1"), chapter, note("Глава 2 - новая."), chapter, article("2")
    )
    assert act.problems == ()
