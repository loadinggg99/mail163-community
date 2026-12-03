#!/usr/bin/env bash
# Write credentials to .env.local (mode 600, gitignored) in the project root.
# Input is hidden and not added to shell history; never echo the auth code.
set -u
root=$(cd "$(dirname "$0")" && pwd) || exit 1

read -r -p '163 邮箱地址（完整 @163.com）：' email || exit 1
read -r -s -p '客户端授权码（输入不显示）：' code || exit 1
printf '\n'
read -r -p '模式 readonly（只读）/ send（可发送）/ full（可整理），直接回车 readonly：' mode || exit 1
read -r -p '允许下载附件？输入 yes 开启，直接回车关闭：' allow_attachments || exit 1

case "$email" in
  *@163.com) ;;
  *) printf '地址必须是完整的 @163.com 邮箱。\n' >&2; exit 1 ;;
esac
if [ -z "$code" ]; then
  printf '授权码不能为空。\n' >&2
  exit 1
fi
mode=${mode:-readonly}
case "$mode" in
  readonly|send|full) ;;
  *) printf '模式只能是 readonly、send 或 full。\n' >&2; exit 1 ;;
esac
attachments=0
if [ "$allow_attachments" = yes ]; then
  attachments=1
fi

umask 077
printf 'NETEASE_EMAIL=%s\nNETEASE_AUTH_CODE=%s\nNETEASE_MAIL_MODE=%s\nNETEASE_ALLOW_ATTACHMENTS=%s\n' \
  "$email" "$code" "$mode" "$attachments" > "$root/.env.local" || exit 1
printf '已写入 %s/.env.local（模式 %s，附件 %s，权限 600，不会提交到 Git）。\n' \
  "$root" "$mode" "$([ "$attachments" = 1 ] && printf 开启 || printf 关闭)"
unset email code mode allow_attachments
