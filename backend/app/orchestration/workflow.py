"""From a request to a report: the part of the Orchestrator that is code.

A model may propose the plan. Who runs when, whether claims go back to their authors, what is published and
how the task ends is decided here. After a crash the same function runs again: finished steps are skipped,
because their results are in the state.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass

from app.agents.base import Desk
from app.agents.fact_checker import problems_to_fix
from app.agents.legal_writer import to_sections, write
from app.agents.registry import WORK
from app.harness.contracts import AgentSpec, RetrievalQuery, ReworkRequest
from app.harness.runtime import AgentRuntime
from app.harness.session import TaskSession
from app.harness.steps import StepResult, StepWork, run_step, run_steps
from app.knowledge.references import named_provisions
from app.orchestration.phrases import Phrase
from app.orchestration.reporting import (
    Draft,
    choose_text,
    finish,
    notice_text,
    sources_text,
    unfinished_steps,
)
from app.ports import Journal, LawIndex, SearchUnavailable
from app.schemas.base import MAX_REWORK_CYCLES, AgentId, Language
from app.schemas.claims import StatementStatus
from app.schemas.contract import ParsedContract
from app.schemas.legal import SearchHit
from app.schemas.plan import ExecutionPlan, PlanStep, TaskType
from app.schemas.report import ReportBasis
from app.schemas.run import Budget, Failure, Outcome
from app.schemas.state import (
    RUNTIME,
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
_FOUND_WITHOUT_ANALYSIS = 6


@dataclass(frozen=True)
class Specialists:
    """The agents that use a model. Without an API key there are none."""

    runtime: AgentRuntime
    specs: Mapping[AgentId, AgentSpec]


class LegalWorkflow:
    """Implements ``Workflow``."""

    def __init__(self, law: LawIndex, journal: Journal, specialists: Specialists | None) -> None:
        self._law = law
        self._journal = journal
        self._specialists = specialists

    def budget_for(self, request: TaskRequest) -> Budget:
        return CONTRACT if request.document_ids else QUESTION

    async def run(self, session: TaskSession) -> None:
        if self._specialists is None:
            await self._only_search(session, Phrase.NO_MODEL)
        else:
            await self._work_out(session, self._specialists)
        await self._end(session)

    # --- With a model ---

    async def _work_out(self, session: TaskSession, team: Specialists) -> None:
        contract: ParsedContract | None = None
        desk = Desk(session, team.runtime, self._law, contract)

        async def work(step: PlanStep, cycle: int) -> StepResult:
            return await WORK[step.agent](desk, team.specs[step.agent], step, cycle)

        await run_step(session, PLANNING, work)
        plan = session.state.plan
        if plan is None:
            raise RuntimeError("the planning step ended without a plan")
        if plan.task_type is TaskType.OUT_OF_SCOPE:
            language = session.state.request.reply_language
            await self._publish(session, notice_text(Phrase.OUT_OF_SCOPE, language))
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
            await self._only_search(session, Phrase.NOTHING_CONFIRMED)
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

    async def _only_search(self, session: TaskSession, why: Phrase) -> None:
        hits: list[SearchHit] = []  # empty after a crash; the report then shows how each article begins

        async def work(step: PlanStep, cycle: int) -> StepResult:
            try:
                hits.extend(await self._closest_articles(session.state.request))
            except SearchUnavailable:
                log.warning("search_not_available", extra={"task_id": session.state.task_id}, exc_info=True)
                return StepResult(Outcome.FAILED, failure=Failure.UNAVAILABLE)
            evidence = EvidenceFound(evidence=tuple(hit.evidence for hit in hits))
            return StepResult(Outcome.COMPLETED, events=((AgentId.RETRIEVAL, evidence),))

        search = await run_step(session, SEARCHING, work)
        if search.outcome is not Outcome.COMPLETED:
            await self._publish(session, notice_text(Phrase.NO_SEARCH, session.state.request.reply_language))
        else:
            await self._publish(session, sources_text(session.state, why, hits))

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

    async def _publish(self, session: TaskSession, draft: Draft) -> None:
        """A text without any conclusion: nothing in it comes from a model."""
        if session.state.report_id is None:
            await session.record((AgentId.ORCHESTRATOR, await self._keep(session, draft, ai_generated=False)))

    async def _keep(
        self,
        session: TaskSession,
        draft: Draft,
        contract: ParsedContract | None = None,
        ai_generated: bool = True,
    ) -> ReportWritten:
        acts = await self._law.acts(session.state.request.reply_language)
        clauses = contract.clauses if contract else ()
        report = finish(session.state, draft, acts, session.now(), clauses, ai_generated)
        return ReportWritten(
            report_id=await self._journal.keep(session.state.task_id, report.model_dump_json())
        )

    async def _end(self, session: TaskSession) -> None:
        status, why = final_status(session.state)
        await session.record((RUNTIME, StatusChanged(status=status, reason=why)))


def final_status(state: TaskState) -> tuple[TaskStatus, str]:
    """``PARTIAL`` whenever the reader does not get everything that was asked for, checked."""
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
