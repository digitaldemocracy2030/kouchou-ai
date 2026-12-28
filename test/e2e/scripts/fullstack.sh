#!/usr/bin/env bash
# 本物の API・分析・画面を compose で起動し、外部の AI だけを偽物にして通しで確かめる。
#   test/e2e/scripts/fullstack.sh [Playwright の引数]
#   KEEP=1 を付けると、終わっても止めない（管理画面は http://localhost:14200）
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../../.."

LOG_DIR=test/e2e/playwright-report
export COMPOSE_PROJECT_NAME=${COMPOSE_PROJECT_NAME:-kouchou-ai-fullstack-e2e}
compose() {
  docker compose --env-file .env.example --env-file test/e2e/fullstack/fullstack.env \
    -f compose.yaml -f test/e2e/fullstack/compose.fullstack.yaml "$@"
}

finish() {
  status=$?
  trap - EXIT
  if [ "$status" -ne 0 ]; then
    mkdir -p "$LOG_DIR"
    compose logs --no-color >"$LOG_DIR/containers.log" 2>&1 || true
    echo "失敗しました。コンテナのログ: $LOG_DIR/containers.log" >&2
  fi
  [ "${KEEP:-}" = 1 ] || compose down --volumes --remove-orphans || true
  exit "$status"
}
trap finish EXIT

# 前の実行のレポートが残っていると結果が変わるので、毎回まっさらから始める
compose down --volumes --remove-orphans
compose up --build --wait --wait-timeout 300 api public-viewer admin
pnpm --filter @kouchou-ai/e2e-tests exec playwright test --config playwright.fullstack.config.ts "$@"
