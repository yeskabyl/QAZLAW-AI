"""A finished report as its owner sees it: with the original contract and the real names.

The report itself contains only placeholders. The real values lie with the document. When the document is
deleted, they are gone, and the report stays readable without them.
"""

from collections.abc import Callable, Mapping
from functools import partial
from typing import Any

from app.documents.masking import unmask
from app.documents.parser import DocumentParser
from app.orchestration.view import ReportView, view_of
from app.ports import TaskStore
from app.schemas.contract import Clause, ParsedContract
from app.schemas.report import Report

type Reader = Callable[[str, str], Any]


class Reports:
    """``read`` gets stored content of a task by its reference, see ``PostgresJournal.read``."""

    def __init__(self, tasks: TaskStore, read: Reader, contracts: DocumentParser) -> None:
        self._tasks = tasks
        self._read = read
        self._contracts = contracts

    async def view(self, task_id: str) -> ReportView | None:
        """``None`` as long as there is no report. The caller has checked whose task it is."""
        state = await self._tasks.load(task_id)
        if state.report_id is None:
            return None
        report = Report.model_validate_json(await self._read(task_id, state.report_id))
        clauses, values = await self._contract(task_id, state.contract_ref, state.request.document_ids)
        view = view_of(state.report_id, report, state, clauses)
        return ReportView.model_validate(_deeply(partial(unmask, values=values), view.model_dump()))

    async def _contract(
        self, task_id: str, ref: str | None, document_ids: tuple[str, ...]
    ) -> tuple[tuple[Clause, ...], Mapping[str, str]]:
        if ref is None:
            return (), {}
        if (stored := await self._contracts.stored(document_ids[0])) is not None:
            return stored.original.clauses, stored.values
        masked = ParsedContract.model_validate_json(await self._read(task_id, ref))
        return masked.clauses, {}


def _deeply(change: Callable[[str], str], value: Any) -> Any:
    """Change every text in a structure, whatever field it is in. So no field can be forgotten."""
    if type(value) is str:
        return change(value)
    if isinstance(value, dict):
        return {key: _deeply(change, item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_deeply(change, item) for item in value]
    return value
