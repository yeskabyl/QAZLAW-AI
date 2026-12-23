"""A whole task without a database: only the place for its events is different, everything else is real.

The measurements run hundreds of tasks. In the database they would stand among the tasks of a person.
"""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.documents.parser import contract_from
from app.documents.process import read_file
from app.evaluation.layouts import LAYOUTS, Sample
from app.harness.approvals import ApprovalNeeded
from app.harness.contracts import AgentMessage, TraceSpan
from app.harness.limits import Meter
from app.harness.session import TaskSession
from app.harness.trace import Clock, utc_now
from app.orchestration.workflow import LegalWorkflow, Specialists
from app.ports import ConcurrentWrite, ContractRejected, LawIndex
from app.schemas.approval import ApprovalDecision
from app.schemas.contract import ParsedContract, Rejection
from app.schemas.report import Report
from app.schemas.run import Budget
from app.schemas.state import (
    RUNTIME,
    ApprovalDecided,
    ApprovalRequested,
    RecordedEvent,
    StatusChanged,
    TaskRequest,
    TaskState,
    TaskStatus,
    replay,
)


class MemoryStore:
    """Implements ``TaskStore`` for one task."""

    def __init__(self, request: TaskRequest) -> None:
        self.request = request
        self.log: list[RecordedEvent] = []

    async def create(self, task_id: str, owner_id: str, request: TaskRequest) -> None:
        raise NotImplementedError("the constructor gets the request")

    async def load(self, task_id: str) -> TaskState:
        return replay(TaskState(task_id=task_id, request=self.request), self.log)

    async def append(self, events: Sequence[RecordedEvent]) -> None:
        if events[0].seq != len(self.log) + 1:
            raise ConcurrentWrite
        self.log.extend(events)

    async def events(self, task_id: str, after: int = 0) -> Sequence[RecordedEvent]:
        return self.log[after:]


class MemoryJournal:
    """Implements ``Journal``."""

    def __init__(self) -> None:
        self.spans: list[TraceSpan] = []
        self.messages: list[AgentMessage] = []
        self.contents: dict[str, str] = {}

    async def record_span(self, span: TraceSpan) -> None:
        self.spans.append(span)

    async def record_message(self, message: AgentMessage) -> None:
        self.messages.append(message)

    async def keep(self, task_id: str, content: str) -> str:
        ref = hashlib.sha256(content.encode()).hexdigest()
        self.contents[ref] = content
        return ref

    def of_kind(self, kind: str) -> list[TraceSpan]:
        return [span for span in self.spans if span.kind == kind]


async def start(
    request: TaskRequest, budget: Budget, journal: MemoryJournal, clock: Clock = utc_now
) -> TaskSession:
    """A task that a worker has just taken."""
    store = MemoryStore(request)
    session = TaskSession(await store.load("evaluation"), store, journal, Meter(budget), clock)
    await session.record((RUNTIME, StatusChanged(status=TaskStatus.RUNNING, reason="started")))
    return session


class SampleContracts:
    """Implements ``ContractParser``: the invented contracts, each in the first layout that fits it."""

    def __init__(self, samples: Sequence[Sample] = ()) -> None:
        self._samples: Mapping[str, Sample] = {sample.name: sample for sample in samples}
        self._parsed: dict[str, ParsedContract] = {}

    async def parse(self, document_id: str) -> ParsedContract:
        if document_id not in self._samples:
            raise ContractRejected(Rejection.DELETED)
        if document_id not in self._parsed:
            sample = self._samples[document_id]
            layout = next(item for item in LAYOUTS if item.fits(sample))
            read = read_file(layout.kind, layout.make(sample))
            self._parsed[document_id] = contract_from(document_id, read).masked
        return self._parsed[document_id]


@dataclass(frozen=True)
class DoneTask:
    state: TaskState
    report: Report


class Bench:
    """The real workflow, for tasks that nobody keeps."""

    def __init__(
        self, law: LawIndex, samples: Sequence[Sample] = (), team: Specialists | None = None
    ) -> None:
        self.contracts = SampleContracts(samples)
        self.journal = MemoryJournal()
        self._workflow = LegalWorkflow(law, self.journal, self.contracts, team)

    async def run(self, request: TaskRequest) -> DoneTask:
        session = await start(request, self._workflow.budget_for(request), self.journal)
        try:
            await self._workflow.run(session)
        except ApprovalNeeded as asked:
            # These contracts are invented. Who starts a measurement with a model allows it by doing so.
            decision = ApprovalDecision(
                approval_id=asked.request.approval_id,
                approved=True,
                decided_by="measurement",
                decided_at=session.now(),
            )
            await session.record(
                (RUNTIME, ApprovalRequested(request=asked.request)),
                (RUNTIME, ApprovalDecided(decision=decision)),
            )
            await self._workflow.run(session)
        if session.state.report_id is None:
            raise RuntimeError("the workflow ended without a report")
        report = Report.model_validate_json(self.journal.contents[session.state.report_id])
        return DoneTask(session.state, report)
