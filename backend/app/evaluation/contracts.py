"""Metric 5, contract clause extraction, and how well personal data is hidden before a contract is sent.

The contracts are invented. So the numbers show which layouts and which kinds of data the rules handle. They
do not say how often real contracts look like this. The opposite mistake, hiding what is no personal data, is
counted on the real legislation: it names no people, so everything that is hidden there is a false alarm.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path

from app.documents.clauses import split
from app.documents.masking import Hidden, Kind, mask
from app.documents.process import read_file
from app.evaluation.layouts import LAYOUTS, Layout, Paragraph, Sample, load_samples, load_sentences
from app.evaluation.results import Origin, Result, share_of
from app.schemas.contract import ParseWarning

CLAUSES = "5. Contract clause extraction accuracy"
MASKING = "Hiding of personal data"


def extraction(sample: Sample, layout: Layout) -> list[bool]:
    """One entry for each clause that should be there, and one for each that should not."""
    found = split(read_file(layout.kind, layout.make(sample)).lines).clauses
    left = [(item.number, " ".join(item.text.split())) for item in found]
    hits = []
    for clause in sample.clauses:
        hits.append(clause in left)
        if hits[-1]:
            left.remove(clause)
    return [*hits, *(False for _ in range(len(found) - len(hits)))]


def measure_extraction(samples: Sequence[Sample]) -> list[Result]:
    by_layout: dict[str, list[bool]] = defaultdict(list)
    without_numbers: list[bool] = []
    for sample in samples:
        for layout in (item for item in LAYOUTS if item.fits(sample)):
            hits = extraction(sample, layout)
            if ParseWarning.NO_NUMBERS in sample.warnings:
                without_numbers += hits
            else:
                by_layout[layout.name] += hits
    results = []
    for name, hits in by_layout.items():
        count, share = share_of(hits)
        what = f"clauses with the right number and text; {name}"
        results.append(
            Result(metric=CLAUSES, what=what, origin=Origin.INVENTED, count=count, share=share, target=0.95)
        )
    count, share = share_of(without_numbers)
    what = "the same for a text without numbers, split by paragraphs"
    results.append(Result(metric=CLAUSES, what=what, origin=Origin.INVENTED, count=count, share=share))
    return results


def is_hidden(paragraph: Paragraph, start: int, end: int, hidden: Iterable[Hidden]) -> bool:
    """Every letter and digit of it. A name of which a part can still be read is not hidden."""
    covered = {place for item in hidden for place in range(item.start, item.end)}
    return all(place in covered for place in range(start, end) if paragraph.text[place].isalnum())


def measure_masking(name: str, texts: Sequence[Sequence[Paragraph]]) -> list[Result]:
    """``texts``: documents. The rules look at one document as a whole."""
    found: dict[Kind, list[bool]] = defaultdict(list)
    for paragraphs in texts:
        masked = mask([item.text for item in paragraphs])
        for paragraph, hidden in zip(paragraphs, masked.hidden, strict=True):
            for item in paragraph.personal:
                found[item.kind].append(is_hidden(paragraph, item.start, item.end, hidden))
    others = [hit for kind, hits in found.items() if kind not in _BY_CONTEXT for hit in hits]
    results = []
    for what, hits in (*((kind.value, found[kind]) for kind in _BY_CONTEXT), ("everything else", others)):
        count, share = share_of(hits)
        results.append(
            Result(
                metric=MASKING,
                what=f"hidden: {what}; {name}",
                origin=Origin.INVENTED,
                count=count,
                share=share,
            )
        )
    return results


_BY_CONTEXT = (Kind.PERSON, Kind.COMPANY, Kind.ADDRESS)  # the others have a fixed form


def measure_false_alarms(passages: Iterable[str]) -> Result:
    count, share = share_of(not mask([text]).values for text in passages)
    what = "passages of the law in which nothing is hidden, as it should be"
    return Result(metric=MASKING, what=what, origin=Origin.LAW, count=count, share=share)


def measure_contracts(folder: Path, passages: Iterable[str]) -> list[Result]:
    samples = load_samples(folder / "contracts")
    contracts = [[item for column in sample.columns for item in column] for sample in samples]
    return [
        *measure_extraction(samples),
        *measure_masking("nine contracts", contracts),
        *measure_masking("first set of sentences", [load_sentences(folder / "masking" / "sentences.yaml")]),
        *measure_masking(
            "second set of sentences", [load_sentences(folder / "masking" / "sentences-2.yaml")]
        ),
        measure_false_alarms(passages),
    ]
