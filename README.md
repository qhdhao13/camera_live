# 相机实时取景应用（Canon EOS 5D Mark II）

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.x-blue.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Linux-lightgrey.svg)]()

一个基于 **Python/Tkinter + gphoto2/libgphoto2** 的 Linux 桌面应用，用于低延迟实时取景、遥控拍摄、定时/延时摄影和证件照制作（在 Canon EOS 5D Mark II 上实测）。

> A lightweight Linux desktop app for low-latency Canon EOS live view and tethered shooting via gphoto2/libgphoto2 (tested on EOS 5D Mark II).

启动：双击桌面「相机实时取景」，或运行项目目录下的 `./start.sh`。

功能：低延迟实时取景（预览数字缩放 1x–4x）、拍照（自动对焦+曝光/清晰度质检）、参数控制（ISO/光圈/曝光补偿/对焦/白平衡、更多参数）、B门长曝光（1–3600 秒，超过 30 秒）、延时拍照、定时拍照（间隔/张数/暂停/倒计时/合成延时视频）、证件照裁剪（自动人脸检测裁剪/参考框）、换底(实验)/6寸排版、照片回看、打开文件夹、删除本地+相机卡、同步相机卡新照片、直方图/过曝提示、配置自动记忆。

摄影大师智能体：实时分析曝光/对焦/构图/色彩与场景，给出大师心法提示与可直接写入相机的参数方案；支持一键大师拍摄（自动应用参数、闭环重拍最多 3 次、可选 -1/0/+1EV HDR 合成、按场景调色并另存 `_master` 文件）和成片点评。纯离线可用，也可通过环境变量接入外部 LLM 做深度点评。

快捷键：空格=拍照，A=自动对焦，+/-=预览缩放，0=缩放复原，F11=全屏，Esc=退出全屏，F9=隐藏/显示控制面板，F8=大师拍摄，F7=应用大师参数，F6=点评上一张，F10=高级设置与运行诊断。

人脸检测模型：`models/`（OpenCV haarcascade/lbp，来自系统 opencv-data 包）。

## 安装与迁移

```bash
cd 项目目录
./install.sh              # 编译 lvstream/lvtool、检查依赖、安装桌面快捷方式
./install.sh --deps       # 先通过 apt 安装系统依赖（需要 sudo）
./install.sh --test       # 安装后运行离线自动化测试
```

系统依赖（Ubuntu/Debian）：

```bash
sudo apt install python3 python3-tk python3-pil python3-numpy python3-opencv \
  libgphoto2-dev gphoto2 ffmpeg gcc pkg-config xdotool
```

默认路径不再写死用户名，可用环境变量覆盖（适用于迁移或自定义目录）：

| 环境变量 | 说明 | 默认值 |
|---|---|---|
| `CAMERA_LIVE_HOME` | 项目根目录 | 本脚本所在目录 |
| `CAMERA_LIVE_OUTDIR` | 默认照片/调色/报告输出目录 | `~/图片/DslrDashboard` |
| `CAMERA_LIVE_CONFIG` | 配置文件路径 | `<项目目录>/config.json` |
| `CAMERA_LIVE_MODELS` | OpenCV 模型目录 | `<项目目录>/models` |
| `CAMERA_LIVE_STATE_DIR` | 日志/状态文件目录 | `<项目目录>` |
| `CAMERA_LIVE_LVSTREAM` | lvstream 可执行文件 | `<项目目录>/lvstream` |
| `CAMERA_LIVE_ACTIVE_FPS` | 操作/拍摄时预览帧率（5–30） | `20` |
| `CAMERA_LIVE_IDLE_FPS` | 静置取景时预览帧率（3–30） | `7` |
| `CAMERA_LIVE_AI_MIN_INTERVAL` | 实时分析最小间隔秒（0.4–10） | `1.0` |
| `CAMERA_LIVE_AI_MAX_INTERVAL` | 实时分析最大间隔秒（1–15） | `2.5` |

以上帧率/分析间隔也可以在应用内按 **F10** 或点击右上角 **⚙** 打开“高级设置与运行诊断”实时调整，并显示当前 fps、延迟、AI 分析耗时、累计分析次数和进程 CPU 时间。

配置文件由应用自动记忆（上次参数、输出目录、延时/定时/证件照选项及大师智能体开关/场景），不纳入版本管理。日志：`lvstream.log`、`loop.log`；大师点评报告保存在输出目录 `master_report_*.txt`。

## 项目结构（模块化）

| 文件/目录 | 说明 |
|---|---|
| `viewer.py` | 启动入口（精简为调用 `cameralive.app.App`） |
| `cameralive/app.py` | 应用核心：初始化、状态、配置读写、主循环与调度 |
| `cameralive/camera_ui.py` | 相机控制页 UI 与参数菜单、更多参数对话框 |
| `cameralive/capture_mixin.py` | 拍照、延时/定时、B门、包围曝光、视频合成 |
| `cameralive/idphoto_mixin.py` | 证件照参考框/人脸裁剪/换底/排版 |
| `cameralive/gallery_mixin.py` | 照片回看、删除、相机卡同步、文件夹 |
| `cameralive/settings_ui.py` | 高级设置与运行诊断窗口（F10） |
| `cameralive/options.py` | 相机参数与界面选项常量 |
| `cameralive/master_ui.py` | 摄影大师智能体界面（Mixin）：实时面板、一键拍摄、点评窗口 |
| `cameralive/master/` | 摄影大师智能体模块：`knowledge` / `utils` / `analysis` / `advisor` / `critique` / `grade` / `cli` |
| `cameralive/imaging.py` | 图像质检、人脸检测、证件照裁剪/换底/排版 |
| `cameralive/overlays.py` | 预览叠加层与缓存（大师徽标、三分线、直方图等） |
| `cameralive/stream.py` | lvstream 取流子进程与帧共享 |
| `cameralive/camera.py` | gphoto2 调用与相机参数解析 |
| `cameralive/paths.py` | 可配置路径、配置读写与默认值 |
| `cameralive/theme.py` | 统一配色、字体层级与状态反馈 |
| `cameralive/throttle.py` | 自适应分析节流器 |
| `master.py` | 兼容命令行入口：`python3 master.py 图片.JPG [--grade]` |
| `lvstream.c` / `lvtool.c` | 低延迟取流 / 早期对焦取景测试工具 |
| `install.sh` / `start.sh` / `stop.sh` | 安装迁移 / 启动 / 停止 |
| `loop.py` / `stop_auto.sh` | 自动拍照与参数优化循环 / 停止脚本 |
| `tests/` | 离线自动化测试（unittest，不依赖相机） |
| `models/` | OpenCV 人脸检测模型（来自 `opencv/opencv` 数据文件） |

## 性能与界面优化

- **动态预览帧率**：操作/拍摄时自动升到约 20fps，静置 3 秒后降到约 7fps；可按需配置并实时显示档位。
- **实时分析节流**：分析间隔根据耗时在 1.0–2.5 秒间自适应；加入画面变化检测，画面稳定时跳过重复分析，场景明显变化时立即重新分析；画面先缩到 640px 内，OpenCV 限制单线程，避免多核 CPU 峰值。
- **叠加层缓存**：大师叠加层按分析结果缓存，直方图按约 4fps 更新，并与大师层合并后每帧只做一次透明合成。
- **实测效果**：实时取景 CPU 占用从约 150–160% 降到静置约 60–70%，交互操作时仍保持流畅响应。
- **界面**：统一深色主题、Noto Sans CJK 字体层级；右侧面板加宽到 300px，大师页改为卡片式 2×2 选项与结果卡；底部状态栏带颜色圆点与语义色（进行中/完成/失败）；新增 F10 高级设置与运行诊断窗口。

## 自动拍摄与参数优化

`loop.py` 可以每隔 60 秒自动拍摄一张，并自动评估曝光/高光溢出/清晰度/快门速度，
动态调整 ISO、曝光补偿；画质不达标会自动重拍（最多 2 次）。拍摄间隙会自动恢复实时取景。

```bash
nohup python3 loop.py >/dev/null 2>&1 &   # 启动，每 60 秒一张
./stop_auto.sh                            # 停止并恢复实时取景
```

日志：`auto_shoot.log`；当前参数与最佳照片记录：`auto_state.json`；
自动选出的最佳照片：`<输出目录>/auto_best.JPG`。

## 摄影大师智能体

在应用右侧切换到「🎓 大师智能体」标签页：

- **实时指导**：自适应间隔分析画面，在预览上叠加场景/评分徽标、构图辅助线、人脸框与水平线，并在侧栏给出最多 4 条建议。
- **构图辅助线**：即使关闭实时指导也可单独显示三分线。
- **应用大师参数**（F7）：按当前场景与现场测光结果生成参数并写入相机。
- **大师拍摄**（F8）：自动应用参数→拍摄→评分→按点评调整重拍（最多 3 次，取最高分）→可选拍 -1/0/+1EV 合成 HDR→按场景调色另存→生成 `master_report_*.txt` 点评报告。
- **点评上一张**（F6）：对最近照片或最近一次大师拍摄原片做评分、点评与改进建议。
- **自动调色**：保留原片，另存为 `原文件名_master.jpg`；**HDR 包围**：仅 AV/TV 模式启用，合成文件为 `HDR_*.JPG`。

纯离线即可工作；如需 AI 深度点评，可设置环境变量：

```bash
# OpenAI 兼容接口
export MASTER_LLM_URL="https://api.openai.com/v1"
export MASTER_LLM_MODEL="gpt-4o-mini"
export MASTER_LLM_API_KEY="sk-..."
# 或自定义命令（从 stdin 读取提示词，stdout 输出点评）
export MASTER_LLM_CMD="your-llm-cli"
```

命令行自测（点评照片，加 `--grade` 同时输出调色结果）：

```bash
python3 master.py 图片.JPG [--grade]
```

## 自动化测试

离线测试不访问相机，覆盖：大师分析/推荐/点评/调色、路径与环境变量、相机参数与文件解析、图像质检/证件照排版、自适应节流、动态帧率控制器、画面变化检测、叠加层缓存与状态颜色、无相机 UI 冒烟测试（窗口构建/标签切换/高级设置）。GitHub Actions 会在 `xvfb` 无头显示下运行全部测试。

```bash
python3 -m unittest discover -s tests -v
# 无显示器的服务器/CI：
xvfb-run -a python3 -m unittest discover -s tests -v
```

## 开源协议

- 本项目代码采用 **MIT License**，见 [LICENSE](LICENSE)。
- `models/` 中的人脸检测模型文件来自 [OpenCV](https://github.com/opencv/opencv)，采用 **Apache License 2.0**，许可文本见 [models/LICENSE-OpenCV.txt](models/LICENSE-OpenCV.txt)。

欢迎提交 Issue 和 Pull Request。
