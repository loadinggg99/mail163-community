"""In-memory mailbox with relative dates, used by demos and tests without an account."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta

from .models import Attachment, Body, Folder, Header, MailError


@dataclass(frozen=True)
class _Message:
    uid: int
    received: date
    subject: str
    sender: str
    unread: bool
    text: str
    attachments: tuple[str, ...] = ()
    to: str = "demo@163.com"
    message_id: str = ""
    references: str = ""
    reply_to: str = ""
    folder: str = "INBOX"


class _DemoBox:
    """In-memory implementation of the Mailbox protocol."""
    epoch = "10001"  # The demo mailbox is rebuilt per tool call; a fixed epoch keeps IDs reusable.

    def __init__(self, today: date, folder: str = "INBOX"):
        # Freeze "today" for one session so results do not change across midnight.
        messages = (
            _Message(104, today, "演示周报", "周报机器人 <weekly@example.invalid>", True,
                     "这是虚构的演示周报，本周的阅读清单已经整理好。"),
            _Message(103, today - timedelta(days=2), "演示订单的电子发票", "演示票务 <billing@example.invalid>", True,
                     "演示订单的电子发票已开具。附件仅展示虚构文件名。", ("演示电子发票.pdf",)),
            _Message(102, today - timedelta(days=6), "演示活动日程", "活动助手 <events@example.invalid>", False,
                     "演示活动分为签到、交流、总结三个环节。"),
            _Message(101, today - timedelta(days=10), "已归档的演示发票", "演示归档 <archive@example.invalid>", False,
                     "这是一封已归档的模拟邮件。", ("演示归档清单.txt",)),
            _Message(105, today - timedelta(days=1), "演示已发送邮件", "demo@163.com", False,
                     "这是模拟的已发送邮件。", folder="Sent"),
        )
        self._messages = {message.uid: message for message in messages}
        self.folder = folder
        self._folders = ["INBOX", "Sent", "Drafts", "Trash"]

    def _in_folder(self, message: _Message) -> bool:
        return message.folder == self.folder

    def candidates(self, since: date | None, before: date | None, unread_only: bool, before_uid: int | None) -> list[int]:
        return [
            uid for uid, msg in self._messages.items()
            if self._in_folder(msg)
            and (since is None or since <= msg.received)
            and (before is None or msg.received < before)
            and (not unread_only or msg.unread)
            and (before_uid is None or uid < before_uid)
        ]

    def headers(self, uids: list[int]) -> dict[int, Header]:
        return {
            uid: Header(
                uid=uid, subject=msg.subject, sender=msg.sender, date=msg.received.isoformat(),
                unread=msg.unread, to=msg.to, message_id=msg.message_id or f"<{uid}@demo.invalid>",
                references=msg.references, reply_to=msg.reply_to,
            )
            for uid in uids
            if (msg := self._messages.get(uid)) is not None and self._in_folder(msg)
        }

    def folders(self) -> list[Folder]:
        return [
            Folder("INBOX", ("\\inbox",)),
            Folder("Sent", ("\\sent",)),
            Folder("Drafts", ("\\drafts",)),
            Folder("Trash", ("\\trash",)),
        ]

    def stats(self) -> dict:
        messages = [msg for msg in self._messages.values() if self._in_folder(msg)]
        return {
            "folder": self.folder,
            "messages": len(messages),
            "unseen": sum(1 for msg in messages if msg.unread),
            "uidnext": max((msg.uid for msg in messages), default=0) + 1,
            "uidvalidity": int(self.epoch),
        }

    def body(self, uid: int) -> Body:
        msg = self._messages.get(uid)
        if msg is None or not self._in_folder(msg):
            raise MailError("演示邮件不存在")
        return Body(text=msg.text, truncated=False, attachments=list(msg.attachments))

    def attachments(self, uid: int) -> list[Attachment]:
        msg = self._messages.get(uid)
        if msg is None or not self._in_folder(msg):
            return []
        return [Attachment(str(index), name, "application/octet-stream", len(name.encode()), "7bit")
                for index, name in enumerate(msg.attachments, start=1)]

    def attachment(self, uid: int, attachment_id: str, max_bytes: int) -> tuple[Attachment, bytes]:
        target = next((item for item in self.attachments(uid) if item.attachment_id == attachment_id), None)
        if target is None:
            raise MailError("附件不存在，请重新读取附件列表。")
        data = f"演示附件：{target.filename}\n".encode()
        if len(data) > max_bytes:
            raise MailError("附件超过下载大小上限，未返回内容。")
        return target, data

    def mark(self, uids: list[int], read: bool) -> int:
        return len(uids)

    def move(self, uids: list[int], folder: str) -> int:
        if folder not in self._folders:
            raise MailError("目标文件夹不存在，请先列出文件夹。")
        return len(uids)

    def trash_folder(self) -> str:
        return "Trash"

    def create_folder(self, name: str) -> None:
        if name not in self._folders:
            self._folders.append(name)

    def append_draft(self, raw: bytes) -> int:
        return 1


@contextmanager
def open_demo(folder: str = "INBOX"):
    """Open a fresh in-memory mailbox for the given folder."""
    yield _DemoBox(date.today(), folder)
