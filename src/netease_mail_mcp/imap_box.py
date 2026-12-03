"""真实 163 邮箱后端。每次工具调用独占一个只读 IMAP 会话，不与其他调用共享连接。

先用 SEARCH 找候选 UID，再用 FETCH 取必要的字段或 MIME 部件，不取整封邮件。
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

from imapclient import IMAPClient
from imapclient.exceptions import IMAPClientAbortError

from .mime import decode_header_bytes, decode_text
from .models import Body, Header, MailError

_MAX_WIRE_BYTES = 256 * 1024
_HEADER = "HEADER.FIELDS (SUBJECT FROM DATE)"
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
        # 协议异常可含原始命令、邮件或服务器响应，不向调用方传递。
        raise MailError(message) from None


@contextmanager
def open_live() -> Iterator["_Box"]:
    """先校验配置，再经 TLS 登录并只读选择 INBOX；调用方异常退出也必须释放连接。"""
    address = os.environ.get("NETEASE_EMAIL", "")
    code = os.environ.get("NETEASE_AUTH_CODE", "")
    if not _ADDRESS.fullmatch(address) or len(address.split("@")[0]) > 64:
        raise MailError("请将 NETEASE_EMAIL 设置为完整的 @163.com 邮箱地址。")
    if not re.fullmatch(r"[\x21-\x7e]+", code):
        raise MailError("请将 NETEASE_AUTH_CODE 设置为邮箱客户端授权码。")

    # IMAP 调试日志可能包含邮件或认证信息；本 MCP 进程不输出协议日志。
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
        with _errors("无法以只读方式打开 163 收件箱。"):
            info = client.select_folder("INBOX", readonly=True)
            epoch = info.get(b"UIDVALIDITY")
            if not isinstance(epoch, int) or not 1 <= epoch <= 0xFFFFFFFF:
                raise MailError("收件箱未提供有效的 UIDVALIDITY，无法安全标识邮件。")
        yield _Box(client, str(epoch))
    finally:
        try:
            client.logout()
        except Exception:
            with suppress(Exception):
                client.shutdown()


def _field(node, index):
    return node[index] if isinstance(node, (tuple, list)) and index < len(node) else None


def _string(value) -> str:
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return value.decode("gb18030", "replace")
    return value if isinstance(value, str) else ""


def _params(values) -> dict[str, str]:
    if not isinstance(values, (tuple, list)):
        return {}
    return {_string(k).lower(): _string(v) for k, v in zip(values[::2], values[1::2])}


def _filename(params: dict[str, str], key: str) -> str | None:
    # 交给标准库拼接 RFC 2231 的分段，也兼容常见的 RFC 2047 文件名。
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
    """只遍历 BODYSTRUCTURE（邮件的部件目录），返回一个正文位置和可识别的附件名。

    path 是服务器用的 1 起始部件编号，如 2.1；display 表示当前分支是否有资格作正文。
    命名附件、内嵌邮件均不能成为外层正文；合格部件中优先选纯文本，才回退到 HTML。
    """
    best = None
    names = []

    def visit(node, path: str, display: bool) -> None:
        nonlocal best
        first = _field(node, 0)
        multi = isinstance(first, list)  # IMAPClient BodyData.create 将子树收在首个 list。
        major, subtype = _string(first).lower(), _string(_field(node, 1)).lower()
        params = _params(_field(node, 2))
        # 单部件的 MD5、disposition 位于类型专用字段（行数或嵌套邮件）之后。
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
            # related 中仅根部件是正文，其他部件即便是 text/plain 也可能只是资源。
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
        # message/* 不递归：嵌入邮件不是外层正文。

    visit(root, "", True)
    return best, names


class _Box:
    def __init__(self, client: IMAPClient, epoch: str):
        self._client = client
        self.epoch = epoch

    def candidates(self, since: date | None, before: date | None, unread_only: bool,
                   before_uid: int | None) -> list[int]:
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
        if not uids:
            return {}
        with _errors("读取邮件头失败。"):
            rows = self._client.fetch(uids, [f"BODY.PEEK[{_HEADER}]", "FLAGS"])
            headers = {}
            for uid in uids:
                row = rows.get(uid, {})
                raw = row.get(f"BODY[{_HEADER}]".encode("ascii"))
                if raw is None:  # SEARCH 后可能已被其他客户端移除；忽略单独的 FLAGS 通知。
                    continue
                subject, sender, date_value = decode_header_bytes(raw)
                unread = not any(f.lower() == b"\\seen" for f in row[b"FLAGS"])
                headers[uid] = Header(uid, subject, sender, date_value, unread)
            return headers

    def body(self, uid: int) -> Body:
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
            # PEEK 不置已读，只取选中的部件；多请求 1 字节，才能区分恰好到上限和实际超限。
            # 即使服务器未在 BODYSTRUCTURE 提供大小，也不能回退为下载整封邮件。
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
