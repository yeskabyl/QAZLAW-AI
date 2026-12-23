"""From a request to a report: the part of the Orchestrator that is code.

A model may propose the plan. Who runs when, whether claims go back to their authors, what is published and
how the task ends is decided here. After a crash the same function runs again: finished steps are skipped,
because their results are in the state.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from app.agents.base import Desk
from app.agents.fact_checker import problems_to_fix
from app.agents.legal_writer import to_sections, write
from app.agents.registry import WORK
from app.harness.approvals import is_approved
from app.harness.contracts import AgentSpec, RetrievalQuery, ReworkRequest
from app.harness.runtime import AgentRuntime
from app.harness.session import TaskSession
from app.harness.steps import StepResult, StepWork, run_step, run_steps
from app.knowledge.references import named_provisions
from app.orchestration.contracts import PLACEHOLDER, as_sent
from app.orchestration.phrases import MODEL_PROVIDER, Phrase, say, why_rejected
from app.orchestration.remarks import remarks
from app.orchestration.reporting import (
    Draft,
    Found,
    choose_text,
    finish,
    notice_text,
    sources_text,
    unfinished_steps,
)
from app.orchestration.view import evidence_behind
from app.ports import ContractParser, ContractRejected, Journal, LawIndex, SearchUnavailable
from app.schemas.approval import ApprovalKind
from app.schemas.base import KAZAKHSTAN, MAX_REWORK_CYCLES, AgentId, Language
from app.schemas.claims import StatementStatus
from app.schemas.contract import ParsedContract, Rejection
from app.schemas.legal import SearchHit, comparable
from app.schemas.plan import ExecutionPlan, PlanStep, TaskType
from app.schemas.report import ChangedArticle, ReportBasis
from app.schemas.run import Budget, Failure, Outcome
from app.schemas.state import (
    RUNTIME,
    ContractParsed,
    EvidenceFound,
    ReportWritten,
    StatusChanged,
    TaskRequest,
    TaskState,
    TaskStatus,
)

log = logging.getLogger(__name__)

# Limits for a whole task. Each is a ceiling on money and time, chosen before anything could be measured.
QUESTION = Budget(
    max_turns=40, max_tool_calls=60, max_input_tokens=250_000, max_output_tokens=50_000, max_seconds=600
)
CONTRACT = Budget(
    max_turns=80, max_tool_calls=80, max_input_tokens=600_000, max_output_tokens=100_000, max_seconds=1800
)

PLANNING = PlanStep(step_id="plan", agent=AgentId.ORCHESTRATOR, objective="Decide who works on this request.")
SEARCHING = PlanStep(
    step_id="search",
    agent=AgentId.RETRIEVAL,
    objective="Find the articles closest to the request, without any analysis.",
)
READING = PlanStep(
    step_id="parse",
    agent=AgentId.CONTRACT_REVIEWER,
    objective="Read the file, split it into clauses and hide personal data.",
)
_FOUND_WITHOUT_ANALYSIS = 6
_FOUND_FOR_A_CLAUSE = 2
_SEARCHED_CHARS = 1_500  # of a clause


@dataclass(frozen=True)
class Specialists:
    """The agents that use a model. Without an API key there are none."""

    runtime: AgentRuntime
    specs: Mapping[AgentId, AgentSpec]


class LegalWorkflow:
    """Implements ``Workflow``."""

    def __init__(
        self, law: LawIndex, journal: Journal, contracts: ContractParser, specialists: Specialists | None
    ) -> None:
        self._law = law
        self._journal = journal
        self._contracts = contracts
        self._specialists = specialists

    def budget_for(self, request: TaskRequest) -> Budget:
        return CONTRACT if request.document_ids else QUESTION

    async def run(self, session: TaskSession) -> None:
        contract = None
        if session.state.request.document_ids:
            contract = await self._read_contract(session)
            if contract is None:
                await self._end(session)
                return
        if self._specialists is None:
            why = Phrase.NO_MODEL_FOR_A_CONTRACT if contract else Phrase.NO_MODEL
            await self._only_search(session, why, contract)
        elif contract is not None and not await self._may_send(session, contract):
            await self._only_search(session, Phrase.REFUSED_BY_USER, contract)
        else:
            await self._work_out(session, self._specialists, contract)
        await self._end(session)

    # --- The contract ---

    async def _read_contract(self, session: TaskSession) -> ParsedContract | None:
        """``None`` if the file cannot be reviewed. Then the report already says why."""
        document_id = session.state.request.document_ids[0]
        result: ParsedContract | Rejection | None = None

        async def work(step: PlanStep, cycle: int) -> StepResult:
            nonlocal result
            result = await self._parsed(document_id)
            if isinstance(result, Rejection):
                return StepResult(Outcome.FAILED, failure=Failure.INVALID_INPUT)
            parsed = ContractParsed(
                document_id=document_id,
                contract_ref=await self._journal.keep(session.state.task_id, result.model_dump_json()),
                clause_ids=tuple(clause.clause_id for clause in result.clauses),
                warnings=result.warnings,
            )
            return StepResult(Outcome.COMPLETED, events=((AgentId.CONTRACT_REVIEWER, parsed),))

        await run_step(session, READING, work)
        if result is None:  # an earlier worker did this step
            result = await self._parsed(document_id)
        if isinstance(result, Rejection):
            text = why_rejected(result, session.state.request.reply_language)
            await self._publish(session, notice_text(text))
            return None
        return result

    async def _parsed(self, document_id: str) -> ParsedContract | Rejection:
        try:
            return await self._contracts.parse(document_id)
        except ContractRejected as error:
            return error.reason

    async def _may_send(self, session: TaskSession, contract: ParsedContract) -> bool:
        """The owner reads the exact text that the model would get, and decides. Until then the task waits."""
        if not contract.masked:
            raise RuntimeError("a contract must be masked before it is sent anywhere")
        text = as_sent(contract)
        await self._journal.keep(session.state.task_id, text)  # the page shows it, found by its hash
        summary = say(
            Phrase.MAY_WE_SEND,
            session.state.request.reply_language,
            clauses=len(contract.clauses),
            size=len(text),
            hidden=len(set(PLACEHOLDER.findall(text))),
        )
        return is_approved(session, ApprovalKind.SEND_DOCUMENT, text, summary, MODEL_PROVIDER)

    # --- With a model ---

    async def _work_out(
        self, session: TaskSession, team: Specialists, contract: ParsedContract | None
    ) -> None:
        desk = Desk(session, team.runtime, self._law, contract)

        async def work(step: PlanStep, cycle: int) -> StepResult:
            return await WORK[step.agent](desk, team.specs[step.agent], step, cycle)

        await run_step(session, PLANNING, work)
        plan = session.state.plan
        if plan is None:
            raise RuntimeError("the planning step ended without a plan")
        if plan.task_type is TaskType.OUT_OF_SCOPE:
            text = say(Phrase.OUT_OF_SCOPE, session.state.request.reply_language)
            await self._publish(session, notice_text(text), contract)
            return

        writer = next(step for step in plan.steps if step.agent is AgentId.LEGAL_WRITER)
        # Risks are rated last, when no claim behind a finding can change any more.
        late = [step for step in plan.steps if step.agent is AgentId.RISK_ANALYST]
        await run_steps(session, [step for step in plan.steps if step not in (*late, writer)], work)
        await self._rework(session, plan, work)
        await run_steps(session, late, work)
        if not session.state.evidence and not session.state.findings:
            # Nobody found an article, perhaps because the model or the search did not work. Without the law
            # there is nothing to write about, so code tries once itself and says what it got.
            await self._only_search(session, Phrase.NOTHING_CONFIRMED, contract)
            return
        await run_step(session, writer, self._writing(desk, team.specs[writer.agent]))

    async def _rework(self, session: TaskSession, plan: ExecutionPlan, work: StepWork) -> None:
        """Send claims with problems back to their authors, and check them again. At most twice."""
        checker = next(step for step in plan.steps if step.agent is AgentId.FACT_CHECKER)
        for cycle in range(1, MAX_REWORK_CYCLES + 1):
            state = session.state
            if (checker.step_id, cycle) in state.finished:
                continue  # done before this worker took over
            reasons = problems_to_fix(state)
            authors = [
                step
                for step in plan.steps
                if (step.step_id, cycle) in state.finished or _claims_of(step, reasons)
            ]
            if not authors:
                return
            for step in authors:
                if own := _claims_of(step, reasons):
                    request = ReworkRequest(reasons=own, cycle=cycle)
                    await session.send(AgentId.FACT_CHECKER, step.agent, request)
            await run_steps(session, authors, work, cycle)
            await run_step(session, checker, work, cycle)

    def _writing(self, desk: Desk, spec: AgentSpec) -> StepWork:
        async def work(step: PlanStep, cycle: int) -> StepResult:
            report = await write(desk, spec, step, cycle)
            state = desk.state
            draft = choose_text(state, to_sections(report.output) if report.output else ())
            outcome, failure = report.outcome, report.failure
            if draft.author == "code" and outcome is Outcome.COMPLETED:
                outcome, failure = Outcome.FAILED, Failure.INVALID_OUTPUT
            author = AgentId.LEGAL_WRITER if draft.author == "writer" else AgentId.ORCHESTRATOR
            written = await self._keep(desk.session, draft, desk.contract)
            return StepResult(outcome, report.usage, failure, events=((author, written),))

        return work

    # --- Without a model ---

    async def _only_search(self, session: TaskSession, why: Phrase, contract: ParsedContract | None) -> None:
        found: list[Found] = []  # empty after a crash; the report then shows how each article begins

        async def work(step: PlanStep, cycle: int) -> StepResult:
            try:
                if contract is None:
                    found.append(Found(None, await self._closest_articles(session.state.request)))
                else:
                    found.extend(await self._closest_to_clauses(session.state.request, contract))
            except SearchUnavailable:
                log.warning("search_not_available", extra={"task_id": session.state.task_id}, exc_info=True)
                return StepResult(Outcome.FAILED, failure=Failure.UNAVAILABLE)
            evidence = {hit.evidence.evidence_id: hit.evidence for item in found for hit in item.hits}
            return StepResult(
                Outcome.COMPLETED,
                events=((AgentId.RETRIEVAL, EvidenceFound(evidence=tuple(evidence.values()))),),
            )

        search = await run_step(session, SEARCHING, work)
        if search.outcome is not Outcome.COMPLETED:
            text = say(Phrase.NO_SEARCH, session.state.request.reply_language)
            await self._publish(session, notice_text(text), contract)
        else:
            await self._publish(session, sources_text(session.state, why, found), contract)

    async def _closest_to_clauses(self, request: TaskRequest, contract: ParsedContract) -> list[Found]:
        """For each clause with a number. The beginning of a contract names the parties and rules nothing."""
        language = request.reply_language if request.reply_language.quotable else Language.RU
        found = []
        for clause in [item for item in contract.clauses if item.number] or contract.clauses:
            text = PLACEHOLDER.sub("", f"{clause.heading or ''} {clause.text}")[:_SEARCHED_CHARS]
            query = RetrievalQuery(
                text=text, as_of=request.as_of, languages=(language,), limit=_FOUND_FOR_A_CLAUSE
            )
            found.append(Found(clause, list(await self._law.search(query))))
        return found

    async def _closest_articles(self, request: TaskRequest) -> list[SearchHit]:
        """Articles that the text names, then those that are close to it in meaning."""
        language = request.reply_language if request.reply_language.quotable else Language.RU
        found: dict[str, SearchHit] = {}
        for act_id, number in named_provisions(request.text)[:_FOUND_WITHOUT_ANALYSIS]:
            evidence = await self._law.article(act_id, number, language, request.as_of)
            if evidence is not None:
                found[evidence.evidence_id] = SearchHit(evidence=evidence)
        query = RetrievalQuery(
            text=request.text, as_of=request.as_of, languages=(language,), limit=_FOUND_WITHOUT_ANALYSIS
        )
        for hit in await self._law.search(query):
            found.setdefault(hit.evidence.evidence_id, hit)
        return list(found.values())[:_FOUND_WITHOUT_ANALYSIS]

    # --- The end ---

    async def _publish(
        self, session: TaskSession, draft: Draft, contract: ParsedContract | None = None
    ) -> None:
        """A text without any conclusion: nothing in it comes from a model."""
        if session.state.report_id is None:
            written = await self._keep(session, draft, contract, ai_generated=False)
            await session.record((AgentId.ORCHESTRATOR, written))

    async def _keep(
        self,
        session: TaskSession,
        draft: Draft,
        contract: ParsedContract | None,
        ai_generated: bool = True,
    ) -> ReportWritten:
        state = session.state
        acts = await self._law.acts(state.request.reply_language)
        changed = await self._changed_since(state, draft, session.now().astimezone(KAZAKHSTAN).date())
        noticed = await remarks(state.request, contract, self._law)
        report = finish(state, draft, acts, session.now(), contract, changed, ai_generated, noticed)
        return ReportWritten(report_id=await self._journal.keep(state.task_id, report.model_dump_json()))

    async def _changed_since(self, state: TaskState, draft: Draft, today: date) -> tuple[ChangedArticle, ...]:
        """Articles of the report that read differently today. A contract keeps running while laws change."""
        if state.request.as_of >= today:
            return ()
        changed = []
        for evidence_id in evidence_behind(draft.sections, state):
            old = state.evidence[evidence_id]
            new = await self._law.article(old.edition.act_id, old.article, old.edition.language, today)
            if new is None or comparable(new.text) != comparable(old.text):
                day = new.edition.edition_date if new else None
                changed.append(ChangedArticle(evidence_id=evidence_id, edition_date=day))
        return tuple(changed)

    async def _end(self, session: TaskSession) -> None:
        status, why = final_status(session.state)
        await session.record((RUNTIME, StatusChanged(status=status, reason=why)))


def final_status(state: TaskState) -> tuple[TaskStatus, str]:
    """``PARTIAL`` whenever the reader does not get everything that was asked for, checked."""
    if state.request.document_ids and not state.clause_ids:
        return TaskStatus.FAILED, "the contract could not be read"
    if (search := state.finished.get((SEARCHING.step_id, 0))) is not None:
        if search.outcome is not Outcome.COMPLETED:
            return TaskStatus.FAILED, "the search is not available"
        return TaskStatus.PARTIAL, "there is no analysis, only a search"
    if unfinished_steps(state):
        return TaskStatus.PARTIAL, "a step did not finish"
    if state.unreviewed_clauses:
        return TaskStatus.PARTIAL, "clauses were not reviewed"
    if not state.evidence and state.plan is not None and state.plan.steps:
        return TaskStatus.PARTIAL, "no article was found"
    basis = ReportBasis.of(state)
    if StatementStatus.UNCONFIRMED in (*basis.claims.values(), *basis.findings.values()):
        return TaskStatus.PARTIAL, "something could not be confirmed"
    return TaskStatus.COMPLETED, "the report is ready"


def _claims_of(step: PlanStep, reasons: Mapping[str, str]) -> dict[str, str]:
    """The claims of this step that have problems. A claim's ID starts with the step that made it."""
    return {key: why for key, why in reasons.items() if key.split(".")[0] == step.step_id}
