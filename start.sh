#!/usr/bin/env bash
# 启动低延迟 Canon 实时取景窗口
DIR="$(cd "$(dirname "$0")" && pwd)"
pkill -x mpv 2>/dev/null
pkill -f '^python3 .*/camera_live/viewer\.py$' 2>/dev/null
if pgrep -x lvstream >/dev/null; then
  kill -TERM $(pgrep -x lvstream) 2>/dev/null; sleep 1
fi
DISP="${DISPLAY:-:0}"
setsid nohup env -u WAYLAND_DISPLAY DISPLAY="$DISP" HOME="$HOME" \
  python3 "$DIR/viewer.py" >/tmp/lvviewer.log 2>&1 < /dev/null &
sleep 3
w=$(DISPLAY="$DISP" xdotool search --name "相机实时取景（实时）" 2>/dev/null | tail -1)
[ -n "$w" ] && DISPLAY="$DISP" xdotool windowraise "$w" 2>/dev/null
echo "窗口: ${w:-未找到}"
tail -2 "$DIR/lvstream.log"
