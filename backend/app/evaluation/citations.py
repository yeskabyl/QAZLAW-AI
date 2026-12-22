"""Metric 2, citation correctness: does code alone catch a citation that is wrong on purpose?

The raw material is the real law, so the quotes look as they do in practice. Then each is spoiled in one way.
The language model is assumed to be fooled every time: it says "supported" to everything. So a spoiled
citation that still ends as "verified fact" is a hole in the code.
"""

import random
import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date

from app.database.law_index import Place, PostgresLawIndex
from app.evaluation.results import Origin, Result, share_of
from app.schemas.base import AgentId, Language
from app.schemas.claims import Claim, ClaimKind, ClaimVerification, StatementStatus, Support, classify
from app.schemas.legal import Citation, CitationProblem, Evidence, check_citation, comparable

_ARTICLES = 150  # per language
_SHORTEST, _LONGEST = 40, 300  # characters of a quote
_SENTENCE = re.compile(r"(?<=[.;:])\s+|\n")

type Spoil = Callable[[str, random.Random], str | None]


@dataclass(frozen=True)
class CitedArticle:
    evidence: Evidence
    quote: str


def quotes_of(text: str) -> list[str]:
    return [part for part in _SENTENCE.split(text) if _SHORTEST <= len(part) <= _LONGEST]


def change_a_digit(quote: str, chance: random.Random) -> str | None:
    """ "3 месяца" becomes "4 месяца". A person would easily miss that."""
    places = [match.start() for match in re.finditer(r"\d", quote)]
    if not places:
        return None
    at = chance.choice(places)
    return f"{quote[:at]}{(int(quote[at]) + 1) % 10}{quote[at + 1 :]}"


def drop_the_negation(quote: str, chance: random.Random) -> str | None:
    spoiled = re.sub(r"\bне\s+", "", quote, count=1)
    return spoiled if spoiled != quote else None


def reorder_the_words(quote: str, chance: random.Random) -> str | None:
    """The right words in an order that the law does not have."""
    words = quote.split()
    mixed = words[:]
    chance.shuffle(mixed)
    return " ".join(mixed) if mixed != words else None


SPOILED: dict[str, Spoil] = {
    "one digit changed": change_a_digit,
    "the word «не» left out": drop_the_negation,
    "words in another order": reorder_the_words,
}


def survives(citation: Citation, sources: Sequence[Evidence], as_of: date) -> bool:
    """Would the reader see a claim with this citation as a verified fact, if the model is fooled?"""
    claim = Claim(
        claim_id="c1",
        author=AgentId.LEGAL_ANALYST,
        kind=ClaimKind.LEGAL_RULE,
        text="Invented for the test.",
        citations=(citation,),
    )
    check = check_citation(citation, {item.evidence_id: item for item in sources}, as_of)
    fooled = ClaimVerification(
        claim_id="c1", revision=1, citation_checks=(check,), support=Support.SUPPORTED, reason="fooled"
    )
    return classify([claim], {"c1": fooled})["c1"] is StatementStatus.VERIFIED_FACT


def is_found(citation: Citation, source: Evidence, as_of: date) -> bool:
    """The opposite mistake: a true quote must not be called invented."""
    problems = check_citation(citation, {source.evidence_id: source}, as_of).problems
    return CitationProblem.QUOTE_NOT_FOUND not in problems


def spoiled_citations(
    articles: Sequence[CitedArticle], seed: int = 1
) -> dict[str, list[tuple[Citation, Evidence]]]:
    """Citations by the way in which they are wrong, each with the article that it points to."""
    chance = random.Random(seed)
    found: dict[str, list[tuple[Citation, Evidence]]] = defaultdict(list)
    for item in articles:
        own = item.evidence
        for name, spoil in SPOILED.items():
            if (quote := spoil(item.quote, chance)) and comparable(quote) not in comparable(own.text):
                found[name].append((Citation(evidence_id=own.evidence_id, quote=quote), own))
        other = chance.choice([one for one in articles if one is not item]).evidence
        if comparable(item.quote) not in comparable(other.text):
            wrong = Citation(evidence_id=other.evidence_id, quote=item.quote)
            found["true words, wrong article"].append((wrong, other))
        act_id, _, rest = own.evidence_id.split(":", 2)
        missing = Citation(evidence_id=f"{act_id}:9999:{rest}", quote=item.quote)
        found["an article that does not exist"].append((missing, own))
    return found


async def measure_citations(law: PostgresLawIndex, as_of: date, earlier: date) -> list[Result]:
    """``earlier``: a day for which we have older editions of some acts."""
    chance = random.Random(1)
    true: list[bool] = []
    caught: dict[str, list[bool]] = defaultdict(list)
    for language in (Language.RU, Language.KZ):
        texts = await _texts(law, language, as_of)
        old_texts = await _texts(law, language, earlier)
        articles = []
        for place in chance.sample(sorted(texts), _ARTICLES):
            evidence = await law.article(*place, language, as_of)
            if evidence and (quotes := quotes_of(evidence.text)):
                articles.append(CitedArticle(evidence, chance.choice(quotes)))
        true += [
            is_found(Citation(evidence_id=item.evidence.evidence_id, quote=item.quote), item.evidence, as_of)
            for item in articles
        ]
        for name, citations in spoiled_citations(articles).items():
            caught[name] += [not survives(citation, [source], as_of) for citation, source in citations]

        changed = sorted(place for place, text in old_texts.items() if texts.get(place, text) != text)
        for place in chance.sample(changed, min(_ARTICLES, len(changed))):
            now = await law.article(*place, language, as_of)
            then = await law.article(*place, language, earlier)
            if now is None or then is None:
                continue
            gone = [quote for quote in quotes_of(then.text) if comparable(quote) not in comparable(now.text)]
            if gone:
                quote = chance.choice(gone)
                in_new = Citation(evidence_id=now.evidence_id, quote=quote)
                caught["words of an earlier edition"].append(not survives(in_new, [now], as_of))
                in_old = Citation(evidence_id=then.evidence_id, quote=quote)
                caught["an earlier edition, cited for today"].append(not survives(in_old, [then], as_of))

    outcomes = {"true quotes that are found": true}
    outcomes |= {f"caught: {name}": hits for name, hits in caught.items()}
    results = []
    for what, hits in outcomes.items():
        count, share = share_of(hits)
        metric = "2. Citation correctness"
        results.append(
            Result(metric=metric, what=what, origin=Origin.LAW, count=count, share=share, target=1)
        )
    return results


async def _texts(law: PostgresLawIndex, language: Language, as_of: date) -> dict[Place, str]:
    found: dict[Place, list[str]] = defaultdict(list)
    for item in await law.passages(language, as_of):
        found[item.place].append(item.text)
    return {place: "\n".join(parts) for place, parts in found.items()}
