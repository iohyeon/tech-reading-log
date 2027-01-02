import json
import sys
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import collect
import fetch
import render
import safety
import summarize

NOW = datetime(2027, 1, 4, 7, tzinfo=collect.KST)


def item(n, source, topic, hours=1):
    return {"id": f"id{n}", "title": f"제목 {n}", "url": f"https://example.com/{n}", "source": source, "topic": topic,
            "published": (NOW - timedelta(hours=hours)).isoformat(), "excerpt": "", "_body": ""}


class Safety(unittest.TestCase):
    def test_finds_secrets_and_pii(self):
        # 검사기가 이 파일을 잡지 않도록 값을 나눠 적는다
        for s in ("sk-" + "ant-api03-abcdefghijk", "gh" + "p_" + "a" * 36, "AKIA" + "ABCDEFGHIJKLMNOP",
                  "010-" + "1234-5678", "900101-" + "1234567", "someone@" + "gmail.com",
                  "api_key" + " = 'abcdefghijklmnop1234'", "sk_" + "live_" + "a1" * 10, "glpat" + "-" + "a1" * 10,
                  "Bearer " + "a1" * 12, "비밀번호" + ": Hunter2!pw", "+82 10-" + "1234-5678", "０１０-" + "１２３４-５６７８",
                  "4111-1111-" + "1111-1111", "some\u200bone@" + "naver.com", "postgres://u" + ":pw@db/x"):
            self.assertTrue(safety.find_sensitive(s), s[:6])
            self.assertFalse(safety.find_sensitive(safety.clean_text(s)))

    def test_allows_normal_text(self):
        for s in ("1+a@users.noreply.github.com", "git@github.com:a/b.git", "2027-01-01 토큰 1,000개", "https://a.com/20270101123456", "2002 2003 2004 2005"):
            self.assertEqual(safety.find_sensitive(s), [])

    def test_hostile_input_stays_fast(self):
        n = 300_000
        started = time.monotonic()
        for s in ("a" * n, "a-" * (n // 2), "<script " * (n // 8), "<!--" * (n // 4), "<a " * (n // 3), "a@" + "a." * (n // 2),
                  "eyJaaaaaaaaaaa-" * (n // 15), "0" * n):
            safety.clean_text(s)
        self.assertLess(time.monotonic() - started, 20)

    def test_url(self):
        for bad in ("javascript:alert(1)", "file:///etc/passwd", "https://u:p@example.com/", "", None, "https://a b/"):
            self.assertIsNone(safety.clean_url(bad))
        self.assertEqual(safety.clean_url("https://example.com/a(b)?id=1&utm_source=x"), "https://example.com/a%28b%29?id=1")

    def test_markdown_is_inert(self):
        out = safety.md("<img src=x onerror=1> [x](javascript:1) @someone #12 &lt;b&gt;")
        self.assertNotIn("<", out)
        self.assertIn("\\[x\\]", out)
        self.assertNotIn("@someone", out)
        self.assertNotIn("#12", out)


class Fetch(unittest.TestCase):
    def test_blocks_internal_addresses(self):
        for url in ("http://127.0.0.1/", "http://169.254.169.254/latest", "http://10.0.0.1/", "http://168.63.129.16/", "file:///etc/passwd"):
            with self.assertRaises(ValueError):
                fetch.assert_public(url)


class Collect(unittest.TestCase):
    def test_entity_feed_rejected(self):
        for raw in (b'<!DOCTYPE a [<!ENTITY x "y">]><rss/>', b'<!DOCTYPE a [<!EN\x00TITY x "y">]><rss/>'):
            with self.assertRaises(ValueError):
                collect.parse_feed(raw, {"name": "a", "topic": "ai"})

    def test_select(self):
        config = {"topics": [{"id": "ai", "slots": 2, "max_age_days": 3}, {"id": "korea", "slots": 1, "max_age_days": 3}]}
        items = [item(1, "A", "ai"), item(2, "A", "ai", 2), item(3, "B", "ai", 3), item(4, "B", "ai", 24 * 9)]
        history = [{"date": "2027-01-01", "picks": [{"id": "id1", "source": "A"}]}]
        picks, more = collect.select(items, config, history, NOW)
        self.assertEqual({p["id"] for p in picks}, {"id2", "id3"})
        self.assertEqual(more, [])


class Summarize(unittest.TestCase):
    def call(self, stop, data):
        create = mock.Mock(return_value=SimpleNamespace(stop_reason=stop, content=[
            SimpleNamespace(type="thinking"), SimpleNamespace(type="text", text=json.dumps(data))]))
        client = SimpleNamespace(messages=SimpleNamespace(create=create))
        return summarize.tidy(summarize.ask_api(client, item(1, "A", "ai"), "본문"))

    def test_output_is_cleaned(self):
        out = self.call("end_turn", {"title_ko": "<b>제목</b>", "summary": ["a", "b", "c", "d"], "question": "왜?"})
        self.assertEqual(out["title_ko"], "제목")
        self.assertEqual(len(out["summary"]), 3)

    def test_refusal_is_not_used(self):
        with self.assertRaises(RuntimeError):
            self.call("refusal", {})


class Render(unittest.TestCase):
    def test_summary_is_folded_and_issue_link_is_indirect(self):
        p = item(1, "A", "ai") | {"url": "https://github.com/a/b/issues/1", "summary": ["요약"], "question": "왜?"}
        out = render.render_picks({"date": "2027-01-04", "picks": [p]}, {"ai": "AI"}, for_issue=True)
        self.assertLess(out.index("왜?"), out.index("<details>"))
        self.assertLess(out.index("<details>"), out.index("- 요약"))
        self.assertIn("](https://redirect.github.com/a/b/issues/1)", out)


class ClaudeCodeTest(unittest.TestCase):
    def test_runs_without_tools_or_api_key(self):
        data = {"title_ko": "제목", "summary": ["한 문장"], "question": "왜?"}
        reply = mock.Mock(returncode=0, stdout=json.dumps({"is_error": False, "structured_output": data}))
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x"}), \
                mock.patch("summarize.subprocess.run", return_value=reply) as run:
            self.assertEqual(summarize.ask_claude_code({"title": "t"}, "본문"), data)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertIn("--safe-mode", cmd)
        self.assertNotIn("ANTHROPIC_API_KEY", run.call_args.kwargs["env"])


if __name__ == "__main__":
    unittest.main()
