"""What kind of file is this, and may it be opened at all? The name and the browser's word do not count."""

import io
import re
import zipfile
from typing import Literal

from app.ports import ContractRejected
from app.schemas.contract import Rejection

type FileKind = Literal["pdf", "docx"]

_OLD_WORD = bytes.fromhex("d0cf11e0a1b11ae1")  # .doc, and also every Office file with a password
_MAIN_PART = re.compile(r"word/document\d*\.xml")
_MAX_FILES = 5_000
_MAX_UNPACKED = 200 * 1024 * 1024


def kind_of(data: bytes) -> FileKind:
    """Raises ``ContractRejected``."""
    if b"%PDF-" in data[:1024]:
        return "pdf"
    if data.startswith(_OLD_WORD):
        raise ContractRejected(Rejection.OLD_OR_LOCKED_WORD)
    if not data.startswith(b"PK\x03\x04"):
        raise ContractRejected(Rejection.WRONG_TYPE)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            files = archive.infolist()
    except (zipfile.BadZipFile, ValueError, NotImplementedError) as error:
        raise ContractRejected(Rejection.BROKEN) from error
    names = [item.filename for item in files]
    if "[Content_Types].xml" not in names or not any(map(_MAIN_PART.fullmatch, names)):
        raise ContractRejected(Rejection.WRONG_TYPE)
    # The unpacking stops at the size that is stated here, so a file cannot hide a bigger one.
    if len(files) > _MAX_FILES or sum(item.file_size for item in files) > _MAX_UNPACKED:
        raise ContractRejected(Rejection.TOO_LARGE)
    if any(name.lower().endswith("vbaproject.bin") for name in names):
        raise ContractRejected(Rejection.MACROS)
    return "docx"
