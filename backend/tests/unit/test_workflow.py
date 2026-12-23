"""A whole task from the request to the report. The model is played from a script and the law is invented.

The point of these tests is what the code guarantees when the model makes mistakes: what comes back to it,
what is published, and how the task ends.
"""

import json
import re
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

import pytest

from app.agents import legal_writer, orchestrator
from app.agents.retrieval import RetrievalAgent
from app.evaluation.memory import MemoryJournal, MemoryStore
from app.harness.approvals import ApprovalNeeded
from app.harness.contracts import ReworkRequest
from app.harness.model import ModelCallFailed
from app.harness.runtime import AgentRuntime
from app.harness.session import TaskSession
from app.harness.tools import ToolEngine
from app.knowledge.references import named_provisions
from app.orchestration.phrases import (
    _REJECTED,
    _TEXTS,
    _WHY,
    _WORK,
    MODEL_PROVIDER,
    Phrase,
    say,
    why_rejected,
)
from app.orchestration.reporting import _beginning, choose_text
from app.orchestration.workflow import QUESTION, LegalWorkflow, Specialists
from app.ports import SearchUnavailable
from app.schemas.approval import ApprovalDecision, ApprovalKind
from app.schemas.base import AgentId, Language
from app.schemas.claims import ClaimKind, StatementStatus, classify
from app.schemas.contract import Clause, ParsedContract, Rejection
from app.schemas.legal import EditionRef, SearchHit
from app.schemas.plan import TaskType
from app.schemas.report import Report, ReportBlock, ReportSection, SectionKind
from app.schemas.run import Budget, Failure
from app.schemas.state import (
    RUNTIME,
    ApprovalDecided,
    ApprovalRequested,
    ContractParsed,
    RecordedEvent,
    StepFinished,
    TaskRequest,
    TaskStatus,
)
from app.tools.law import law_tools
from tests.fakes import (
    AMPLE,
    FakeContracts,
    FakeLaw,
    ScriptedModel,
    Turn,
    running_session,
    says,
    uses,
)
from tests.unit.builders import NOW, TODAY, edition, evidence
from tests.unit.test_agents import (
    E1,
    E2,
    GOOD_PLAN,
    SKILLS,
    SPECS,
    YES,
    analysis,
    draft,
    issue,
    reading,
    routing,
    verdicts,
)

FOUND = uses(("search_law", {"text": "срок проверки", "languages": ["rus"], "act_id": None, "limit": 5}))


class Case:
    """One task in the hands of a workflow."""

    def __init__(self, session: TaskSession, store: MemoryStore, journal: MemoryJournal) -> None:
        self.session, self.store, self.journal = session, store, journal
        self.law = FakeLaw(E1, E2)
        self.contracts = FakeContracts()
        self.model = ScriptedModel()

    @classmethod
    async def open(
        cls,
        budget: Budget = AMPLE,
        events: Sequence[RecordedEvent] = (),
        request: TaskRequest | None = None,
    ) -> "Case":
        return cls(*await running_session(budget, events, request))

    def workflow(self, *script: Turn, repeat: bool = False) -> LegalWorkflow:
        self.model = ScriptedModel(*script, repeat=repeat)
        runtime = AgentRuntime(self.model, ToolEngine(law_tools(RetrievalAgent(self.law))), SKILLS)
        return LegalWorkflow(self.law, self.journal, self.contracts, Specialists(runtime, SPECS))

    def without_model(self) -> LegalWorkflow:
        return LegalWorkflow(self.law, self.journal, self.contracts, None)

    async def run(self, *script: Turn) -> Report:
        await self.workflow(*script).run(self.session)
        assert self.model.left == 0, "the workflow ended before the script did"
        return self.report

    @property
    def report(self) -> Report:
        assert self.session.state.report_id is not None
        return Report.model_validate_json(self.journal.contents[self.session.state.report_id])

    @property
    def status(self) -> TaskStatus:
        return self.session.state.status

    @property
    def claims(self) -> dict[str, StatementStatus]:
        return classify(self.session.state.claims.values(), self.session.state.verifications)


def written(*blocks: tuple[SectionKind, str, tuple[str, ...]]) -> Turn:
    return says(
        legal_writer.WritingOutput(
            sections=tuple(
                legal_writer.SectionDraft.model_validate(
                    {"kind": kind, "blocks": [{"text": text, "claim_ids": claims, "finding_ids": ()}]}
                )
                for kind, text, claims in blocks
            )
        )
    )


ANSWER = written((SectionKind.ANSWER, "Не больше трёх месяцев (ст. 36).", ("s2.c1",)))


def texts(report: Report, kind: SectionKind) -> list[str]:
    return [block.text for section in report.sections if section.kind is kind for block in section.blocks]


async def test_a_question_becomes_a_checked_report() -> None:
    case = await Case.open()
    report = await case.run(
        routing(*GOOD_PLAN), FOUND, issue("e1"), analysis(draft("c1")), verdicts(c1=YES), ANSWER
    )
    assert case.status is TaskStatus.COMPLETED
    assert (report.author, report.ai_generated) == ("writer", True)
    assert texts(report, SectionKind.ANSWER) == ["Не больше трёх месяцев (ст. 36)."]
    assert case.claims == {"s2.c1": StatementStatus.VERIFIED_FACT}
    assert say(Phrase.NOT_ADVICE, Language.RU) in report.limitations
    assert any("Invented act for tests" in item for item in report.limitations)
    assert any("23.12.2026" in item for item in report.limitations)


async def test_a_wrong_claim_goes_back_to_its_author_with_the_reason() -> None:
    case = await Case.open()
    await case.run(
        routing(*GOOD_PLAN),
        FOUND,
        issue("e1"),
        analysis(draft("c1", quote="Срок проверки не превышает 30 месяцев")),  # the number was changed
        analysis(draft("c1")),
        verdicts(c1=YES),
        ANSWER,
    )
    [message] = [item for item in case.journal.messages if isinstance(item.body, ReworkRequest)]
    assert (message.sender, message.recipient) == (AgentId.FACT_CHECKER, AgentId.LEGAL_ANALYST)
    assert isinstance(message.body, ReworkRequest)
    assert "30 месяцев" in message.body.reasons["s2.c1"]
    assert case.claims == {"s2.c1": StatementStatus.VERIFIED_FACT}
    assert case.status is TaskStatus.COMPLETED


async def test_a_claim_that_never_gets_better_is_dropped_after_two_rounds() -> None:
    case = await Case.open()
    bad = analysis(draft("c1", quote="Этих слов в статье нет вообще"), draft("c2"))
    again = analysis(draft("c1", quote="И этих слов в статье тоже нет"))
    report = await case.run(
        routing(*GOOD_PLAN),
        FOUND,
        issue("e1"),
        bad,
        verdicts(c2=YES),
        again,
        again,
        written((SectionKind.ANSWER, "Не больше трёх месяцев.", ("s2.c2",))),
    )
    assert case.claims["s2.c1"] is StatementStatus.REJECTED
    assert [cycle for step, cycle in case.session.state.finished if step == "s3"] == [0, 1, 2]
    assert "s2.c1" not in report.model_dump_json()


async def test_after_a_crash_no_author_gets_the_same_correction_again() -> None:
    again = analysis(draft("c1", quote="И этих слов в статье тоже нет"))
    end = written((SectionKind.ANSWER, "Не больше трёх месяцев.", ("s2.c2",)))
    first = await Case.open()
    bad = analysis(draft("c1", quote="Этих слов в статье нет вообще"), draft("c2"))
    await first.run(routing(*GOOD_PLAN), FOUND, issue("e1"), bad, verdicts(c2=YES), again, again, end)

    log = first.store.log
    checked_once = next(
        item.seq
        for item in log
        if isinstance(item.event, StepFinished) and item.event.cycle == 1 and item.event.step_id == "s3"
    )
    second = await Case.open(events=log[:checked_once])
    await second.run(again, end)
    sent = [item.body for item in second.journal.messages if isinstance(item.body, ReworkRequest)]
    assert [item.cycle for item in sent] == [2]


async def test_the_gate_looks_at_every_text_that_claims_to_be_ready() -> None:
    case = await Case.open()
    await case.run(routing(*GOOD_PLAN), FOUND, issue("e1"), analysis(draft("c1")), verdicts(c1=YES), ANSWER)

    def text(words: str) -> list[ReportSection]:
        block = ReportBlock(text=words, claim_ids=("s2.c1",))
        return [ReportSection(kind=SectionKind.ANSWER, blocks=(block,))]

    assert choose_text(case.session.state, text("Не больше трёх месяцев.")).author == "writer"
    assert choose_text(case.session.state, text("Смотрите ст. 999.")).author == "code"


async def test_a_report_that_the_gate_refuses_is_replaced_by_the_checked_claims() -> None:
    """Three attempts, each with an article that no claim cites."""
    case = await Case.open()
    invented = written((SectionKind.ANSWER, "Смотрите также ст. 999.", ("s2.c1",)))
    report = await case.run(
        routing(*GOOD_PLAN),
        FOUND,
        issue("e1"),
        analysis(draft("c1"), reading("c2", "c1")),
        verdicts(c1=YES, c2=YES),
        invented,
        invented,
        invented,
    )
    assert report.author == "code"
    assert "999" not in report.model_dump_json()
    assert texts(report, SectionKind.APPLICABLE_LAW) == ["Claim c1"]
    assert texts(report, SectionKind.ANSWER) == ["Claim c2"]
    assert texts(report, SectionKind.NOTICE) == [say(Phrase.PLAIN, Language.RU)]
    assert case.status is TaskStatus.PARTIAL


async def test_the_plain_list_has_to_pass_the_gate_too() -> None:
    case = await Case.open()
    smuggled = draft("c1", text="Это следует из ст. 999.")  # the quote is real, the article is not
    invented = written((SectionKind.ANSWER, "Смотрите ст. 999.", ("s2.c1",)))
    report = await case.run(
        routing(*GOOD_PLAN),
        FOUND,
        issue("e1"),
        analysis(smuggled),
        verdicts(c1=YES),
        invented,
        invented,
        invented,
    )
    assert "999" not in report.model_dump_json()
    assert report.limitations[0] == say(Phrase.BLOCKED, Language.RU, count=1)
    assert texts(report, SectionKind.NOTICE) == [say(Phrase.NOTHING_CONFIRMED, Language.RU)]
    assert [block.evidence_ids for block in report.sections[-1].blocks] == [("e1",), ("e2",)]


async def test_doubts_make_the_result_partial_and_are_named() -> None:
    case = await Case.open()
    case.law = FakeLaw(E1.model_copy(update={"next_edition_date": date(2026, 12, 1)}))
    report = await case.run(
        routing(*GOOD_PLAN),
        FOUND,
        issue("e1"),
        analysis(draft("c1")),
        verdicts(c1=YES),
        written(
            (SectionKind.ANSWER, "Вероятно, не больше трёх месяцев.", ("s2.c1",)),
            (SectionKind.LIMITATIONS, "Возможно, текст уже изменился.", ("s2.c1",)),
        ),
    )
    assert case.claims == {"s2.c1": StatementStatus.UNCONFIRMED}
    assert case.status is TaskStatus.PARTIAL
    assert report.author == "writer"


async def test_a_request_outside_the_subject_gets_a_fixed_reply() -> None:
    case = await Case.open()
    report = await case.run(routing(kind=TaskType.OUT_OF_SCOPE))
    assert texts(report, SectionKind.NOTICE) == [say(Phrase.OUT_OF_SCOPE, Language.RU)]
    assert (case.status, report.ai_generated) == (TaskStatus.COMPLETED, False)
    assert case.law.asked == []


async def test_without_a_model_the_user_gets_the_closest_articles_and_no_analysis() -> None:
    case = await Case.open()
    await LegalWorkflow(case.law, case.journal, case.contracts, None).run(case.session)
    report = case.report
    assert (case.status, report.author, report.ai_generated) == (TaskStatus.PARTIAL, "code", False)
    assert [section.kind for section in report.sections] == [SectionKind.NOTICE, SectionKind.SOURCES]
    assert texts(report, SectionKind.NOTICE) == [say(Phrase.NO_MODEL, Language.RU)]
    assert report.sections[1].blocks[0].text == E1.text
    assert case.session.state.claims == {}


@pytest.mark.parametrize("with_model", [False, True])
async def test_without_a_working_search_the_task_fails_and_says_why(with_model: bool) -> None:
    case = await Case.open()
    case.law.fails = SearchUnavailable("no model files")
    if with_model:
        unknown = draft("c1", quote=None, kind=ClaimKind.MISSING_INFORMATION)
        await case.workflow(routing(*GOOD_PLAN), FOUND, issue(), analysis(unknown)).run(case.session)
    else:
        await LegalWorkflow(case.law, case.journal, case.contracts, None).run(case.session)
    assert case.status is TaskStatus.FAILED
    assert texts(case.report, SectionKind.NOTICE) == [say(Phrase.NO_SEARCH, Language.RU)]
    assert any("поиск по законодательству" in item for item in case.report.limitations)


def test_a_long_article_is_cut_after_a_sentence_and_not_after_the_number_of_the_next_one() -> None:
    first, second = f"1. {'Слово и слово. ' * 40}".strip(), f"2. {'Другое слово ' * 60}"
    shown = _beginning(SearchHit(evidence=evidence(text=f"{first}\n{second}")))
    assert shown == f"{first} …"
    assert _beginning(SearchHit(evidence=evidence(text=first))) == first


async def test_a_crash_between_the_search_and_the_report_loses_nothing() -> None:
    first = await Case.open()
    first.journal.keep = _breaks  # type: ignore[method-assign]
    with pytest.raises(ConnectionError):
        await LegalWorkflow(first.law, first.journal, first.contracts, None).run(first.session)

    second = await Case.open(events=first.store.log)
    await LegalWorkflow(second.law, second.journal, second.contracts, None).run(second.session)
    assert second.law.asked == []  # the articles come from the state
    assert texts(second.report, SectionKind.SOURCES) == [E1.text, E2.text]
    assert second.status is TaskStatus.PARTIAL


async def test_a_crash_after_the_report_does_not_publish_a_second_one() -> None:
    first = await Case.open()
    await LegalWorkflow(first.law, first.journal, first.contracts, None).run(first.session)
    assert first.store.log[-1].event.kind == "status_changed"
    second = await Case.open(events=first.store.log[:-1])  # the last event was never stored
    await LegalWorkflow(second.law, second.journal, second.contracts, None).run(second.session)
    assert [item.event.kind for item in second.store.log].count("report_written") == 1
    assert second.status is TaskStatus.PARTIAL


async def test_an_article_that_the_question_names_comes_first_and_is_looked_up_exactly() -> None:
    """The text is invented. Only the number of the act is real, because the lookup has to know its name."""
    named = evidence(evidence_id="e9", article="131", text="Invented text for a test.", edition=labour_code())
    text = "Что говорит статья 131 Трудового кодекса?"
    case = await Case.open(request=TaskRequest(text=text, reply_language=Language.RU, as_of=TODAY))
    case.law = FakeLaw(E1, named)
    await LegalWorkflow(case.law, case.journal, case.contracts, None).run(case.session)
    assert case.law.asked[0] == ("K1500000414", "131", Language.RU, TODAY)
    assert texts(case.report, SectionKind.SOURCES)[0] == "Invented text for a test."


def labour_code() -> EditionRef:
    return edition().model_copy(update={"act_id": "K1500000414"})


async def _breaks(task_id: str, content: str) -> str:
    raise ConnectionError


async def test_when_the_model_does_not_answer_the_user_still_gets_articles() -> None:
    case = await Case.open()
    broken = ScriptedModel(ModelCallFailed(Failure.REFUSED), repeat=True)
    runtime = AgentRuntime(broken, ToolEngine(law_tools(RetrievalAgent(case.law))), SKILLS)
    await LegalWorkflow(case.law, case.journal, case.contracts, Specialists(runtime, SPECS)).run(case.session)
    report = case.report
    assert case.status is TaskStatus.PARTIAL
    assert SectionKind.SOURCES in [section.kind for section in report.sections]
    assert any("модель отказалась отвечать" in item for item in report.limitations)


async def test_a_task_limit_ends_in_a_report_that_says_so() -> None:
    tight = QUESTION.model_copy(update={"max_turns": 4})
    case = await Case.open(tight)
    report = await case.run(routing(*GOOD_PLAN), FOUND, issue("e1"), analysis(draft("c1")))
    assert case.status is TaskStatus.PARTIAL
    assert report.author == "code"
    assert any("достигнут лимит" in item for item in report.limitations)
    # Nobody checked the meaning, so the claim is shown among the doubts and not as an answer.
    assert texts(report, SectionKind.ANSWER) == []
    assert texts(report, SectionKind.LIMITATIONS) == ["Claim c1"]


SCRIPT: tuple[Turn, ...] = (
    routing(*GOOD_PLAN),
    FOUND,
    issue("e1"),
    analysis(draft("c1", quote="Этих слов в статье нет вообще"), draft("c2")),
    verdicts(c2=YES),
    analysis(draft("c1")),
    verdicts(c1=YES),
    ANSWER,
)


@pytest.mark.parametrize("stopped_after", range(1, len(SCRIPT)))
async def test_after_a_crash_at_any_model_call_the_task_goes_on_without_repeating_steps(
    stopped_after: int,
) -> None:
    """The first worker dies during a model call. Another one starts with the stored events only."""
    first = await Case.open()

    def dies(_: object) -> Exception:
        return KeyboardInterrupt()  # type: ignore[return-value]

    with pytest.raises((KeyboardInterrupt, BaseException)):
        await first.workflow(*SCRIPT[:stopped_after], dies).run(first.session)

    second = await Case.open(events=first.store.log)
    done_before = len(second.session.state.finished)
    # A step that was interrupted starts again from its first call.
    left = _script_from(second, stopped_after)
    await second.run(*left)
    assert second.status is TaskStatus.COMPLETED
    assert second.claims == {
        "s2.c1": StatementStatus.VERIFIED_FACT,
        "s2.c2": StatementStatus.VERIFIED_FACT,
    }
    assert len(second.session.state.finished) == 7
    assert done_before == len({key for key in first.session.state.finished})


def _script_from(case: Case, stopped_after: int) -> tuple[Turn, ...]:
    # The research step takes two calls, so an interruption at its second call repeats the first.
    return SCRIPT[1:] if stopped_after == 2 else SCRIPT[stopped_after:]


async def test_all_fixed_texts_exist_in_three_languages() -> None:
    for table in (_TEXTS, _WORK, _WHY, _REJECTED):
        for key, entry in table.items():
            assert entry.keys() == set(Language), key
            assert all(text.strip() for text in entry.values()), key
            fields = {language: set(re.findall(r"\{(\w+)\}", text)) for language, text in entry.items()}
            assert len({frozenset(names) for names in fields.values()}) == 1, key
    assert _TEXTS.keys() == set(Phrase)
    assert _WORK.keys() == set(AgentId)
    assert _WHY.keys() == set(Failure)
    assert _REJECTED.keys() == set(Rejection)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Что говорит статья 131 Трудового кодекса?", [("K1500000414", "131")]),
        ("Еңбек кодексінің 131-бабы не дейді?", [("K1500000414", "131")]),
        (
            "ст. 36 ТК РК и ст. 383 ГК РК",
            [("K1500000414", "36"), ("K940001000_", "383"), ("K990000409_", "383")],
        ),
        ("What does article 29 of the AI law... artificial intelligence say?", [("Z2500000230", "29")]),
        ("Сколько длится отпуск?", []),
        ("Что в статье 5?", []),  # of which act?
        ("Статья 5 Уголовно-процессуального кодекса", []),  # that is not the code of civil procedure
        ("Конституциялық заңның 5-бабы", []),  # a constitutional law is not the Constitution
    ],
)
def test_a_named_provision_is_looked_up_exactly(text: str, expected: list[tuple[str, str]]) -> None:
    assert list(named_provisions(text)) == expected


# --- Contracts -----------------------------------------------------------------------------------------


def contract(*clauses: str, masked: bool = True, **more: Any) -> ParsedContract:
    return ParsedContract(
        document_id="d1",
        text_sha256="0" * 64,
        languages=(Language.EN,),
        clauses=tuple(
            Clause(clause_id=f"k{number}", number=f"1.{number}", text=text, start=number, end=number + 1)
            for number, text in enumerate(clauses, start=1)
        ),
        masked=masked,
        **more,
    )


TWO_CLAUSES = contract("[PERSON_1] works without a review period.", "The review period is six months.")


async def contract_case(known: ParsedContract | Rejection = TWO_CLAUSES, as_of: date = TODAY) -> Case:
    request = TaskRequest(
        text="Is this contract fair?", reply_language=Language.EN, as_of=as_of, document_ids=("d1",)
    )
    case = await Case.open(request=request)
    case.contracts = FakeContracts(d1=known)
    return case


async def decided(case: Case, approved: bool) -> Case:
    """The task waits until its owner decides. Then another worker takes it."""
    with pytest.raises(ApprovalNeeded) as caught:
        await case.workflow().run(case.session)
    request = caught.value.request
    decision = ApprovalDecision(
        approval_id=request.approval_id, approved=approved, decided_by="u1", decided_at=NOW
    )
    await case.session.record(
        (RUNTIME, ApprovalRequested(request=request)), (RUNTIME, ApprovalDecided(decision=decision))
    )
    later = await Case.open(events=case.store.log, request=case.session.state.request)
    later.contracts, later.journal.contents = case.contracts, case.journal.contents
    return later


async def test_without_a_model_a_contract_gets_its_clauses_and_the_closest_articles() -> None:
    case = await contract_case()
    await case.without_model().run(case.session)
    assert case.status is TaskStatus.PARTIAL
    assert texts(case.report, SectionKind.NOTICE) == [say(Phrase.NO_MODEL_FOR_A_CONTRACT, Language.EN)]
    (sources,) = [section for section in case.report.sections if section.kind is SectionKind.SOURCES]
    assert [block.clause_ids for block in sources.blocks] == [("k1",), ("k2",)]
    assert all(block.evidence_ids for block in sources.blocks)
    assert {query.limit for query in case.law.queries} == {3}, "see `answers` in app/evaluation"
    assert "1.2" in sources.blocks[1].text
    assert not case.session.state.approvals, "nothing leaves the platform, so nobody has to allow it"
    assert all("PERSON" not in query.text for query in case.law.queries), (
        "a placeholder says nothing about law"
    )


async def test_a_contract_waits_for_the_owner_before_a_model_sees_it() -> None:
    case = await contract_case()
    with pytest.raises(ApprovalNeeded) as caught:
        await case.workflow().run(case.session)
    asked = caught.value.request
    assert case.model.requests == []
    assert asked.kind is ApprovalKind.SEND_DOCUMENT
    assert asked.recipient == MODEL_PROVIDER
    shown = case.journal.contents[asked.payload_sha256]
    assert shown == "1.1. [PERSON_1] works without a review period.\n\n1.2. The review period is six months."
    assert "2" in asked.summary


async def test_after_the_approval_the_agents_get_the_text_that_was_shown() -> None:
    case = await decided(await contract_case(), approved=True)
    plan = says(
        orchestrator.RoutingOutput(
            task_type=TaskType.CONTRACT_REVIEW,
            reason="a contract",
            steps=tuple(
                orchestrator.StepDraft.model_validate(step.model_dump())
                for step in orchestrator.standard_plan(is_contract=True).steps
            ),
        )
    )
    await case.workflow(plan, *[ModelCallFailed(Failure.REFUSED)] * 20).run(case.session)
    (request,) = case.session.state.approvals.values()
    shown = case.journal.contents[request.payload_sha256]
    inputs = [json.loads(str(asked.messages[0]["content"])) for asked in case.model.requests]
    given = [clause["text"] for item in inputs for clause in item.get("clauses", ())]
    assert {item.text for item in TWO_CLAUSES.clauses} <= set(given)
    assert all(text in shown for text in given)


async def test_a_refusal_keeps_the_contract_here() -> None:
    case = await decided(await contract_case(), approved=False)
    await case.workflow().run(case.session)
    assert case.model.requests == []
    assert case.status is TaskStatus.PARTIAL
    assert texts(case.report, SectionKind.NOTICE) == [say(Phrase.REFUSED_BY_USER, Language.EN)]


async def test_an_unmasked_contract_is_never_offered_for_sending() -> None:
    case = await contract_case(contract("A clause.", masked=False))
    with pytest.raises(RuntimeError, match="masked"):
        await case.workflow().run(case.session)
    assert case.model.requests == []


@pytest.mark.parametrize("rejection", list(Rejection))
async def test_a_file_that_cannot_be_read_ends_with_the_reason(rejection: Rejection) -> None:
    case = await contract_case(rejection)
    await case.workflow().run(case.session)
    assert case.model.requests == []
    assert case.status is TaskStatus.FAILED
    assert texts(case.report, SectionKind.NOTICE) == [why_rejected(rejection, Language.EN)]


async def test_a_second_worker_does_not_repeat_the_reading() -> None:
    first = await contract_case()
    with pytest.raises(ApprovalNeeded):
        await first.workflow().run(first.session)
    second = await Case.open(events=first.store.log, request=first.session.state.request)
    second.contracts = FakeContracts(d1=TWO_CLAUSES)
    with pytest.raises(ApprovalNeeded):
        await second.workflow().run(second.session)
    parsed = [item for item in second.store.log if isinstance(item.event, ContractParsed)]
    assert len(parsed) == 1


async def test_a_document_deleted_while_waiting_ends_the_task() -> None:
    first = await contract_case()
    with pytest.raises(ApprovalNeeded):
        await first.workflow().run(first.session)
    second = await Case.open(events=first.store.log, request=first.session.state.request)
    await second.workflow().run(second.session)
    assert texts(second.report, SectionKind.NOTICE) == [why_rejected(Rejection.DELETED, Language.EN)]


async def test_another_date_in_the_contract_is_pointed_out() -> None:
    case = await contract_case(contract("A clause.", dated=date(2024, 3, 1)))
    await case.without_model().run(case.session)
    assert any("01.03.2024" in text for text in case.report.limitations)
    same = await contract_case(contract("A clause.", dated=TODAY))
    await same.without_model().run(same.session)
    assert not any("01.03.2024" in text or "begins with the date" in text for text in same.report.limitations)


async def test_an_article_that_changed_since_the_signing_is_flagged() -> None:
    signed = TODAY - timedelta(days=400)
    case = await contract_case(as_of=signed)
    case.law.today[E1.article] = E1.model_copy(
        update={"text": "Invented: the period is now two months.", "edition": edition(TODAY)}
    )
    await case.without_model().run(case.session)
    assert [item.evidence_id for item in case.report.changed] == [E1.evidence_id]
    assert any(E1.article in text and "A lawyer" in text for text in case.report.limitations)


async def test_an_article_that_is_gone_is_flagged() -> None:
    case = await contract_case(as_of=TODAY - timedelta(days=400))
    case.law.today[E2.article] = None
    await case.without_model().run(case.session)
    assert [(item.evidence_id, item.edition_date) for item in case.report.changed] == [(E2.evidence_id, None)]


async def test_for_today_nothing_is_compared() -> None:
    case = await contract_case()
    case.law.today[E1.article] = None
    await case.without_model().run(case.session)
    assert case.report.changed == ()
