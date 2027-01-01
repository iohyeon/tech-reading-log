"""비밀값과 개인정보 탐지, 외부 텍스트 정리. 표준 라이브러리만 사용한다."""
import html
import re
import unicodedata
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

# 반복 횟수에 상한을 둬서, 일부러 길게 만든 글이 검사를 멈추게 하지 못하게 한다
PATTERNS = {
    "Anthropic 키": r"sk-ant-[A-Za-z0-9_\-]{8,}",
    "OpenAI 계열 키": r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{24,}",
    "GitHub 토큰": r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})",
    "GitLab 토큰": r"\bglpat-[A-Za-z0-9_\-]{16,}",
    "npm 토큰": r"\bnpm_[A-Za-z0-9]{30,}",
    "Hugging Face 토큰": r"\bhf_[A-Za-z0-9]{30,}",
    "Stripe 키": r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{16,}",
    "AWS 키": r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "Google 키": r"\b(?:AIza[A-Za-z0-9_\-]{30,}|ya29\.[A-Za-z0-9_\-]{20,})",
    "Slack 토큰": r"\bxox[abeoprs]-[A-Za-z0-9\-]{10,}|hooks\.slack\.com/services/[A-Za-z0-9/]{20,}",
    "개인 키": r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----",
    "JWT": r"\beyJ[A-Za-z0-9_\-]{10,300}\.[A-Za-z0-9_\-]{10,2000}\.[A-Za-z0-9_\-]{10,}",
    "인증 헤더": r"(?i)\bbearer\s{1,3}[A-Za-z0-9_\-.=+/]{20,}",
    "비밀번호가 든 주소": r"://[^\s:/@]{1,64}:[^\s/@]{1,128}@(?!example\.(?:com|org)\b)",
    "비밀값 대입": r"(?i)(?:api[_\-]?key|access[_\-]?key|token|secret)[\"']?\s{0,5}[:=]\s{0,5}[\"']?[A-Za-z0-9_\-+/]{16,}",
    "비밀번호 대입": r"(?i)(?:passwd|password|비밀번호|패스워드|비번)[\"']?\s{0,5}[:=]\s{0,5}[\"']?"
                r"(?=[!-~]{0,64}\d)(?=[!-~]{0,64}[A-Za-z])[!-~]{8,64}",
    "휴대전화 번호": r"(?<![\w\-])(?:\+?82[\-. ]?0?|0)1[016789][\-. ]?\d{3,4}[\-. ]?\d{4}(?![\w\-])",
    "주민등록번호": r"(?<![\w\-])\d{6}-[1-8]\d{6}(?![\w\-])",
    "카드번호": r"(?<![\w\-])[3-6]\d{3}[\- ](?:\d{4}[\- ]){2}\d{4}(?![\w\-])",
    "이메일": r"(?<![A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]{1,63}(?:\.[A-Za-z0-9\-]{1,63}){0,5}\.[A-Za-z]{2,24}",
}
COMPILED = {name: re.compile(p) for name, p in PATTERNS.items()}
ALLOWED_EMAIL = re.compile(r"(?i)@(?:users\.noreply\.github\.com|(?:[\w\-]+\.)?example\.(?:com|org))$|^noreply@|^git@github\.com$")
INVISIBLE = re.compile(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
MAX_INPUT = 300_000
TRACKING = re.compile(r"(?i)^(utm_.*|fbclid|gclid|ref_src|source)$")


def find_sensitive(text):
    """(종류, 시작 위치) 목록. 찾은 값은 로그에 남지 않도록 돌려주지 않는다."""
    # 전각 문자나 보이지 않는 문자로 모양을 바꾼 값도 찾는다
    text = INVISIBLE.sub("", unicodedata.normalize("NFKC", text))
    hits = []
    for name, pattern in COMPILED.items():
        for m in pattern.finditer(text):
            if name == "이메일" and ALLOWED_EMAIL.search(m.group()):
                continue
            hits.append((name, m.start()))
    return hits


def drop_between(text, start, end):
    """start부터 end까지를 한 번만 훑어서 지운다."""
    lower, out, pos = text.lower(), [], 0
    while (i := lower.find(start, pos)) >= 0:
        out.append(text[pos:i])
        j = lower.find(end, i)
        if j < 0:
            return " ".join(out)
        pos = j + len(end)
    return " ".join(out + [text[pos:]])


def clean_text(value, limit=None):
    """외부 글의 태그와 제어 문자를 없애고 개인정보를 가린 한 줄 텍스트로 만든다."""
    text = html.unescape((value or "")[:MAX_INPUT])
    for start, end in (("<script", "</script>"), ("<style", "</style>"), ("<!--", "-->")):
        text = drop_between(text, start, end)
    text = re.sub(r"</?[A-Za-z][^<>]{0,5000}>", " ", text)
    text = INVISIBLE.sub("", unicodedata.normalize("NFC", text))
    text = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", text)
    for name, pattern in COMPILED.items():
        text = pattern.sub("[가림]", text)
    if find_sensitive(text):
        text = "[가림]"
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
    text = re.sub(r"(?i)\bGH-(?=\d)", "GH-\u200b", text)
    return re.sub(r"(?i)\bwww\.", "www\u200b.", text)


def issue_url(url):
    """이슈에 적은 GitHub 링크가 남의 저장소에 참조 기록을 남기지 않게 우회 주소를 쓴다."""
    return re.sub(r"^https?://(?:www\.)?github\.com/", "https://redirect.github.com/", url)
