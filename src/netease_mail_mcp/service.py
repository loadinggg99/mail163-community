"""Client-facing mailbox rules: turn UIDs, headers and bodies into query results.

This module does not import MCP or open IMAP, so the same filtering and
pagination rules can be tested with the in-memory mailbox.
"""
import base64
import hashlib
import json
import re
import time
import unicodedata
from datetime import date

from .models import Attachment, Header, Mailbox, MailError

MAX_SCAN = 200  # Maximum number of candidate headers examined per search.
BATCH = 25      # Fetch headers in batches to avoid one round trip per email.
MAX_BODY = 16_000  # Maximum characters returned to the client, not an IMAP byte limit.
UINT32 = 2**32 - 1


def normalized(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


def account_scope(account: str) -> str:
    return hashlib.sha256(account.strip().casefold().encode()).hexdigest()[:16]


def folder_token(name: str) -> str:
    return base64.urlsafe_b64encode(name.encode("utf-8")).decode("ascii").rstrip("=")


def folder_from_token(token: str) -> str:
    try:
        padded = token + "=" * (-len(token) % 4)
        return base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
    except (ValueError, UnicodeError):
        raise MailError("文件夹标识无效，请重新列出邮件。") from None


def folder_from_email_id(email_id: str) -> str:
    parts = email_id.split(":")
    if len(parts) != 4:
        raise MailError("邮件 ID 已失效或不属于当前文件夹，请重新列出邮件。")
    return folder_from_token(parts[1])


def _folder(value: str) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 255 or re.search(r"[\x00-\x1f\x7f]", value):
        raise MailError("邮箱文件夹名称无效。")
    return value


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
    """One generation of a folder. Public IDs bind the account, folder and epoch so an old UID cannot point at another email.

    These IDs prevent accidental misuse; they are not an authorization check.
    Access is controlled by the mailbox login session.
    """

    def __init__(self, box: Mailbox, account: str, folder: str = "INBOX"):
        self.box = box
        self.folder = _folder(folder)
        self.prefix = f"{account_scope(account)}:{folder_token(self.folder)}:{box.epoch}"

    def _summary(self, header: Header) -> dict:
        return {"email_id": f"{self.prefix}:{header.uid}", "subject": header.subject,
                "sender": header.sender, "date": header.date, "unread": header.unread}

    def find(self, *, subject: str = "", sender: str = "", since: str | None = None,
             before: str | None = None, unread_only: bool = False, limit: int = 10,
             cursor: str | None = None) -> dict:
        """Return one page of summaries in descending UID order.

        The backend filters by received date and unread flag; text matching happens
        locally after decoding. limit caps returned items and MAX_SCAN caps examined
        candidates. Use complete, not items, to decide whether the search is done.
        The cursor includes a filter fingerprint, so a different query must start
        from page one.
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
            if len(parts) != 5 or ":".join(parts[:3]) != self.prefix or parts[3] != tag:
                raise MailError("游标已失效或与当前筛选不匹配，请从第一页重新查找。")
            before_uid = _positive(parts[4])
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
        # Continue from the last UID actually examined, not the last hit or
        # prefetched UID: a sparse search can return a full page of misses, and a
        # prefetched email must not be skipped when limit is reached.
        more = examined < len(ids)
        return {"items": items, "examined": examined, "complete": not more,
                "next_cursor": f"{self.prefix}:{tag}:{ids[examined - 1]}" if more else None}

    def header_detail(self, email_id: str) -> dict:
        """Return headers and thread fields for one email without reading its body."""
        parts = email_id.split(":")
        if len(parts) != 4 or ":".join(parts[:3]) != self.prefix:
            raise MailError("邮件 ID 已失效或不属于当前文件夹，请重新列出邮件。")
        h = self.box.headers([uid := _positive(parts[3])]).get(uid)
        if h is None:
            raise MailError("邮件不存在，可能已被其他客户端移动或删除。")
        return {**self._summary(h), "to": h.to, "cc": h.cc, "message_id": h.message_id,
                "references": h.references, "reply_to": h.reply_to}

    def read(self, email_id: str, max_chars: int = 4000) -> dict:
        """Return one email with a truncated body and attachment names; the unread flag is unchanged."""
        if not 1 <= max_chars <= MAX_BODY:
            raise MailError(f"max_chars 应在 1 到 {MAX_BODY} 之间。")
        parts = email_id.split(":")
        if len(parts) != 4 or ":".join(parts[:3]) != self.prefix:
            raise MailError("邮件 ID 已失效或不属于当前文件夹，请重新列出邮件。")
        uid = _positive(parts[3])
        h = self.box.headers([uid]).get(uid)
        if h is None:
            raise MailError("邮件不存在，可能已被其他客户端移动或删除。")
        body = self.box.body(uid)
        return {**self._summary(h), "to": h.to, "cc": h.cc, "message_id": h.message_id,
                "references": h.references, "reply_to": h.reply_to,
                "body": body.text[:max_chars],
                "body_truncated": body.truncated or len(body.text) > max_chars,
                "attachments": body.attachments}

    def folders(self) -> dict:
        """List folder names, flags and delimiters."""
        return {"folders": [
            {"name": folder.name, "flags": list(folder.flags), "delimiter": folder.delimiter}
            for folder in self.box.folders()
        ]}

    def _uids(self, email_ids: list[str]) -> list[int]:
        if not isinstance(email_ids, list) or not 1 <= len(email_ids) <= 100:
            raise MailError("email_ids 需要 1 到 100 个邮件 ID。")
        uids = []
        for email_id in email_ids:
            parts = email_id.split(":")
            if len(parts) != 4 or ":".join(parts[:3]) != self.prefix:
                raise MailError("批次中有邮件 ID 不属于当前文件夹，请按文件夹分别操作。")
            uids.append(_positive(parts[3]))
        return uids

    @staticmethod
    def _attachment(attachment: Attachment) -> dict:
        return {"attachment_id": attachment.attachment_id, "filename": attachment.filename,
                "content_type": attachment.content_type, "size": attachment.size}

    def attachments(self, email_id: str) -> dict:
        """Return attachment metadata for one email."""
        parts = email_id.split(":")
        if len(parts) != 4 or ":".join(parts[:3]) != self.prefix:
            raise MailError("邮件 ID 已失效或不属于当前文件夹，请重新列出邮件。")
        uid = _positive(parts[3])
        return {"attachments": [self._attachment(item) for item in self.box.attachments(uid)]}

    def download_attachment(self, email_id: str, attachment_id: str, max_bytes: int = 1_048_576) -> dict:
        """Return one attachment as Base64, capped by max_bytes."""
        if not 1 <= max_bytes <= 5_242_880:
            raise MailError("max_bytes 应在 1 到 5242880 之间。")
        parts = email_id.split(":")
        if len(parts) != 4 or ":".join(parts[:3]) != self.prefix:
            raise MailError("邮件 ID 已失效或不属于当前文件夹，请重新列出邮件。")
        uid = _positive(parts[3])
        attachment, data = self.box.attachment(uid, attachment_id, max_bytes)
        return {**self._attachment(attachment), "data_base64": base64.b64encode(data).decode("ascii")}

    def mark(self, email_ids: list[str], read: bool = True) -> dict:
        """Mark a batch of emails as read or unread."""
        uids = self._uids(email_ids)
        return {"updated": self.box.mark(uids, bool(read)), "read": bool(read)}

    def move(self, email_ids: list[str], folder: str) -> dict:
        """Move a batch of emails to another folder."""
        target = _folder(folder)
        if target == self.folder:
            raise MailError("目标文件夹与当前文件夹相同。")
        uids = self._uids(email_ids)
        return {"moved": self.box.move(uids, target), "folder": target}

    def delete(self, email_ids: list[str]) -> dict:
        """Move a batch of emails to the trash folder; never delete permanently."""
        uids = self._uids(email_ids)
        trash = self.box.trash_folder()
        if trash == self.folder:
            raise MailError("邮件已经在垃圾箱里。")
        return {"moved": self.box.move(uids, trash), "folder": trash}

    def create_folder(self, name: str) -> dict:
        """Create a new mailbox folder."""
        target = _folder(name)
        self.box.create_folder(target)
        return {"created": target}

    def save_draft(self, raw: bytes) -> dict:
        """Append a raw message to the drafts folder."""
        self.box.append_draft(raw)
        return {"saved": True}

    def stats(self) -> dict:
        """Return message counts and UID metadata for the selected folder."""
        return self.box.stats()

    def wait(self, *, subject: str = "", sender: str = "", since: str | None = None,
             unread_only: bool = True, timeout_seconds: int = 20, interval_seconds: int = 2,
             limit: int = 5) -> dict:
        """Wait for a matching email with a UID newer than the current newest UID.

        Only headers are polled; no body is read. Returns found=False on timeout.
        """
        if not 1 <= timeout_seconds <= 60:
            raise MailError("timeout_seconds 应在 1 到 60 之间。")
        if not 1 <= interval_seconds <= 10:
            raise MailError("interval_seconds 应在 1 到 10 之间。")
        if not 1 <= limit <= 10:
            raise MailError("limit 应在 1 到 10 之间。")
        if since is None:
            since = date.today().isoformat()

        baseline_page = self.find(limit=1)
        baseline = self._uid(baseline_page["items"][0]["email_id"]) if baseline_page["items"] else 0
        started = time.monotonic()
        deadline = started + timeout_seconds
        while True:
            page = self.find(subject=subject, sender=sender, since=since,
                             unread_only=unread_only, limit=limit)
            fresh = [item for item in page["items"] if self._uid(item["email_id"]) > baseline]
            if fresh or time.monotonic() >= deadline:
                return {"found": bool(fresh), "items": fresh, "complete": page["complete"],
                        "next_cursor": page["next_cursor"],
                        "waited_seconds": round(min(time.monotonic() - started, timeout_seconds), 1)}
            time.sleep(min(interval_seconds, max(0.1, deadline - time.monotonic())))

    @staticmethod
    def _uid(email_id: str) -> int:
        try:
            return int(email_id.rsplit(":", 1)[1])
        except (IndexError, ValueError):
            raise MailError("邮件 ID 格式无效，请重新列出邮件。") from None
