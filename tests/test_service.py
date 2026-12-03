import unittest

from netease_mail_mcp.models import Attachment, Folder, Header, Body, MailError
from netease_mail_mcp.service import Inbox


class MemoryBox:
    epoch = "123"

    def __init__(self, n=4):
        self.rows = {i: Header(i, f"订单 {i}", "模拟 <demo@example.invalid>", "", True)
                     for i in range(1, n + 1)}
        self.header_calls = []
        self.body_calls = []

    def candidates(self, since, before, unread_only, before_uid):
        return [u for u in self.rows if before_uid is None or u < before_uid]

    def headers(self, uids):
        self.header_calls.append(uids)
        return {u: self.rows[u] for u in uids if u in self.rows}

    def body(self, uid):
        self.body_calls.append(uid)
        return Body("电子发票，请查收。", False, ["发票.pdf"])

    def folders(self):
        return [Folder("INBOX", ("\\inbox",))]

    def stats(self):
        return {"folder": "INBOX", "messages": len(self.rows),
                "unseen": sum(1 for h in self.rows.values() if h.unread),
                "uidnext": max(self.rows, default=0) + 1, "uidvalidity": int(self.epoch)}

    def attachments(self, uid):
        return [Attachment("1", "a.txt", "text/plain", 3, "7bit")] if uid in self.rows else []

    def attachment(self, uid, attachment_id, max_bytes):
        target = self.attachments(uid)[0]
        return target, b"abc"

    def mark(self, uids, read):
        return len(uids)

    def move(self, uids, folder):
        return len(uids)

    def trash_folder(self):
        return "Trash"

    def create_folder(self, name):
        self.created = name

    def append_draft(self, raw):
        self.draft = raw
        return 1


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.box = MemoryBox()
        self.inbox = Inbox(self.box, "demo")

    def test_headers_only_and_pagination(self):
        a = self.inbox.find(limit=2)
        b = self.inbox.find(limit=2, cursor=a["next_cursor"])
        self.assertEqual([m["subject"] for m in a["items"] + b["items"]],
                         ["订单 4", "订单 3", "订单 2", "订单 1"])
        self.assertTrue(b["complete"])
        self.assertIsNone(b["next_cursor"])
        self.assertNotIn("body", a["items"][0])
        self.assertEqual(self.box.body_calls, [])

    def test_bounded_search_cannot_report_false_completion(self):
        box = MemoryBox(210)
        box.rows[5] = Header(5, "报销：电子发票", "财务ＡＢＣ", "", True)
        inbox = Inbox(box, "demo")
        args = dict(subject="发票", sender="abc", unread_only=True)
        page1 = inbox.find(**args)
        self.assertEqual(page1["items"], [])
        self.assertEqual(sum(map(len, box.header_calls)), 200)
        self.assertFalse(page1["complete"])
        page2 = inbox.find(cursor=page1["next_cursor"], **args)
        self.assertEqual(len(page2["items"]), 1)
        self.assertTrue(page2["complete"])

    def test_id_bound_to_account_and_mailbox_generation(self):
        key = self.inbox.find()["items"][0]["email_id"]
        self.assertEqual(self.inbox.read(key, 2)["body"], "电子")
        self.assertTrue(self.inbox.read(key, 2)["body_truncated"])
        for stale in (Inbox(self.box, "another account"),):
            with self.assertRaises(MailError):
                stale.read(key)
        self.box.epoch = "456"
        with self.assertRaises(MailError):
            Inbox(self.box, "demo").read(key)

    def test_deleted_message_and_invalid_uid(self):
        key = self.inbox.find()["items"][0]["email_id"]
        self.box.rows.pop(4)
        for candidate in (key, key[:-1] + "0", key[:-1] + "1:*", "4"):
            with self.assertRaises(MailError):
                self.inbox.read(candidate)
        self.assertFalse(self.box.body_calls)

    def test_reject_invalid_input(self):
        for kwargs in ({"since": "2025-02-30"}, {"since": "20261201"},
                       {"since": "2026-03-12", "before": "2026-03-12"}, {"limit": 0},
                       {"limit": 51}, {"subject": "1" * 257}, {"cursor": "bad"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(MailError):
                self.inbox.find(**kwargs)
        cursor = self.inbox.find(limit=1)["next_cursor"]
        with self.assertRaises(MailError):
            self.inbox.find(cursor=cursor, sender="other")
        with self.assertRaises(MailError):
            self.inbox.read("foo", 16001)

    def test_empty_inbox(self):
        self.assertEqual(Inbox(MemoryBox(0), "demo").find(),
                         {"items": [], "examined": 0, "complete": True, "next_cursor": None})

    def test_folders_stats_and_read_headers(self):
        self.assertEqual(self.inbox.folders(), {
            "folders": [{"name": "INBOX", "flags": ["\\inbox"], "delimiter": "/"}],
        })
        stats = self.inbox.stats()
        self.assertEqual((stats["messages"], stats["unseen"], stats["uidvalidity"]), (4, 4, 123))
        self.box.rows[4] = Header(4, "订单 4", "seller", "", True, "me@163.com", "cc@163.com",
                                  "<id@example.invalid>", "<ref@example.invalid>", "reply@example.invalid")
        detail = self.inbox.read(self.inbox.find(limit=1)["items"][0]["email_id"])
        self.assertEqual(detail["to"], "me@163.com")
        self.assertEqual(detail["cc"], "cc@163.com")
        self.assertEqual(detail["message_id"], "<id@example.invalid>")
        self.assertEqual(detail["references"], "<ref@example.invalid>")
        self.assertEqual(detail["reply_to"], "reply@example.invalid")

    def test_wait_only_returns_newer_matches(self):
        class GrowingBox(MemoryBox):
            def __init__(self):
                super().__init__()
                self.grown = False

            def headers(self, uids):
                rows = super().headers(uids)
                if not self.grown:
                    self.grown = True
                    self.rows[9] = Header(9, "验证码 1234", "系统", "", True)
                return rows

        inbox = Inbox(GrowingBox(), "demo")
        result = inbox.wait(subject="验证码", timeout_seconds=2, interval_seconds=1)
        self.assertTrue(result["found"])
        self.assertEqual([item["subject"] for item in result["items"]], ["验证码 1234"])
        self.assertTrue(result["items"][0]["email_id"].endswith(":9"))

    def test_wait_timeout_and_invalid_input(self):
        result = Inbox(MemoryBox(0), "demo").wait(subject="x", timeout_seconds=1, interval_seconds=1)
        self.assertFalse(result["found"])
        for kwargs in ({"timeout_seconds": 0}, {"timeout_seconds": 61}, {"interval_seconds": 0},
                       {"interval_seconds": 11}, {"limit": 0}, {"limit": 11}):
            with self.subTest(kwargs=kwargs), self.assertRaises(MailError):
                self.inbox.wait(**kwargs)

    def test_folder_scoped_ids_attachments_and_actions(self):
        invoice = Inbox(self.box, "demo", "发票")
        item = invoice.find(limit=2)["items"][0]
        self.assertNotEqual(item["email_id"].split(":")[1], self.inbox.prefix.split(":")[1])
        self.assertEqual(invoice.read(item["email_id"], 2)["body"], "电子")
        with self.assertRaises(MailError):
            self.inbox.read(item["email_id"])
        with self.assertRaises(MailError):
            self.inbox.find(cursor=invoice.find(limit=2)["next_cursor"])

        self.assertEqual(invoice.mark([item["email_id"]], True)["updated"], 1)
        self.assertEqual(invoice.move([item["email_id"]], "Sent")["moved"], 1)
        self.assertEqual(invoice.delete([item["email_id"]])["folder"], "Trash")
        self.assertEqual(invoice.create_folder("新文件夹")["created"], "新文件夹")
        self.assertEqual(invoice.save_draft(b"raw"), {"saved": True})

        attachments = invoice.attachments(item["email_id"])["attachments"]
        self.assertEqual(attachments[0]["filename"], "a.txt")
        self.assertEqual(invoice.download_attachment(item["email_id"], "1")["data_base64"], "YWJj")
        with self.assertRaises(MailError):
            invoice.download_attachment(item["email_id"], "1", 0)

    def test_batch_ids_must_share_folder(self):
        inbox_item = self.inbox.find(limit=1)["items"][0]["email_id"]
        invoice_item = Inbox(self.box, "demo", "发票").find(limit=1)["items"][0]["email_id"]
        with self.assertRaises(MailError):
            self.inbox.mark([inbox_item, invoice_item], True)
        with self.assertRaises(MailError):
            self.inbox.mark([], True)


if __name__ == "__main__":
    unittest.main()
