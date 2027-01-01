"""비밀값과 개인정보 탐지, 외부 텍스트 정리. 표준 라이브러리만 사용한다."""
import html
import re
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

PATTERNS = {
    "Anthropic 키": r"sk-ant-[A-Za-z0-9_\-]{8,}",
    "OpenAI 계열 키": r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{24,}",
    "GitHub 토큰": r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})",
    "AWS 키": r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "Google 키": r"\bAIza[A-Za-z0-9_\-]{30,}",
    "Slack 토큰": r"\bxox[abeoprs]-[A-Za-z0-9\-]{10,}",
    "개인 키": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "JWT": r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}",
    "비밀값 대입": r"(?i)\b[\w\-]*(?:api[_\-]?key|token|secret|passwd|password)\b[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9_\-+/]{16,}",
    "휴대전화 번호": r"(?<![\w\-])01[016789][\-. ]?\d{3,4}[\-. ]?\d{4}(?![\w\-])",
    "주민등록번호": r"(?<![\w\-])\d{6}-[1-8]\d{6}(?![\w\-])",
    "이메일": r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}",
}
COMPILED = {name: re.compile(p) for name, p in PATTERNS.items()}
ALLOWED_EMAIL = re.compile(r"(?i)@(?:users\.noreply\.github\.com|(?:[\w\-]+\.)?example\.(?:com|org))$|^noreply@|^git@github\.com$")
TRACKING = re.compile(r"(?i)^(utm_.*|fbclid|gclid|ref_src|source)$")


def find_sensitive(text):
    """(종류, 시작 위치) 목록. 찾은 값은 로그에 남지 않도록 돌려주지 않는다."""
    hits = []
    for name, pattern in COMPILED.items():
        for m in pattern.finditer(text):
            if name == "이메일" and ALLOWED_EMAIL.search(m.group()):
                continue
            hits.append((name, m.start()))
    return hits


def clean_text(value, limit=None):
    """외부 글의 태그와 제어 문자를 없애고 개인정보를 가린 한 줄 텍스트로 만든다."""
    text = html.unescape(value or "")
    text = re.sub(r"(?is)<(script|style)\b.*?</\1\s*>", " ", text)
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    text = re.sub(r"(?s)</?[A-Za-z][^>]*>", " ", text)
    text = re.sub(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]", " ", text)
    for name, pattern in COMPILED.items():
        text = pattern.sub("[가림]", text)
    text = re.sub(r"\s+", " ", text).strip()
    if limit and len(text) > limit:
        text = text[:limit].rstrip() + "…"
    return text


def clean_url(value):
    """http(s)만 허용하고 추적 값을 뗀다. 마크다운 링크를 깨는 문자는 인코딩한다."""
    try:
        parts = urlsplit((value or "").strip())
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
        return None
    try:
        netloc = host.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    if not re.fullmatch(r"[A-Za-z0-9.\-]+", netloc):
        return None
    if port:
        netloc += f":{port}"
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not TRACKING.match(k)])
    path = quote(parts.path, safe="/%:@!$&+,;=~-._")
    return urlunsplit((parts.scheme, netloc, path, query, quote(parts.fragment, safe="/%-._~=&")))


def md(text):
    """마크다운과 GitHub 자동 링크(@멘션, #번호)로 해석되지 않게 만든다."""
    text = clean_text(text)
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"([\\`*_\[\]|~$])", r"\\\1", text)
    text = re.sub(r"@(?=\w)", "@\u200b", text)
    text = re.sub(r"#(?=\d)", "#\u200b", text)
    text = re.sub(r"(?i)\b(https?)://", "\\1:\u200b//", text)
    return re.sub(r"(?i)\bwww\.", "www\u200b.", text)


def issue_url(url):
    """이슈에 적은 GitHub 링크가 남의 저장소에 참조 기록을 남기지 않게 우회 주소를 쓴다."""
    return re.sub(r"^https?://(?:www\.)?github\.com/", "https://redirect.github.com/", url)
