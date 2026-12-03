"""邮件解码层，只处理字节和文本，不访问邮箱、链接或远程图片。"""
from email import policy
from email.errors import HeaderParseError
from email.header import decode_header
from email.parser import BytesHeaderParser
from html.parser import HTMLParser
import re


def _decode_bytes(data: bytes, charset: str | None) -> str:
    for encoding in (charset, "utf-8", "gb18030"):
        if encoding:
            try:
                return data.decode(encoding)
            except (LookupError, ValueError, UnicodeError):
                continue
    return data.decode("utf-8", errors="replace")


def _header_value(value: str) -> str:
    # compat32 的 raw_items 保留原始字节；Latin-1 仅用作可逆的字节映射。
    raw = re.sub(r"\r?\n[ \t]+", " ", value).encode("ascii", "surrogateescape")
    try:
        parts = decode_header(raw.decode("latin-1"))
    except (HeaderParseError, ValueError):
        return _decode_bytes(raw, None).strip()
    return "".join(
        _decode_bytes(part if isinstance(part, bytes) else part.encode("latin-1"), charset)
        for part, charset in parts
    ).strip()


def decode_header_bytes(raw: bytes) -> tuple[str, str, str]:
    """解码邮件头，按 (主题, 发件人, 发件方日期) 返回，缺项留空；日期不是收件日。"""
    message = BytesHeaderParser(policy=policy.compat32).parsebytes(raw)
    fields = {}
    for key, value in message.raw_items():
        name = key.lower()
        if name in ("subject", "from", "date") and name not in fields:
            fields[name] = _header_value(value)
    return fields.get("subject", ""), fields.get("from", ""), fields.get("date", "")


class _HTMLText(HTMLParser):
    _hidden = {"head", "script", "style", "iframe", "object", "svg", "template", "noscript", "audio", "video"}
    _blocks = {"address", "article", "aside", "blockquote", "br", "div", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "p", "pre", "section", "table", "td", "th", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self._hidden:
            self.hidden.append(tag)
        elif not self.hidden and tag in self._blocks:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
        elif tag in self._blocks:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))


def decode_text(payload: bytes, charset: str | None, subtype: str) -> str:
    """将已去除 Base64 / quoted-printable 编码的字节转成文本；不要重复做传输解码。

    纯文本保留原样；HTML 只提取文字，不渲染页面。先尝试声明的字符集，再用 UTF-8 和
    GB18030 兜底；不能保证发件人声明了错误但仍可解码的字符集时也能纠正乱码。
    """
    text = _decode_bytes(payload, charset)
    if subtype.lower() not in ("html", "text/html"):
        return text
    parser = _HTMLText()
    try:
        parser.feed(text)
        parser.close()
    except AssertionError:
        # HTMLParser 对损坏的标记声明会抛错；只保留已解析的可见文本。
        pass
    return "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())
