"""Steps run in order of dependency, side by side where possible, and never twice."""

import asyncio
from collections.abc import Awaitable, Callable

import pytest

from app.evaluation.memory import MemoryJournal, MemoryStore
from app.harness.approvals import ApprovalNeeded, is_approved
from app.harness.session import TaskSession
from app.harness.steps import StepResult, run_steps
from app.schemas.approval import ApprovalKind
from app.schemas.base import AgentId
from app.schemas.plan import ExecutionPlan, PlanStep, TaskType
from app.schemas.run import Failure, Outcome, Usage
from app.schemas.state import EvidenceFound, PlanAccepted, StepFinished, StepStarted
from tests.fakes import running_session
from tests.unit.builders import evidence

type Work = Callable[[PlanStep, int], Awaitable[StepResult]]

#        ┌─ s2 ─┐
#   s1 ──┤      ├── s4 ── s5
#        └─ s3 ─┘
STEPS = (
    PlanStep(step_id="s1", agent=AgentId.LEGAL_RESEARCHER, objective="search"),
    PlanStep(step_id="s2", agent=AgentId.LEGAL_ANALYST, objective="analyse", depends_on=("s1",)),
    PlanStep(step_id="s3", agent=AgentId.COMPLIANCE, objective="compare", depends_on=("s1",)),
    PlanStep(step_id="s4", agent=AgentId.FACT_CHECKER, objective="check", depends_on=("s2", "s3")),
    PlanStep(
        step_id="s5", agent=AgentId.LEGAL_WRITER, objective="write", depends_on=("s1", "s2", "s3", "s4")
    ),
)


async def planned() -> tuple[TaskSession, MemoryStore, MemoryJournal]:
    session, store, journal = await running_session()
    plan = ExecutionPlan(task_type=TaskType.LEGAL_QUESTION, steps=STEPS)
    await session.record((AgentId.ORCHESTRATOR, PlanAccepted(plan=plan)))
    return session, store, journal


async def test_steps_wait_for_what_they_need_and_not_for_each_other() -> None:
    session, store, journal = await planned()
    active: set[str] = set()
    together: list[set[str]] = []

    async def work(step: PlanStep, _: int) -> StepResult:
        active.add(step.step_id)
        await asyncio.sleep(0.01)
        together.append(set(active))
        active.remove(step.step_id)
        return StepResult(Outcome.COMPLETED, Usage(turns=1))

    await run_steps(session, STEPS, work)
    assert {"s2", "s3"} in together
    order = [item.event.step_id for item in store.log if isinstance(item.event, StepFinished)]
    assert (order[0], set(order[1:3]), order[3:]) == ("s1", {"s2", "s3"}, ["s4", "s5"])
    assert session.state.used.turns == 5
    assert [m.body.kind for m in journal.messages].count("assignment") == 5
    assert [m.body.kind for m in journal.messages].count("run_result") == 5


async def test_a_finished_step_is_not_repeated_after_a_restart() -> None:
    session, _, _ = await planned()
    done: list[str] = []

    async def crash_at_s4(step: PlanStep, _: int) -> StepResult:
        if step.step_id == "s4":
            raise RuntimeError("the worker dies")
        done.append(step.step_id)
        return StepResult(Outcome.COMPLETED)

    async def healthy(step: PlanStep, _: int) -> StepResult:
        done.append(step.step_id)
        return StepResult(Outcome.COMPLETED)

    with pytest.raises(RuntimeError):
        await run_steps(session, STEPS, crash_at_s4)
    assert set(session.state.running) == {"s4"}
    await run_steps(session, STEPS, healthy)
    assert sorted(done) == ["s1", "s2", "s3", "s4", "s5"]


async def test_results_and_the_finished_mark_are_stored_together() -> None:
    session, store, _ = await planned()

    async def impossible(step: PlanStep, _: int) -> StepResult:
        found = (AgentId.RETRIEVAL, EvidenceFound(evidence=(evidence(),)))
        contradiction = (AgentId.RETRIEVAL, EvidenceFound(evidence=(evidence(text="Other words."),)))
        return StepResult(Outcome.COMPLETED, events=(found, contradiction))

    before = len(store.log)
    with pytest.raises(ValueError, match="cannot be replaced"):
        await run_steps(session, STEPS[:1], impossible)
    assert [type(item.event) for item in store.log[before:]] == [StepStarted]
    assert not session.state.evidence


async def test_a_failed_step_is_recorded_and_the_plan_goes_on() -> None:
    session, _, _ = await planned()

    async def work(step: PlanStep, _: int) -> StepResult:
        if step.step_id == "s3":
            return StepResult(Outcome.FAILED, failure=Failure.REFUSED)
        return StepResult(Outcome.COMPLETED)

    await run_steps(session, STEPS, work)
    assert session.state.finished["s3", 0].failure is Failure.REFUSED
    assert ("s5", 0) in session.state.finished


async def test_a_step_that_waits_for_a_person_lets_the_others_finish_first() -> None:
    session, _, _ = await planned()

    async def work(step: PlanStep, _: int) -> StepResult:
        if step.step_id == "s2":
            is_approved(session, ApprovalKind.SEND_DOCUMENT, "text", "Send the text", "a provider")
        await asyncio.sleep(0.01)
        return StepResult(Outcome.COMPLETED)

    with pytest.raises(ApprovalNeeded):
        await run_steps(session, STEPS, work)
    assert session.state.finished.keys() == {("s1", 0), ("s3", 0)}


async def test_rework_runs_the_same_step_again_in_a_new_cycle() -> None:
    session, _, _ = await planned()
    cycles: list[tuple[str, int]] = []

    async def work(step: PlanStep, cycle: int) -> StepResult:
        cycles.append((step.step_id, cycle))
        return StepResult(Outcome.COMPLETED)

    await run_steps(session, STEPS[:4], work)
    await run_steps(session, (STEPS[1], STEPS[3]), work, cycle=1)
    assert cycles[-2:] == [("s2", 1), ("s4", 1)]
