import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from netease_mail_mcp import attachments
from netease_mail_mcp.models import MailError


class OutboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.base = Path(self.tmp).resolve()
        self.root = self.base / "outbox"
        self.root.mkdir()
        self.enterContext(patch.dict(os.environ, {attachments.DIR_ENV: str(self.root)}))

    def write(self, name, data=b"hello"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_reads_file_and_guesses_type(self):
        self.write("报告 2026.pdf", b"%PDF-1.4")
        items = attachments.from_paths([str(self.root / "报告 2026.pdf")])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].filename, "报告 2026.pdf")
        self.assertEqual(items[0].content_type, "application/pdf")
        self.assertEqual(items[0].size, 8)
        self.assertEqual(items[0].data, b"%PDF-1.4")

    def test_relative_path_and_unknown_type(self):
        self.write("sub/data.weird")
        items = attachments.from_paths(["sub/data.weird"])
        self.assertEqual(items[0].content_type, "application/octet-stream")

    def test_empty_selection_needs_no_configuration(self):
        with patch.dict(os.environ, {attachments.DIR_ENV: ""}):
            self.assertEqual(attachments.from_paths(None), [])
            self.assertEqual(attachments.from_paths([]), [])

    def test_missing_directory_blocks_attachment_sending(self):
        with patch.dict(os.environ, {attachments.DIR_ENV: ""}):
            with self.assertRaisesRegex(MailError, attachments.DIR_ENV):
                attachments.from_paths(["a.txt"])
        with patch.dict(os.environ, {attachments.DIR_ENV: str(self.root / "absent")}):
            with self.assertRaisesRegex(MailError, "不存在"):
                attachments.from_paths(["a.txt"])

    def test_rejects_paths_outside_the_allowed_directory(self):
        secret = self.base / "secret.txt"
        secret.write_bytes(b"top secret")
        (self.root / "sub").mkdir()
        cases = (
            str(secret),                              # 绝对路径越界
            "../secret.txt",                          # 相对路径穿出去
            str(self.root / ".." / "secret.txt"),      # 显式 ..
            str(self.root / "sub" / ".." / ".." / "secret.txt"),
        )
        for raw in cases:
            with self.subTest(path=raw), self.assertRaises(MailError) as error:
                attachments.from_paths([raw])
            self.assertNotIn("top secret", str(error.exception))

    def test_symlink_cannot_escape_the_directory(self):
        secret = self.base / "secret.txt"
        secret.write_bytes(b"top secret")
        link = self.root / "innocent.txt"
        try:
            link.symlink_to(secret)
        except (OSError, NotImplementedError):
            self.skipTest("当前平台不支持符号链接")
        with self.assertRaises(MailError):
            attachments.from_paths(["innocent.txt"])

    def test_rejects_missing_empty_directory_and_bad_names(self):
        (self.root / "folder").mkdir()
        self.write("empty.txt", b"")
        self.write("ctrl\nname.txt", b"x")
        cases = ("absent.txt", "folder", "empty.txt", "ctrl\nname.txt")
        for raw in cases:
            with self.subTest(path=raw), self.assertRaises(MailError):
                attachments.from_paths([raw])
        for raw in ("", "   ", "a\x00b.txt"):
            with self.subTest(path=raw), self.assertRaises(MailError):
                attachments.from_paths([raw])

    def test_rejects_non_list_input(self):
        with self.assertRaisesRegex(MailError, "列表"):
            attachments.from_paths("a.txt")

    def test_enforces_file_count_and_size_caps(self):
        for index in range(attachments.MAX_FILES + 1):
            self.write(f"f{index}.txt")
        with self.assertRaisesRegex(MailError, "最多"):
            attachments.from_paths([f"f{index}.txt" for index in range(attachments.MAX_FILES + 1)])

        self.write("big.bin", b"x" * 11)
        with patch.object(attachments, "MAX_FILE_BYTES", 10):
            with self.assertRaisesRegex(MailError, "超过"):
                attachments.from_paths(["big.bin"])

        self.write("a.bin", b"x" * 60)
        self.write("b.bin", b"x" * 60)
        with patch.object(attachments, "MAX_TOTAL_BYTES", 100):
            with self.assertRaisesRegex(MailError, "总大小"):
                attachments.from_paths(["a.bin", "b.bin"])


if __name__ == "__main__":
    unittest.main()
