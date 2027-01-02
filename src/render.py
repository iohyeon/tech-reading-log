"""data/와 thoughts/를 읽어 README, 날짜별, 주제별 문서와 이슈 본문을 만든다."""
import argparse
import json
import re
from pathlib import Path
from urllib.parse import quote

from collect import ROOT
from safety import clean_text, clean_url, issue_url, md

REPO = "iohyeon/tech-reading-log"
BASE = f"https://github.com/{REPO}"
DEFAULT_QUESTION = "이 글의 주장에 동의하나요? 반대로 볼 근거는 무엇일까요?"


def title_of(p):
    return p.get("title_ko") or p["title"]


def thought_link(p, date):
    template = (
        f"# {clean_text(title_of(p))}\n\n- 원문: {p['url']}\n- 출처: {p['source']}\n- 읽은 날: {date}\n\n"
        "## 내가 읽은 핵심\n\n\n## 내 생각\n\n\n## 더 궁금한 것\n\n"
    )
    return f"{BASE}/new/main/thoughts?filename={date}-{p['id']}.md&value={quote(template, safe='')}"


def render_picks(day, topics, for_issue=False):
    out, n, current = [], 0, None
    for p in day["picks"]:
        n += 1
        if p["topic"] != current:
            current = p["topic"]
            out.append(f"## {topics[current]}\n")
        url = issue_url(p["url"]) if for_issue else p["url"]
        out.append(f"### {n}. [{md(title_of(p))}]({url})\n")
        original = f", 원제: {md(p['title'])}" if p.get("title_ko") and p["title_ko"] != p["title"] else ""
        out.append(f"{md(p['source'])}, {p['published'][:10]}{original}\n")
        out.append(f"**생각해 볼 질문:** {md(p.get('question') or DEFAULT_QUESTION)}\n")
        if p.get("summary"):
            lines = "\n".join(f"- {md(s)}" for s in p["summary"])
            basis = "피드 소개글만 보고 쓴 요약" if p.get("from_intro") else "원문을 읽은 뒤 확인"
            out.append(f"<details><summary>AI 요약 보기 ({basis})</summary>\n\n{lines}\n\n</details>\n")
        elif p.get("excerpt"):
            out.append(f"<details><summary>피드 소개글 보기 (AI 요약 없음)</summary>\n\n{md(p['excerpt'])}\n\n</details>\n")
        out.append(f"[내 생각 쓰기]({thought_link(p, day['date'])})\n")
    return "\n".join(out)


def render_day(day, topics):
    out = [f"# {day['date']} 오늘의 글 {len(day['picks'])}개\n", render_picks(day, topics)]
    if day.get("more"):
        out.append(f"<details><summary>제목만 더 보기 ({len(day['more'])}개)</summary>\n")
        for tid, name in topics.items():
            rows = [m for m in day["more"] if m["topic"] == tid]
            if rows:
                out.append(f"**{name}**\n")
                out.append("\n".join(f"- [{md(m['title'])}]({m['url']}) ({md(m['source'])})" for m in rows) + "\n")
        out.append("</details>\n")
    if day.get("failed_sources"):
        out.append("이날 읽지 못한 사이트: " + ", ".join(map(md, day["failed_sources"])) + "\n")
    return "\n".join(out)


def day_path(date):
    return f"daily/{date[:4]}/{date[5:7]}/{date}.md"


def load_thoughts():
    rows = []
    for p in sorted((ROOT / "thoughts").glob("*.md"), reverse=True):
        if p.name == "README.md":
            continue
        text = p.read_text("utf-8")
        m = re.search(r"(?m)^#\s+(.+)$", text)
        mine = re.search(r"(?ms)^## 내 생각\s*\n(.*?)(?=^## |\Z)", text)
        rows.append((p.name, m.group(1) if m else p.stem, clean_text(mine.group(1), 120) if mine else ""))
    return rows


def write(rel, text):
    path = ROOT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n", "utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--issue", help="이슈 본문을 쓸 파일")
    ap.add_argument("--date", help="이슈 본문으로 쓸 날짜(기본은 가장 최근)")
    args = ap.parse_args()
    config = json.loads((ROOT / "sources.json").read_text("utf-8"))
    topics = {t["id"]: t["name"] for t in config["topics"]}
    days = [json.loads(p.read_text("utf-8")) for p in sorted((ROOT / "data").glob("*.json"), reverse=True)]
    saved = json.loads((ROOT / "saved.json").read_text("utf-8"))
    for s in saved:
        s["url"] = clean_url(s["url"])
        if not s["url"] or s["topic"] not in topics:
            raise SystemExit("saved.json의 주소나 주제를 확인할 것")

    for day in days:
        write(day_path(day["date"]), render_day(day, topics))

    for tid, name in topics.items():
        out = [f"# {name}\n"]
        mine = [s for s in saved if s["topic"] == tid]
        if mine:
            out.append("## 직접 고른 글\n")
            out.append("\n".join(f"- {s['saved_on']} [{md(s['title'])}]({s['url']}) ({md(s['source'])})" for s in reversed(mine)) + "\n")
        out.append("## 오늘의 글로 읽은 기록\n")
        out.append("\n".join(
            f"- {d['date']} [{md(title_of(p))}]({p['url']}) ({md(p['source'])})"
            for d in days for p in d["picks"] if p["topic"] == tid) or "아직 없습니다.")
        write(f"topics/{tid}.md", "\n".join(out))

    thoughts = load_thoughts()
    out = ["# 테크 리딩 로그\n",
           "개발자이자 직장인으로서 궁금한 기술 글을 모으고, 읽고, 생각을 적는 곳입니다. 평일 아침마다 여러 주제의 글 10개가 자동으로 올라옵니다.\n",
           "## 읽고 남긴 생각\n"]
    if thoughts:
        out.append("\n".join(f"- [{md(t)}](thoughts/{quote(n)})" + (f": {md(s)}" if s else "") for n, t, s in thoughts[:15]) + "\n")
        if len(thoughts) > 15:
            out.append(f"[전체 {len(thoughts)}개 보기](thoughts/)\n")
    else:
        out.append("첫 글을 읽는 중입니다.\n")
    if days:
        d = days[0]
        out.append(f"## 오늘의 글 ({d['date']})\n")
        out.append("| 주제 | 글 | 출처 |\n|---|---|---|")
        out.append("\n".join(f"| {topics[p['topic']]} | [{md(title_of(p))}]({p['url']}) | {md(p['source'])} |" for p in d["picks"]) + "\n")
        out.append(f"[질문과 요약까지 보기]({day_path(d['date'])})\n")
    out.append("## 주제별로 보기\n")
    out.append("| 주제 | 모은 글 | 수집하는 곳 |\n|---|---|---|")
    for tid, name in topics.items():
        n = sum(p["topic"] == tid for d in days for p in d["picks"]) + sum(s["topic"] == tid for s in saved)
        names = ", ".join(s["name"] for s in config["sources"] if s["topic"] == tid)
        out.append(f"| [{name}](topics/{tid}.md) | {n} | {names} |")
    out.append("\n## 지난 글\n")
    out.append("\n".join(f"- [{d['date']}]({day_path(d['date'])})" for d in days[:10]) + "\n\n[전체 보기](daily/)\n")
    out.append("## 운영 원칙\n")
    out.append("- 원문은 복사하지 않습니다. 제목, 링크, 짧은 소개와 요약만 둡니다.\n"
               "- AI 요약은 틀릴 수 있습니다. 판단은 원문을 기준으로 합니다.\n"
               "- 비밀값과 개인정보는 올리지 않습니다. 자세한 내용은 [SECURITY.md](SECURITY.md)에 있습니다.\n"
               "- 여기 적은 생각은 개인 의견입니다.\n")
    write("README.md", "\n".join(out))

    if args.issue and days:
        d = next(x for x in days if x["date"] == args.date) if args.date else days[0]
        text = (f"읽었으면 이 이슈를 닫으면 됩니다. [저장소에서 보기]({BASE}/blob/main/{day_path(d['date'])})\n\n"
                + render_picks(d, topics, for_issue=True))
        if len(text) > 60_000:
            text = text[:text.rfind("\n### ", 0, 60_000)] + "\n\n나머지는 저장소에서 볼 수 있습니다."
        Path(args.issue).write_text(text, "utf-8")


if __name__ == "__main__":
    main()
