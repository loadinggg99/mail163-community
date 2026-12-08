"""SMTP sending, the only write path outside the read-only IMAP backend.

Registered only in send/full mode. confirm=True is required before connecting to
SMTP; without it the caller gets a preview. Attachments arrive already validated
and read by attachments.from_paths, so this module never touches the filesystem.
"""
import os
import re
import smtplib
import ssl
from collections.abc import Sequence
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from .attachments import Outgoing
from .models import MailError

_SMTP_HOST = "smtp.163.com"
_SMTP_PORT = 465
_MAX_BODY = 100_000
_MAX_RECIPIENTS = 20
_SENDER = re.compile(r"[A-Za-z0-9_+\-]+(?:\.[A-Za-z0-9_+\-]+)*@163\.com", re.ASCII)
_RECIPIENT = re.compile(r"[^@\s,;<>]{1,64}@[^@\s,;<>]{1,190}\.[^@\s,;<>]{2,63}", re.ASCII)


def _config() -> tuple[str, str]:
    address = os.environ.get("NETEASE_EMAIL", "")
    code = os.environ.get("NETEASE_AUTH_CODE", "")
    if not _SENDER.fullmatch(address) or len(address.split("@")[0]) > 64:
        raise MailError("请将 NETEASE_EMAIL 设置为完整的 @163.com 邮箱地址。")
    if not re.fullmatch(r"[\x21-\x7e]+", code):
        raise MailError("请将 NETEASE_AUTH_CODE 设置为邮箱客户端授权码。")
    return address, code


def _recipients(value: str, label: str) -> list[str]:
    if not isinstance(value, str):
        raise MailError(f"{label} 必须是逗号分隔的邮箱地址。")
    parts = [part.strip() for part in re.split(r"[,;]", value) if part.strip()]
    if len(parts) > _MAX_RECIPIENTS:
        raise MailError(f"{label} 最多 {_MAX_RECIPIENTS} 个地址。")
    for part in parts:
        if len(part) > 254 or not _RECIPIENT.fullmatch(part):
            raise MailError(f"{label} 含无效邮箱地址。")
    return parts


def _text(value: str, label: str, limit: int) -> str:
    if not isinstance(value, str):
        raise MailError(f"{label} 必须是文本。")
    if not value.strip():
        raise MailError(f"{label} 不能为空。")
    if len(value) > limit:
        raise MailError(f"{label} 不能超过 {limit} 个字符。")
    if "\x00" in value:
        raise MailError(f"{label} 含非法控制字符。")
    return value


def _thread_header(value: str, label: str) -> str:
    value = (value or "").strip()
    if any(ch in value for ch in "\r\n\x00") or len(value) > 2000:
        raise MailError(f"{label} 头无效。")
    return value


def prepare(*, to: str, subject: str, body: str, cc: str = "", bcc: str = "",
            html: bool = False, demo: bool = False,
            in_reply_to: str = "", references: str = "",
            attachments: Sequence[Outgoing] = ()):
    """Validate inputs and build an EmailMessage with recipient lists."""
    to_list = _recipients(to, "to")
    cc_list = _recipients(cc, "cc")
    bcc_list = _recipients(bcc, "bcc")
    if not to_list:
        raise MailError("to 不能为空。")
    if len(to_list) + len(cc_list) + len(bcc_list) > _MAX_RECIPIENTS:
        raise MailError(f"收件人总数最多 {_MAX_RECIPIENTS} 个。")
    subject = _text(subject, "subject", 200)
    body = _text(body, "body", _MAX_BODY)
    if "\r" in subject or "\n" in subject:
        raise MailError("subject 不能包含换行。")
    in_reply_to = _thread_header(in_reply_to, "In-Reply-To")
    references = _thread_header(references, "References")
    sender = "demo@163.com" if demo else _config()[0]

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(to_list)
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="163.com")
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    if html:
        msg.set_content(re.sub(r"<[^>]+>", " ", body) or " ")
        msg.add_alternative(body, subtype="html")
    else:
        msg.set_content(body)
    # add_attachment converts the message to multipart/mixed, so it must run after
    # the body and its HTML alternative; the reverse order loses the body.
    for item in attachments:
        msg.add_attachment(item.data, maintype=item.maintype, subtype=item.subtype,
                           filename=item.filename)
    return msg, to_list, cc_list, bcc_list


def _summary(attachments: Sequence[Outgoing]) -> list[dict]:
    """Describe attachments for the confirmation preview: names and sizes only."""
    return [{"filename": item.filename, "size": item.size,
             "content_type": item.content_type} for item in attachments]


def preview(*, to: str, subject: str, body: str, cc: str = "", bcc: str = "",
            html: bool = False, demo: bool = False,
            in_reply_to: str = "", references: str = "",
            attachments: Sequence[Outgoing] = ()) -> dict:
    """Validate inputs and return a preview without connecting to SMTP."""
    msg, to_list, cc_list, bcc_list = prepare(to=to, subject=subject, body=body,
                                              cc=cc, bcc=bcc, html=html, demo=demo,
                                              in_reply_to=in_reply_to, references=references,
                                              attachments=attachments)
    return {
        "sent": False,
        "needs_confirmation": True,
        "preview": {
            "to": to_list, "cc": cc_list, "bcc": bcc_list,
            "subject": msg["Subject"], "body_preview": body[:500],
            "body_chars": len(body), "html": bool(html),
            "attachments": _summary(attachments),
            "in_reply_to": in_reply_to or None,
        },
        "next": "确认后以 confirm=true 再调用；不会自动重试。",
    }


def send(*, to: str, subject: str, body: str, cc: str = "", bcc: str = "",
         html: bool = False, confirm: bool = False, demo: bool = False,
         in_reply_to: str = "", references: str = "",
         attachments: Sequence[Outgoing] = ()) -> dict:
    """Send only when confirm=True; otherwise return a preview."""
    if not confirm:
        return preview(to=to, subject=subject, body=body, cc=cc, bcc=bcc, html=html, demo=demo,
                       in_reply_to=in_reply_to, references=references,
                       attachments=attachments)
    msg, to_list, cc_list, bcc_list = prepare(to=to, subject=subject, body=body,
                                              cc=cc, bcc=bcc, html=html, demo=demo,
                                              in_reply_to=in_reply_to, references=references,
                                              attachments=attachments)
    if demo:
        return {"sent": True, "demo": True, "to": to_list, "cc": cc_list,
                "bcc_count": len(bcc_list), "subject": msg["Subject"],
                "attachment_count": len(attachments),
                "message_id": msg["Message-ID"], "note": "演示模式未连接 SMTP。"}

    address, code = _config()
    try:
        with smtplib.SMTP_SSL(_SMTP_HOST, _SMTP_PORT,
                              context=ssl.create_default_context(), timeout=20) as smtp:
            smtp.login(address, code)
            smtp.send_message(msg, from_addr=address, to_addrs=to_list + cc_list + bcc_list)
    except smtplib.SMTPAuthenticationError:
        raise MailError("163 SMTP 认证失败，请检查客户端授权码并确认已开启 SMTP 服务。") from None
    except smtplib.SMTPRecipientsRefused:
        raise MailError("收件人被 163 SMTP 拒绝，请检查地址。") from None
    except smtplib.SMTPException:
        raise MailError("163 SMTP 发送失败，请稍后重试。") from None
    except (OSError, TimeoutError):
        raise MailError("163 SMTP 网络连接失败或超时。") from None
    return {"sent": True, "demo": False, "to": to_list, "cc": cc_list,
            "bcc_count": len(bcc_list), "subject": msg["Subject"],
            "attachment_count": len(attachments),
            "message_id": msg["Message-ID"]}
