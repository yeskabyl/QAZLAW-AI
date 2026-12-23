"""Who is asking, and may they? Signing in and out.

Every route of the API needs a session, except signing in and the health checks. A session is a cookie that
scripts cannot read. Requests that change something also need a token that only our own page knows.
"""

import asyncio
import hmac
from collections import Counter
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import AwareDatetime, Field

from app.api.errors import ApiError
from app.core.container import Container
from app.core.settings import Settings
from app.database.accounts import SignedIn, normal
from app.schemas.base import Schema
from app.security.limits import MOST_LIVE, REQUESTS, SIGN_IN, SIGN_IN_ALL, Limit, Limiter
from app.security.passwords import LONGEST, is_correct
from app.services.stores import open_accounts

_ONLY_READS = frozenset({"GET", "HEAD", "OPTIONS"})


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


def get_limiter(request: Request) -> Limiter:
    limiter: Limiter = request.app.state.limiter
    return limiter


ContainerDep = Annotated[Container, Depends(get_container)]
LimiterDep = Annotated[Limiter, Depends(get_limiter)]


def cookie_name(settings: Settings) -> str:
    """With this prefix a browser accepts the cookie only over HTTPS and only from this very host."""
    return "__Host-qazlaw_session" if settings.cookie_secure else "qazlaw_session"


async def within(limiter: Limiter, limit: Limit, who: str) -> None:
    if (wait := await limiter.hit(limit, who)) is not None:
        raise ApiError(429, "too_many_requests", f"Too many requests. Try again in {wait} seconds", wait)


def from_our_page(request: Request) -> None:
    """Browsers say where a request comes from. Another site must not even sign somebody in here."""
    if request.method not in _ONLY_READS:
        origin = request.headers.get("sec-fetch-site", "same-origin")
        if origin not in ("same-origin", "none"):
            raise ApiError(403, "foreign_page", "This request came from another site")


async def session_of(request: Request, container: Container) -> SignedIn | None:
    token = request.cookies.get(cookie_name(container.settings))
    return await open_accounts(container).signed_in(token) if token else None


async def signed_in(request: Request, container: ContainerDep, limiter: LimiterDep) -> SignedIn:
    from_our_page(request)
    account = await session_of(request, container)
    if account is None:
        raise ApiError(401, "not_signed_in", "Sign in first")
    if request.method not in _ONLY_READS:
        sent = request.headers.get("x-csrf-token", "")
        if not hmac.compare_digest(sent.encode(), account.csrf_token.encode()):
            raise ApiError(403, "wrong_token", "Send the token of this session in X-CSRF-Token")
    await within(limiter, REQUESTS, account.user_id)
    return account


AccountDep = Annotated[SignedIn, Depends(signed_in)]


async def live_connection(request: Request, account: AccountDep) -> AsyncIterator[None]:
    """One of the few that a user may keep open. Each asks the database every two seconds for as long as it
    lives, and the limit for requests counts only its beginning."""
    live: Counter[str] = request.app.state.live
    if live[account.user_id] >= MOST_LIVE:
        raise ApiError(429, "too_many_requests", f"At most {MOST_LIVE} live connections at once", 3)
    live[account.user_id] += 1
    try:
        yield
    finally:
        live[account.user_id] -= 1


class Credentials(Schema):
    email: Annotated[str, Field(min_length=3, max_length=254)]
    password: Annotated[str, Field(min_length=1, max_length=LONGEST)]


class AccountView(Schema):
    email: str
    csrf_token: str
    session_ends: AwareDatetime


def _shown(account: SignedIn) -> AccountView:
    return AccountView(email=account.email, csrf_token=account.csrf_token, session_ends=account.expires_at)


auth = APIRouter(prefix="/auth", tags=["session"])


@auth.post("/login")
async def login(
    request: Request, response: Response, body: Credentials, container: ContainerDep, limiter: LimiterDep
) -> AccountView:
    from_our_page(request)
    settings, accounts, email = container.settings, open_accounts(container), normal(body.email)
    await within(limiter, SIGN_IN_ALL, "everybody")
    await within(limiter, SIGN_IN, email)
    known = await accounts.credentials(email)
    correct = await asyncio.to_thread(is_correct, body.password, known[1] if known else None)
    if known is None or not correct:
        raise ApiError(401, "wrong_credentials", "The address or the password is wrong")
    await limiter.forget(SIGN_IN, email)
    if old := request.cookies.get(cookie_name(settings)):
        await accounts.close_session(old)
    token = await accounts.open_session(known[0], settings.session_hours)
    account = await accounts.signed_in(token)
    if account is None:
        raise ApiError(401, "wrong_credentials", "The address or the password is wrong")
    response.set_cookie(
        cookie_name(settings),
        token,
        max_age=settings.session_hours * 3600,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )
    return _shown(account)


@auth.get("/me")
async def me(account: AccountDep) -> AccountView:
    return _shown(account)


@auth.post("/logout", status_code=204)
async def logout(request: Request, response: Response, account: AccountDep, container: ContainerDep) -> None:
    name = cookie_name(container.settings)
    await open_accounts(container).close_session(request.cookies[name])
    response.delete_cookie(
        name, path="/", secure=container.settings.cookie_secure, httponly=True, samesite="strict"
    )
