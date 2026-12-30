"""Finished reports, and what the platform knows."""

from collections.abc import Sequence
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import AwareDatetime

from app.api.access import AccountDep, ContainerDep
from app.api.errors import not_found
from app.api.tasks import today
from app.core import heartbeat
from app.database.law import NewestEdition
from app.orchestration.markdown import as_markdown
from app.orchestration.phrases import MODEL_PROVIDER
from app.orchestration.view import ReportView
from app.schemas.base import Language, NonEmpty, Schema, Sha256
from app.services.stores import open_library, open_reports, open_tasks

reports = APIRouter(prefix="/reports", tags=["reports"])
platform = APIRouter(tags=["platform"])


@reports.get("/{report_id}")
async def one_report(report_id: Sha256, account: AccountDep, container: ContainerDep) -> ReportView:
    task_id = await open_tasks(container).of_report(account.user_id, report_id)
    view = await open_reports(container).view(task_id) if task_id else None
    if view is None:
        raise not_found()
    return view


@reports.get("/{report_id}/markdown")
async def as_file(report_id: Sha256, account: AccountDep, container: ContainerDep) -> Response:
    view = await one_report(report_id, account, container)
    name = f"qazlaw-{view.created_at:%Y-%m-%d}-{view.task_id[:8]}.md"
    return Response(
        as_markdown(view),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


class PlatformStatus(Schema):
    worker: heartbeat.Pulse | Literal["absent", "unknown"]
    model_provider: NonEmpty  # who receives the text of a question, if a model is connected
    laws_checked_at: AwareDatetime | None
    max_upload_mb: int
    document_days: int  # after which an uploaded contract is deleted


@platform.get("/status")
async def status(account: AccountDep, container: ContainerDep) -> PlatformStatus:
    return PlatformStatus(
        worker=await heartbeat.pulse(container.redis),
        model_provider=MODEL_PROVIDER,
        laws_checked_at=await open_library(container).last_check(),
        max_upload_mb=container.settings.max_upload_mb,
        document_days=container.settings.document_days,
    )


@platform.get("/laws")
async def laws(
    account: AccountDep, container: ContainerDep, language: Literal[Language.RU, Language.KZ] = Language.RU
) -> Sequence[NewestEdition]:
    """The acts that we cover. Nothing else is searched."""
    return await open_library(container).newest(language, until=today())
