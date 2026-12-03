import unittest

from netease_mail_mcp.models import Header, Body, MailError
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


if __name__ == "__main__":
    unittest.main()
