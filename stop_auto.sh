#!/usr/bin/env bash
# 停止自动拍照优化循环（会等待当前拍摄完成后退出并恢复实时取景）
cd "$(dirname "$0")"
touch auto_stop
for i in $(seq 1 40); do
  [ -f auto_shoot.pid ] || break
  sleep 1
done
if [ -f auto_shoot.pid ]; then
  kill -TERM "$(cat auto_shoot.pid)" 2>/dev/null || true
  sleep 2
fi
rm -f auto_stop
echo "自动拍照已停止"
