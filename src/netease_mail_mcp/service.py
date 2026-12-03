"""只读业务层：把收件箱后端的 UID、邮件头和正文转换成客户端可用的查询结果。

这里不导入 MCP 或连接 IMAP，因此同一套筛选与分页规则可直接用内存邮箱测试。
"""
import hashlib
import json
import re
import unicodedata
from datetime import date

from .models import Header, Mailbox, MailError

MAX_SCAN = 200  # 每次最多检查的候选邮件头数，不是候选 UID 总数或返回条数。
BATCH = 25      # 合并取头请求，避免为每封邮件做一次网络往返。
MAX_BODY = 16_000  # 返回给客户端的字符数，不是 IMAP 的字节下载上限。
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
    """一个账号的一代收件箱。对外 ID 同时绑定账号和 epoch，避免旧 UID 指向另一封信。

    这些标识只用于防止误用，不能作为权限校验；访问权限来自邮箱登录会话。
    """

    def __init__(self, box: Mailbox, account: str):
        self.box = box
        self.prefix = f"{account_scope(account)}:{box.epoch}"

    def _summary(self, header: Header) -> dict:
        return {"email_id": f"{self.prefix}:{header.uid}", "subject": header.subject,
                "sender": header.sender, "date": header.date, "unread": header.unread}

    def find(self, *, subject: str = "", sender: str = "", since: str | None = None,
             before: str | None = None, unread_only: bool = False, limit: int = 10,
             cursor: str | None = None) -> dict:
        """按 UID 倒序返回一页摘要。后端先按收件日和未读筛选，本地再匹配解码后的文字。

        limit 限制返回条数，MAX_SCAN 限制检查多少候选；判断搜索结束要看 complete 而非 items。
        游标带筛选条件指纹，因此换主题、日期或账号时必须从第一页开始。
        """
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
        # 用最后实际检查的 UID 续查，而不是最后命中或批量预取的 UID：
        # 稀疏搜索会出现整页零命中；达到 limit 时，已预取但未检查的邮件也不能跳过。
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
