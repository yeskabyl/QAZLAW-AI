"""An uploaded contract in the real database and on the real disk. Contract, law and model are invented.

The question behind most of these tests: where could the name of a person or the text of a contract come out?
"""

import json
import logging
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core.container import Container
from app.core.logs import configure_logging
from app.database.documents import PostgresDocuments, StoredDocument
from app.database.models import Base
from app.documents import parser
from app.documents.parser import DocumentParser
from app.harness.model import ModelCallFailed
from app.orchestration.markdown import as_markdown
from app.orchestration.workflow import LegalWorkflow
from app.ports import ContractRejected
from app.schemas.base import Language
from app.schemas.contract import Rejection
from app.schemas.run import Failure
from app.schemas.state import TaskRequest, TaskStatus
from app.services.assistant import specialists
from app.services.documents import accept, open_documents
from app.services.reports import Reports
from tests.fakes import ScriptedModel
from tests.integration.test_assistant import AS_OF, Office
from tests.integration.test_law_import import FIRST
from tests.integration.test_law_index import KAZAKH, RUSSIAN
from tests.unit.test_documents import word

pytestmark = pytest.mark.asyncio(loop_scope="session")

NAME, NUMBER, SECRET = "Сарсенова", "851399300123", "неразглашаемые"
CONTRACT = word(
    "Договор от 12.01.2026",
    f"Директор {NAME} Айгерим Маратовна, ИИН {NUMBER}, и работник заключили договор.",
    "1. Работнику дают отпуск.",
    f"2. {NAME} А.М. хранит {SECRET} сведения.",
    "3. Договор действует один год.",
)


@pytest.fixture
async def office(container: Container, tmp_path: Path) -> AsyncIterator[Office]:
    settings = container.settings.model_copy(update={"storage_dir": tmp_path / "documents"})
    changed = Container(settings, container.engine, container.sessions, container.redis)
    office = Office(changed)
    await office.library.add(FIRST, RUSSIAN, KAZAKH)
    yield office


@pytest.fixture
def documents(office: Office) -> PostgresDocuments:
    return open_documents(office.container)


async def upload(office: Office, owner: str, data: bytes = CONTRACT) -> StoredDocument:
    return await accept(office.container, owner, f"Договор {NAME}.docx", data)


async def everything_stored(office: Office) -> str:
    """All rows of all tables as text, and all files."""
    async with office.container.sessions() as session:
        rows = [
            str(row)
            for table in Base.metadata.sorted_tables
            for row in await session.scalars(text(f"SELECT to_jsonb(t)::text FROM {table.name} t"))
        ]
    folder = office.container.settings.storage_dir
    files = [path.name + path.read_bytes().decode("utf-8", "replace") for path in folder.glob("*")]
    return "\n".join([*rows, *files])


async def test_nothing_readable_lies_on_the_disk_or_in_the_database(office: Office) -> None:
    owner = await office.platform.user()
    document = await upload(office, owner)
    await DocumentParser(open_documents(office.container)).parse(document.document_id)
    stored = await everything_stored(office)
    assert document.document_id in stored
    for word_ in (NAME, NUMBER, SECRET, "word/document.xml"):
        assert word_ not in stored
        assert word_.encode().hex() not in stored


async def test_only_the_owner_finds_and_deletes_a_document(
    office: Office, documents: PostgresDocuments
) -> None:
    owner, stranger = await office.platform.user(), await office.platform.user()
    document = await upload(office, owner)
    assert await documents.find(stranger, document.document_id) is None
    assert not await documents.delete(stranger, document.document_id)
    assert await documents.owned_by(stranger) == []
    assert await documents.find(owner, document.document_id) == document
    assert [item.name for item in await documents.owned_by(owner)] == [f"Договор {NAME}.docx"]


async def test_deleting_removes_the_row_and_the_file(office: Office, documents: PostgresDocuments) -> None:
    owner = await office.platform.user()
    document = await upload(office, owner)
    folder = office.container.settings.storage_dir
    assert len(list(folder.iterdir())) == 1
    assert await documents.delete(owner, document.document_id)
    assert list(folder.iterdir()) == []
    assert await documents.file(document.document_id) is None
    with pytest.raises(ContractRejected) as caught:
        await DocumentParser(documents).parse(document.document_id)
    assert caught.value.reason is Rejection.DELETED


async def test_documents_disappear_on_their_last_day_and_forgotten_files_too(
    office: Office, documents: PostgresDocuments
) -> None:
    owner = await office.platform.user()
    old = await upload(office, owner)
    young = await upload(office, owner)
    folder = office.container.settings.storage_dir
    forgotten, half, running = (folder / f"{uuid4()}{end}" for end in (".sealed", ".half", ".sealed"))
    for path in (forgotten, half, running):
        path.write_bytes(b"x")
    long_ago = (datetime.now(UTC) - timedelta(days=2)).timestamp()
    for path in (forgotten, half):
        os.utime(path, (long_ago, long_ago))
    async with office.container.sessions.begin() as session:
        await session.execute(
            text("UPDATE documents SET delete_after = now() - interval '1 minute' WHERE id = :id"),
            {"id": old.document_id},
        )
    assert await documents.sweep(datetime.now(UTC)) == 1
    assert {path.stem for path in folder.iterdir()} == {young.document_id, running.stem}
    assert [item.document_id for item in await documents.owned_by(owner)] == [young.document_id]


async def test_a_contract_is_read_only_once(
    office: Office, documents: PostgresDocuments, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = await upload(office, await office.platform.user())
    first = await DocumentParser(documents).parse(document.document_id)

    def never(*_: object) -> None:
        raise AssertionError("the file was read again")

    monkeypatch.setattr(parser, "read_file", never)
    assert await DocumentParser(documents).parse(document.document_id) == first
    assert first.masked
    assert NAME not in first.model_dump_json()


async def test_a_file_that_is_too_large_is_not_stored(office: Office) -> None:
    owner = await office.platform.user()
    limit = office.container.settings.max_upload_mb * 1024 * 1024
    with pytest.raises(ContractRejected) as caught:
        await upload(office, owner, b"%PDF-" + b"x" * limit)
    assert caught.value.reason is Rejection.TOO_LARGE
    assert not office.container.settings.storage_dir.exists()


def reports(office: Office, documents: PostgresDocuments) -> Reports:
    return Reports(office.platform.tasks, office.platform.journal.read, DocumentParser(documents))


async def review(office: Office, document: StoredDocument, owner: str) -> str:
    request = TaskRequest(
        text="Проверьте договор",
        reply_language=Language.RU,
        as_of=AS_OF,
        document_ids=(document.document_id,),
    )
    return await office.platform.service.create(owner, request)


async def test_the_owner_sees_names_in_the_report_until_the_document_is_deleted(
    office: Office, documents: PostgresDocuments
) -> None:
    owner = await office.platform.user()
    document = await upload(office, owner)
    workflow = LegalWorkflow(office.library.index, office.platform.journal, DocumentParser(documents), None)
    async with office.worker(workflow):
        task_id = await review(office, document, owner)
        assert await office.ends(task_id) is TaskStatus.PARTIAL
    before = await reports(office, documents).view(task_id)
    assert before is not None
    assert [clause.name for clause in before.clauses] == ["фрагмент 1", "1", "2", "3"]
    assert before.clauses[2].text == f"{NAME} А.М. хранит {SECRET} сведения."
    assert before.sources[before.clauses[1].sources[0] - 1].article == "2", "the article about leave"
    assert f"{NAME} А.М." in as_markdown(before)

    await documents.delete(owner, document.document_id)
    after = await reports(office, documents).view(task_id)
    assert after is not None
    assert after.clauses[2].text == f"[PERSON_1] хранит {SECRET} сведения."
    assert NAME not in after.model_dump_json()
    assert NUMBER not in after.model_dump_json()


async def test_no_personal_data_reaches_the_model_the_trace_or_the_logs(
    office: Office, documents: PostgresDocuments, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging()
    logging.getLogger().setLevel(logging.DEBUG)
    model = ScriptedModel(ModelCallFailed(Failure.REFUSED), repeat=True)
    law = office.library.index
    contracts = DocumentParser(documents)
    team = specialists(law, model, "claude-opus-5-6")
    owner = await office.platform.user()
    document = await upload(office, owner)
    async with office.worker(LegalWorkflow(law, office.platform.journal, contracts, team)):
        task_id = await review(office, document, owner)
        assert await office.ends(task_id) is TaskStatus.AWAITING_APPROVAL
        assert model.requests == []
        [request] = (await office.platform.tasks.load(task_id)).approvals.values()
        shown = await office.platform.journal.read(task_id, request.payload_sha256)
        assert shown is not None
        assert SECRET in shown
        await office.platform.service.decide(task_id, request.approval_id, True, owner)
        assert await office.ends(task_id) is TaskStatus.PARTIAL
    sent = json.dumps([request.messages for request in model.requests], ensure_ascii=False, default=str)
    assert SECRET in sent, "the model did get the masked contract"
    contents = [
        await office.platform.journal.read(task_id, ref)
        for span in await office.platform.journal.spans(task_id)
        for ref in (span.input_ref, span.output_ref)
        if ref
    ]
    printed = "".join(capsys.readouterr())
    assert "task_left" in printed
    for place in (sent, shown, printed, *filter(None, contents), await everything_stored(office)):
        assert NAME not in place
        assert NUMBER not in place
    for place in (printed, await everything_stored(office)):
        assert SECRET not in place
