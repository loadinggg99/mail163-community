import base64
from datetime import date, timedelta
import unittest
from unittest.mock import patch

from netease_mail_mcp.demo import open_demo
from netease_mail_mcp.mime import decode_header_bytes, decode_header_values, decode_text
from netease_mail_mcp.models import MailError


class MimeTests(unittest.TestCase):
    def test_rfc2047_folded_chinese_headers(self):
        def word(text, charset):
            return b"=?" + charset.encode() + b"?B?" + base64.b64encode(text.encode(charset)) + b"?="

        raw = (b"Subject: " + word("电子", "utf-8") + b"\r\n " + word("发票", "gbk")
               + b"\r\nFrom: " + word("票务助手", "gb18030") + b" <demo@example.invalid>"
               + b"\r\nDate: Mon, 30 Nov 2026 12:00:00 +0800\r\n\r\nSubject: ignored")
        self.assertEqual(decode_header_bytes(raw), ("电子发票", "票务助手 <demo@example.invalid>",
                                                     "Mon, 30 Nov 2026 12:00:00 +0800"))

    def test_raw_gb18030_and_missing_fields(self):
        self.assertEqual(decode_header_bytes("Subject: 演示𠀀\r\n".encode("gb18030")), ("演示𠀀", "", ""))
        self.assertEqual(decode_header_bytes(b""), ("", "", ""))

    def test_extra_thread_headers(self):
        raw = (b"To: a@example.com\r\nCc: b@example.com\r\nMessage-ID: <m@example>\r\n"
               b"References: <r1@example> <r2@example>\r\nReply-To: r@example.com\r\n"
               b"Subject: S\r\n\r\n")
        values = decode_header_values(raw)
        self.assertEqual(values["to"], "a@example.com")
        self.assertEqual(values["cc"], "b@example.com")
        self.assertEqual(values["message-id"], "<m@example>")
        self.assertEqual(values["references"], "<r1@example> <r2@example>")
        self.assertEqual(values["reply-to"], "r@example.com")

    def test_damaged_encoding(self):
        raw = b"Subject: =?unknown?B?" + base64.b64encode("发票".encode("gbk")) + b"?="
        self.assertEqual(decode_header_bytes(raw)[0], "发票")
        self.assertEqual(decode_header_bytes(b"Subject: =?utf-8?B?A?="), ("=?utf-8?B?A?=", "", ""))
        self.assertEqual(decode_text(b"\xff", "missing", "plain"), "\ufffd")

    def test_plain_text_is_not_html(self):
        text = "中文 <b>原文</b>\n第二行"
        for charset in ("gbk", "gb18030", None):
            with self.subTest(charset=charset):
                self.assertEqual(decode_text(text.encode(charset or "utf-8"), charset, "plain"), text)

    def test_html_only_returns_visible_text_without_network(self):
        html = '''<html><head><title>内部标题</title></head><body>
        <p>账单&amp;清单</p><script>脚本</script><style>样式</style>
        <img src="https://image.example.invalid/x"><iframe src="https://frame.example.invalid/">远程内容</iframe>
        <p><a href="https://link.example.invalid/">查看说明</a><br>结束</p></body></html>'''
        with patch("socket.socket", side_effect=AssertionError("不应创建网络连接")) as socket:
            self.assertEqual(decode_text(html.encode("gbk"), "GBK", "html"), "账单&清单\n查看说明\n结束")
            socket.assert_not_called()


class DemoTests(unittest.TestCase):
    def test_dates_unread_and_uid_boundaries(self):
        # Use the first day of the month to check received-date filtering across a year boundary.
        today = date(2026, 1, 3)
        with patch("netease_mail_mcp.demo.date") as clock:
            clock.today.return_value = today
            with open_demo() as box:
                headers = box.headers(box.candidates(None, None, False, None))
                self.assertEqual(len(headers), 4)
                ids = box.candidates(today - timedelta(days=6), today + timedelta(days=1), True, None)
                invoices = [uid for uid in ids if "发票" in headers[uid].subject]
                self.assertTrue(invoices)
                uid = invoices[0]
                day = date.fromisoformat(headers[uid].date)
                self.assertIn(uid, box.candidates(day, day + timedelta(days=1), False, None))
                self.assertNotIn(uid, box.candidates(None, day, False, None))
                self.assertNotIn(uid, box.candidates(day + timedelta(days=1), None, False, None))
                self.assertEqual(box.candidates(None, None, False, uid), [n for n in headers if n < uid])
                self.assertEqual(set(ids), {n for n, h in headers.items() if h.unread and
                                             today - timedelta(days=6) <= date.fromisoformat(h.date) <= today})

    def test_folders_and_stats(self):
        with open_demo() as box:
            self.assertEqual([folder.name for folder in box.folders()], ["INBOX", "Sent", "Drafts", "Trash"])
            stats = box.stats()
            self.assertEqual((stats["messages"], stats["unseen"]), (4, 2))

    def test_repeat_reads_and_attachment_names(self):
        with open_demo() as box:
            self.assertRegex(box.epoch, r"^[0-9]+$")
            epoch = box.epoch
            headers = box.headers(box.candidates(None, None, True, None))
            uid = next(n for n, h in headers.items() if "发票" in h.subject)
            body = box.body(uid)
            self.assertEqual(box.body(uid), body)
            self.assertFalse(body.truncated)
            self.assertEqual(body.attachments, ["演示电子发票.pdf"])
            body.attachments.clear()
            self.assertEqual(box.body(uid).attachments, ["演示电子发票.pdf"])
            self.assertEqual(box.headers([uid])[uid], headers[uid])
            self.assertIn(uid, box.candidates(None, None, True, None))
            self.assertEqual(box.headers([-1]), {})
            with self.assertRaises(MailError):
                box.body(-1)
        with open_demo() as box:
            self.assertEqual(box.epoch, epoch)


if __name__ == "__main__":
    unittest.main()
