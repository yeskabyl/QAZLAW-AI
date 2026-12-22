"""The acts we import, and since when each of them applies.

An adopted act does not apply at once: the Constitution of 2026 was adopted in March and applies since
July. The source has no field for this, so a person read the acts and wrote the dates down here. If the
act says it itself, the quote is stored too, and every import checks that it is still in the text. If it
is not, the start counts as not established, and no article of the act is shown as "in force".
"""

from datetime import date

from app.schemas.base import ActId, ArticleNumber, NonEmpty, Schema


class Act(Schema):
    act_id: ActId
    applies_since: date
    basis: NonEmpty  # how we know, for the person who checks it
    article: ArticleNumber | None = None  # where the act says so
    quote: NonEmpty | None = None  # the exact words, in Russian
    history_since: date | None = None  # past editions are imported from this day on


_HISTORY = date(2024, 1, 1)
_NOT_STATED = (
    "The act does not say when it starts. It has applied at the latest since the oldest amended edition "
    "in the source."
)

ACTS = (
    Act(  # the Constitution
        act_id="K2600000000",
        applies_since=date(2026, 7, 1),
        basis="Stated in the act.",
        article="94",
        quote="вступает в силу с 1 июля 2026 года",
    ),
    Act(  # the Civil Code, General Part
        act_id="K940001000_",
        applies_since=date(1996, 7, 15),
        basis="Put into force by resolution 269-XIII of the Supreme Council of 27 December 1994. The source "
        "does not have its text. This is the date of the oldest edition there.",
        history_since=_HISTORY,
    ),
    Act(  # the Civil Code, Special Part
        act_id="K990000409_",
        applies_since=date(1999, 7, 1),
        basis="Law 410 of 1 July 1999 (Z990000410_), article 1: applies from 1 July 1999.",
        history_since=_HISTORY,
    ),
    Act(  # the Labour Code
        act_id="K1500000414",
        applies_since=date(2016, 1, 1),
        basis="Stated in the act.",
        article="204",
        quote="Настоящий Кодекс вводится в действие с 1 января 2016 года",
        history_since=_HISTORY,
    ),
    Act(  # the Entrepreneurial Code
        act_id="K1500000375",
        applies_since=date(2016, 1, 1),
        basis="Stated in the act. Provisions that started later carry a notice in the text.",
        article="324",
        quote="Настоящий Кодекс вводится в действие с 1 января 2016 года",
    ),
    Act(  # the Civil Procedure Code
        act_id="K1500000377",
        applies_since=date(2016, 1, 1),
        basis="Stated in the act.",
        article="505",
        quote="Настоящий Кодекс вводится в действие с 1 января 2016 года",
    ),
    Act(  # Consumer Protection
        act_id="Z100000274_",
        applies_since=date(2010, 8, 19),
        basis="Three months after the first publication on 18 May 2010.",
        article="44",
        quote="вводится в действие по истечении трех месяцев после его первого официального опубликования",
    ),
    Act(  # Housing Relations
        act_id="Z970000094_",
        applies_since=date(1999, 6, 7),
        basis=_NOT_STATED,
    ),
    Act(  # Limited Liability Partnerships
        act_id="Z980000220_",
        applies_since=date(1999, 7, 16),
        basis=_NOT_STATED,
    ),
    Act(  # Languages
        act_id="Z970000151_",
        applies_since=date(2004, 12, 20),
        basis=_NOT_STATED,
    ),
    Act(  # Personal Data
        act_id="Z1300000094",
        applies_since=date(2013, 11, 26),
        basis="Six months after the first publication on 25 May 2013.",
        article="31",
        quote="вводится в действие по истечении шести месяцев после его первого официального опубликования",
    ),
    Act(  # Artificial Intelligence
        act_id="Z2500000230",
        applies_since=date(2026, 1, 18),
        basis="Sixty calendar days after the first publication on 18 November 2025.",
        article="31",
        quote="вводится в действие по истечении шестидесяти календарных дней после дня его первого "
        "официального опубликования",
    ),
    Act(  # Legal Acts: which law wins if two contradict each other
        act_id="Z1600000480",
        applies_since=date(2016, 4, 19),
        basis="Ten calendar days after the first publication on 8 April 2016.",
        article="67",
        quote="вводится в действие по истечении десяти календарных дней после дня его первого "
        "официального опубликования",
    ),
)
