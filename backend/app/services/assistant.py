"""Puts the parts together: the agents, their tools and the search. Also the loop in which tasks are taken."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from app.adapters.claude import ClaudeClient
from app.adapters.embedder import shared_embedder
from app.agents.registry import load_configuration
from app.agents.retrieval import RetrievalAgent
from app.core.container import Container
from app.core.signals import WORK, Signals
from app.database.journal import PostgresJournal
from app.database.law_index import PostgresLawIndex
from app.database.tasks import PostgresTasks
from app.documents.parser import DocumentParser
from app.harness.model import ModelClient
from app.harness.runtime import AgentRuntime
from app.harness.supervisor import Supervisor, Workflow
from app.harness.tools import ToolEngine
from app.orchestration.workflow import LegalWorkflow, Specialists
from app.ports import LawIndex, StoreUnavailable
from app.security.crypto import Cipher
from app.services.documents import open_documents
from app.tools.law import law_tools

log = logging.getLogger(__name__)

_LOOK_AGAIN_S = 2.0
_AFTER_AN_ERROR_S = 5.0


def open_law_index(container: Container) -> PostgresLawIndex:
    folder = container.settings.embedding_dir
    return PostgresLawIndex(container.sessions, lambda: shared_embedder(folder))


def open_journal(container: Container) -> PostgresJournal:
    return PostgresJournal(container.sessions, Cipher(container.settings.encryption_key))


def specialists(law: LawIndex, model: ModelClient, model_name: str) -> Specialists:
    tools = law_tools(RetrievalAgent(law))
    specs, skills = load_configuration(model_name, [tool.spec for tool in tools])
    return Specialists(AgentRuntime(model, ToolEngine(tools), skills), specs)


@asynccontextmanager
async def open_workflow(container: Container) -> AsyncIterator[LegalWorkflow]:
    """With an API key all agents work. Without one, only the search does, and every report says so."""
    settings = container.settings
    law, journal = open_law_index(container), open_journal(container)
    contracts = DocumentParser(open_documents(container))
    if settings.anthropic_api_key is None:
        log.info("no_model_key")
        yield LegalWorkflow(law, journal, contracts, None)
        return
    model = ClaudeClient(settings.anthropic_api_key)
    try:
        yield LegalWorkflow(law, journal, contracts, specialists(law, model, settings.model_name))
    finally:
        await model.close()


async def take_tasks(container: Container, workflow: Workflow) -> None:
    """Runs until it is cancelled. A task in progress is then handed back to the queue."""
    signals = Signals(container.redis)
    tasks = PostgresTasks(container.sessions, signals)
    supervisor = Supervisor(tasks, tasks, open_journal(container), workflow, worker_id=str(uuid4()))
    async with signals.listen(WORK) as listener:
        while True:
            try:
                worked = await supervisor.run_next()
            except StoreUnavailable:
                log.warning("queue_not_available")
                await asyncio.sleep(_AFTER_AN_ERROR_S)
            except Exception as error:  # the edge of a job: the next task must still be taken
                log.error("task_not_settled", extra={"failure": type(error).__name__}, exc_info=error)
                await asyncio.sleep(_AFTER_AN_ERROR_S)
            else:
                if not worked:
                    await listener.wait(_LOOK_AGAIN_S)
