"""Removing a user, which reaches beyond the database."""

from app.core.container import Container
from app.services.stores import open_accounts, open_documents


async def remove_user(container: Container, email: str) -> bool:
    """The account, its tasks and reports, and the files of its contracts. ``False``: no such user."""
    accounts, documents = open_accounts(container), open_documents(container)
    user_id = await accounts.id_of(email)
    if user_id is None:
        return False
    for document in await documents.owned_by(user_id):
        await documents.delete(user_id, document.document_id)
    await accounts.remove(user_id)
    return True
