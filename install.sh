#!/usr/bin/env bash
# 相机实时取景应用 —— 安装 / 迁移脚本
# 用法：
#   ./install.sh              编译取流工具、检查依赖、安装桌面快捷方式
#   ./install.sh --deps       先通过 apt 安装系统依赖（需要 sudo）
#   ./install.sh --test       安装后运行离线自动化测试
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
DO_DEPS=0
DO_TEST=0
for arg in "$@"; do
  case "$arg" in
    --deps) DO_DEPS=1 ;;
    --test) DO_TEST=1 ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) echo "未知参数: $arg" >&2; exit 2 ;;
  esac
done

if [ "$DO_DEPS" = 1 ]; then
  echo "== 安装系统依赖 =="
  sudo apt-get update
  sudo apt-get install -y python3 python3-tk python3-pil python3-numpy python3-opencv \
    libgphoto2-dev gphoto2 ffmpeg gcc pkg-config xdotool
fi

echo "== 检查 Python 依赖 =="
python3 - <<'PY'
import sys
missing = []
for mod, pkg in (("tkinter", "python3-tk"), ("PIL", "python3-pil"),
                 ("numpy", "python3-numpy"), ("cv2", "python3-opencv")):
    try:
        __import__(mod)
    except Exception:
        missing.append(pkg)
if missing:
    print("缺少依赖：" + " ".join(sorted(set(missing))))
    print("可运行 ./install.sh --deps 安装，或手动 apt install")
    sys.exit(1)
print("Python 依赖正常")
PY

if ! command -v gphoto2 >/dev/null 2>&1; then
  echo "警告：未找到 gphoto2，实时取景/拍摄需要它（apt install gphoto2）" >&2
fi

echo "== 编译 lvstream / lvtool =="
if [ -f lvstream.c ] && command -v gcc >/dev/null 2>&1 && pkg-config --exists libgphoto2; then
  gcc -O2 -o lvstream lvstream.c $(pkg-config --cflags --libs libgphoto2)
  gcc -O2 -o lvtool lvtool.c $(pkg-config --cflags --libs libgphoto2)
  echo "编译完成"
elif [ ! -x lvstream ]; then
  echo "错误：无法编译 lvstream（需要 gcc + libgphoto2-dev）" >&2
  exit 1
else
  echo "复用已有 lvstream"
fi

chmod +x start.sh stop.sh stop_auto.sh loop.py viewer.py master.py install.sh

echo "== 安装桌面快捷方式 =="
mkdir -p "$HOME/.local/share/applications"
DESKTOP_APPS="$HOME/.local/share/applications"
cat > "$DESKTOP_APPS/camera-live.desktop" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=相机实时取景
Name[zh_CN]=相机实时取景
Comment=打开 Canon EOS 实时取景窗口（支持摄影大师智能体）
Exec=$DIR/start.sh
Icon=camera-photo
Terminal=false
Categories=AudioVideo;Video;Graphics;
StartupNotify=false
EOF
chmod +x "$DESKTOP_APPS/camera-live.desktop"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
[ -z "$DESKTOP_DIR" ] && [ -d "$HOME/桌面" ] && DESKTOP_DIR="$HOME/桌面"
if [ -n "$DESKTOP_DIR" ] && [ -d "$DESKTOP_DIR" ]; then
  cp "$DESKTOP_APPS/camera-live.desktop" "$DESKTOP_DIR/相机实时取景.desktop"
  chmod +x "$DESKTOP_DIR/相机实时取景.desktop"
  echo "已创建桌面图标：$DESKTOP_DIR/相机实时取景.desktop"
fi

if [ ! -f config.json ]; then
  python3 - <<'PY'
from cameralive.paths import DEFAULT_CFG, default_outdir, save_config
cfg = dict(DEFAULT_CFG)
cfg["outdir"] = default_outdir()
save_config(cfg)
print("已生成默认配置 config.json")
PY
fi

echo "== 安装完成 =="
echo "项目目录：$DIR"
echo "启动：$DIR/start.sh  或双击桌面图标"
echo "可选环境变量：CAMERA_LIVE_HOME / CAMERA_LIVE_OUTDIR / CAMERA_LIVE_CONFIG /"
echo "              CAMERA_LIVE_MODELS / CAMERA_LIVE_STATE_DIR / CAMERA_LIVE_LVSTREAM /"
echo "              CAMERA_LIVE_ACTIVE_FPS / CAMERA_LIVE_IDLE_FPS / CAMERA_LIVE_AI_*_INTERVAL"

if [ "$DO_TEST" = 1 ]; then
  echo "== 运行离线测试 =="
  python3 -m unittest discover -s tests -v
fi
