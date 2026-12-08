"""Outgoing attachment intake: one allow-listed directory, hard caps, MIME sniffing.

The directory is a jail, not a convenience. A path taken from an inbound email
would turn sending into remote file exfiltration, so callers must only pass
paths that their own code produced or that the account owner typed.
Relative paths resolve inside the allowed directory; symlinks are followed
before the check, so they cannot escape it either.
"""
import mimetypes
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .models import MailError

DIR_ENV = "NETEASE_OUTBOX_DIR"
MAX_FILES = 5
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 10 * 1024 * 1024
_BAD_NAME = re.compile(r"[\x00-\x1f\x7f]")
_MEBIBYTE = 1024 * 1024


@dataclass(frozen=True)
class Outgoing:
    """One validated attachment, already read into memory."""

    filename: str
    data: bytes
    maintype: str
    subtype: str

    @property
    def size(self) -> int:
        return len(self.data)

    @property
    def content_type(self) -> str:
        return f"{self.maintype}/{self.subtype}"


def _root() -> Path:
    raw = os.environ.get(DIR_ENV, "").strip()
    if not raw:
        raise MailError(f"未配置 {DIR_ENV}，无法发送附件。")
    try:
        root = Path(raw).expanduser().resolve(strict=True)
    except OSError:
        raise MailError(f"{DIR_ENV} 指向的路径不存在。") from None
    if not root.is_dir():
        raise MailError(f"{DIR_ENV} 必须是目录。")
    return root


def _resolve(raw: str, root: Path) -> Path:
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        raise MailError("附件路径无效。")
    path = Path(raw.strip()).expanduser()
    if not path.is_absolute():
        path = root / path
    try:
        real = path.resolve(strict=True)
    except OSError:
        raise MailError(f"附件不存在或无法读取：{path.name}")
    if real == root or root not in real.parents:
        raise MailError(f"附件不在 {DIR_ENV} 目录内，已拒绝：{path.name}")
    return real


def from_paths(paths: list[str] | None) -> list[Outgoing]:
    """Validate and read every path, or raise MailError on the first problem."""
    if paths is None:
        return []
    if not isinstance(paths, list):
        raise MailError("attachments 必须是文件路径列表。")
    if not paths:
        return []
    if len(paths) > MAX_FILES:
        raise MailError(f"attachments 最多 {MAX_FILES} 个文件。")
    root = _root()
    items: list[Outgoing] = []
    total = 0
    for raw in paths:
        real = _resolve(raw, root)
        if not real.is_file():
            raise MailError(f"附件不是普通文件：{real.name}")
        if _BAD_NAME.search(real.name):
            raise MailError(f"附件文件名含非法字符：{real.name!r}")
        size = real.stat().st_size
        if size == 0:
            raise MailError(f"附件为空：{real.name}")
        if size > MAX_FILE_BYTES:
            raise MailError(f"附件超过 {MAX_FILE_BYTES // _MEBIBYTE} MiB：{real.name}")
        data = real.read_bytes()
        if len(data) > MAX_FILE_BYTES:
            raise MailError(f"附件超过 {MAX_FILE_BYTES // _MEBIBYTE} MiB：{real.name}")
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise MailError(f"附件总大小超过 {MAX_TOTAL_BYTES // _MEBIBYTE} MiB。")
        guessed = mimetypes.guess_type(real.name)[0] or "application/octet-stream"
        maintype, _, subtype = guessed.partition("/")
        items.append(Outgoing(filename=real.name, data=data,
                              maintype=maintype or "application",
                              subtype=subtype or "octet-stream"))
    return items
