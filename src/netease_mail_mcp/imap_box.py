"""Real 163 IMAP backend. Each tool call uses its own session.

SEARCH finds candidate UIDs; FETCH reads only the needed headers, MIME part or
flags, never a whole message.
"""
import base64
import binascii
import logging
import os
import quopri
import re
import ssl
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import date
from email import policy
from email.message import Message

from imapclient import IMAPClient, imap_utf7
from imapclient.exceptions import IMAPClientAbortError

from .mime import decode_header_values, decode_text
from .models import Attachment, Body, Folder, Header, MailError

_MAX_WIRE_BYTES = 256 * 1024
_HEADER_FIELDS = (b"SUBJECT", b"FROM", b"DATE", b"TO", b"CC", b"MESSAGE-ID", b"REFERENCES", b"REPLY-TO")
_HEADER = "HEADER.FIELDS (" + b" ".join(_HEADER_FIELDS).decode("ascii") + ")"
_HEADER_FIELD_SET = frozenset(_HEADER_FIELDS)
_HEADER_RESPONSE = re.compile(rb"BODY\[HEADER\.FIELDS[ \t]+\(([A-Z \t-]+)\)\]", re.I | re.ASCII)
_ADDRESS = re.compile(r"[a-z0-9_+\-]+(?:\.[a-z0-9_+\-]+)*@163\.com", re.I | re.ASCII)
_TOO_LARGE = "正文部分超过 256 KiB 的传输上限，未返回正文。"


@contextmanager
def _errors(message: str) -> Iterator[None]:
    try:
        yield
    except MailError:
        raise
    except TimeoutError:
        raise MailError("连接 163 IMAP 超时，请稍后重试。") from None
    except ssl.SSLError:
        raise MailError("163 IMAP 的 TLS 安全连接失败，请检查证书和网络。") from None
    except (OSError, EOFError, IMAPClientAbortError):
        raise MailError("163 IMAP 网络连接失败或已断开。") from None
    except Exception:
        # Protocol errors can contain raw commands, email content or server responses.
        raise MailError(message) from None


@contextmanager
def open_live(folder: str = "INBOX", readonly: bool = True) -> Iterator["_Box"]:
    """Validate config, log in over TLS and select a folder; the connection is always released."""
    address = os.environ.get("NETEASE_EMAIL", "")
    code = os.environ.get("NETEASE_AUTH_CODE", "")
    if not _ADDRESS.fullmatch(address) or len(address.split("@")[0]) > 64:
        raise MailError("请将 NETEASE_EMAIL 设置为完整的 @163.com 邮箱地址。")
    if not re.fullmatch(r"[\x21-\x7e]+", code):
        raise MailError("请将 NETEASE_AUTH_CODE 设置为邮箱客户端授权码。")
    if not isinstance(folder, str) or not 1 <= len(folder) <= 255 or re.search(r"[\x00-\x1f\x7f]", folder):
        raise MailError("邮箱文件夹名称无效。")

    # IMAP debug logs may contain email or credentials; this process never enables them.
    for name in ("imapclient.imapclient", "imapclient.imaplib"):
        logging.getLogger(name).disabled = True
    with _errors("无法建立 163 IMAP 连接。"):
        client = IMAPClient("imap.163.com", port=993, ssl=True, use_uid=True,
                            ssl_context=ssl.create_default_context(), timeout=20)
    try:
        with _errors("163 IMAP 认证失败，请检查客户端授权码并确认已开启 IMAP 服务。"):
            client.login(address, code)
        with _errors("163 IMAP 客户端标识协商失败。"):
            if client.has_capability("ID"):
                client.id_({"name": "netease-mail-mcp"})
        with _errors("无法打开 163 邮箱文件夹。"):
            info = client.select_folder(folder, readonly=readonly)
            epoch = info.get(b"UIDVALIDITY")
            if not isinstance(epoch, int) or not 1 <= epoch <= 0xFFFFFFFF:
                raise MailError("收件箱未提供有效的 UIDVALIDITY，无法安全标识邮件。")
        yield _Box(client, str(epoch), folder, readonly)
    finally:
        try:
            client.logout()
        except Exception:
            with suppress(Exception):
                client.shutdown()


def _field(node, index):
    return node[index] if isinstance(node, (tuple, list)) and index < len(node) else None


def _header_part(row: dict) -> bytes | None:
    # Servers may echo the BODY[HEADER.FIELDS ...] key in another order or case.
    # Accept the same field set; otherwise every header is silently dropped.
    for key, value in row.items():
        if isinstance(key, bytes) and isinstance(value, bytes):
            match = _HEADER_RESPONSE.fullmatch(key)
            if match and frozenset(match.group(1).upper().split()) == _HEADER_FIELD_SET:
                return value
    return None


def _string(value) -> str:
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return value.decode("gb18030", "replace")
    return value if isinstance(value, str) else ""


def _folder_name(value) -> str:
    # NetEase uses modified UTF-7 for Chinese folder names; ASCII names pass through.
    try:
        return imap_utf7.decode(value)
    except Exception:
        return _string(value)


def _params(values) -> dict[str, str]:
    if not isinstance(values, (tuple, list)):
        return {}
    return {_string(k).lower(): _string(v) for k, v in zip(values[::2], values[1::2])}


def _filename(params: dict[str, str], key: str) -> str | None:
    # Let the stdlib join RFC 2231 segments; also accept common RFC 2047 filenames.
    extended = {k: v for k, v in params.items() if re.fullmatch(key + r"\*(?:[0-9]+\*?)?", k)}
    if not extended and key not in params:
        return None
    msg = Message(policy=policy.default)
    values = extended or {key: params[key]}
    msg.add_header("Content-Disposition", "attachment", **{
        "filename" + k[len(key):]: " ".join(v.splitlines()) for k, v in values.items()
    })
    return msg.get_filename() or ""


@dataclass(frozen=True)
class _Part:
    section: str
    subtype: str
    charset: str | None
    encoding: str
    size: int | None


def _inspect(root) -> tuple[_Part | None, list[str]]:
    """Walk BODYSTRUCTURE and return one display body part plus recognized attachment names.

    path is the 1-based server part number (for example 2.1). Named attachments and
    embedded messages cannot be the outer body. Prefer text/plain over HTML.
    """
    best = None
    names = []

    def visit(node, path: str, display: bool) -> None:
        nonlocal best
        first = _field(node, 0)
        multi = isinstance(first, list)  # IMAPClient BodyData.create stores child parts in the first list.
        major, subtype = _string(first).lower(), _string(_field(node, 1)).lower()
        params = _params(_field(node, 2))
        # For a single part, MD5 and disposition follow type-specific fields.
        embedded = major == "message" and subtype in ("rfc822", "global")
        disp_idx = 3 if multi else 11 if embedded else 9 if major == "text" else 8
        disposition = _field(node, disp_idx)
        kind = _string(_field(disposition, 0)).lower()
        name = _filename(_params(_field(disposition, 1)), "filename")
        if name is None:
            name = _filename(params, "name")
        if name is not None or (disposition is not None and kind != "inline"):
            if name:
                names.append(name)
            return
        if multi:
            # In a related part only the root is the body; other text/plain parts may be resources.
            root_index = 0
            if subtype == "related" and params.get("start"):
                target = params["start"].strip("<>")
                root_index = next((i for i, part in enumerate(first)
                                   if _string(_field(part, 3)).strip("<>") == target), -1)
            for i, child in enumerate(first):
                visit(child, f"{path}.{i + 1}" if path else str(i + 1),
                      display and (subtype != "related" or i == root_index))
        elif display and major == "text" and subtype in ("plain", "html"):
            if best is None or (subtype == "plain" and best.subtype == "html"):
                size = _field(node, 6)
                best = _Part(path or "1", subtype, params.get("charset"),
                             _string(_field(node, 5)).lower() or "7bit",
                             size if isinstance(size, int) else None)
        # Do not recurse into message/*: an embedded message is not the outer body.

    visit(root, "", True)
    return best, names


def _attachment_parts(root) -> list[Attachment]:
    """Walk BODYSTRUCTURE and return metadata for named or explicit attachment parts."""
    found: list[Attachment] = []

    def visit(node, path: str) -> None:
        first = _field(node, 0)
        multi = isinstance(first, list)
        major, subtype = _string(first).lower(), _string(_field(node, 1)).lower()
        params = _params(_field(node, 2))
        embedded = major == "message" and subtype in ("rfc822", "global")
        disp_idx = 3 if multi else 11 if embedded else 9 if major == "text" else 8
        disposition = _field(node, disp_idx)
        kind = _string(_field(disposition, 0)).lower()
        name = _filename(_params(_field(disposition, 1)), "filename")
        if name is None:
            name = _filename(params, "name")
        if name is not None or (disposition is not None and kind != "inline"):
            size = _field(node, 6) if not multi else None
            found.append(Attachment(
                attachment_id=path or "1",
                filename=name or "",
                content_type=f"{major}/{subtype}" if major and subtype else "application/octet-stream",
                size=size if isinstance(size, int) else None,
                encoding=_string(_field(node, 5)).lower() or "7bit",
            ))
            return
        if multi:
            for i, child in enumerate(first):
                visit(child, f"{path}.{i + 1}" if path else str(i + 1))

    visit(root, "")
    return found


class _Box:
    """IMAP operations for one selected folder."""

    def __init__(self, client: IMAPClient, epoch: str, folder: str = "INBOX", readonly: bool = True):
        self._client = client
        self.epoch = epoch
        self.folder = folder
        self.readonly = readonly

    def _ensure_writable(self) -> None:
        if self.readonly:
            raise MailError("当前是只读会话，不能修改邮箱。")

    def folders(self) -> list[Folder]:
        """Return all folders with their flags and delimiter."""
        with _errors("读取邮箱文件夹失败。"):
            rows = self._client.list_folders()
        return [Folder(_folder_name(name), tuple(_string(flag).lower() for flag in flags), _string(delimiter))
                for flags, delimiter, name in rows]

    def stats(self) -> dict:
        """Return message counts and UID metadata for this folder."""
        with _errors("读取邮箱统计失败。"):
            wanted = ["MESSAGES", "UNSEEN", "UIDNEXT", "UIDVALIDITY"]
            try:
                raw = self._client.folder_status(self.folder, wanted)
            except Exception:
                raw = {}

            def pick(name: str):
                for key in (name, name.encode("ascii"), name.lower(), name.lower().encode("ascii")):
                    if key in raw:
                        return raw[key]
                return None

            if raw:
                messages, unseen, uidnext = (pick("MESSAGES"), pick("UNSEEN"), pick("UIDNEXT"))
            else:
                messages = len(self._client.search(["ALL"]))
                unseen = len(self._client.search(["UNSEEN"]))
                uidnext = None
        def number(value):
            return int(value) if isinstance(value, int) else None
        return {"folder": self.folder, "messages": number(messages), "unseen": number(unseen),
                "uidnext": number(uidnext), "uidvalidity": int(self.epoch)}

    def candidates(self, since: date | None, before: date | None, unread_only: bool,
                   before_uid: int | None) -> list[int]:
        """Return candidate UIDs matching the date and unread filters."""
        if before_uid is not None and before_uid <= 1:
            return []
        criteria = []
        if since is not None:
            criteria.extend(["SINCE", since])
        if before is not None:
            criteria.extend(["BEFORE", before])
        if unread_only:
            criteria.append("UNSEEN")
        if before_uid is not None:
            criteria.extend(["UID", f"1:{before_uid - 1}"])
        with _errors("检索 163 收件箱失败。"):
            return list(self._client.search(criteria or ["ALL"]))

    def headers(self, uids: list[int]) -> dict[int, Header]:
        """Fetch headers and unread flags for the given UIDs."""
        if not uids:
            return {}
        with _errors("读取邮件头失败。"):
            rows = self._client.fetch(uids, [f"BODY.PEEK[{_HEADER}]", "FLAGS"])
            headers = {}
            for uid in uids:
                row = rows.get(uid, {})
                raw = _header_part(row)
                if raw is None:  # A message can vanish after SEARCH; ignore FLAGS-only responses.
                    continue
                values = decode_header_values(raw)
                unread = not any(f.lower() == b"\\seen" for f in row.get(b"FLAGS", ()))
                headers[uid] = Header(uid, values["subject"], values["from"], values["date"], unread,
                                      values["to"], values["cc"], values["message-id"],
                                      values["references"], values["reply-to"])
            return headers

    def body(self, uid: int) -> Body:
        """Fetch one display body part; never fetch the whole message."""
        with _errors("读取邮件正文失败，或服务器返回了无效的邮件结构。"):
            row = self._client.fetch([uid], ["BODYSTRUCTURE"]).get(uid, {})
            structure = row.get(b"BODYSTRUCTURE")
            if not structure:
                raise MailError("邮件不存在或无法读取其 MIME 结构。")
            part, names = _inspect(structure)
            if part is None:
                return Body("", False, names)
            if part.size is not None and part.size > _MAX_WIRE_BYTES:
                raise MailError(_TOO_LARGE)
            if part.encoding not in ("7bit", "8bit", "binary", "base64", "quoted-printable"):
                raise MailError("正文使用了不支持的传输编码。")
            # PEEK keeps the message unread and fetches only this part. Request one
            # extra byte to tell "exactly at limit" from "over limit". Even when
            # BODYSTRUCTURE has no size, never download the whole message.
            section = f"BODY.PEEK[{part.section}]<0.{_MAX_WIRE_BYTES + 1}>"
            row = self._client.fetch([uid], [section]).get(uid, {})
            data = row.get(f"BODY[{part.section}]<0>".encode("ascii"))
            if not isinstance(data, bytes):
                raise MailError("邮件已移动、删除或未返回请求的正文部分。")
            if len(data) > _MAX_WIRE_BYTES:
                raise MailError(_TOO_LARGE)
            if part.size is not None and len(data) < part.size:
                raise MailError("服务器返回的正文不完整，未返回截断内容。")
            if part.encoding == "base64":
                try:
                    data = base64.b64decode(b"".join(data.split()), validate=True)
                except binascii.Error:
                    raise MailError("正文的 Base64 传输编码无效。") from None
            elif part.encoding == "quoted-printable":
                data = quopri.decodestring(data)
            return Body(decode_text(data, part.charset, part.subtype), False, names)

    def attachments(self, uid: int) -> list[Attachment]:
        """Return attachment metadata for one email."""
        with _errors("读取附件列表失败。"):
            row = self._client.fetch([uid], ["BODYSTRUCTURE"]).get(uid, {})
            structure = row.get(b"BODYSTRUCTURE")
            if not structure:
                raise MailError("邮件不存在或无法读取其 MIME 结构。")
        return _attachment_parts(structure)

    def attachment(self, uid: int, attachment_id: str, max_bytes: int) -> tuple[Attachment, bytes]:
        """Fetch one attachment part, capped by max_bytes."""
        target = next((item for item in self.attachments(uid) if item.attachment_id == attachment_id), None)
        if target is None:
            raise MailError("附件不存在，请重新读取附件列表。")
        if target.size is not None and target.size > max_bytes:
            raise MailError("附件超过下载大小上限，未返回内容。")
        if target.encoding not in ("7bit", "8bit", "binary", "base64", "quoted-printable"):
            raise MailError("附件使用了不支持的传输编码。")
        section = f"BODY.PEEK[{attachment_id}]<0.{max_bytes + 1}>"
        with _errors("读取附件内容失败。"):
            row = self._client.fetch([uid], [section]).get(uid, {})
            data = row.get(f"BODY[{attachment_id}]<0>".encode("ascii"))
            if not isinstance(data, bytes):
                raise MailError("邮件已移动、删除或未返回请求的附件。")
            if len(data) > max_bytes:
                raise MailError("附件超过下载大小上限，未返回内容。")
            if target.encoding == "base64":
                try:
                    data = base64.b64decode(b"".join(data.split()), validate=True)
                except binascii.Error:
                    raise MailError("附件的 Base64 传输编码无效。") from None
            elif target.encoding == "quoted-printable":
                data = quopri.decodestring(data)
        return target, data

    def mark(self, uids: list[int], read: bool) -> int:
        """Set or clear the Seen flag for a batch of messages."""
        self._ensure_writable()
        if not uids:
            return 0
        with _errors("标记邮件失败。"):
            if read:
                self._client.add_flags(uids, [b"\\Seen"])
            else:
                self._client.remove_flags(uids, [b"\\Seen"])
        return len(uids)

    def move(self, uids: list[int], folder: str) -> int:
        """Move a batch to another folder; fall back to COPY + DELETE + UID EXPUNGE."""
        self._ensure_writable()
        if not uids:
            return 0
        if folder not in {item.name for item in self.folders()}:
            raise MailError("目标文件夹不存在，请先列出文件夹。")
        if folder == self.folder:
            raise MailError("目标文件夹与当前文件夹相同。")
        with _errors("移动邮件失败。"):
            if self._client.has_capability("MOVE"):
                self._client.move(uids, folder)
            else:
                # 163 has no MOVE: copy to target, mark source deleted, expunge only these UIDs.
                self._client.copy(uids, folder)
                self._client.delete_messages(uids, silent=True)
                if self._client.has_capability("UIDPLUS"):
                    self._client.expunge(uids)
                else:
                    self._client.expunge()
        return len(uids)

    def trash_folder(self) -> str:
        """Return the folder flagged as Trash."""
        folders = self.folders()
        for item in folders:
            if "\\trash" in item.flags:
                return item.name
        for name in ("Trash", "已删除", "垃圾箱", "Deleted"):
            for item in folders:
                if item.name.casefold() == name.casefold():
                    return item.name
        raise MailError("找不到垃圾箱文件夹，已取消删除。")

    def create_folder(self, name: str) -> None:
        """Create a new folder."""
        self._ensure_writable()
        with _errors("创建文件夹失败。"):
            self._client.create_folder(name)

    def append_draft(self, raw: bytes) -> int:
        """Append a raw message to the Drafts folder."""
        self._ensure_writable()
        folders = self.folders()
        drafts = next((item.name for item in folders if "\\drafts" in item.flags), None)
        if drafts is None:
            drafts = next((item.name for item in folders
                           if item.name.casefold() in {"drafts", "草稿箱"}), None)
        if drafts is None:
            raise MailError("找不到草稿箱文件夹，草稿未保存。")
        with _errors("保存草稿失败。"):
            self._client.append(drafts, raw, flags=(b"\\Draft",))
        return 1
