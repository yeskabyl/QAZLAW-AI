"""bge-m3 on our own CPU: turns text into vectors without sending it to anyone.

The files come from one fixed version of a public repository and are checked against their hashes, so
that vectors made on two computers can be compared.
"""

import hashlib
import os
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from threading import Lock

import httpx
import numpy as np
import onnxruntime
from numpy.typing import NDArray
from tokenizers import Encoding, Tokenizer

from app.ports import PassageTooLong, SearchUnavailable

MODEL_ID = "bge-m3-int8@4de13258"
DIMENSIONS = 1024
MAX_TOKENS = 1024  # the longest passage in our acts has 788

_VERSION = "https://huggingface.co/Xenova/bge-m3/resolve/4de13258303883538bd53b696b452bf8099f0858"
_TOKENS_PER_BATCH = 2048  # padding included; larger batches need more memory and are not faster
_PADDING = 1


@dataclass(frozen=True)
class ModelFile:
    path: str
    size: int
    sha256: str

    @property
    def name(self) -> str:
        return Path(self.path).name


MODEL = ModelFile(
    "onnx/model_int8.onnx",
    568_456_694,
    "a206e10e995aa2a833924bcd725ba5dd6c3425cd34bac3cf2b5677cd2a1c51d6",
)
TOKENIZER = ModelFile(
    "tokenizer.json", 17_082_821, "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790"
)


class ModelMissing(SearchUnavailable):
    """The model files are not in their folder. ``python -m app.cli download-model`` fetches them."""


class OnnxEmbedder:
    """Implements ``Embedder``. The model takes about a gigabyte of memory, so it is loaded on first use."""

    def __init__(self, folder: Path, threads: int | None = None) -> None:
        if missing := [file.name for file in (MODEL, TOKENIZER) if not (folder / file.name).is_file()]:
            raise ModelMissing(f"{', '.join(missing)} not found in {folder}")
        self._folder = folder
        self._threads = threads or min(8, os.cpu_count() or 1)  # more threads gave nothing
        self._loading = Lock()
        self._loaded: tuple[Tokenizer, onnxruntime.InferenceSession] | None = None

    @property
    def model_id(self) -> str:
        return MODEL_ID

    def _model(self) -> tuple[Tokenizer, onnxruntime.InferenceSession]:
        with self._loading:  # calls come from several threads
            if self._loaded is None:
                tokenizer = Tokenizer.from_file(str(self._folder / TOKENIZER.name))
                tokenizer.no_padding()
                tokenizer.no_truncation()
                options = onnxruntime.SessionOptions()
                options.intra_op_num_threads = self._threads
                session = onnxruntime.InferenceSession(
                    str(self._folder / MODEL.name), options, providers=["CPUExecutionProvider"]
                )
                self._loaded = tokenizer, session
            return self._loaded

    def _encode(self, texts: Sequence[str]) -> list[Encoding]:
        encoded: list[Encoding] = self._model()[0].encode_batch(list(texts))
        return encoded

    def embed_passages(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Fails on a text that the model would read only in part: its end could never be found."""
        encoded = self._encode(texts)
        if any(len(item.ids) > MAX_TOKENS for item in encoded):
            raise PassageTooLong(f"a passage has more than {MAX_TOKENS} tokens")
        return self._embed(encoded)

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        encoded = self._encode(texts)
        for item in encoded:
            item.truncate(MAX_TOKENS)
        return self._embed(encoded)

    def _embed(self, encoded: list[Encoding]) -> Sequence[Sequence[float]]:
        vectors: list[Sequence[float]] = [()] * len(encoded)
        for batch in _batches([len(item.ids) for item in encoded]):
            longest = max(len(encoded[index].ids) for index in batch)
            ids = np.full((len(batch), longest), _PADDING, dtype=np.int64)
            for row, index in enumerate(batch):
                ids[row, : len(encoded[index].ids)] = encoded[index].ids
            for index, vector in zip(batch, self._run(ids), strict=True):
                vectors[index] = vector.tolist()
        return vectors

    def _run(self, ids: NDArray[np.int64]) -> NDArray[np.float32]:
        inputs = {"input_ids": ids, "attention_mask": (ids != _PADDING).astype(np.int64)}
        output = self._model()[1].run(None, inputs)
        hidden: NDArray[np.float32] = output[0]
        first = hidden[:, 0] if hidden.ndim == 3 else hidden  # bge-m3 puts the meaning into the first token
        normalised: NDArray[np.float32] = first / np.linalg.norm(first, axis=1, keepdims=True)
        return normalised


@lru_cache(maxsize=1)
def shared_embedder(folder: Path) -> OnnxEmbedder:
    """One copy of the model for the whole process. If the files are missing, the next call looks again."""
    return OnnxEmbedder(folder)


def _batches(lengths: Sequence[int]) -> Iterator[list[int]]:
    """Texts of similar length together, so that little time goes into padding."""
    batch: list[int] = []
    for index in sorted(range(len(lengths)), key=lengths.__getitem__):
        if batch and lengths[index] * (len(batch) + 1) > _TOKENS_PER_BATCH:
            yield batch
            batch = []
        batch.append(index)
    if batch:
        yield batch


def download_model(folder: Path, report: Callable[[str], None] = print) -> None:
    """Fetch the files that are missing. A file with a wrong hash is thrown away."""
    folder.mkdir(parents=True, exist_ok=True)
    for file in (MODEL, TOKENIZER):
        target = folder / file.name
        if target.is_file():
            report(f"{file.name}: already there")
            continue
        report(f"{file.name}: {file.size / 1e6:.0f} MB")
        partial = target.with_suffix(".part")
        digest = hashlib.sha256()
        with (
            httpx.stream("GET", f"{_VERSION}/{file.path}", timeout=60, follow_redirects=True) as answer,
            partial.open("wb") as output,
        ):
            answer.raise_for_status()
            for piece in answer.iter_bytes(1 << 20):
                digest.update(piece)
                output.write(piece)
        if digest.hexdigest() != file.sha256:
            partial.unlink()
            raise ValueError(f"{file.name} is not the file we expect")
        partial.replace(target)
    report("the model is complete")
