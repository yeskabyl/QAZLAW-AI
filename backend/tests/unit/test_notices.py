"""Remarks of the publisher. The texts are taken from the source, shortened where marked with dots."""

from datetime import date

import pytest

from app.knowledge.notices import NoticeKind, classify, to_notice, without_label


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Для удобства пользования ИЗПИ создано Содержание", NoticeKind.TABLE_OF_CONTENTS),
        ("Қолданушыларға ыңғайлы болуы үшін ЗҚАИ мазмұнды жасады.", NoticeKind.TABLE_OF_CONTENTS),
        ("Порядок вступления в силу см. ст. 94.", NoticeKind.START_OF_ACT),
        ("Вводится в действие с 1 января 2016 года.", NoticeKind.START_OF_ACT),
        ("Осы Заңның қолданысқа енгізілу тәртібін 31-баптан қараңыз.", NoticeKind.START_OF_ACT),
        (
            "Главу 12 предусматривается дополнить статьей 139-1 в соответствии с Законом РК от 26.06.2025 "
            "№ 198-VIII ((вводится в действие с 01.01.2027).",
            NoticeKind.NEW_ARTICLE,
        ),
        (
            "Подпункт 1) предусматривается в редакции Закона РК от 14.07.2026 № 350-VIII (вводится в действие "
            "после внесения соответствующих изменений в Кодекс …).",
            NoticeKind.CHANGE_WITHOUT_DATE,
        ),
        (
            "Статья 22 вводится в действие после введения в действие законодательного акта о саморегулировании "
            "в соответствии с Кодексом РК от 29.10.2015 № 375-V.",
            NoticeKind.STARTS_LATER,
        ),
        (
            "Порядок введения в действие подпункта 2) см. пункт 6 статьи 324 Кодекса РК от 29.10.2015 № 375-V.",
            NoticeKind.STARTS_LATER,
        ),
        (
            "Действие подпункта 2-1) приостановлено на три года после дня первого официального опубликования …",
            NoticeKind.SUSPENDED,
        ),
        (
            "Данная редакция пункта 2 действует с 01.01.2018 для городов районного значения, сел, поселков, "
            "сельских округов с численностью населения более двух тысяч человек …",
            NoticeKind.LIMITED,
        ),
        (
            "Конституционным Судом РК начато производство по проверке конституционности подпункта 3) пункта 2 "
            "статьи 26.",
            NoticeKind.COURT_REVIEW,
        ),
        (
            "Нормативным постановлением Конституционного Суда РК от 06.10.2023 № 32-НП пункт 2 статьи 951 "
            "настоящего Гражданского кодекса РК признан соответствующим Конституции Республики Казахстан.",
            NoticeKind.COURT_CONFIRMED,
        ),
        (
            "Нормативным постановлением Конституционного Суда РК от 08.06.2026 № 81-НП подпункт 2) части первой … "
            "признаны соответствующими Конституции РК в следующем истолковании: …",
            NoticeKind.COURT_RULING,
        ),
        (
            "ҚР Конституциялық Сотының 12.06.2026 № 88-НҚ нормативтік қаулысымен осы кодекстің 455-бабының "
            "бірінші бөлігі ҚР Конституциясына сәйкес келеді деп танылды.",
            NoticeKind.COURT_CONFIRMED,
        ),
        ("Что-то, чего мы ещё не видели.", NoticeKind.UNKNOWN),
    ],
)
def test_the_meaning_of_a_remark(text: str, kind: NoticeKind) -> None:
    assert classify(text) is kind


@pytest.mark.parametrize(
    "text",
    [
        "Пункт 8 предусматривается в редакции Закона РК от 04.07.2023 № 15-VIII (вводится в действие с 01.01.2030).",
        "Часть вторая пункта 2 вводится в действие с 01.01.2030 в соответствии с Законом РК (текст исключен).",
        "8-тармаққа өзгеріс енгізу көзделген – ҚР 04.07.2023 № 15-VIII (01.01.2030 бастап қолданысқа енгізіледі).",
    ],
)
def test_an_announced_change_has_its_date(text: str) -> None:
    assert classify(text) is NoticeKind.CHANGE_ON_DATE
    assert to_notice(text).effective_from == date(2030, 1, 1)


def test_only_a_confirmed_text_takes_nothing_away_from_an_article() -> None:
    confirmed = to_notice(
        "Постановлением Конституционного Суда РК статья признана соответствующей Конституции."
    )
    unknown = to_notice("Что-то, чего мы ещё не видели.")
    assert confirmed.only_information
    assert not unknown.only_information
    assert unknown.effective_from is None  # so the article counts as unconfirmed


@pytest.mark.parametrize(
    ("text", "rest"),
    [
        ("Примечание ИЗПИ!", ""),
        (
            "Примечание РЦПИ! Вводится в действие с 1 января 2016 года.",
            "Вводится в действие с 1 января 2016 года.",
        ),
        ("ЗҚАИ-ның ескертрпесі! Мәтін", "Мәтін"),  # misspelled in the source
        ("Вниманию пользователей! Текст", "Текст"),
    ],
)
def test_the_label_is_not_part_of_the_remark(text: str, rest: str) -> None:
    assert without_label(text) == rest


def test_a_note_about_changes_is_not_a_remark() -> None:
    assert without_label("Сноска. Статья 1 с изменениями, внесенными Законом РК.") is None
    assert without_label("Ескерту. 1-бапқа өзгеріс енгізілді.") is None
