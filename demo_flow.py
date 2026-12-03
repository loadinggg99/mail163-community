"""Client-side acceptance test: start the server over stdio, then search, read and re-check.

The demo mailbox is used by default. Only --live passes a test account to the
server process and connects to a real inbox.
"""
import argparse
import asyncio
import json
import os
import re
import sys
from contextlib import contextmanager, nullcontext
from datetime import date, timedelta

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult


class LiveCheckError(Exception):
    """A safe error for live checks; it never includes raw email data."""


_IMAP_HINTS = {
    "认证失败": "授权码认证失败或 IMAP 未启用。",
    "客户端标识协商失败": "网易 IMAP 客户端标识协商失败。",
    "只读方式打开": "无法只读打开收件箱。",
    "TLS 安全连接失败": "无法建立 TLS 安全连接。",
    "连接失败或已断开": "网易 IMAP 网络连接失败或已断开。",
    "连接 163 IMAP 超时": "连接网易 IMAP 超时。",
    "检索 163 收件箱失败": "网易 IMAP 搜索候选邮件失败。",
    "读取邮件头失败": "网易 IMAP 返回的邮件头无法读取。",
    "读取邮件正文失败": "网易 IMAP 返回的正文或 MIME 结构无法读取。",
    "未返回请求的正文部分": "网易 IMAP 未返回请求的正文部件。",
    "服务器返回的正文不完整": "网易 IMAP 返回的正文部件不完整。",
    "超过 256 KiB": "正文超过 256 KiB 的传输上限。",
}


def _safe_tool_hint(result: CallToolResult) -> str:
    # Classify with fixed keywords and return fixed sentences; unknown responses may contain email or credentials.
    text = getattr(result.content[0], "text", "") if result.content else ""
    return next((hint for key, hint in _IMAP_HINTS.items() if key in text),
                "工具返回错误，未显示原始响应。")


@contextmanager
def _live_stage(label: str):
    try:
        yield
    except LiveCheckError as exc:
        raise LiveCheckError(f"{label}：{exc}") from None
    except Exception:
        raise LiveCheckError(f"{label}：MCP 请求失败或返回的数据格式不符合预期。") from None


def _live_cli_error(exc: Exception) -> str:
    if isinstance(exc, LiveCheckError):
        return str(exc)
    # stdio/session uses task groups; business exceptions can be wrapped in nested ExceptionGroups.
    if isinstance(exc, ExceptionGroup):
        safe, other = exc.split(LiveCheckError)
        if safe is not None and other is None:
            while isinstance(safe, ExceptionGroup) and len(safe.exceptions) == 1:
                safe = safe.exceptions[0]
            if isinstance(safe, LiveCheckError):
                return str(safe)
    return "启动或关闭本地 MCP 会话失败；请先运行模拟演示检查本地环境。"


async def _search_items(call, query):
    cursor = None
    for _ in range(5):
        page = await call("search_emails", dict(query, cursor=cursor))
        for email in page["items"]:
            yield email
        cursor = page["next_cursor"]
        if cursor is None:
            return
    raise LiveCheckError("达到 5 页检查上限，尚不能断定没有匹配邮件。")


async def _locate(call, query, *, exact_subject=None, target_id=None):
    async for email in _search_items(call, query):
        if exact_subject is not None and email["subject"] != exact_subject:
            continue
        if target_id is None or email["email_id"] == target_id:
            return email
    return None


async def _diagnose_live_miss(call, query, test_id: str, exact_subject: str) -> str:
    # Only after the first search misses, re-check headers by test ID; diagnosis must never read a body.
    diagnostic_query = dict(query, subject=test_id, unread_only=False)
    found_partial = False
    async for item in _search_items(call, diagnostic_query):
        if item["subject"] == exact_subject:
            if item["unread"]:
                return "补查找到了未读测试信，但首次搜索未命中；可能是邮件刚到或状态刚更新，请重试。"
            return "找到了完整主题匹配的测试信，但它已读；请在收件箱列表中标为未读，或重发一封新测试信。"
        found_partial = True
    if found_partial:
        return "收件箱里有主题包含测试编号的邮件，但完整主题不同；请原样复制终端提示的主题，不要加前缀或多余空格。"
    return "近两天的收件箱里未找到本次测试编号（也查了已读邮件）；请检查是否投递成功、是否在垃圾箱或其他文件夹，以及编号是否属于本次运行。"


async def _verify_live(call, test_id: str) -> None:
    # Use a unique subject; search is substring-based, so compare the full subject before reading a body.
    subject = f"发票 MCP测试-{test_id}"
    query = {"subject": subject, "unread_only": True, "limit": 10,
             "since": (date.today() - timedelta(days=1)).isoformat()}
    with _live_stage("查找测试信"):
        hit = await _locate(call, query, exact_subject=subject)
        if hit is None:
            raise LiveCheckError(await _diagnose_live_miss(call, query, test_id, subject))
        if not hit["unread"]:
            raise LiveCheckError("测试信不再是未读；请在收件箱列表中标为未读后再试。")
        email_id = hit["email_id"]
    with _live_stage("读取正文"):
        detail = await call("read_email", {"email_id": email_id, "max_chars": 100})
        if not detail["body"].strip():
            raise LiveCheckError("测试信未返回非空的可读正文；请用一行普通文字重新发测试信。")
    with _live_stage("复查未读"):
        readback = await _locate(call, query, exact_subject=subject, target_id=email_id)
        if not readback or not readback["unread"]:
            raise LiveCheckError("读后未在未读结果中找到同一封信；请检查网页端的状态。")


async def exercise(*, live: bool = False, test_id: str | None = None) -> dict:
    args = ["-B", "-m", "netease_mail_mcp.server"]
    mode = os.environ.get("NETEASE_MAIL_MODE", "readonly").strip().lower()
    allow_attachments = os.environ.get("NETEASE_ALLOW_ATTACHMENTS", "0").strip().lower() in {"1", "true", "yes"}
    env = {"NETEASE_MAIL_MODE": mode, "NETEASE_ALLOW_ATTACHMENTS": "1" if allow_attachments else "0"}
    if live:
        if not test_id or not re.fullmatch(r"[0-9a-f]{12}", test_id):
            raise LiveCheckError("真实模式必须提供 --test-id，格式为 12 位小写十六进制字符。")
        # Do not scan the machine for credentials; read only the process environment the user configured.
        env.update({k: os.environ.get(k, "") for k in ("NETEASE_EMAIL", "NETEASE_AUTH_CODE")})
        if not all(env.get(k) for k in ("NETEASE_EMAIL", "NETEASE_AUTH_CODE")):
            raise LiveCheckError("请先在本机终端设置 NETEASE_EMAIL 和 NETEASE_AUTH_CODE，再运行真实验收。")
    else:
        args.append("--demo")
        mode, allow_attachments = "full", True
        env["NETEASE_MAIL_MODE"] = mode
        env["NETEASE_ALLOW_ATTACHMENTS"] = "1"
    expected = ["get_email_attachments", "get_mailbox_stats", "list_emails", "list_folders",
                "read_email", "search_emails", "wait_for_message"]
    if allow_attachments:
        expected.append("download_attachment")
    if mode in {"send", "full"}:
        expected.extend(["forward_email", "reply_email", "save_draft", "send_email"])
    if mode == "full":
        expected.extend(["create_folder", "delete_emails", "mark_emails_read", "move_emails"])
    expected.sort()
    params = StdioServerParameters(command=sys.executable, args=args, env=env)
    # This is a real parent/child protocol connection; it covers startup, handshake, serialization and dispatch.
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
        with (_live_stage("MCP 握手与工具发现") if live else nullcontext()):
            await client.initialize()
            tools = sorted(t.name for t in (await client.list_tools()).tools)
            if tools != expected:
                raise LiveCheckError("找不到预期的工具集合；请确认启动的是本项目且模式配置有效。")

        async def call(name, args):
            result = await client.call_tool(name, args)
            if not isinstance(result, CallToolResult):
                raise RuntimeError(f"{name} 返回了不支持的 MCP 结果类型。")
            if result.is_error:
                if live:
                    raise LiveCheckError(_safe_tool_hint(result))
                raise RuntimeError(f"{name} 调用失败：{result.content}")
            if result.structured_content is None:
                raise RuntimeError(f"{name} 没有返回预期的结构化数据。")
            return result.structured_content

        if live:
            assert test_id is not None  # Validated before the server process starts.
            await _verify_live(call, test_id)
            stats = await call("get_mailbox_stats", {})
            folders = await call("list_folders", {})
            return {"模式": "真实 163 测试收件箱", "可用工具": tools, "找到了指定测试邮件": True,
                    "正文非空": True, "读取后仍未读": True,
                    "收件箱统计": {"messages": stats["messages"], "unseen": stats["unseen"]},
                    "文件夹数": len(folders["folders"])}

        recent = await call("list_emails", {"limit": 2})
        folders = await call("list_folders", {})
        stats = await call("get_mailbox_stats", {})
        sent_folder = await call("list_emails", {"folder": "Sent", "limit": 5})
        waited = await call("wait_for_message", {"subject": "演示中不存在的主题", "timeout_seconds": 1,
                                                 "interval_seconds": 1})
        query = {"subject": "发票", "unread_only": True,
                 "since": (date.today() - timedelta(days=6)).isoformat(), "limit": 10}
        hit = await _locate(call, query)
        if hit is None:
            raise RuntimeError("内置演示中缺少匹配的未读发票。")
        detail = await call("read_email", {"email_id": hit["email_id"]})
        readback = await _locate(call, query, target_id=hit["email_id"])
        if not detail["body"] or not readback or not readback["unread"]:
            raise RuntimeError("未通过正文和未读标记复查。")

        attachments = await call("get_email_attachments", {"email_id": hit["email_id"]})
        attachment = attachments["attachments"][0]
        downloaded = await call("download_attachment", {"email_id": hit["email_id"],
                                                        "attachment_id": attachment["attachment_id"]})
        reply = await call("reply_email", {"email_id": hit["email_id"], "body": "演示回复。",
                                           "confirm": False})
        forward = await call("forward_email", {"email_id": hit["email_id"], "to": "demo@163.com",
                                               "body": "演示转发。", "confirm": False})
        draft = await call("save_draft", {"to": "demo@163.com", "subject": "演示草稿",
                                          "body": "演示草稿正文。"})
        marked = await call("mark_emails_read", {"email_ids": [hit["email_id"]], "read": True})
        moved = await call("move_emails", {"email_ids": [hit["email_id"]], "folder": "Sent"})
        delete_preview = await call("delete_emails", {"email_ids": [hit["email_id"]], "confirm": False})
        created = await call("create_folder", {"name": "演示文件夹"})
        report = {"模式": "离线模拟邮箱，经 stdio 调用", "可用工具": tools,
                  "最近邮件": [m["subject"] for m in recent["items"]],
                  "文件夹数": len(folders["folders"]), "未读数": stats["unseen"],
                  "已发送条数": len(sent_folder["items"]),
                  "等待超时": waited["found"] is False,
                  "搜索命中": detail["subject"], "正文": detail["body"],
                  "附件名（未下载）": detail["attachments"], "附件数": len(attachments["attachments"]),
                  "附件下载字节": len(downloaded["data_base64"]),
                  "回复预览": reply["preview"]["subject"],
                  "转发预览": forward["preview"]["subject"],
                  "草稿保存": draft["saved"], "标记": marked["updated"],
                  "移动": moved["moved"], "删除需确认": delete_preview["needs_confirmation"],
                  "新建文件夹": created["created"], "读取后仍未读": True}
        if mode in {"send", "full"}:
            preview = await call("send_email", {"to": "demo@163.com", "subject": "演示发送",
                                                "body": "仅演示，不联网。", "confirm": False})
            sent = await call("send_email", {"to": "demo@163.com", "subject": "演示发送",
                                             "body": "仅演示，不联网。", "confirm": True})
            if preview["sent"] or not preview["needs_confirmation"] or not sent["sent"]:
                raise RuntimeError("发送预览或确认演示未通过。")
            report["发送预览"] = preview["preview"]["subject"]
            report["演示发送"] = sent["demo"]
        return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="默认用模拟邮箱验证 MCP 全链路。")
    cli.add_argument("--live", action="store_true", help="显式访问真实测试邮箱；只打印验收结果。")
    cli.add_argument("--test-id", help="真实测试邮件标题中的 12 位小写十六进制编号。")
    options = cli.parse_args()
    if options.test_id and not options.live:
        cli.error("--test-id 只能与 --live 一起使用。")
    try:
        report = asyncio.run(exercise(live=options.live, test_id=options.test_id))
    except Exception as exc:
        if not options.live:
            raise
        print(f"验收未通过：{_live_cli_error(exc)}", file=sys.stderr)
        raise SystemExit(1) from None
    print(json.dumps(report, indent=2, ensure_ascii=False))
