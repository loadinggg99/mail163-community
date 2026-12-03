import asyncio
import os
from pathlib import Path
import runpy
from unittest.mock import AsyncMock, patch
import subprocess
import sys
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_contract_and_handled_errors(self):
        params = StdioServerParameters(command=sys.executable, args=["-B", "-m", "netease_mail_mcp.server", "--demo"])
        async with asyncio.timeout(30), stdio_client(params) as pipes, ClientSession(*pipes) as session:
            await session.initialize()
            names = {t.name: t for t in (await session.list_tools()).tools}
            self.assertEqual(set(names), {"list_emails", "search_emails", "read_email"})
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

    async def test_live_refuses_to_read_partial_match(self):
        call = AsyncMock(return_value={"items": [{"subject": "转发：" + self.subject,
                                                   "email_id": "other", "unread": True}],
                                       "next_cursor": None})
        with self.assertRaisesRegex(self.flow["LiveCheckError"], "指定主题"):
            await self.flow["_verify_live"](call, self.test_id)
        call.assert_awaited_once()
        self.assertEqual(call.await_args.args[0], "search_emails")

    async def test_live_checks_id_and_credentials_before_connecting(self):
        with patch.dict(os.environ, {"NETEASE_EMAIL": "", "NETEASE_AUTH_CODE": ""}):
            with self.assertRaisesRegex(self.flow["LiveCheckError"], "--test-id"):
                await self.flow["exercise"](live=True)
            with self.assertRaisesRegex(self.flow["LiveCheckError"], "NETEASE_AUTH_CODE"):
                await self.flow["exercise"](live=True, test_id=self.test_id)


if __name__ == "__main__":
    unittest.main()
