"""The report for its owner: real names while the document exists, placeholders after that. Invented data."""

from collections.abc import Mapping

from app.documents.parser import DocumentParser, StoredContract, contract_from
from app.documents.process import ReadLine, ReadText
from app.schemas.base import AgentId, Language
from app.schemas.contract import (
    ClauseReview,
    Confidence,
    Finding,
    FindingKind,
    Obligation,
    RiskAssessment,
    RiskLevel,
)
from app.schemas.report import Report, ReportBlock, ReportSection, SectionKind
from app.schemas.state import TaskRequest, TaskState
from app.services.reports import Reports
from tests.unit.builders import NOW, TODAY

LINES = ("1. Сарсенова Айгерим Маратовна платит.", "2. Срок один год.", "3. Споры решает суд.")
CONTRACT = contract_from("d1", ReadText(lines=tuple(ReadLine(text=line) for line in LINES), warnings=()))
HIDDEN = "[PERSON_1]"


class Contracts(DocumentParser):
    def __init__(self, known: StoredContract | None) -> None:
        self.known = known

    async def stored(self, document_id: str) -> StoredContract | None:
        assert document_id == "d1"
        return self.known


def finished_task() -> tuple[TaskState, Mapping[str, str]]:
    """Every text that a model can write here contains the placeholder."""
    text = f"{HIDDEN} рискует."
    finding = Finding(
        finding_id="f1",
        author=AgentId.CONTRACT_REVIEWER,
        kind=FindingKind.AMBIGUOUS,
        title=text,
        explanation=text,
        clause_ids=("k1",),
        claim_ids=(),
    )
    risk = RiskAssessment(
        finding_id="f1",
        level=RiskLevel.HIGH,
        confidence=Confidence.LOW,
        confidence_reason=text,
        consequence=text,
        lawyer_question=text,
    )
    duty = Obligation(party=HIDDEN, duty=text, deadline=text)
    state = TaskState(
        task_id="t1",
        request=TaskRequest(text="?", reply_language=Language.RU, as_of=TODAY, document_ids=("d1",)),
        findings={"f1": finding},
        risks={"f1": risk},
        clause_ids=("k1", "k2", "k3"),
        clause_reviews={"k1": ClauseReview(clause_id="k1", summary=text, obligations=(duty,))},
        contract_ref="c1",
        report_id="r1",
    )
    report = Report(
        task_id="t1",
        language=Language.RU,
        as_of=TODAY,
        created_at=NOW,
        author="writer",
        sections=(
            ReportSection(kind=SectionKind.RISKS, blocks=(ReportBlock(text=text, finding_ids=("f1",)),)),
        ),
        limitations=(text,),
    )
    return state, {"r1": report.model_dump_json(), "c1": CONTRACT.masked.model_dump_json()}


async def shown(known: StoredContract | None) -> str:
    state, contents = finished_task()

    class Tasks:
        async def load(self, task_id: str) -> TaskState:
            return state

    async def read(task_id: str, ref: str) -> str:
        return contents[ref]

    view = await Reports(Tasks(), read, Contracts(known)).view("t1")  # type: ignore[arg-type]
    assert view is not None
    return view.model_dump_json()


async def test_the_owner_reads_the_real_name_wherever_a_model_wrote_the_placeholder() -> None:
    text = await shown(CONTRACT)
    assert HIDDEN not in text
    assert text.count("Сарсенова Айгерим Маратовна рискует.") == 10


async def test_without_the_document_the_report_stays_readable_but_names_nobody() -> None:
    text = await shown(None)
    assert "Сарсенова" not in text
    assert text.count(f"{HIDDEN} рискует.") == 10
