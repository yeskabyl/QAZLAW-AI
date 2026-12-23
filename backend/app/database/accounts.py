"""Users and their signed-in browsers."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import AwareDatetime
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app.database.engine import Sessions
from app.database.models import Session, User
from app.database.tasks import transaction
from app.schemas.base import NonEmpty, Schema


class SignedIn(Schema):
    user_id: NonEmpty
    email: NonEmpty
    csrf_token: NonEmpty  # has to come back with every request that changes something
    expires_at: AwareDatetime


class AccountExists(Exception):
    """This address is taken."""


def normal(email: str) -> str:
    return email.strip().lower()


def _digest(token: str) -> str:
    """The token has 256 random bits, so a plain hash is enough: there is nothing to guess."""
    return hashlib.sha256(token.encode()).hexdigest()


class PostgresAccounts:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def add(self, email: str, password_hash: str) -> str:
        user = User(email=normal(email), password_hash=password_hash)
        try:
            async with transaction(self._sessions) as session:
                session.add(user)
        except IntegrityError as error:
            raise AccountExists from error
        return str(user.id)

    async def set_password(self, email: str, password_hash: str) -> bool:
        """Signs the user out everywhere. ``False``: there is no such user."""
        return await self._change(email, password_hash=password_hash)

    async def set_disabled(self, email: str, disabled: bool) -> bool:
        return await self._change(email, disabled=disabled)

    async def id_of(self, email: str) -> str | None:
        async with transaction(self._sessions) as session:
            user_id = await session.scalar(select(User.id).where(User.email == normal(email)))
        return str(user_id) if user_id else None

    async def remove(self, user_id: str) -> None:
        """With everything that belongs to the user in the database."""
        async with transaction(self._sessions) as session:
            await session.execute(delete(User).where(User.id == UUID(user_id)))

    async def _change(self, email: str, **values: object) -> bool:
        async with transaction(self._sessions) as session:
            user_id = await session.scalar(
                update(User).where(User.email == normal(email)).values(values).returning(User.id)
            )
            await session.execute(delete(Session).where(Session.user_id == user_id))
        return user_id is not None

    async def credentials(self, email: str) -> tuple[str, str] | None:
        """The user's ID and password hash."""
        async with transaction(self._sessions) as session:
            user = await session.scalar(select(User).where(User.email == normal(email), ~User.disabled))
            return (str(user.id), user.password_hash) if user else None

    async def open_session(self, user_id: str, hours: int) -> str:
        """Returns the secret for the cookie. It is not stored and cannot be read again."""
        token = secrets.token_urlsafe(32)
        async with transaction(self._sessions) as session:
            session.add(
                Session(
                    token_sha256=_digest(token),
                    user_id=UUID(user_id),
                    csrf_token=secrets.token_urlsafe(32),
                    expires_at=datetime.now(UTC) + timedelta(hours=hours),
                )
            )
        return token

    async def signed_in(self, token: str) -> SignedIn | None:
        async with transaction(self._sessions) as session:
            row = (
                await session.execute(
                    select(User.id, User.email, Session.csrf_token, Session.expires_at)
                    .join(User, User.id == Session.user_id)
                    .where(
                        Session.token_sha256 == _digest(token),
                        Session.expires_at > datetime.now(UTC),
                        ~User.disabled,
                    )
                )
            ).one_or_none()
        if row is None:
            return None
        return SignedIn(
            user_id=str(row.id), email=row.email, csrf_token=row.csrf_token, expires_at=row.expires_at
        )

    async def close_session(self, token: str) -> None:
        async with transaction(self._sessions) as session:
            await session.execute(delete(Session).where(Session.token_sha256 == _digest(token)))

    async def sweep(self, now: datetime) -> None:
        """Forget sessions that have run out."""
        async with transaction(self._sessions) as session:
            await session.execute(delete(Session).where(Session.expires_at <= now))
