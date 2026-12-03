import base64
import logging
import quopri
import ssl
import unittest
from datetime import date
from unittest.mock import Mock, call, patch

from imapclient.exceptions import LoginError, ProtocolError
from imapclient.response_parser import parse_fetch_response
from imapclient.response_types import BodyData

from netease_mail_mcp import imap_box
from netease_mail_mcp.models import Body, Header, MailError


# 只传给假客户端；所有测试均不建立网络连接。
_ENV = {"NETEASE_EMAIL": "offline-fixture@163.com", "NETEASE_AUTH_CODE": "fake-test-code"}
_HEADER = "HEADER.FIELDS (SUBJECT FROM DATE)"
_LIMIT = 256 * 1024


def text(subtype=b"PLAIN", size=2, encoding=b"7BIT", params=None, disposition=None):
    return (b"TEXT", subtype, params, None, None, encoding, size, 1, None, disposition)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.factory = self.enterContext(patch.object(imap_box, "IMAPClient", autospec=True))
        self.client = self.factory.return_value
        self.client.has_capability.return_value = True
        self.client.select_folder.return_value = {b"UIDVALIDITY": 42}
        self.enterContext(patch.dict(imap_box.os.environ, _ENV, clear=True))
        for name in ("imapclient.imapclient", "imapclient.imaplib"):
            logger = logging.getLogger(name)
            self.addCleanup(setattr, logger, "disabled", logger.disabled)

    def test_tls_uid_mode_id_and_readonly_lifecycle(self):
        with imap_box.open_live() as box:
            self.assertEqual(box.epoch, "42")
            args, kw = self.factory.call_args
            self.assertEqual(args, ("imap.163.com",))
            self.assertEqual((kw["port"], kw["ssl"], kw["use_uid"]), (993, True, True))
            self.assertGreater(kw["timeout"], 0)
            self.assertTrue(kw["ssl_context"].check_hostname)
            self.assertEqual(kw["ssl_context"].verify_mode, ssl.CERT_REQUIRED)
            self.assertEqual(self.client.method_calls, [
                call.login(_ENV["NETEASE_EMAIL"], _ENV["NETEASE_AUTH_CODE"]),
                call.has_capability("ID"), call.id_({"name": "netease-mail-mcp"}),
                call.select_folder("INBOX", readonly=True),
            ])
        self.client.logout.assert_called_once_with()
        self.client.shutdown.assert_not_called()

    def test_no_id_capability_and_caller_error(self):
        self.client.has_capability.return_value = False
        self.client.logout.side_effect = OSError("模拟清理出错")
        with self.assertRaisesRegex(RuntimeError, "调用方错误"), imap_box.open_live():
            raise RuntimeError("调用方错误")
        self.client.id_.assert_not_called()
        self.client.shutdown.assert_called_once_with()

    def test_invalid_credentials_rejected_before_connect(self):
        for field, values in (("NETEASE_EMAIL", ("", "local", "a@b@163.com", "a@163.com.evil",
                                               "a..b@163.com", "a\n@163.com", "a@126.com")),
                              ("NETEASE_AUTH_CODE", ("", "  ", "mock\r\nline"))):
            for value in values:
                with self.subTest(field=field, value=value), patch.dict(imap_box.os.environ, {field: value}):
                    with self.assertRaisesRegex(MailError, field), imap_box.open_live():
                        self.fail("错误的配置不应创建会话")
        self.factory.assert_not_called()

    def test_connect_errors_hide_server_details(self):
        for exc, category in ((TimeoutError, "超时"), (ssl.SSLError, "TLS"), (OSError, "网络")):
            with self.subTest(exc=exc):
                self.factory.side_effect = exc("secret-marker")
                with self.assertRaisesRegex(MailError, category) as error, imap_box.open_live():
                    self.fail("不应进入会话")
                self.assertNotIn("secret-marker", str(error.exception))
                self.assertTrue(error.exception.__suppress_context__)
        self.client.login.assert_not_called()

    def test_failed_setup_cleans_up_without_logging_credentials(self):
        def reject(*args):
            logging.getLogger("imapclient.imapclient").debug("%s", args)
            logging.getLogger("imapclient.imaplib").debug("%s", args)
            raise LoginError("secret-marker")

        for method, action, category in (("login", reject, "认证"),
                                         ("id_", ProtocolError("secret-marker"), "标识"),
                                         ("select_folder", ProtocolError("secret-marker"), "只读")):
            with self.subTest(method=method):
                op = getattr(self.client, method)
                op.side_effect = action
                with self.assertNoLogs("imapclient", level="DEBUG"):
                    with self.assertRaisesRegex(MailError, category) as error, imap_box.open_live():
                        self.fail("不应进入会话")
                self.assertNotIn("secret-marker", str(error.exception))
                self.client.logout.assert_called_once()
                op.side_effect = None
                self.client.reset_mock()

    def test_invalid_uidvalidity(self):
        for info in ({}, {b"UIDVALIDITY": 0}, {b"UIDVALIDITY": 1 << 32}):
            with self.subTest(info=info):
                self.client.select_folder.return_value = info
                with self.assertRaisesRegex(MailError, "UIDVALIDITY"), imap_box.open_live():
                    self.fail("不应产生不稳定的邮件标识")
                self.client.logout.assert_called_once()
                self.client.reset_mock()


class BoxTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock(spec=imap_box.IMAPClient)
        self.box = imap_box._Box(self.client, "1")

    def parts(self, structure, section=None, payload=None):
        rows = [{5: {b"BODYSTRUCTURE": BodyData.create(structure)}}]
        if section is not None:
            rows.append({5: {f"BODY[{section}]<0>".encode(): payload}})
        self.client.fetch.side_effect = rows
        self.client.reset_mock()

    def assert_reads(self, section=None):
        calls = [call([5], ["BODYSTRUCTURE"])]
        if section:
            calls.append(call([5], [f"BODY.PEEK[{section}]<0.{_LIMIT + 1}>"]))
        self.assertEqual(self.client.fetch.call_args_list, calls)

    def test_search_by_internal_date_and_uid(self):
        start, end = date(2025, 2, 1), date(2025, 3, 1)
        self.client.search.return_value = [2, 9]
        self.assertEqual(self.box.candidates(start, end, True, 10), [2, 9])
        self.client.search.assert_called_once_with(["SINCE", start, "BEFORE", end, "UNSEEN", "UID", "1:9"])
        self.box.candidates(None, None, False, None)
        self.client.search.assert_called_with(["ALL"])
        self.client.search.reset_mock()
        for uid in (1, 0, -1):
            self.assertEqual(self.box.candidates(None, None, False, uid), [])
        self.client.search.assert_not_called()

    def test_fetch_batch_header_peek_and_flags(self):
        field = f"BODY[{_HEADER}]".encode()
        raw = b"Subject: =?utf-8?b?5rWL6K+V?=\r\nFrom: Fixture\r\nDate: Mon, 1 Dec 2025 11:00:00 +0000\r\n\r\n"
        self.client.fetch.return_value = {5: {field: raw, b"FLAGS": (b"\\sEeN",)},
                                          8: {field: b"", b"FLAGS": ()}, 9: {b"FLAGS": ()}}
        self.assertEqual(self.box.headers([]), {})
        self.assertEqual(self.box.headers([5, 8, 9, 11]), {
            5: Header(5, "测试", "Fixture", "Mon, 1 Dec 2025 11:00:00 +0000", False),
            8: Header(8, "", "", "", True),
        })
        self.client.fetch.assert_called_once_with([5, 8, 9, 11], [f"BODY.PEEK[{_HEADER}]", "FLAGS"])

    def test_singlepart_real_fetch_parser_and_base64_charset(self):
        payload = base64.b64encode("测试".encode("gb18030"))
        structure = parse_fetch_response([b'1 (UID 5 BODYSTRUCTURE ("TEXT" "PLAIN" ("CHARSET" "GB18030") NIL NIL "BASE64" 8 1))'])
        content = parse_fetch_response([(b"1 (UID 5 BODY[1]<0> {8}", payload), b")"])
        self.client.fetch.side_effect = [structure, content]
        self.assertEqual(self.box.body(5), Body("测试", False, []))
        self.assert_reads("1")

    def test_nested_multipart_skips_attachments_and_embedded_mail(self):
        encoded = base64.b64encode(b"inside")
        alternative = (text(b"HTML"), text(size=len(encoded), encoding=b"base64"), b"ALTERNATIVE")
        attached_text = text(disposition=(b"attachment", (b"filename*0*", b"utf-8''%E6%8A%A5",
                                                          b"filename*1*", b"%E5%91%8A.txt")))
        attached_mail = (b"MESSAGE", b"RFC822", None, None, None, b"7BIT", 100, None,
                         text(), 2, None, (b"ATTACHMENT", (b"FILENAME", b"forward.eml")))
        attached_tree = (text(), b"MIXED", None, (b"ATTACHMENT", (b"FILENAME", b"bundle")))
        named_inline = text(params=(b"NAME", b"=?utf-8?b?5rWL6K+VLnR4dA==?="),
                            disposition=(b"INLINE", None))
        outer = (attached_text, attached_mail, attached_tree, named_inline, alternative, b"MIXED")
        self.parts(outer, "5.2", encoded)
        self.assertEqual(self.box.body(5), Body("inside", False, ["报告.txt", "forward.eml", "bundle", "测试.txt"]))
        self.assert_reads("5.2")

    def test_related_uses_explicit_root_not_plain_resource(self):
        html = quopri.encodestring("<p>正文</p>".encode())
        root = list(text(b"HTML", len(html), b"QUOTED-PRINTABLE", (b"CHARSET", b"utf-8")))
        root[3] = b"<root>"
        outer = (text(), tuple(root), b"RELATED", (b"START", b"<root>"))
        self.parts(outer, "2", html)
        self.assertEqual(self.box.body(5), Body("正文", False, []))
        self.assert_reads("2")

    def test_no_displayable_part_never_fetches_payload(self):
        attached = text(disposition=(b"ATTACHMENT", None))
        # 没有 disposition 的内嵌邮件也绝不能把内层 text/plain 当成正文。
        embedded = (b"MESSAGE", b"RFC822", None, None, None, b"7bit", 10, None, text(), 1)
        inline_image = (b"IMAGE", b"PNG", (b"NAME", b"diagram.png"))
        self.parts((attached, embedded, inline_image, b"MIXED"))
        self.assertEqual(self.box.body(5), Body("", False, ["diagram.png"]))
        self.assert_reads()

    def test_short_structures_and_empty_payload(self):
        self.parts((b"TEXT", b"PLAIN"), "1", b"")
        self.assertEqual(self.box.body(5), Body("", False, []))
        self.assert_reads("1")

    def test_wire_limit_and_incomplete_response(self):
        self.parts(text(size=_LIMIT + 1))
        with self.assertRaisesRegex(MailError, "上限"):
            self.box.body(5)
        self.assert_reads()
        self.parts((b"TEXT", b"PLAIN"), "1", b"x" * (_LIMIT + 1))
        with self.assertRaisesRegex(MailError, "上限"):
            self.box.body(5)
        self.assert_reads("1")
        self.parts(text(size=99), "1", b"x")
        with self.assertRaisesRegex(MailError, "不完整"):
            self.box.body(5)
        self.assert_reads("1")

    def test_invalid_or_unsupported_encoding(self):
        self.parts(text(encoding=b"BASE64"), "1", b"!?")
        with self.assertRaisesRegex(MailError, "Base64"):
            self.box.body(5)
        self.assert_reads("1")
        self.parts(text(encoding=b"x-custom"))
        with self.assertRaisesRegex(MailError, "不支持"):
            self.box.body(5)
        self.assert_reads()

    def test_vanished_message_and_protocol_error_do_not_leak(self):
        self.client.fetch.side_effect = [{}, {5: {b"BODYSTRUCTURE": BodyData.create(text())}}, {}]
        for _ in range(2):
            with self.assertRaises(MailError):
                self.box.body(5)
        self.client.fetch.side_effect = ProtocolError("secret-marker")
        self.client.search.side_effect = ProtocolError("secret-marker")
        for action in (lambda: self.box.body(5), lambda: self.box.headers([5]),
                       lambda: self.box.candidates(None, None, False, None)):
            with self.assertRaises(MailError) as error:
                action()
            self.assertNotIn("secret-marker", str(error.exception))
            self.assertTrue(error.exception.__suppress_context__)


if __name__ == "__main__":
    unittest.main()
