from dataclasses import dataclass
from datetime import date
from typing import Protocol


class MailError(ValueError):
    """User-facing error. Never include credentials or raw server responses."""


@dataclass(frozen=True)
class Header:
    uid: int
    subject: str
    sender: str
    date: str
    unread: bool


@dataclass(frozen=True)
class Body:
    text: str
    truncated: bool
    attachments: list[str]


class Mailbox(Protocol):
    epoch: str

    def candidates(self, since: date | None, before: date | None, unread_only: bool,
                   before_uid: int | None) -> list[int]: ...

    def headers(self, uids: list[int]) -> dict[int, Header]: ...

    def body(self, uid: int) -> Body: ...
