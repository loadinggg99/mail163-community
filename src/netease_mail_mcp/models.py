"""Shared data structures and the mailbox protocol; the service layer never touches the network."""
from dataclasses import dataclass
from datetime import date
from typing import Protocol


class MailError(ValueError):
    """A failure message that is safe to show to users. It must not contain credentials, email content or raw server responses."""


@dataclass(frozen=True)
class Header:
    uid: int
    subject: str
    sender: str
    date: str
    unread: bool
    to: str = ""
    cc: str = ""
    message_id: str = ""
    references: str = ""
    reply_to: str = ""


@dataclass(frozen=True)
class Folder:
    name: str
    flags: tuple[str, ...] = ()
    delimiter: str = "/"


@dataclass(frozen=True)
class Body:
    text: str
    truncated: bool
    attachments: list[str]


@dataclass(frozen=True)
class Attachment:
    attachment_id: str
    filename: str
    content_type: str
    size: int | None = None
    encoding: str = ""


class Mailbox(Protocol):
    """Backend contract: find candidate UIDs, fetch headers in batches, and fetch a body only when the user reads one email.

    epoch identifies one generation of a folder (UIDVALIDITY in the real backend).
    before_uid is an exclusive upper bound. headers may omit UIDs removed by another
    client. All read operations must keep the unread flag unchanged.
    """
    epoch: str

    def candidates(self, since: date | None, before: date | None, unread_only: bool,
                   before_uid: int | None) -> list[int]: ...

    def headers(self, uids: list[int]) -> dict[int, Header]: ...

    def body(self, uid: int) -> Body: ...

    def folders(self) -> list[Folder]: ...

    def stats(self) -> dict: ...

    def attachments(self, uid: int) -> list[Attachment]: ...

    def attachment(self, uid: int, attachment_id: str, max_bytes: int) -> tuple[Attachment, bytes]: ...

    def mark(self, uids: list[int], read: bool) -> int: ...

    def move(self, uids: list[int], folder: str) -> int: ...

    def trash_folder(self) -> str: ...

    def create_folder(self, name: str) -> None: ...

    def append_draft(self, raw: bytes) -> int: ...
