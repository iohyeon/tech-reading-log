#!/usr/bin/env bash
# GitHub가 발급한 일회용 신원 토큰으로 요약한다. 실패해도 글 게시는 계속한다.
set -euo pipefail
umask 077
export ANTHROPIC_IDENTITY_TOKEN_FILE="$RUNNER_TEMP/identity-token"
trap 'rm -f "$ANTHROPIC_IDENTITY_TOKEN_FILE"' EXIT
if ! curl -sSf --retry 3 -H "Authorization: bearer $ACTIONS_ID_TOKEN_REQUEST_TOKEN" \
  "$ACTIONS_ID_TOKEN_REQUEST_URL&audience=https://api.anthropic.com" \
  | jq -jer '.value' > "$ANTHROPIC_IDENTITY_TOKEN_FILE"; then
  echo "::warning::신원 토큰을 받지 못해 요약을 건너뜀"
  exit 0
fi
unset ACTIONS_ID_TOKEN_REQUEST_TOKEN ACTIONS_ID_TOKEN_REQUEST_URL
python src/summarize.py --bodies "$RUNNER_TEMP/bodies.json"
