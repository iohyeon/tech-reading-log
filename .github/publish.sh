#!/usr/bin/env bash
# 검사를 통과한 생성 문서만 커밋하고 올린다.
set -euo pipefail
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add data daily topics README.md
if git diff --cached --quiet; then
  echo "바뀐 내용 없음"
  exit 0
fi
new_day=$(git diff --cached --name-only --diff-filter=A -- data | sed -n 's#^data/\(.*\)\.json$#\1#p' | tail -1)
git commit --quiet -m "$1"
gh auth setup-git
git pull --quiet --rebase origin main
git push --quiet origin HEAD:main
echo "new_day=$new_day" >> "$GITHUB_OUTPUT"
