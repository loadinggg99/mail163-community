"""模拟邮箱和 IMAP 共用的数据结构与接口；业务层只依赖这里，不关心网络。"""
from dataclasses import dataclass
from datetime import date
from typing import Protocol


class MailError(ValueError):
    """可以原样展示给用户的失败原因，消息里不得含凭据、邮件内容或服务器原始响应。"""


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
    """后端契约：先查候选 UID，再批取邮件头；只有用户读指定邮件时才取正文。

    epoch 是收件箱这一代的标识（真实后端取自 UIDVALIDITY）。before_uid 是严格上界；
    headers 允许不返回已被其他客户端移除的 UID。所有操作都必须保持已读标志不变。
    """
    epoch: str

    def candidates(self, since: date | None, before: date | None, unread_only: bool,
                   before_uid: int | None) -> list[int]: ...

    def headers(self, uids: list[int]) -> dict[int, Header]: ...

    def body(self, uid: int) -> Body: ...
