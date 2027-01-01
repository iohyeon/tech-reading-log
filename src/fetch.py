"""크기, 시간, 대상 주소를 제한한 HTTP 읽기."""

import ipaddress
import re
import socket
import urllib.error
import urllib.request
import zlib
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

USER_AGENT = "rss-reader/1.0"
CLOUD_INTERNAL = {"168.63.129.16"}  # 공인 대역이지만 Azure 내부용이라 따로 막는다
_robots = {}


def assert_public(url):
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("허용하지 않는 주소")
    for info in socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM):
        address = info[4][0].split("%")[0]
        if address in CLOUD_INTERNAL or not ipaddress.ip_address(address).is_global:
            raise ValueError("내부 주소는 읽지 않음")


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        assert_public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(SafeRedirect)


def get(url, max_bytes, timeout=20):
    assert_public(url)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
    with _opener.open(req, timeout=timeout) as res:
        raw = res.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise ValueError("응답이 너무 큼")
        if res.headers.get("Content-Encoding", "").lower() == "gzip":
            d = zlib.decompressobj(16 + zlib.MAX_WBITS)
            raw = d.decompress(raw, max_bytes * 4)
            if d.unconsumed_tail:
                raise ValueError("압축을 푼 응답이 너무 큼")
        return raw, res.headers


def allowed_by_robots(url):
    """robots.txt가 막거나 AI 입력을 거부하면 본문을 읽지 않는다."""
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    if origin not in _robots:
        try:
            raw, _ = get(origin + "/robots.txt", 1_000_000, timeout=10)
            text = raw.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            text = "" if 400 <= e.code < 500 and e.code not in (401, 403, 429) else None
        except Exception:
            text = None
        _robots[origin] = text
    text = _robots[origin]
    if text is None:
        return False
    if re.search(r"(?im)^\s*content-signal\s*:.*ai-input\s*=\s*no", text):
        return False
    parser = RobotFileParser()
    parser.parse(text.splitlines())
    return parser.can_fetch(USER_AGENT, url)


class _Text(HTMLParser):
    SKIP = {"script", "style", "nav", "header", "footer", "aside", "form", "svg", "noscript", "template"}
    BLOCK = {"p", "li", "h1", "h2", "h3", "h4", "pre", "blockquote", "td"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.block = 0
        self.out = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.block += 1
            self.out.append(" ")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.block = max(0, self.block - 1)
            self.out.append(" ")

    def handle_data(self, data):
        if self.block and not self.skip:
            self.out.append(data)


def article_text(url):
    """본문 글자를 돌려준다. 읽을 수 없으면 빈 문자열."""
    if not allowed_by_robots(url):
        return ""
    raw, headers = get(url, 5_000_000)
    if "html" not in headers.get("Content-Type", ""):
        return ""
    page = raw.decode(headers.get_content_charset() or "utf-8", "replace")
    lower = page.lower()
    start = lower.find("<article")
    end = lower.find("</article>", start) if start >= 0 else -1
    for chunk in ([page[start:end]] if end > 0 else []) + [page]:
        p = _Text()
        p.feed(chunk)
        text = re.sub(r"\s+", " ", "".join(p.out)).strip()
        if len(text) >= 800:
            return text
    return ""
