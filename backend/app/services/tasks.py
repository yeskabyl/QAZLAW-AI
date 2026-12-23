"""What a person can do with a task: start it, decide about an approval, stop it."""

from uuid import uuid4

from app.database.tasks import PostgresTasks
from app.harness.trace import Clock, utc_now
from app.ports import ConcurrentWrite
from app.schemas.approval import ApprovalDecision
from app.schemas.state import (
    RUNTIME,
    ApprovalDecided,
    Event,
    RecordedEvent,
    StatusChanged,
    TaskRequest,
    TaskState,
    TaskStatus,
)

_ENDED = {TaskStatus.COMPLETED, TaskStatus.PARTIAL, TaskStatus.FAILED, TaskStatus.CANCELLED}
_TRIES = 5


class DecisionRefused(Exception):
    """The approval does not exist, is already decided, or has run out."""


class TaskService:
    def __init__(self, tasks: PostgresTasks, clock: Clock = utc_now) -> None:
        self._tasks = tasks
        self._clock = clock

    async def create(self, owner_id: str, request: TaskRequest) -> str:
        task_id = str(uuid4())
        await self._tasks.create(task_id, owner_id, request)
        return task_id

    async def decide(self, task_id: str, approval_id: str, approved: bool, user_id: str) -> None:
        """Record a person's decision and let the task continue. A refusal continues too: the workflow
        then ends the task without the refused action."""
        state = await self._tasks.load(task_id)
        request = state.approvals.get(approval_id)
        now = self._clock()
        if request is None or approval_id in state.decisions or now >= request.expires_at:
            raise DecisionRefused(approval_id)
        if state.status is not TaskStatus.AWAITING_APPROVAL:
            raise DecisionRefused(approval_id)
        decision = ApprovalDecision(
            approval_id=approval_id, approved=approved, decided_by=user_id, decided_at=now
        )
        answer = "approved" if approved else "refused"
        try:
            await self._append(
                state,
                ApprovalDecided(decision=decision),
                StatusChanged(status=TaskStatus.RUNNING, reason=f"the user {answer}"),
                wake=True,
            )
        except ConcurrentWrite as error:
            raise DecisionRefused(approval_id) from error  # decided in another window at the same moment

    async def cancel(self, task_id: str) -> None:
        """Stop a task. A worker that runs it is told to stop; otherwise it ends here."""
        for _ in range(_TRIES):
            if await self._tasks.ask_to_cancel(task_id):
                return
            state = await self._tasks.load(task_id)
            if state.status in _ENDED:
                return
            end = StatusChanged(status=TaskStatus.CANCELLED, reason="cancelled by the user")
            try:
                await self._append(state, end)
            except ConcurrentWrite:
                continue  # a worker took the task in the meantime
            await self._tasks.withdraw(task_id)
            return
        raise ConcurrentWrite(task_id)

    async def _append(self, state: TaskState, *events: Event, wake: bool = False) -> None:
        recorded = [
            RecordedEvent(task_id=state.task_id, seq=seq, actor=RUNTIME, at=self._clock(), event=event)
            for seq, event in enumerate(events, start=state.version + 1)
        ]
        for item in recorded:
            state = state.apply(item)
        await self._tasks.append(recorded, wake=wake)
