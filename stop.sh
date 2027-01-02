#!/usr/bin/env bash
DIR="$(cd "$(dirname "$0")" && pwd)"
# 停止实时取景（正常关闭相机会话，避免 PTP 卡死）
pkill -x mpv 2>/dev/null
pkill -f "^python3 $DIR/viewer\.py$" 2>/dev/null
sleep 1
pids=$(pgrep -x lvstream)
[ -n "$pids" ] && kill -TERM $pids && sleep 2
pgrep -x lvstream >/dev/null && echo "仍在运行" || echo "已停止"
