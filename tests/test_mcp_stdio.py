import asyncio
import os
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import AsyncMock, patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import CallToolResult, TextContent


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_contract_and_handled_errors(self):
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", "-m", "netease_mail_mcp.server", "--demo"],
            env={"NETEASE_MAIL_MODE": "readonly"},
        )
        async with asyncio.timeout(30), stdio_client(params) as pipes, ClientSession(*pipes) as session:
            await session.initialize()
            names = {t.name: t for t in (await session.list_tools()).tools}
            self.assertEqual(set(names), {"list_emails", "search_emails", "read_email",
                                          "list_folders", "get_mailbox_stats",
                                          "get_email_attachments", "wait_for_message"})
            self.assertTrue(all(t.annotations and t.annotations.read_only_hint for t in names.values()))
            result = await session.call_tool("list_emails", {"limit": 1})
            self.assertFalse(result.is_error)
            self.assertIsNotNone(result.structured_content)
            self.assertEqual(len(result.structured_content["items"]), 1)
            response = await session.call_tool("read_email", {"email_id": "stale"})
            self.assertTrue(response.is_error)
            self.assertIn("重新列出邮件", response.content[0].text)
            response = await session.call_tool("search_emails", {"since": "2026-02-30"})
            self.assertTrue(response.is_error)

    def test_missing_config_never_opens_mailbox(self):
        env = {k: v for k, v in os.environ.items() if k not in {"NETEASE_EMAIL", "NETEASE_AUTH_CODE"}}
        run = subprocess.run([sys.executable, "-B", "-m", "netease_mail_mcp.server", "--check"],
                             capture_output=True, text=True, env=env, timeout=20)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("检查失败", run.stderr)
        self.assertNotIn("Traceback", run.stderr)

    async def test_send_mode_registers_confirmed_send_tool(self):
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", "-m", "netease_mail_mcp.server", "--demo"],
            env={"NETEASE_MAIL_MODE": "send"},
        )
        async with asyncio.timeout(30), stdio_client(params) as pipes, ClientSession(*pipes) as session:
            await session.initialize()
            names = {t.name: t for t in (await session.list_tools()).tools}
            self.assertIn("send_email", names)
            self.assertFalse(names["send_email"].annotations.read_only_hint)
            self.assertFalse(names["send_email"].annotations.destructive_hint)

            args = {"to": "demo@163.com", "subject": "演示发送", "body": "仅演示，不联网。"}
            preview = await session.call_tool("send_email", args)
            self.assertFalse(preview.structured_content["sent"])
            self.assertTrue(preview.structured_content["needs_confirmation"])
            sent = await session.call_tool("send_email", dict(args, confirm=True))
            self.assertTrue(sent.structured_content["sent"])
            self.assertTrue(sent.structured_content["demo"])
            for name in ("reply_email", "forward_email", "save_draft"):
                self.assertIn(name, names)
            for name in ("mark_emails_read", "move_emails", "delete_emails", "create_folder"):
                self.assertNotIn(name, names)

    async def test_full_mode_registers_read_attachments_compose_and_write_tools(self):
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", "-m", "netease_mail_mcp.server", "--demo"],
            env={"NETEASE_MAIL_MODE": "full", "NETEASE_ALLOW_ATTACHMENTS": "1"},
        )
        async with asyncio.timeout(30), stdio_client(params) as pipes, ClientSession(*pipes) as session:
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            self.assertEqual(names, {
                "list_emails", "search_emails", "read_email", "list_folders", "get_mailbox_stats",
                "get_email_attachments", "download_attachment", "wait_for_message",
                "send_email", "reply_email", "forward_email", "save_draft",
                "mark_emails_read", "move_emails", "delete_emails", "create_folder",
            })
            found = (await session.call_tool("search_emails", {"subject": "发票"})).structured_content
            email_id = found["items"][0]["email_id"]

            attachments = (await session.call_tool("get_email_attachments",
                                                    {"email_id": email_id})).structured_content
            attachment_id = attachments["attachments"][0]["attachment_id"]
            downloaded = (await session.call_tool("download_attachment", {
                "email_id": email_id, "attachment_id": attachment_id})).structured_content
            self.assertTrue(downloaded["data_base64"])

            reply = (await session.call_tool("reply_email", {
                "email_id": email_id, "body": "回复", "confirm": False})).structured_content
            forward = (await session.call_tool("forward_email", {
                "email_id": email_id, "to": "demo@163.com", "confirm": False})).structured_content
            self.assertTrue(reply["needs_confirmation"])
            self.assertTrue(forward["needs_confirmation"])

            draft = (await session.call_tool("save_draft", {
                "to": "demo@163.com", "subject": "草稿", "body": "草稿正文"})).structured_content
            self.assertTrue(draft["saved"])
            marked = (await session.call_tool("mark_emails_read", {
                "email_ids": [email_id], "read": True})).structured_content
            self.assertEqual(marked["updated"], 1)
            moved = (await session.call_tool("move_emails", {
                "email_ids": [email_id], "folder": "Sent"})).structured_content
            self.assertEqual(moved["moved"], 1)
            preview = (await session.call_tool("delete_emails", {
                "email_ids": [email_id], "confirm": False})).structured_content
            self.assertTrue(preview["needs_confirmation"])
            created = (await session.call_tool("create_folder", {
                "name": "演示文件夹"})).structured_content
            self.assertEqual(created["created"], "演示文件夹")

    def test_demo_walkthrough(self):
        script = Path(__file__).resolve().parents[1] / "demo_flow.py"
        run = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('"读取后仍未读": true', run.stdout)


class LiveWalkthroughTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = Path(__file__).resolve().parents[1] / "demo_flow.py"
        cls.flow = runpy.run_path(str(cls.script))
        cls.test_id = "012345abcdef"
        cls.subject = f"发票 MCP测试-{cls.test_id}"

    async def test_only_reads_exact_live_subject_and_checks_same_id(self):
        similar = {"subject": "回复：" + self.subject, "email_id": "other", "unread": True}
        target = {"subject": self.subject, "email_id": "test", "unread": True}
        call = AsyncMock(side_effect=[
            {"items": [similar], "next_cursor": "next-page"},
            {"items": [target], "next_cursor": None},
            {"body": "虚构验收正文"},
            {"items": [dict(target, email_id="new-test"), target], "next_cursor": None},
        ])
        await self.flow["_verify_live"](call, self.test_id)
        self.assertEqual([x.args[0] for x in call.await_args_list],
                         ["search_emails", "search_emails", "read_email", "search_emails"])
        self.assertEqual(call.await_args_list[2].args[1], {"email_id": "test", "max_chars": 100})
        self.assertEqual(call.await_args_list[1].args[1]["cursor"], "next-page")

    async def test_live_refuses_read_and_diagnoses_misses_using_headers_only(self):
        scenarios = [
            ({"subject": "转发：" + self.subject, "email_id": "other", "unread": True}, "完整主题不同"),
            ({"subject": self.subject, "email_id": "other", "unread": False}, "但它已读"),
            ({"subject": self.subject, "email_id": "other", "unread": True}, "首次搜索未命中"),
            (None, "未找到本次测试编号"),
        ]
        for item, message in scenarios:
            with self.subTest(message=message):
                call = AsyncMock(side_effect=[{"items": [], "next_cursor": None},
                                              {"items": [item] if item else [], "next_cursor": None}])
                with self.assertRaisesRegex(self.flow["LiveCheckError"], message):
                    await self.flow["_verify_live"](call, self.test_id)
                self.assertEqual([x.args[0] for x in call.await_args_list], ["search_emails", "search_emails"])
                first, followup = (x.args[1] for x in call.await_args_list)
                self.assertTrue(first["unread_only"])
                self.assertFalse(followup["unread_only"])
                self.assertEqual(followup["subject"], self.test_id)
                self.assertEqual(followup["since"], first["since"])

    async def test_live_cli_preserves_diagnosis_through_real_stdio_session(self):
        params = StdioServerParameters(command=sys.executable,
                                      args=["-B", "-m", "netease_mail_mcp.server", "--demo"])
        try:
            async with asyncio.timeout(30), stdio_client(params) as pipes, ClientSession(*pipes) as session:
                await session.initialize()

                async def call(name, args):
                    result = await session.call_tool(name, args)
                    return result.structured_content

                # The demo mailbox has no such test ID; reproduce the old lost-diagnosis path through a real stdio session.
                await self.flow["_verify_live"](call, self.test_id)
        except Exception as exc:
            message = self.flow["_live_cli_error"](exc)
        else:
            self.fail("内置演示邮箱不应命中真实测试主题")
        self.assertIn("查找测试信：近两天的收件箱里未找到本次测试编号", message)
        self.assertNotIn(self.test_id, message)

    async def test_live_reports_read_failure_without_dumping_response(self):
        target = {"subject": self.subject, "email_id": "test", "unread": True}
        secret = "虚构私密邮件内容"
        call = AsyncMock(side_effect=[{"items": [target], "next_cursor": None}, ValueError(secret)])
        with self.assertRaisesRegex(self.flow["LiveCheckError"], "读取正文") as raised:
            await self.flow["_verify_live"](call, self.test_id)
        self.assertNotIn(secret, str(raised.exception))
        tool_error = CallToolResult(is_error=True, content=[TextContent(type="text", text=secret)])
        self.assertEqual(self.flow["_safe_tool_hint"](tool_error), "工具返回错误，未显示原始响应。")
        tool_error.content[0].text = "邮件不存在或未返回请求的正文部分。" + secret
        self.assertEqual(self.flow["_safe_tool_hint"](tool_error), "网易 IMAP 未返回请求的正文部件。")

    async def test_live_reports_unread_recheck_separately(self):
        target = {"subject": self.subject, "email_id": "test", "unread": True}
        call = AsyncMock(side_effect=[{"items": [target], "next_cursor": None},
                                      {"body": "虚构验收正文"}, {"items": [], "next_cursor": None}])
        with self.assertRaisesRegex(self.flow["LiveCheckError"], "复查未读"):
            await self.flow["_verify_live"](call, self.test_id)

    async def test_live_checks_id_and_credentials_before_connecting(self):
        with patch.dict(os.environ, {"NETEASE_EMAIL": "", "NETEASE_AUTH_CODE": ""}):
            with self.assertRaisesRegex(self.flow["LiveCheckError"], "--test-id"):
                await self.flow["exercise"](live=True)
            with self.assertRaisesRegex(self.flow["LiveCheckError"], "NETEASE_AUTH_CODE"):
                await self.flow["exercise"](live=True, test_id=self.test_id)


if __name__ == "__main__":
    unittest.main()
