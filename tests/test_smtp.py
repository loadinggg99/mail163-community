import os
import smtplib
import unittest
from unittest.mock import patch

from netease_mail_mcp import smtp_sender
from netease_mail_mcp.attachments import Outgoing
from netease_mail_mcp.models import MailError

_ENV = {"NETEASE_EMAIL": "offline-fixture@163.com", "NETEASE_AUTH_CODE": "fake-code"}


class SmtpTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, _ENV, clear=True))

    def test_preview_and_unconfirmed_send_never_connect(self):
        with patch("smtplib.SMTP_SSL") as factory:
            for call in (
                lambda: smtp_sender.preview(to="friend@example.com", subject="Hi", body="Hello"),
                lambda: smtp_sender.send(to="friend@example.com", subject="Hi", body="Hello",
                                         confirm=False),
            ):
                result = call()
                self.assertFalse(result["sent"])
                self.assertTrue(result["needs_confirmation"])
                self.assertEqual(result["preview"]["attachments"], [])
            factory.assert_not_called()

    def test_demo_send_never_connects(self):
        with patch("smtplib.SMTP_SSL") as factory:
            result = smtp_sender.send(to="friend@example.com", subject="Hi", body="Hello",
                                      confirm=True, demo=True)
            self.assertTrue(result["sent"])
            self.assertTrue(result["demo"])
            factory.assert_not_called()

    def test_real_send_uses_ssl_login_and_includes_bcc_in_envelope_only(self):
        with patch("smtplib.SMTP_SSL") as factory:
            smtp = factory.return_value.__enter__.return_value
            result = smtp_sender.send(
                to="a@example.com", cc="b@example.com", bcc="c@example.com",
                subject="主题", body="正文", confirm=True)
            self.assertTrue(result["sent"])
            self.assertFalse(result["demo"])
            self.assertEqual(result["to"], ["a@example.com"])
            self.assertEqual(result["bcc_count"], 1)
            smtp.login.assert_called_once_with(_ENV["NETEASE_EMAIL"], _ENV["NETEASE_AUTH_CODE"])
            args, kwargs = smtp.send_message.call_args
            self.assertEqual(kwargs["to_addrs"], ["a@example.com", "b@example.com", "c@example.com"])
            self.assertEqual(kwargs["from_addr"], _ENV["NETEASE_EMAIL"])
            self.assertNotIn("Bcc", args[0])

    def test_html_body_builds_alternative(self):
        msg, _, _, _ = smtp_sender.prepare(
            to="friend@example.com", subject="HTML", body="<p>正文</p>", html=True)
        self.assertTrue(msg.is_multipart())
        self.assertIsNotNone(msg.get_body(preferencelist=("html",)))

    def test_attachment_becomes_mixed_and_keeps_body(self):
        out = Outgoing(filename="报告 2026.pdf", data=b"%PDF-1.4", maintype="application",
                       subtype="pdf")
        for html in (False, True):
            with self.subTest(html=html):
                msg, _, _, _ = smtp_sender.prepare(
                    to="friend@example.com", subject="附件", body="<p>正文</p>" if html else "正文",
                    html=html, attachments=[out])
                self.assertEqual(msg.get_content_type(), "multipart/mixed")
                self.assertIsNotNone(msg.get_body(preferencelist=("html",) if html else ("plain",)))
                names = [part.get_filename() for part in msg.iter_attachments()]
                self.assertEqual(names, ["报告 2026.pdf"])
                # 中文件名按 RFC 2231 编码，客户端才能正确显示
                self.assertIn(b"filename*=utf-8''", msg.as_bytes())

    def test_preview_lists_attachments_and_send_reports_count(self):
        out = Outgoing(filename="a.txt", data=b"hello", maintype="text", subtype="plain")
        preview = smtp_sender.preview(to="friend@example.com", subject="Hi", body="Hello",
                                      attachments=[out])
        self.assertEqual(preview["preview"]["attachments"],
                         [{"filename": "a.txt", "size": 5, "content_type": "text/plain"}])
        with patch("smtplib.SMTP_SSL") as factory:
            smtp = factory.return_value.__enter__.return_value
            result = smtp_sender.send(to="friend@example.com", subject="Hi", body="Hello",
                                      confirm=True, attachments=[out])
            self.assertEqual(result["attachment_count"], 1)
            sent = smtp.send_message.call_args[0][0]
            self.assertEqual(sent.get_content_type(), "multipart/mixed")

    def test_auth_and_network_errors_are_sanitized(self):
        with patch("smtplib.SMTP_SSL") as factory:
            smtp = factory.return_value.__enter__.return_value
            smtp.login.side_effect = smtplib.SMTPAuthenticationError(535, b"secret-marker")
            with self.assertRaisesRegex(MailError, "SMTP 认证失败") as error:
                smtp_sender.send(to="friend@example.com", subject="Hi", body="Hello", confirm=True)
            self.assertNotIn("secret-marker", str(error.exception))

            factory.side_effect = OSError("secret-marker")
            with self.assertRaisesRegex(MailError, "网络连接失败") as error:
                smtp_sender.send(to="friend@example.com", subject="Hi", body="Hello", confirm=True)
            self.assertNotIn("secret-marker", str(error.exception))

    def test_rejects_invalid_recipients_and_content(self):
        cases = (
            {"to": "", "subject": "Hi", "body": "Hello"},
            {"to": "not-an-email", "subject": "Hi", "body": "Hello"},
            {"to": "a@example.com", "subject": "", "body": "Hello"},
            {"to": "a@example.com", "subject": "a\nb", "body": "Hello"},
            {"to": "a@example.com", "subject": "Hi", "body": ""},
            {"to": "a@example.com", "subject": "Hi", "body": "Hello", "cc": "bad"},
            {"to": "a@example.com", "subject": "Hi", "body": "Hello",
             "bcc": ",".join(f"u{i}@example.com" for i in range(21))},
        )
        for kwargs in cases:
            with self.subTest(kwargs=kwargs), self.assertRaises(MailError):
                smtp_sender.preview(**kwargs)


if __name__ == "__main__":
    unittest.main()
