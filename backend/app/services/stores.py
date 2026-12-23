"""Opens the stores that both processes use. The API imports this and never the model or the search."""

from app.core.container import Container
from app.core.signals import Signals
from app.database.accounts import PostgresAccounts
from app.database.documents import PostgresDocuments
from app.database.journal import PostgresJournal
from app.database.law import PostgresLibrary
from app.database.tasks import PostgresTasks
from app.documents.parser import DocumentParser
from app.security.crypto import Cipher
from app.services.reports import Reports


def open_accounts(container: Container) -> PostgresAccounts:
    return PostgresAccounts(container.sessions)


def open_tasks(container: Container) -> PostgresTasks:
    return PostgresTasks(container.sessions, Signals(container.redis))


def open_journal(container: Container) -> PostgresJournal:
    return PostgresJournal(container.sessions, Cipher(container.settings.encryption_key))


def open_documents(container: Container) -> PostgresDocuments:
    settings = container.settings
    return PostgresDocuments(container.sessions, Cipher(settings.encryption_key), settings.storage_dir)


def open_library(container: Container) -> PostgresLibrary:
    return PostgresLibrary(container.sessions)


def open_reports(container: Container) -> Reports:
    contracts = DocumentParser(open_documents(container))
    return Reports(open_tasks(container), open_journal(container).read, contracts)
