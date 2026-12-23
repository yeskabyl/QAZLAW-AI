"""Cutting articles into passages, and reading them with the model. The model itself is not needed here."""

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

import httpx
import numpy as np
import pytest
from numpy.typing import NDArray

from app.adapters import embedder
from app.adapters.embedder import MODEL, TOKENIZER, ModelFile, ModelMissing, OnnxEmbedder, download_model
from app.knowledge.chunks import LONGEST_PASSAGE, split_article, to_embed
from app.ports import PassageTooLong


def words(count: int, word: str = "слово") -> str:
    return " ".join([word] * count) + "."


def test_a_short_article_stays_whole() -> None:
    assert split_article("Название", "1. Первый.\n2. Второй.") == ("1. Первый.\n2. Второй.",)


@pytest.mark.parametrize(
    "text",
    [
        "\n".join(f"{number}. {words(100)}" for number in range(1, 8)),
        "1. " + "\n".join(f"{number}) {words(80)}" for number in range(1, 12)),
        "1. " + " ".join(words(30) for _ in range(20)),  # one paragraph of many sentences
        words(900),  # one sentence without any place to cut
    ],
)
def test_passages_hold_the_whole_text_and_fit(text: str) -> None:
    passages = split_article("Название", text)
    assert len(passages) > 1
    assert all(len(to_embed("Название", passage)) <= LONGEST_PASSAGE for passage in passages)
    assert re.sub(r"\s+", " ", " ".join(passages)) == re.sub(r"\s+", " ", text)


def test_a_long_article_is_cut_between_its_paragraphs() -> None:
    text = "\n".join(f"{number}. {words(150)}" for number in range(1, 5))
    assert [passage[:2] for passage in split_article("", text)] == ["1.", "3."]


def test_the_library_of_the_model_is_told_to_report_nothing_before_it_is_loaded() -> None:
    code = """
import os, sys
class Look:
    def find_spec(self, name, path, target=None):
        if name == "onnxruntime":
            print(os.environ.get("ORT_DISABLE_TELEMETRY"))
sys.meta_path.insert(0, Look())
import app.adapters.embedder
"""
    environment = {name: value for name, value in os.environ.items() if name != "ORT_DISABLE_TELEMETRY"}
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).parents[2],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout == "1\n"


class FakeModel(OnnxEmbedder):
    """One token for each word. The "vector" of a text is its number of tokens."""

    def __init__(self, folder: Path) -> None:
        for file in (MODEL, TOKENIZER):
            (folder / file.name).write_bytes(b"")
        super().__init__(folder)
        self.batches: list[tuple[int, int]] = []

    def _encode(self, texts):  # type: ignore[no-untyped-def]
        return [_Encoding(text) for text in texts]

    def _run(self, ids: NDArray[np.int64]) -> NDArray[np.float32]:
        self.batches.append((ids.shape[0], ids.shape[1]))
        return np.asarray((ids != 1).sum(axis=1, keepdims=True), dtype=np.float32)


class _Encoding:
    def __init__(self, text: str) -> None:
        self.ids = [7] * len(text.split())

    def truncate(self, length: int) -> None:
        self.ids = self.ids[:length]


def test_vectors_come_back_in_the_order_of_the_texts(tmp_path: Path) -> None:
    model = FakeModel(tmp_path)
    lengths = [900, 3, 500, 40, 1000, 7, 600, 41]
    vectors = model.embed_passages([words(length) for length in lengths])
    assert [vector[0] for vector in vectors] == lengths
    assert all(texts * longest <= 2048 for texts, longest in model.batches)
    assert len(model.batches) < len(lengths)


def test_a_passage_that_the_model_cannot_read_whole_is_refused_but_a_long_question_is_cut(
    tmp_path: Path,
) -> None:
    model = FakeModel(tmp_path)
    with pytest.raises(PassageTooLong):
        model.embed_passages([words(1025)])
    assert model.embed_queries([words(1025)]) == [[1024.0]]


def test_without_the_model_files_nothing_starts(tmp_path: Path) -> None:
    with pytest.raises(ModelMissing, match=r"model_int8\.onnx, tokenizer\.json not found"):
        OnnxEmbedder(tmp_path)


def test_a_downloaded_file_with_another_content_is_thrown_away(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good, asked = b"tokenizer", []
    digest = hashlib.sha256(good).hexdigest()

    def stream(method: str, url: str, **_: object) -> object:
        asked.append(url)
        content = b"changed" if url.endswith(".onnx") and len(asked) == 1 else good
        return httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=content))
        ).stream(method, url)

    monkeypatch.setattr(httpx, "stream", stream)
    monkeypatch.setattr(embedder, "MODEL", ModelFile("onnx/model_int8.onnx", 9, digest))
    monkeypatch.setattr(embedder, "TOKENIZER", ModelFile("tokenizer.json", 9, digest))

    with pytest.raises(ValueError, match=r"model_int8\.onnx is not the file we expect"):
        download_model(tmp_path, report=lambda _: None)
    assert list(tmp_path.iterdir()) == []

    download_model(tmp_path, report=lambda _: None)
    download_model(tmp_path, report=lambda _: None)  # everything is there, so nothing is fetched
    assert sorted(file.name for file in tmp_path.iterdir()) == ["model_int8.onnx", "tokenizer.json"]
    assert len(asked) == 3
