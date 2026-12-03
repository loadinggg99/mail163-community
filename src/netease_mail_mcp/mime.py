"""MIME decoding helpers. Works on bytes and text only; no network or link access."""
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
    # compat32 keeps raw header bytes; Latin-1 is only a reversible byte mapping.
    raw = re.sub(r"\r?\n[ \t]+", " ", value).encode("ascii", "surrogateescape")
    try:
        parts = decode_header(raw.decode("latin-1"))
    except (HeaderParseError, ValueError):
        return _decode_bytes(raw, None).strip()
    return "".join(
        _decode_bytes(part if isinstance(part, bytes) else part.encode("latin-1"), charset)
        for part, charset in parts
    ).strip()


_HEADER_FIELDS = ("subject", "from", "date", "to", "cc", "message-id", "references", "reply-to")


def decode_header_values(raw: bytes) -> dict[str, str]:
    """Decode selected headers into a lowercase field map; missing fields are empty."""
    message = BytesHeaderParser(policy=policy.compat32).parsebytes(raw)
    fields: dict[str, str] = {}
    for key, value in message.raw_items():
        name = key.lower()
        if name in _HEADER_FIELDS and name not in fields:
            fields[name] = _header_value(value)
    return {name: fields.get(name, "") for name in _HEADER_FIELDS}


def decode_header_bytes(raw: bytes) -> tuple[str, str, str]:
    """Return (Subject, From, Date) as text; missing fields are empty. Date is not the received date."""
    fields = decode_header_values(raw)
    return fields["subject"], fields["from"], fields["date"]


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
    """Decode bytes that are already transfer-decoded; do not decode transfer encoding twice.

    Plain text is returned as is. HTML is reduced to visible text and is never rendered.
    Try the declared charset first, then UTF-8 and GB18030 as fallbacks.
    """
    text = _decode_bytes(payload, charset)
    if subtype.lower() not in ("html", "text/html"):
        return text
    parser = _HTMLText()
    try:
        parser.feed(text)
        parser.close()
    except AssertionError:
        # HTMLParser can raise on malformed markup; keep the text parsed so far.
        pass
    return "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())
