"""A task in the hands of one worker: its state, its limits and its trace.

Everything that changes a task goes through here, so there is one place that numbers events, checks them
against the current state and sends messages along the permitted routes.
"""

import asyncio
from uuid import uuid4

from app.harness.contracts import AgentMessage, Body
from app.harness.limits import Meter
from app.harness.trace import Clock, Tracer, utc_now
from app.ports import Journal, TaskStore
from app.schemas.base import AgentId
from app.schemas.state import Actor, Event, RecordedEvent, TaskState, replay


class TaskSession:
    def __init__(
        self, state: TaskState, store: TaskStore, journal: Journal, meter: Meter, clock: Clock = utc_now
    ) -> None:
        self._state = state
        self._store = store
        self._journal = journal
        self._clock = clock
        self._writing = asyncio.Lock()  # steps that run side by side take turns to write
        self.meter = meter
        self.tracer = Tracer(journal, state.task_id, clock)
        self.now = clock

    @property
    def state(self) -> TaskState:
        return self._state

    async def record(self, *events: tuple[Actor, Event]) -> tuple[int, ...]:
        """Append events, all or none, and return their numbers."""
        async with self._writing:
            recorded = [
                RecordedEvent(
                    task_id=self._state.task_id, seq=seq, actor=actor, at=self._clock(), event=event
                )
                for seq, (actor, event) in enumerate(events, start=self._state.version + 1)
            ]
            state = replay(self._state, recorded)  # refuse an impossible change before it is stored
            await self._store.append(recorded)
            self._state = state
        return tuple(item.seq for item in recorded)

    async def send(
        self, sender: AgentId, recipient: AgentId, body: Body, in_reply_to: str | None = None
    ) -> str:
        message = AgentMessage(
            message_id=str(uuid4()),
            task_id=self._state.task_id,
            sender=sender,
            recipient=recipient,
            sent_at=self._clock(),
            in_reply_to=in_reply_to,
            body=body,
        )
        await self._journal.record_message(message)
        return message.message_id
