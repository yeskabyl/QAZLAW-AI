"""Provisions that a text names, such as "статья 131 Трудового кодекса" or "Еңбек кодексінің 131-бабы".

A named article is looked up exactly. Search by meaning would only guess it.
"""

import re
from collections.abc import Mapping
from types import MappingProxyType

from app.schemas.report import mentions

# How people write the names of our acts: full names in three languages and the usual abbreviations.
_NAMES: Mapping[str, str] = MappingProxyType(
    {
        "K2600000000": r"конституци|constitution",
        "K940001000_": r"гражданск\w+ кодекс|\bГК\b|азаматтық кодекс|\bcivil code",
        "K990000409_": r"гражданск\w+ кодекс|\bГК\b|азаматтық кодекс|\bcivil code",
        "K1500000414": r"трудов\w+ кодекс|\bТК\b|еңбек кодекс|labou?r code",
        "K1500000375": r"предпринимательск\w+ кодекс|\bПК\b|кәсіпкерлік кодекс|entrepreneurial code",
        "K1500000377": r"процессуальн\w+ кодекс|\bГПК\b|процестік кодекс|civil procedur\w+ code"
        r"|code of civil procedure",
        "Z100000274_": r"защите прав потребител|тұтынушылардың құқықтарын|consumer protection",
        "Z970000094_": r"жилищных отношениях|тұрғын үй қатынастары|housing relations",
        "Z980000220_": r"товариществах с ограниченной|жауапкершілігі шектеулі|limited liability partnership",
        "Z970000151_": r"\bо языках|тіл(?:дер)? туралы|law on languages",
        "Z1300000094": r"персональных данных|дербес деректер|personal data",
        "Z2500000230": r"искусственном интеллекте|жасанды интеллект|artificial intelligence",
        "Z1600000480": r"о правовых актах|құқықтық актілер туралы|law on legal acts",
    }
)
_PATTERNS = {act_id: re.compile(names, re.IGNORECASE) for act_id, names in _NAMES.items()}


def named_provisions(text: str) -> tuple[tuple[str, str], ...]:
    """Pairs of act and article, in the order of the text. An article goes with the nearest name of an act.

    The two parts of the Civil Code share a name, so both are returned. Only one of them has the article.
    """
    places = [(found, act_id) for act_id, names in _PATTERNS.items() for found in names.finditer(text)]
    pairs: list[tuple[str, str]] = []
    for start, end, numbers in mentions(text):
        if not places:
            break
        distances = [(max(name.start() - end, start - name.end(), 0), act_id) for name, act_id in places]
        nearest = min(distance for distance, _ in distances)
        for number in numbers:
            pairs += [(act_id, number) for distance, act_id in distances if distance == nearest]
    return tuple(dict.fromkeys(pairs))
