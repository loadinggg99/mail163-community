#!/usr/bin/env bash
# stdio launcher for the real 163 mailbox; used by the agent or host process.
# Use host-provided env vars first; otherwise read .env.local from the project root.
# Never write to stdout; stdout is reserved for the MCP protocol.
set -euo pipefail

root=${0%/*}
if [ "$root" = "$0" ]; then
  root=.
fi
root=$(cd "$root" && pwd) || exit 1
cd "$root" || exit 1

if [ -f "$root/.env.local" ] && { [ -z "${NETEASE_EMAIL:-}" ] || [ -z "${NETEASE_AUTH_CODE:-}" ]; }; then
  set -a
  # shellcheck disable=SC1091
  . "$root/.env.local"
  set +a
fi

: "${NETEASE_EMAIL:?真实邮箱模式缺少 NETEASE_EMAIL；请先运行 ./setup_local_env.sh}"
: "${NETEASE_AUTH_CODE:?真实邮箱模式缺少 NETEASE_AUTH_CODE；请先运行 ./setup_local_env.sh}"

if [ -x "$root/.venv/bin/python" ] && "$root/.venv/bin/python" -c \
    'import mcp, imapclient, netease_mail_mcp' >/dev/null 2>&1; then
  exec "$root/.venv/bin/python" -B -m netease_mail_mcp.server "$@"
fi

uv_bin=$(command -v uv || true)
if [ -z "$uv_bin" ]; then
  for candidate in /opt/homebrew/bin/uv /usr/local/bin/uv; do
    if [ -x "$candidate" ]; then uv_bin=$candidate; break; fi
  done
fi
if [ -z "$uv_bin" ]; then
  printf '未找到可用的 Python 虚拟环境或 uv；请先在项目根目录运行 uv sync --frozen。\n' >&2
  exit 1
fi
exec "$uv_bin" run --isolated --frozen --project "$root" mail163-community "$@"
