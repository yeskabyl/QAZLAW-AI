"""The reader behind a socket, as it runs in its own container. Windows has no such sockets in Python."""

import socket
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from app.documents import apart
from app.documents.apart import read_apart, serve
from app.documents.process import read_file
from app.ports import ContractRejected, ReaderUnavailable
from app.schemas.contract import Rejection
from tests.unit.test_documents import pdf, word


def test_without_a_reader_the_work_can_be_repeated_later(tmp_path: Path) -> None:
    with pytest.raises(ReaderUnavailable):
        read_apart(tmp_path / "nobody", "pdf", b"x")


if sys.platform != "win32":

    @pytest.fixture
    def address(tmp_path: Path) -> Path:
        """A reader that listens. The name must be short: the system allows about 100 letters."""
        place = tmp_path / "s"
        place.write_text("left by a container that was stopped")
        threading.Thread(target=serve, args=(place,), daemon=True).start()
        for _ in range(200):
            with socket.socket(socket.AF_UNIX) as knock:  # like the health check
                if knock.connect_ex(str(place)) == 0:
                    return place
            threading.Event().wait(0.02)
        raise AssertionError("the reader does not listen")

    def test_a_file_comes_back_as_if_the_worker_had_read_it(address: Path) -> None:
        for kind, data in (("docx", word("1. Первый", "2. Второй")), ("pdf", pdf("1. First"))):
            assert read_apart(address, kind, data) == read_file(kind, data)  # type: ignore[arg-type]

    def test_the_health_check_starts_no_reading(address: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        asked: list[bytes] = []

        def answers(kind: str, data: bytes) -> bytes:
            asked.append(data)
            return b'{"lines": [], "warnings": []}'

        monkeypatch.setattr(apart, "answer_to", answers)
        for _ in range(3):
            with socket.socket(socket.AF_UNIX) as knock:
                knock.connect(str(address))
        read_apart(address, "pdf", b"a file")
        assert asked == [b"a file"]

    def test_a_reason_comes_back_too(address: Path) -> None:
        for data, reason in ((pdf("x", protect=True), Rejection.PASSWORD), (b"%PDF-", Rejection.BROKEN)):
            with pytest.raises(ContractRejected) as caught:
                read_apart(address, "pdf", data)
            assert caught.value.reason is reason

    @pytest.fixture
    def answers(tmp_path: Path) -> Iterator[Callable[[Callable[[socket.socket], None]], Path]]:
        """A reader that was taken over, or one that dies."""
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(tmp_path / "s"))
            listener.listen()

            def behave(how: Callable[[socket.socket], None]) -> Path:
                def once() -> None:
                    connection, _ = listener.accept()
                    with connection:
                        while connection.recv(1000):
                            pass
                        how(connection)

                threading.Thread(target=once, daemon=True).start()
                return tmp_path / "s"

            yield behave

    def test_a_reader_that_dies_says_nothing_about_the_file(
        answers: Callable[[Callable[[socket.socket], None]], Path],
    ) -> None:
        with pytest.raises(ReaderUnavailable):
            read_apart(answers(lambda connection: None), "pdf", b"x")

    def test_an_answer_without_an_end_is_given_up(
        answers: Callable[[Callable[[socket.socket], None]], Path], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def talks(connection: socket.socket) -> None:
            while True:
                try:
                    connection.sendall(b" " * 1000)
                except OSError:
                    return

        def drips(connection: socket.socket) -> None:
            while True:
                try:
                    connection.sendall(b" ")
                except OSError:
                    return
                threading.Event().wait(0.05)

        monkeypatch.setattr(apart, "_LONGEST_ANSWER", 100_000)
        with pytest.raises(ReaderUnavailable, match="does not end"):
            read_apart(answers(talks), "pdf", b"x")
        monkeypatch.setattr(apart, "TIME_LIMIT_S", 0)
        monkeypatch.setattr(apart, "_PATIENCE_S", 0.4)
        with pytest.raises(ReaderUnavailable, match="Timeout"):
            read_apart(answers(drips), "pdf", b"x")

    def test_what_comes_back_is_not_trusted(
        answers: Callable[[Callable[[socket.socket], None]], Path],
    ) -> None:
        with pytest.raises(ContractRejected) as caught:
            read_apart(answers(lambda it: it.sendall(b'{"lines": "all", "warnings": []}')), "pdf", b"x")
        assert caught.value.reason is Rejection.BROKEN
