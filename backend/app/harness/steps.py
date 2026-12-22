"""Running the steps of a plan: in order of dependency, side by side where possible, never twice."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from graphlib import TopologicalSorter

from app.harness.contracts import Assignment, RunResult
from app.harness.session import TaskSession
from app.harness.trace import Interrupted
from app.schemas.base import AgentId
from app.schemas.plan import PlanStep
from app.schemas.run import NO_USAGE, Failure, Outcome, Usage
from app.schemas.state import RUNTIME, Actor, Event, StepFinished, StepStarted


@dataclass(frozen=True)
class StepResult:
    """What a step produced. It is stored in one piece together with the mark that the step is finished."""

    outcome: Outcome
    usage: Usage = NO_USAGE
    failure: Failure | None = None
    events: tuple[tuple[Actor, Event], ...] = ()


type StepWork = Callable[[PlanStep, int], Awaitable[StepResult]]


async def run_step(session: TaskSession, step: PlanStep, work: StepWork, cycle: int = 0) -> StepFinished:
    """Run one step, unless an earlier worker already finished it."""
    done = session.state.finished.get((step.step_id, cycle))
    if done is not None:
        return done
    await session.record((RUNTIME, StepStarted(step_id=step.step_id, agent=step.agent, cycle=cycle)))
    delegated = step.agent is not AgentId.ORCHESTRATOR
    question = ""
    if delegated:
        task = Assignment(step_id=step.step_id, objective=step.objective)
        question = await session.send(AgentId.ORCHESTRATOR, step.agent, task)
    result = await work(step, cycle)
    finished = StepFinished(
        step_id=step.step_id,
        cycle=cycle,
        outcome=result.outcome,
        failure=result.failure,
        usage=result.usage,
    )
    numbers = await session.record(*result.events, (RUNTIME, finished))
    if delegated:
        answer = RunResult(
            outcome=result.outcome, failure=result.failure, usage=result.usage, event_seqs=numbers
        )
        await session.send(step.agent, AgentId.ORCHESTRATOR, answer, in_reply_to=question)
    return finished


async def run_steps(session: TaskSession, steps: Sequence[PlanStep], work: StepWork, cycle: int = 0) -> None:
    """Run these steps. A dependency outside ``steps`` counts as already done.

    A step that has to wait for a person does not stop the others: they finish first, so that no paid work
    is lost, and then the wait begins.
    """
    by_id = {step.step_id: step for step in steps}
    order = TopologicalSorter(
        {step.step_id: [parent for parent in step.depends_on if parent in by_id] for step in steps}
    )
    order.prepare()
    running: dict[asyncio.Task[StepFinished], str] = {}
    waiting: Interrupted | None = None
    try:
        while order.is_active():
            if waiting is None:
                for step_id in order.get_ready():
                    job = asyncio.create_task(run_step(session, by_id[step_id], work, cycle))
                    running[job] = step_id
            if not running:
                break
            finished, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
            for job in finished:
                step_id = running.pop(job)
                try:
                    job.result()
                except Interrupted as interruption:
                    waiting = waiting or interruption
                else:
                    order.done(step_id)
    finally:
        for job in running:
            job.cancel()
        await asyncio.gather(*running, return_exceptions=True)
    if waiting is not None:
        raise waiting
