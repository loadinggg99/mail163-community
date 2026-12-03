"""从客户端视角验收：启动服务子进程，走真正的 stdio 协议完成搜索、阅读和复查。

默认用虚构邮箱；只有显式 --live 才向服务进程提供测试账号并连接真实收件箱。
"""
import argparse
import asyncio
import json
import os
import sys
from datetime import date, timedelta

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult


async def exercise(*, live: bool = False) -> dict:
    args = ["-B", "-m", "netease_mail_mcp.server"]
    if not live:
        args.append("--demo")
    # 显式控制子进程拿到的邮箱变量：演示不传，真实验收只传这两项。
    env = {k: os.environ[k] for k in ("NETEASE_EMAIL", "NETEASE_AUTH_CODE") if live and k in os.environ}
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
                raise RuntimeError(f"{name} 调用失败：{result.content}")
            if result.structured_content is None:
                raise RuntimeError(f"{name} 没有返回预期的结构化数据。")
            return result.structured_content

        recent = await call("list_emails", {"limit": 2})
        query = {"subject": "发票", "unread_only": True,
                 "since": (date.today() - timedelta(days=6)).isoformat(), "limit": 10}
        async def locate(target=None):
            cursor = None
            for _ in range(5):
                page = await call("search_emails", dict(query, cursor=cursor))
                for email in page["items"]:
                    if target is None or email["email_id"] == target:
                        return email
                cursor = page["next_cursor"]
                if cursor is None:
                    return None
            raise RuntimeError("达到演示的 5 页检查上限，尚不能断定没有匹配邮件。")

        hit = await locate()
        if hit is None:
            raise RuntimeError("没有匹配的测试邮件：请准备近 7 天主题含“发票”的未读测试邮件。")
        detail = await call("read_email", {"email_id": hit["email_id"]})
        readback = await locate(hit["email_id"])
        if not detail["body"] or not readback or not readback["unread"]:
            raise RuntimeError("未通过正文和未读标记复查。")
        if live:
            return {"模式": "真实 163 测试收件箱", "可用工具": tools, "找到了未读发票": True,
                    "正文非空": True, "读取后仍未读": True}
        return {"模式": "离线模拟邮箱，经 stdio 调用", "可用工具": tools,
                "最近邮件": [m["subject"] for m in recent["items"]],
                "搜索命中": detail["subject"], "正文": detail["body"],
                "附件名（未下载）": detail["attachments"], "读取后仍未读": True}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="默认用模拟邮箱验证 MCP 全链路。")
    cli.add_argument("--live", action="store_true", help="显式访问真实测试邮箱；只打印验收结果。")
    print(json.dumps(asyncio.run(exercise(live=cli.parse_args().live)), indent=2, ensure_ascii=False))
