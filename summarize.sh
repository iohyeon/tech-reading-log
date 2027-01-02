#!/usr/bin/env bash
# 요약이 빠진 글을 내 컴퓨터의 Claude Code로 요약하고 저장소와 이슈에 반영한다.
# 사용법: ./summarize.sh [날짜, 예: 2027-01-04]  날짜가 없으면 가장 최근 글
set -euo pipefail
cd "$(dirname "$0")"
if [ "$(git branch --show-current)" != main ] || [ -n "$(git status --porcelain)" ]; then
  echo "main 브랜치에서 작업 중인 변경을 정리한 뒤 실행할 것"
  exit 1
fi
git pull --quiet --rebase origin main
day=${1:-$(ls data | sed -n 's/\.json$//p' | tail -1)}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
python3 src/collect.py --date "$day" --bodies "$tmp/bodies.json"
python3 src/summarize.py --claude-code --date "$day" --bodies "$tmp/bodies.json"
python3 src/render.py --date "$day" --issue "$tmp/issue.md"
python3 src/check.py
git add data daily topics README.md
if git diff --cached --quiet; then
  echo "새로 채운 요약 없음"
  exit 0
fi
git commit --quiet -m "$day 요약 추가"
git pull --quiet --rebase origin main
git push --quiet origin main
repo=iohyeon/tech-reading-log
issue=$(gh issue list -R "$repo" --state all --limit 200 --json number,title --jq ".[] | select(.title == \"$day 오늘의 글\") | .number" | head -1)
if [ -n "$issue" ]; then gh issue edit "$issue" -R "$repo" --body-file "$tmp/issue.md"; fi
echo "완료: $day"
