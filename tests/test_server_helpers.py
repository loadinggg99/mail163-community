import os
import unittest
from unittest.mock import patch

from netease_mail_mcp.server import _reply_to


class ReplyAddressTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"NETEASE_EMAIL": "me@163.com"}, clear=True))

    def test_self_sent_message_can_reply_to_self(self):
        self.assertEqual(_reply_to({"sender": "Me <me@163.com>"}, False), "me@163.com")

    def test_reply_all_adds_others_without_duplicating_self(self):
        self.assertEqual(
            _reply_to({"sender": "Other <o@example.com>",
                       "to": "Me <me@163.com>, c@example.com",
                       "cc": "d@example.com"}, True),
            "o@example.com, c@example.com, d@example.com",
        )

    def test_missing_sender_is_rejected(self):
        with self.assertRaises(Exception):
            _reply_to({"sender": ""}, False)


if __name__ == "__main__":
    unittest.main()
