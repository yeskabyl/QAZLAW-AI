"""A separate worker process that a test kills while it works.

``python -m tests.integration.slow_worker`` takes one task, finishes its first step and then hangs in the
second one. It prints a line when the second step has started.
"""

import asyncio

from app.core.container import open_container
from app.core.signals import Signals
from app.database.journal import PostgresJournal
from app.database.tasks import PostgresTasks
from app.harness.session import TaskSession
from app.harness.steps import StepResult, run_steps
from app.harness.supervisor import Supervisor
from app.schemas.base import AgentId
from app.schemas.plan import ExecutionPlan, PlanStep, TaskType
from app.schemas.run import Budget, Outcome, Usage
from app.schemas.state import RUNTIME, PlanAccepted, StatusChanged, TaskRequest, TaskStatus
from app.security.crypto import Cipher
from tests.fakes import AMPLE
from tests.integration.conftest import service_settings

PLAN = ExecutionPlan(
    task_type=TaskType.LEGAL_QUESTION,
    steps=(
        PlanStep(step_id="s1", agent=AgentId.LEGAL_ANALYST, objective="analyse"),
        PlanStep(step_id="s2", agent=AgentId.FACT_CHECKER, objective="check", depends_on=("s1",)),
        PlanStep(step_id="s3", agent=AgentId.LEGAL_WRITER, objective="write", depends_on=("s1", "s2")),
    ),
)
LEASE_S = 1.5


class ThreeSteps:
    """A workflow without a model. ``ran`` lists the steps this process has worked on."""

    def __init__(self, hang_at: str | None = None) -> None:
        self.ran: list[str] = []
        self.hanging = asyncio.Event()
        self._hang_at = hang_at

    def budget_for(self, request: TaskRequest) -> Budget:
        return AMPLE

    async def run(self, session: TaskSession) -> None:
        if session.state.plan is None:
            await session.record((AgentId.ORCHESTRATOR, PlanAccepted(plan=PLAN)))
        await run_steps(session, PLAN.steps, self._work)
        await session.record((RUNTIME, StatusChanged(status=TaskStatus.COMPLETED, reason="done")))

    async def _work(self, step: PlanStep, _: int) -> StepResult:
        self.ran.append(step.step_id)
        if step.step_id == self._hang_at:
            print("hanging", flush=True)
            self.hanging.set()
            await asyncio.sleep(3600)
        return StepResult(Outcome.COMPLETED, Usage(turns=1))


async def main() -> None:
    async with open_container(service_settings()) as container:
        tasks = PostgresTasks(container.sessions, Signals(container.redis))
        journal = PostgresJournal(container.sessions, Cipher(container.settings.encryption_key))
        workflow = ThreeSteps(hang_at="s2")
        await Supervisor(tasks, tasks, journal, workflow, "victim", LEASE_S, 0.2).run_next()


if __name__ == "__main__":
    asyncio.run(main())
