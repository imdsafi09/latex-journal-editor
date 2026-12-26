"""Reading and writing text files without surprises."""

from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TextFormat:
    encoding: str = "utf-8"
    bom: bool = False
    newline: str = "\n"


def decode(data: bytes) -> tuple[str, TextFormat]:
    """Decode with the encoding found, normalising newlines to ``\\n``."""
    bom = data.startswith(b"\xef\xbb\xbf")
    if bom:
        data = data[3:]
    try:
        text, enc = data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        # Latin-1 maps every byte, so nothing is lost when written back.
        text, enc = data.decode("latin-1"), "latin-1"
    crlf = text.count("\r\n")
    newline = "\r\n" if crlf and crlf * 2 >= text.count("\n") else "\n"
    return text.replace("\r\n", "\n").replace("\r", "\n"), TextFormat(enc, bom, newline)


def read_text(path: Path) -> str:
    return decode(Path(path).read_bytes())[0]


def read_text_format(path: Path) -> tuple[str, TextFormat]:
    return decode(Path(path).read_bytes())


def encode(text: str, fmt: TextFormat | None = None) -> bytes:
    fmt = fmt or TextFormat()
    if fmt.newline != "\n":
        text = text.replace("\n", fmt.newline)
    try:
        data = text.encode(fmt.encoding)
    except UnicodeEncodeError:
        data = text.encode("utf-8")
    return (b"\xef\xbb\xbf" if fmt.bom else b"") + data


def write_atomic(path: Path, data: bytes) -> None:
    """Write to a temporary file in the same folder, then replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".~", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_text(path: Path, text: str, fmt: TextFormat | None = None) -> None:
    write_atomic(path, encode(text, fmt))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
