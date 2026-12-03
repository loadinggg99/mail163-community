"""Shared read-only mailbox workflow, independent of transport and MCP."""
import hashlib
import json
import re
import unicodedata
from datetime import date

from .models import Header, Mailbox, MailError

MAX_SCAN = 200  # maximum candidate headers examined per tool call
BATCH = 25
MAX_BODY = 16_000
UINT32 = 2**32 - 1


def normalized(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


def account_scope(account: str) -> str:
    return hashlib.sha256(account.strip().casefold().encode()).hexdigest()[:16]


def _date(value: str | None) -> date | None:
    if value is None:
        return None
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise MailError("日期必须是 YYYY-MM-DD，例如 2026-12-01。")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise MailError("日期不存在，请检查月和日。") from None


def _positive(value: str) -> int:
    if not re.fullmatch(r"[1-9][0-9]{0,9}", value) or int(value) > UINT32:
        raise MailError("邮件标识或游标格式无效；请重新列出邮件。")
    return int(value)


class Inbox:
    def __init__(self, box: Mailbox, account: str):
        self.box = box
        self.prefix = f"{account_scope(account)}:{box.epoch}"

    def _summary(self, header: Header) -> dict:
        return {"email_id": f"{self.prefix}:{header.uid}", "subject": header.subject,
                "sender": header.sender, "date": header.date, "unread": header.unread}

    def find(self, *, subject: str = "", sender: str = "", since: str | None = None,
             before: str | None = None, unread_only: bool = False, limit: int = 10,
             cursor: str | None = None) -> dict:
        if not 1 <= limit <= 50:
            raise MailError("limit 应在 1 到 50 之间。")
        if max(len(subject), len(sender)) > 256:
            raise MailError("主题和发件人筛选不能超过 256 个字符。")
        s, f = normalized(subject.strip()), normalized(sender.strip())
        start, end = _date(since), _date(before)
        if start and end and start >= end:
            raise MailError("since 必须早于 before（含起日、不含止日）。")
        filters = json.dumps([s, f, since, before, unread_only], ensure_ascii=False)
        tag = hashlib.sha256(filters.encode()).hexdigest()[:16]
        before_uid = None
        if cursor is not None:
            parts = cursor.split(":")
            if len(parts) != 4 or ":".join(parts[:3]) != f"{self.prefix}:{tag}":
                raise MailError("游标已失效或与当前筛选不匹配，请从第一页重新查找。")
            before_uid = _positive(parts[3])
        ids = sorted(set(self.box.candidates(start, end, unread_only, before_uid)), reverse=True)
        items, examined = [], 0
        for pos in range(0, min(len(ids), MAX_SCAN), BATCH):
            batch = ids[pos:min(pos + BATCH, MAX_SCAN)]
            headers = self.box.headers(batch)
            for uid in batch:
                examined += 1
                h = headers.get(uid)  # messages can vanish after SEARCH
                if (h and (not unread_only or h.unread) and s in normalized(h.subject)
                        and f in normalized(h.sender)):
                    items.append(self._summary(h))
                if len(items) == limit:
                    break
            if len(items) == limit:
                break
        more = examined < len(ids)
        return {"items": items, "examined": examined, "complete": not more,
                "next_cursor": f"{self.prefix}:{tag}:{ids[examined - 1]}" if more else None}

    def read(self, email_id: str, max_chars: int = 4000) -> dict:
        if not 1 <= max_chars <= MAX_BODY:
            raise MailError(f"max_chars 应在 1 到 {MAX_BODY} 之间。")
        parts = email_id.split(":")
        if len(parts) != 3 or ":".join(parts[:2]) != self.prefix:
            raise MailError("邮件 ID 已失效或不属于当前收件箱，请重新列出邮件。")
        uid = _positive(parts[2])
        h = self.box.headers([uid]).get(uid)
        if h is None:
            raise MailError("邮件不存在，可能已被其他客户端移动或删除。")
        body = self.box.body(uid)
        return {**self._summary(h), "body": body.text[:max_chars],
                "body_truncated": body.truncated or len(body.text) > max_chars,
                "attachments": body.attachments}
