#!/usr/bin/env bash
# Local 163 acceptance test: check login, wait for a test message, then run the stdio flow.
# Credentials live only in this process; optionally read .env.local, which is gitignored.
set -u
root=$(cd "$(dirname "$0")" && pwd) || exit 1
cd "$root" || exit 1

if ! command -v uv >/dev/null 2>&1; then
  printf '未找到 uv，请先安装：https://docs.astral.sh/uv/\n' >&2
  exit 1
fi

# Optional: put NETEASE_EMAIL and NETEASE_AUTH_CODE in .env.local to avoid retyping them.
if [ -f .env.local ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env.local
  set +a
fi

if [ -z "${NETEASE_EMAIL:-}" ]; then
  read -r -p '163 邮箱地址：' NETEASE_EMAIL || exit 1
fi
if [ -z "${NETEASE_AUTH_CODE:-}" ]; then
  read -r -s -p '客户端授权码（输入不显示）：' NETEASE_AUTH_CODE || exit 1
  printf '\n'
fi
export NETEASE_EMAIL NETEASE_AUTH_CODE

uv run --isolated --frozen mail163-community --check || exit 1
test_id=$(uv run --isolated --frozen python -c 'import secrets; print(secrets.token_hex(6))') || exit 1
printf '\n请发送一封主题完全相同的测试邮件：发票 MCP测试-%s\n' "$test_id"
read -r -p '测试邮件到达收件箱且仍未读后，按回车继续：' _ || exit 1
uv run --isolated --frozen python demo_flow.py --live --test-id "$test_id"
