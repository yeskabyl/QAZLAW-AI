"""From a stored question to a stored report, in the real database. Act and model are invented."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import date

import pytest

from app.agents import legal_analyst, legal_researcher, legal_writer, orchestrator
from app.agents.drafts import ClaimDraft
from app.core.container import Container
from app.database.tasks import PostgresTasks
from app.harness.supervisor import Workflow
from app.orchestration.view import ReportView, view_of
from app.orchestration.workflow import LegalWorkflow
from app.ports import ClaimedTask, StoreUnavailable
from app.schemas.base import Language
from app.schemas.claims import ClaimKind, StatementStatus
from app.schemas.legal import Citation
from app.schemas.plan import TaskType
from app.schemas.report import Report, SectionKind
from app.schemas.state import TaskRequest, TaskStatus
from app.services import assistant
from app.services.assistant import specialists, take_tasks
from tests.fakes import FakeContracts, ScriptedModel, says, uses
from tests.integration.test_law_import import ACT, FIRST
from tests.integration.test_law_index import KAZAKH, RUSSIAN, Library
from tests.integration.test_supervisor import Platform
from tests.unit.test_agents import GOOD_PLAN, verdicts

pytestmark = pytest.mark.asyncio(loop_scope="session")

AS_OF = date(2026, 1, 12)  # two days after the invented edition


class Office:
    def __init__(self, container: Container) -> None:
        self.container = container
        self.platform = Platform(container)
        self.library = Library(container)

    async def ask(self, text: str) -> str:
        return await self.platform.task(TaskRequest(text=text, reply_language=Language.RU, as_of=AS_OF))

    async def ends(self, task_id: str) -> TaskStatus:
        async with asyncio.timeout(20):
            while (status := await self.platform.status(task_id)) in ("queued", "running"):
                await asyncio.sleep(0.05)
        return status

    async def report(self, task_id: str) -> ReportView:
        state = await self.platform.tasks.load(task_id)
        assert state.report_id is not None
        stored = await self.platform.journal.read(task_id, state.report_id)
        assert stored is not None
        return view_of(state.report_id, Report.model_validate_json(stored), state)

    @asynccontextmanager
    async def worker(self, workflow: Workflow) -> AsyncIterator[None]:
        job = asyncio.create_task(take_tasks(self.container, workflow))
        try:
            yield
        finally:
            job.cancel()
            with suppress(asyncio.CancelledError):
                await job


@pytest.fixture
async def office(container: Container) -> Office:
    office = Office(container)
    await office.library.add(FIRST, RUSSIAN, KAZAKH)
    return office


async def test_without_a_model_a_question_ends_in_articles_from_the_database(office: Office) -> None:
    async with office.worker(
        LegalWorkflow(office.library.index, office.platform.journal, FakeContracts(), None)
    ):
        task_id = await office.ask("Когда дают отпуск?")
        assert await office.ends(task_id) is TaskStatus.PARTIAL
    shown = await office.report(task_id)
    assert [section.kind for section in shown.sections] == [SectionKind.NOTICE, SectionKind.SOURCES]
    assert shown.sections[1].blocks[0].text == RUSSIAN["2"]
    assert (shown.sources[0].article, str(shown.sources[0].url)) == ("2", "https://example.org/rus")
    assert not shown.ai_generated


async def test_with_a_model_a_question_ends_in_a_checked_answer(office: Office) -> None:
    law = office.library.index
    article = await law.article(ACT.act_id, "2", Language.RU, AS_OF)
    assert article is not None
    known = article.evidence_id
    issue = legal_researcher.IssueDraft(
        question="Кому дают отпуск?", context="Invented", evidence_ids=(known,), open_points=()
    )
    claim = ClaimDraft(
        key="c1",
        kind=ClaimKind.LEGAL_RULE,
        text="Работнику дают отпуск.",
        citations=(Citation(evidence_id=known, quote="Работнику дают отпуск"),),
        depends_on=(),
    )
    block = legal_writer.BlockDraft(text="Да, дают (ст. 2).", claim_ids=("s2.c1",), finding_ids=())
    answer = legal_writer.SectionDraft(kind=SectionKind.ANSWER, blocks=(block,))
    search = {"text": "отпуск", "languages": ["rus", "kaz"], "act_id": None, "limit": 3}
    model = ScriptedModel(
        says(orchestrator.RoutingOutput(task_type=TaskType.LEGAL_QUESTION, reason="test", steps=GOOD_PLAN)),
        uses(("search_law", search)),
        says(legal_researcher.ResearchOutput(issues=(issue,))),
        says(legal_analyst.AnalysisOutput(claims=(claim,), withdrawn=())),
        verdicts(c1="supported"),  # type: ignore[arg-type]
        says(legal_writer.WritingOutput(sections=(answer,))),
    )
    team = specialists(law, model, "claude-opus-5-6")
    async with office.worker(LegalWorkflow(law, office.platform.journal, FakeContracts(), team)):
        task_id = await office.ask("Дают ли работнику отпуск?")
        assert await office.ends(task_id) is TaskStatus.COMPLETED
    shown = await office.report(task_id)
    [block_shown] = shown.sections[0].blocks
    assert (block_shown.text, block_shown.status) == ("Да, дают (ст. 2).", StatementStatus.VERIFIED_FACT)
    assert shown.statements[0].quotes[0].text == "Работнику дают отпуск"
    spans = await office.platform.journal.spans(task_id)
    assert {span.kind for span in spans} >= {"agent_run", "model_call", "tool_call"}


async def test_a_worker_survives_a_database_that_goes_away(
    office: Office, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real = PostgresTasks.claim
    trouble: list[Exception] = [StoreUnavailable(), RuntimeError("something nobody expected")]

    async def claim(self: PostgresTasks, worker_id: str, lease_s: float) -> ClaimedTask | None:
        if trouble:
            raise trouble.pop(0)
        return await real(self, worker_id, lease_s)

    monkeypatch.setattr(PostgresTasks, "claim", claim)
    monkeypatch.setattr(assistant, "_AFTER_AN_ERROR_S", 0.01)
    with caplog.at_level(logging.WARNING, "app.services.assistant"):
        async with office.worker(
            LegalWorkflow(office.library.index, office.platform.journal, FakeContracts(), None)
        ):
            assert await office.ends(await office.ask("отпуск")) is TaskStatus.PARTIAL
    assert [record.message for record in caplog.records] == ["queue_not_available", "task_not_settled"]
