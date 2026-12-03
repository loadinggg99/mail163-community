"""从客户端视角验收：启动服务子进程，走真正的 stdio 协议完成搜索、阅读和复查。

默认用虚构邮箱；只有显式 --live 才向服务进程提供测试账号并连接真实收件箱。
"""
import argparse
import asyncio
import json
import os
import re
import sys
from datetime import date, timedelta

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult


class LiveCheckError(Exception):
    """真实验收脚本允许显示的、不会包含邮件原文的错误。"""


async def _locate(call, query, *, exact_subject=None, target_id=None):
    cursor = None
    for _ in range(5):
        page = await call("search_emails", dict(query, cursor=cursor))
        for email in page["items"]:
            if exact_subject is not None and email["subject"] != exact_subject:
                continue
            if target_id is None or email["email_id"] == target_id:
                return email
        cursor = page["next_cursor"]
        if cursor is None:
            return None
    raise LiveCheckError("达到 5 页检查上限，尚不能断定没有匹配邮件。")


async def _verify_live(call, test_id: str) -> None:
    # 用独特主题定向验收；搜索允许子串匹配，读取正文前必须再次比较完整主题。
    subject = f"发票 MCP测试-{test_id}"
    query = {"subject": subject, "unread_only": True, "limit": 10,
             "since": (date.today() - timedelta(days=1)).isoformat()}
    hit = await _locate(call, query, exact_subject=subject)
    if hit is None:
        raise LiveCheckError("没有找到指定主题的未读测试邮件；请检查收件箱、主题和已读状态。")
    detail = await call("read_email", {"email_id": hit["email_id"], "max_chars": 100})
    readback = await _locate(call, query, exact_subject=subject, target_id=hit["email_id"])
    if not detail["body"].strip() or not readback or not readback["unread"]:
        raise LiveCheckError("未通过正文非空或读取后仍未读的复查。")


async def exercise(*, live: bool = False, test_id: str | None = None) -> dict:
    args = ["-B", "-m", "netease_mail_mcp.server"]
    env = {}
    if live:
        if not test_id or not re.fullmatch(r"[0-9a-f]{12}", test_id):
            raise LiveCheckError("真实模式必须提供 --test-id，格式为 12 位小写十六进制字符。")
        # 不搜用户机器上的凭据，只从用户显式配置的进程环境读取。
        env = {k: os.environ.get(k, "") for k in ("NETEASE_EMAIL", "NETEASE_AUTH_CODE")}
        if not all(env.values()):
            raise LiveCheckError("请先在本机终端设置 NETEASE_EMAIL 和 NETEASE_AUTH_CODE，再运行真实验收。")
    else:
        args.append("--demo")
    params = StdioServerParameters(command=sys.executable, args=args, env=env)
    # 这里建立的是真正的父子进程协议连接；同时覆盖启动、握手、序列化和工具调度。
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
        await client.initialize()
        tools = sorted(t.name for t in (await client.list_tools()).tools)
        if tools != ["list_emails", "read_email", "search_emails"]:
            raise RuntimeError(f"工具清单与只读首版不符：{tools}")

        async def call(name, args):
            result = await client.call_tool(name, args)
            if not isinstance(result, CallToolResult):
                raise RuntimeError(f"{name} 返回了不支持的 MCP 结果类型。")
            if result.is_error:
                if live:
                    # 不把服务返回的任意内容写到终端；具体认证诊断由 --check 提供。
                    raise LiveCheckError(f"{name} 调用失败；请先运行 --check 确认授权与网络。")
                raise RuntimeError(f"{name} 调用失败：{result.content}")
            if result.structured_content is None:
                raise RuntimeError(f"{name} 没有返回预期的结构化数据。")
            return result.structured_content

        if live:
            assert test_id is not None  # 真实模式在启动子进程前已校验。
            await _verify_live(call, test_id)
            return {"模式": "真实 163 测试收件箱", "可用工具": tools, "找到了指定测试邮件": True,
                    "正文非空": True, "读取后仍未读": True}

        recent = await call("list_emails", {"limit": 2})
        query = {"subject": "发票", "unread_only": True,
                 "since": (date.today() - timedelta(days=6)).isoformat(), "limit": 10}
        hit = await _locate(call, query)
        if hit is None:
            raise RuntimeError("内置演示中缺少匹配的未读发票。")
        detail = await call("read_email", {"email_id": hit["email_id"]})
        readback = await _locate(call, query, target_id=hit["email_id"])
        if not detail["body"] or not readback or not readback["unread"]:
            raise RuntimeError("未通过正文和未读标记复查。")
        return {"模式": "离线模拟邮箱，经 stdio 调用", "可用工具": tools,
                "最近邮件": [m["subject"] for m in recent["items"]],
                "搜索命中": detail["subject"], "正文": detail["body"],
                "附件名（未下载）": detail["attachments"], "读取后仍未读": True}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="默认用模拟邮箱验证 MCP 全链路。")
    cli.add_argument("--live", action="store_true", help="显式访问真实测试邮箱；只打印验收结果。")
    cli.add_argument("--test-id", help="真实测试邮件标题中的 12 位小写十六进制编号。")
    options = cli.parse_args()
    if options.test_id and not options.live:
        cli.error("--test-id 只能与 --live 一起使用。")
    try:
        report = asyncio.run(exercise(live=options.live, test_id=options.test_id))
    except LiveCheckError as exc:
        print(f"验收未通过：{exc}", file=sys.stderr)
        raise SystemExit(1) from None
    except Exception:
        if not options.live:
            raise
        print("验收未通过：本地 MCP 协议或数据异常；请先运行 --check，再验证模拟演示。", file=sys.stderr)
        raise SystemExit(1) from None
    print(json.dumps(report, indent=2, ensure_ascii=False))
