"""Settings, generated secrets and logs."""

import base64
import json
import logging
import stat
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.init_secrets import create_missing, take_over
from app.core.logs import JsonFormatter
from app.core.settings import Settings, load_settings
from app.schemas.base import Schema

KEY = base64.urlsafe_b64encode(b"k" * 32).decode()
MARKER = "СЕКРЕТНЫЙ-ТЕКСТ-ДОГОВОРА"


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)  # no .env file is found here
    for name in ("QAZLAW_DATABASE_PASSWORD", "QAZLAW_ENCRYPTION_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def test_missing_and_invalid_settings_stop_the_start_with_their_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QAZLAW_ENCRYPTION_KEY", "too-short-a-secret")
    monkeypatch.setenv("QAZLAW_DATABASE_PORT", "many")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    message = str(stopped.value)
    assert "QAZLAW_DATABASE_PASSWORD: Field required" in message
    assert "QAZLAW_ENCRYPTION_KEY: " in message and "QAZLAW_DATABASE_PORT: " in message
    assert "too-short-a-secret" not in message


def test_a_complete_configuration_loads_and_hides_its_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QAZLAW_DATABASE_PASSWORD", "p@ss/word")
    monkeypatch.setenv("QAZLAW_ENCRYPTION_KEY", KEY)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    settings = load_settings()
    assert settings.anthropic_api_key is None
    assert settings.database_url.render_as_string(hide_password=False).startswith(
        "postgresql+asyncpg://qazlaw:p%40ss%2Fword@127.0.0.1:5433/"
    )
    assert "p@ss" not in repr(settings) and KEY not in repr(settings)


def test_production_refuses_insecure_cookies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QAZLAW_DATABASE_PASSWORD", "x")
    monkeypatch.setenv("QAZLAW_ENCRYPTION_KEY", KEY)
    monkeypatch.setenv("QAZLAW_ENVIRONMENT", "production")
    assert Settings().cookie_secure
    monkeypatch.setenv("QAZLAW_COOKIE_SECURE", "false")
    with pytest.raises(ValidationError, match="cookies must be secure"):
        Settings()


def test_secrets_are_random_and_never_replaced(tmp_path: Path) -> None:
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    assert create_missing(first) == ["qazlaw_database_password", "qazlaw_encryption_key"]
    create_missing(second)
    key = (first / "qazlaw_encryption_key").read_text()
    assert len(base64.urlsafe_b64decode(key)) == 32
    assert key != (second / "qazlaw_encryption_key").read_text()
    assert create_missing(first) == []
    assert key == (first / "qazlaw_encryption_key").read_text()
    if sys.platform != "win32":
        assert stat.S_IMODE((first / "qazlaw_encryption_key").stat().st_mode) == 0o400


def test_the_key_of_an_earlier_installation_is_taken_over_only_into_an_empty_one(tmp_path: Path) -> None:
    for nonsense in ("", "ключ", "c2hvcnQ=", KEY[:-4]):
        with pytest.raises(ValueError, match="not an encryption key"):
            take_over(tmp_path, nonsense)
    assert list(tmp_path.iterdir()) == []
    take_over(tmp_path, KEY)
    assert create_missing(tmp_path) == ["qazlaw_database_password"]
    take_over(tmp_path, KEY)  # once more does no harm
    with pytest.raises(ValueError, match="another key"):
        take_over(tmp_path, base64.urlsafe_b64encode(b"1" * 32).decode())
    assert (tmp_path / "qazlaw_encryption_key").read_text() == KEY


def _line(**changes: object) -> dict[str, object]:
    record = logging.makeLogRecord({"name": "app.test", "levelno": 20, "levelname": "INFO", **changes})
    line = JsonFormatter().format(record)
    assert MARKER not in line
    parsed: dict[str, object] = json.loads(line)
    return parsed


def test_only_known_short_fields_are_logged() -> None:
    line = _line(msg="tool_finished", tool="search_law", count=3, clause=MARKER, status={"text": MARKER})
    assert line["event"] == "tool_finished" and line["tool"] == "search_law" and line["count"] == 3
    assert line["fields_left_out"] == 2


def test_message_arguments_are_not_logged() -> None:
    assert _line(msg="could not parse %s", args=(MARKER,))["event"] == "could not parse %s"


def test_only_the_first_line_of_a_message_is_logged() -> None:
    forgotten = f"Task exception was never retrieved\nfuture: <Task exception=ValueError('{MARKER}')>"
    assert _line(msg=forgotten)["event"] == "Task exception was never retrieved"


def test_the_text_of_an_exception_is_not_logged() -> None:
    class Strict(Schema):
        size: int

    try:
        Strict.model_validate({"size": MARKER})
    except ValidationError:
        line = _line(msg="failed", exc_info=sys.exc_info())
    assert line["error"] == "ValidationError"
    assert str(line["at_code"]).count("test_core.py:") == 1
