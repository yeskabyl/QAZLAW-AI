"""When a printed change starts to apply. Laws, dates and phrases come from the source (December 2026)."""

from datetime import date

import pytest

from app.knowledge.adilet import first_published, law_id
from app.knowledge.amendments import first_day, fixed_start, recent_amendments

AFTER = "после дня его первого официального опубликования"
TEN_DAYS = f"вводится в действие по истечении десяти календарных дней {AFTER}"
TEN_DAYS_KZ = "алғашқы ресми жарияланған күнінен кейін күнтізбелік он күн өткен соң қолданысқа енгізіледі"
SIXTY_DAYS = TEN_DAYS.replace("десяти", "шестидесяти")
SIXTY_DAYS_KZ = TEN_DAYS_KZ.replace("он күн", "алпыс күн")
SIX_MONTHS = f"вводится в действие по истечении шести месяцев {AFTER}"
SIX_MONTHS_KZ = "алғашқы ресми жарияланған күнінен кейін алты ай өткен соң қолданысқа енгізіледі"


@pytest.mark.parametrize(
    ("published", "starts", "phrases"),
    [
        # Law 350-VIII. The next edition of the Housing Law is dated 14 September 2026.
        (date(2026, 7, 15), date(2026, 9, 14), (SIXTY_DAYS, SIXTY_DAYS_KZ)),
        # Laws 256-VIII and 213-VIII. Editions of the Labour Code are dated with these days.
        (date(2026, 1, 10), date(2026, 7, 12), (SIX_MONTHS, SIX_MONTHS_KZ)),
        (date(2025, 7, 18), date(2026, 1, 20), (SIX_MONTHS, SIX_MONTHS_KZ)),
        (date(2024, 7, 10), date(2024, 7, 21), (TEN_DAYS, TEN_DAYS_KZ)),
        # A month that is too short ends the period on its last day.
        (date(2026, 8, 30), date(2027, 3, 1), (SIX_MONTHS, SIX_MONTHS_KZ)),
    ],
)
def test_periods_are_counted_like_the_source_counts_them(
    published: date, starts: date, phrases: tuple[str, ...]
) -> None:
    assert {first_day(phrase, published) for phrase in phrases} == {starts}


def test_words_that_fit_no_rule_give_no_date() -> None:
    assert first_day("порядок введения в действие см. ст. 2", date(2026, 7, 15)) is None
    assert first_day("вводится в действие по истечении ста календарных дней", date(2026, 7, 15)) is None


@pytest.mark.parametrize(
    ("words", "day"),
    [
        ("вводится в действие с 01.01.2027", date(2027, 1, 1)),
        ("вводится в действие c 01.05.2026", date(2026, 5, 1)),  # a Latin "c"
        ("01.07.2026 бастап қолданысқа енгізіледі", date(2026, 7, 1)),
        (TEN_DAYS, None),
    ],
)
def test_a_stated_date_needs_no_calculation(words: str, day: date | None) -> None:
    assert fixed_start(words) == day


def test_only_laws_from_shortly_before_the_edition_can_be_too_early() -> None:
    footnote = (
        "Сноска. Статья 13 с изменениями, внесенными законами РК от 19.05.2026 № 291-VIII (вводится в "
        f"действие с 01.07.2026); от 14.07.2026 № 350-VIII ({TEN_DAYS})."
    )
    assert [law.number for law in recent_amendments([footnote], date(2026, 7, 14))] == ["350-VIII"]
    assert recent_amendments([footnote], date(2026, 9, 14)) == ()


def test_both_languages_name_the_same_law() -> None:
    russian = f"Сноска. Статья 159 с изменением, внесенным Законом РК от 12.06.2026 № 311-VIII ({TEN_DAYS})."
    # The source typed the last letter of the number in Cyrillic.
    kazakh = f"Ескерту. 159-бапқа өзгеріс енгізілді - ҚР 12.06.2026 № 311-VIIІ ({TEN_DAYS_KZ}) Заңымен."
    found = [recent_amendments([text], date(2026, 6, 12)) for text in (russian, kazakh)]
    assert [(law.number, law.adopted) for laws in found for law in laws] == [
        ("311-VIII", date(2026, 6, 12))
    ] * 2


def test_an_announced_change_is_not_in_the_printed_text() -> None:
    announced = (
        "Закон предусматривается дополнить статьей 119-4 в соответствии с Законом РК от 14.07.2026 "
        f"№ 350-VIII ({SIXTY_DAYS})."
    )
    assert recent_amendments([announced], date(2026, 7, 14)) == ()


def test_the_first_publication_counts() -> None:
    record = {
        "official_name": "Закон Республики Казахстан от 8 июля 2024 года № 116-VIII ЗРК.",
        "publication_reference": (
            'газета "Казахстанская правда" № 131 (30258) от 10.07.2024 г.; Эталонный контрольный банк НПА РК '
            "в электронном виде, 12.07.2024 г."
        ),
    }
    assert law_id("116-VIII", date(2024, 7, 8)) == "Z2400000116"
    assert first_published(record, date(2024, 7, 8)) == date(2024, 7, 10)
    assert first_published(record, date(2024, 7, 9)) is None  # not the law we asked for
    assert first_published(record | {"publication_reference": None}, date(2024, 7, 8)) is None
