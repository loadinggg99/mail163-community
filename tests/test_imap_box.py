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
from imapclient import imap_utf7

from netease_mail_mcp import imap_box
from netease_mail_mcp.models import Attachment, Body, Folder, Header, MailError


# Passed only to the fake client; no test opens a network connection.
_ENV = {"NETEASE_EMAIL": "offline-fixture@163.com", "NETEASE_AUTH_CODE": "fake-test-code"}
_HEADER = imap_box._HEADER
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
                                         ("select_folder", ProtocolError("secret-marker"), "文件夹")):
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

    def test_selects_requested_folder_and_rejects_bad_names(self):
        with imap_box.open_live("Sent") as box:
            self.assertEqual(box.folder, "Sent")
        self.client.select_folder.assert_called_once_with("Sent", readonly=True)
        self.factory.reset_mock()
        for folder in ("", "a\nb", "x" * 256):
            with self.subTest(folder=folder), self.assertRaisesRegex(MailError, "文件夹"):
                with imap_box.open_live(folder):
                    self.fail("非法文件夹名不应建立会话")
        self.factory.assert_not_called()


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

    def test_folders_decode_modified_utf7_and_lower_flags(self):
        self.client.list_folders.return_value = [
            ((b"\\Inbox",), b"/", b"INBOX"),
            ((b"\\Sent", b"\\HasNoChildren"), b"/", imap_utf7.encode("已发送")),
        ]
        self.assertEqual(self.box.folders(), [
            Folder("INBOX", ("\\inbox",), "/"),
            Folder("已发送", ("\\sent", "\\hasnochildren"), "/"),
        ])

    def test_stats_uses_status_with_search_fallback(self):
        self.client.folder_status.return_value = {
            b"MESSAGES": 5, b"UNSEEN": 2, b"UIDNEXT": 6, b"UIDVALIDITY": 42,
        }
        self.assertEqual(self.box.stats(), {
            "folder": "INBOX", "messages": 5, "unseen": 2, "uidnext": 6, "uidvalidity": 1,
        })
        self.client.folder_status.side_effect = ProtocolError("unsupported")
        self.client.search.side_effect = [[1, 2, 3], [2]]
        self.assertEqual(self.box.stats(), {
            "folder": "INBOX", "messages": 3, "unseen": 1, "uidnext": None, "uidvalidity": 1,
        })

    def test_attachments_metadata_and_download(self):
        attached = (b"TEXT", b"PLAIN", (b"NAME", b"a.txt"), None, None, b"7BIT", 3, 1)
        structure = BodyData.create((text(), attached, b"MIXED"))
        self.client.fetch.side_effect = [
            {5: {b"BODYSTRUCTURE": structure}},
            {5: {b"BODYSTRUCTURE": structure}},
            {5: {b"BODY[2]<0>": b"abc"}},
            {5: {b"BODYSTRUCTURE": structure}},
        ]
        self.assertEqual(self.box.attachments(5), [Attachment("2", "a.txt", "text/plain", 3, "7bit")])
        attachment, data = self.box.attachment(5, "2", 10)
        self.assertEqual((attachment.filename, data), ("a.txt", b"abc"))
        with self.assertRaisesRegex(MailError, "不存在"):
            self.box.attachment(5, "9", 10)

    def test_write_methods_require_writable_session(self):
        with self.assertRaisesRegex(MailError, "只读"):
            self.box.mark([1], True)
        box = imap_box._Box(self.client, "1", "INBOX", readonly=False)
        self.client.list_folders.return_value = [
            ((b"\\Trash",), b"/", b"Trash"), ((b"\\Drafts",), b"/", b"Drafts"),
        ]
        self.assertEqual(box.mark([1, 2], True), 2)
        self.client.add_flags.assert_called_once_with([1, 2], [b"\\Seen"])
        self.assertEqual(box.move([1], "Trash"), 1)
        self.client.move.assert_called_once_with([1], "Trash")
        with self.assertRaisesRegex(MailError, "目标文件夹"):
            box.move([1], "Nope")
        self.client.reset_mock()
        self.client.has_capability.side_effect = lambda capability: capability == "UIDPLUS"
        self.assertEqual(box.move([2], "Trash"), 1)
        self.client.copy.assert_called_once_with([2], "Trash")
        self.client.delete_messages.assert_called_once_with([2], silent=True)
        self.client.expunge.assert_called_once_with([2])
        box.create_folder("新文件夹")
        self.client.create_folder.assert_called_once_with("新文件夹")
        self.assertEqual(box.trash_folder(), "Trash")
        self.assertEqual(box.append_draft(b"raw"), 1)
        self.client.append.assert_called_once_with("Drafts", b"raw", flags=(b"\\Draft",))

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

    def test_header_field_order_with_real_fetch_parser(self):
        raw = b"From: Fixture\r\nSubject: =?utf-8?b?5rWL6K+V?=\r\n\r\n"
        response = (b"1 (UID 5 FLAGS () BODY[HEADER.FIELDS (DATE REPLY-TO MESSAGE-ID CC FROM "
                    b"SUBJECT REFERENCES TO)] {%d}" % len(raw))
        self.client.fetch.return_value = parse_fetch_response([(response, raw), b")"])

        self.assertEqual(self.box.headers([5]), {5: Header(5, "测试", "Fixture", "", True)})
        self.client.fetch.assert_called_once_with([5], [f"BODY.PEEK[{_HEADER}]", "FLAGS"])

    def test_header_response_accepts_only_the_requested_top_level_fields(self):
        raw = b"Subject: Fixture\r\n\r\n"
        keys = (
            b"body[header.fields (date from subject to cc message-id references reply-to)]",
            b"BODY[HEADER.FIELDS (DATE SUBJECT)]",
            b"BODY[HEADER.FIELDS (DATE SUBJECT FROM TO)]",
            b"BODY[HEADER.FIELDS.NOT (DATE SUBJECT FROM)]",
            b"BODY[1.HEADER.FIELDS (DATE SUBJECT FROM)]",
            b"BODY[HEADER.FIELDS (DATE SUBJECT FROM)]<0>",
            b"BODY[HEADER]",
            b"BODY[]",
            b"BODY[HEADER.FIELDS (DATE SUBJECT FROM MESSAGE-ID)]",
        )
        self.client.fetch.return_value = {
            uid: {key: raw, b"FLAGS": ()} for uid, key in enumerate(keys, start=1)
        }
        self.assertEqual(self.box.headers(list(self.client.fetch.return_value)), {
            1: Header(1, "Fixture", "", "", True),
        })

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
        # An embedded message without disposition must not expose its inner text/plain as the outer body.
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
