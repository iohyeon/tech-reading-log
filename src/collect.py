"""피드를 읽어 오늘의 글을 고르고 data/날짜.json에 저장한다. 비밀값을 쓰지 않는다."""
import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from fetch import article_text, get
from safety import clean_text, clean_url, find_sensitive

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
MORE_TOTAL, MORE_PER_SOURCE, BODY_LIMIT = 40, 3, 20_000
FULL_TEXT = 800  # 이보다 짧으면 전문이 아니라 소개글로 본다


def local(tag):
    return tag.rsplit("}", 1)[-1]


def parse_date(value):
    value = (value or "").strip()
    if not value:
        return None
    for parse in (
        lambda v: datetime.fromisoformat(v.replace("Z", "+00:00")),
        parsedate_to_datetime,
        lambda v: datetime.strptime(v, "%a %b %d %H:%M:%S UTC %Y"),
    ):
        try:
            d = parse(value)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            pass
    return None


def parse_feed(raw, source):
    # 일부 피드에 섞인, XML이 허용하지 않는 제어 문자를 없앤다
    raw = re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", raw)
    if b"<!ENTITY" in raw:
        raise ValueError("엔티티 선언이 있는 피드는 거부")
    root = ET.fromstring(raw.lstrip())
    entries = [e for e in root.iter() if local(e.tag) in ("item", "entry")]
    channel_date = next((parse_date(e.text) for e in root.iter() if local(e.tag) == "lastBuildDate"), None)
    items = []
    for entry in entries[:60]:
        f, link = {}, None
        for child in entry:
            name = local(child.tag)
            if name == "link":
                if child.get("href"):
                    if child.get("rel", "alternate") == "alternate":
                        link = link or child.get("href")
                else:
                    link = link or child.text
            elif name not in f:
                f[name] = "".join(child.itertext())
        url = clean_url(link)
        title = clean_text(f.get("title"), 200)
        if not url or not title:
            continue
        date = next((d for d in (parse_date(f.get(k)) for k in ("pubDate", "published", "date", "updated")) if d), None)
        if date is None:
            # 날짜가 없는 피드는 위쪽 글만 최신으로 본다
            if channel_date is None or len(items) >= 5:
                continue
            date = channel_date
        bodies = [clean_text(f.get(k)) for k in ("encoded", "content", "description", "summary")]
        item = {
            "id": hashlib.sha256(url.encode()).hexdigest()[:10],
            "title": title, "url": url, "source": source["name"], "topic": source["topic"],
            "published": date.astimezone(KST).isoformat(timespec="minutes"),
            "excerpt": clean_text(f.get("description") or f.get("summary"), 160),
        }
        if find_sensitive(url):
            continue
        item["_body"] = max(bodies, key=len)
        items.append(item)
    return items


def load(source):
    try:
        raw, _ = get(source["url"], 12_000_000, timeout=30)
        return source["name"], parse_feed(raw, source), None
    except Exception as e:
        return source["name"], [], type(e).__name__


def select(items, config, history, now):
    """주제별 자리를 채우되, 최근에 덜 나온 사이트를 먼저 고른다."""
    picked_ids, more_ids, last_used = set(), set(), {}
    for day in history:
        for p in day["picks"]:
            picked_ids.add(p["id"])
            last_used[p["source"]] = max(last_used.get(p["source"], ""), day["date"])
        more_ids.update(m["id"] for m in day.get("more", []))
    age = {t["id"]: timedelta(days=t["max_age_days"]) for t in config["topics"]}
    fresh, seen, titles = [], set(picked_ids), set()
    for it in sorted(items, key=lambda i: i["published"], reverse=True):
        published = datetime.fromisoformat(it["published"])
        key = re.sub(r"\W", "", it["title"]).lower()
        if it["id"] in seen or key in titles or not now - age[it["topic"]] <= published <= now + timedelta(days=1):
            continue
        seen.add(it["id"])
        titles.add(key)
        fresh.append(it)

    picks, count = [], {}

    def take(pool, n, cap):
        for _ in range(n):
            options = [i for i in pool if i not in picks and count.get(i["source"], 0) < cap]
            if not options:
                return
            rank = lambda i: (count.get(i["source"], 0), last_used.get(i["source"], ""))
            best = min(map(rank, options))
            choice = next(i for i in options if rank(i) == best)
            picks.append(choice)
            count[choice["source"]] = count.get(choice["source"], 0) + 1

    for t in config["topics"]:
        take([i for i in fresh if i["topic"] == t["id"]], t["slots"], 2)
    total = sum(t["slots"] for t in config["topics"])
    take(fresh, total - len(picks), 3)
    order = [t["id"] for t in config["topics"]]
    picks.sort(key=lambda i: order.index(i["topic"]))

    more, per = [], {}
    for i in fresh:
        if i in picks or i["id"] in more_ids or per.get(i["source"], 0) >= MORE_PER_SOURCE:
            continue
        per[i["source"]] = per.get(i["source"], 0) + 1
        more.append({k: i[k] for k in ("id", "title", "url", "source", "topic")})
        if len(more) == MORE_TOTAL:
            break
    return picks, more


def best_body(pick, feed_text):
    """피드에 전문이 없으면 원문을 읽고, 원문도 못 읽으면 피드가 준 소개글을 쓴다."""
    if len(feed_text) >= FULL_TEXT:
        return feed_text
    return read_body(pick) or (feed_text if len(feed_text) >= 200 else "")


def read_body(pick):
    try:
        return clean_text(article_text(pick["url"]))
    except Exception as e:
        print(f"본문 읽기 실패: {pick['source']} ({type(e).__name__})")
        return ""


def save_bodies(path, bodies):
    Path(path).write_text(json.dumps({k: v[:BODY_LIMIT] for k, v in bodies.items()}, ensure_ascii=False), "utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bodies", required=True, help="요약에 쓸 본문을 둘 임시 파일(저장소 밖)")
    ap.add_argument("--date", type=date.fromisoformat, help="이미 모은 날짜의 빠진 요약만 준비(새로 모으지 않음)")
    args = ap.parse_args()
    now = datetime.now(KST)
    out = ROOT / "data" / f"{args.date or now.date()}.json"
    if args.date and not out.exists():
        sys.exit(f"{args.date}에 모은 글이 없음")
    if out.exists():
        # 요약이 빠진 글만 본문을 다시 읽어, 뒤 단계에서 요약을 채울 수 있게 한다
        picks = [p for p in json.loads(out.read_text("utf-8"))["picks"] if "summary" not in p]
        feeds = {s["name"]: s for s in json.loads((ROOT / "sources.json").read_text("utf-8"))["sources"]}
        bodies = {}
        for p in picks:
            found = [i["_body"] for i in load(feeds[p["source"]])[1] if i["id"] == p["id"]] if p["source"] in feeds else []
            bodies[p["id"]] = best_body(p, found[0] if found else "")
        save_bodies(args.bodies, bodies)
        print(f"{out.stem} 글이 이미 있음, 요약이 없는 글 {len(picks)}개")
        return
    config = json.loads((ROOT / "sources.json").read_text("utf-8"))
    history = [json.loads(p.read_text("utf-8")) for p in sorted((ROOT / "data").glob("*.json"))]
    items, failed = [], []
    with ThreadPoolExecutor(8) as pool:
        for name, got, error in pool.map(load, config["sources"]):
            print(f"{name}: {len(got)}개" + (f" 실패({error})" if error else ""))
            items += got
            if error or not got:
                failed.append(name)
    picks, more = select(items, config, history, now)
    if not picks:
        sys.exit("고를 글이 없음: 피드 상태를 확인할 것")
    bodies = {}
    for p in picks:
        bodies[p["id"]] = best_body(p, p.pop("_body"))
    save_bodies(args.bodies, bodies)
    day = {"date": f"{now:%Y-%m-%d}", "picks": picks, "more": more, "failed_sources": failed}
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(day, ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"고른 글 {len(picks)}개, 더 볼 글 {len(more)}개, 본문 확보 {sum(bool(b) for b in bodies.values())}개")


if __name__ == "__main__":
    main()
