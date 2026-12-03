"""内存邮箱：用相对今天的虚构邮件实现 Mailbox 接口，供无账号演示和回归测试。"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta

from .models import Body, Header, MailError


@dataclass(frozen=True)
class _Message:
    uid: int
    received: date
    subject: str
    sender: str
    unread: bool
    text: str
    attachments: tuple[str, ...] = ()


class _DemoBox:
    epoch = "10001"  # 工具调用之间会重建模拟邮箱；固定代号才能复用搜索返回的邮件 ID。

    def __init__(self, today: date):
        # 固定一次会话的“今天”，即使跨午夜也不会改变筛选结果。
        messages = (
            _Message(104, today, "演示周报", "周报机器人 <weekly@example.invalid>", True,
                     "这是虚构的演示周报，本周的阅读清单已经整理好。"),
            _Message(103, today - timedelta(days=2), "演示订单的电子发票", "演示票务 <billing@example.invalid>", True,
                     "演示订单的电子发票已开具。附件仅展示虚构文件名。", ("演示电子发票.pdf",)),
            _Message(102, today - timedelta(days=6), "演示活动日程", "活动助手 <events@example.invalid>", False,
                     "演示活动分为签到、交流、总结三个环节。"),
            _Message(101, today - timedelta(days=10), "已归档的演示发票", "演示归档 <archive@example.invalid>", False,
                     "这是一封已归档的模拟邮件。", ("演示归档清单.txt",)),
        )
        self._messages = {message.uid: message for message in messages}

    def candidates(self, since: date | None, before: date | None, unread_only: bool, before_uid: int | None) -> list[int]:
        return [
            uid for uid, msg in self._messages.items()
            if (since is None or since <= msg.received)
            and (before is None or msg.received < before)
            and (not unread_only or msg.unread)
            and (before_uid is None or uid < before_uid)
        ]

    def headers(self, uids: list[int]) -> dict[int, Header]:
        return {
            uid: Header(uid=uid, subject=msg.subject, sender=msg.sender, date=msg.received.isoformat(), unread=msg.unread)
            for uid in uids if (msg := self._messages.get(uid)) is not None
        }

    def body(self, uid: int) -> Body:
        try:
            msg = self._messages[uid]
        except KeyError:
            raise MailError("演示邮件不存在") from None
        return Body(text=msg.text, truncated=False, attachments=list(msg.attachments))


@contextmanager
def open_demo():
    yield _DemoBox(date.today())
