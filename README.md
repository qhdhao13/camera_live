# 相机实时取景应用（Canon EOS 5D Mark II）

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.x-blue.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Linux-lightgrey.svg)]()

一个基于 **Python/Tkinter + gphoto2/libgphoto2** 的 Linux 桌面应用，用于低延迟实时取景、遥控拍摄、定时/延时摄影和证件照制作（在 Canon EOS 5D Mark II 上实测）。

> A lightweight Linux desktop app for low-latency Canon EOS live view and tethered shooting via gphoto2/libgphoto2 (tested on EOS 5D Mark II).

启动：双击桌面「相机实时取景」，或运行 `~/camera_live/start.sh`。

功能：低延迟实时取景（预览数字缩放 1x–4x）、拍照（自动对焦+曝光/清晰度质检）、参数控制（ISO/光圈/曝光补偿/对焦/白平衡、更多参数）、B门长曝光（1–3600 秒，超过 30 秒）、延时拍照、定时拍照（间隔/张数/暂停/倒计时/合成延时视频）、证件照裁剪（自动人脸检测裁剪/参考框）、换底(实验)/6寸排版、照片回看、打开文件夹、删除本地+相机卡、同步相机卡新照片、直方图/过曝提示、配置自动记忆。

摄影大师智能体：实时分析曝光/对焦/构图/色彩与场景，给出大师心法提示与可直接写入相机的参数方案；支持一键大师拍摄（自动应用参数、闭环重拍最多 3 次、可选 -1/0/+1EV HDR 合成、按场景调色并另存 `_master` 文件）和成片点评。纯离线可用，也可通过环境变量接入外部 LLM 做深度点评。

快捷键：空格=拍照，A=自动对焦，+/-=预览缩放，0=缩放复原，F11=全屏，Esc=退出全屏，F9=隐藏/显示控制面板，F8=大师拍摄，F7=应用大师参数，F6=点评上一张。

人脸检测模型：`~/camera_live/models/`（OpenCV haarcascade/lbp，来自系统 opencv-data 包）。

配置文件：`~/camera_live/config.json`（记住上次参数、输出目录、延时/定时/证件照选项及大师智能体开关/场景，不纳入版本管理）。
日志：`~/camera_live/loop.log` 为旧定时脚本日志；本应用状态在界面底部和 `~/camera_live/lvstream.log`；大师点评报告保存在输出目录 `master_report_*.txt`。

## 编译与依赖

系统依赖（Ubuntu/Debian）：

```bash
sudo apt install python3 python3-tk python3-pil python3-numpy python3-opencv \
  libgphoto2-dev gphoto2 ffmpeg
```

编译附带的小工具：

```bash
cd ~/camera_live
gcc -O2 -o lvstream lvstream.c $(pkg-config --cflags --libs libgphoto2)
gcc -O2 -o lvtool lvtool.c $(pkg-config --cflags --libs libgphoto2)
```

## 项目结构

| 文件 | 说明 |
|---|---|
| `viewer.py` | 主应用（Tkinter 界面 + 相机控制 + 大师智能体界面） |
| `master.py` | 摄影大师智能体（场景识别、参数推荐、点评、调色、可选 LLM） |
| `lvstream.c` | 低延迟实时取景取流（libgphoto2） |
| `lvtool.c` | 早期对焦/取景测试工具 |
| `start.sh` / `stop.sh` | 启动 / 停止应用 |
| `loop.py` / `stop_auto.sh` | 自动拍照与参数优化循环 / 停止脚本 |
| `models/` | OpenCV 人脸检测模型（来自 `opencv/opencv` 数据文件） |

## 自动拍摄与参数优化

`loop.py` 可以每隔 60 秒自动拍摄一张，并自动评估曝光/高光溢出/清晰度/快门速度，
动态调整 ISO、曝光补偿；画质不达标会自动重拍（最多 2 次）。拍摄间隙会自动恢复实时取景。

```bash
cd ~/camera_live
nohup python3 loop.py >/dev/null 2>&1 &   # 启动，每 60 秒一张
./stop_auto.sh                            # 停止并恢复实时取景
```

日志：`auto_shoot.log`；当前参数与最佳照片记录：`auto_state.json`；
自动选出的最佳照片：`~/图片/DslrDashboard/auto_best.JPG`。

## 摄影大师智能体

在应用右侧切换到「🎓 大师智能体」标签页：

- **实时指导**：取景时约每 0.8 秒分析一次画面，在预览上叠加场景/评分徽标、构图辅助线、人脸框与水平线，并在侧栏给出最多 4 条建议。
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
python3 ~/camera_live/master.py 图片.JPG [--grade]
```

## 开源协议

- 本项目代码采用 **MIT License**，见 [LICENSE](LICENSE)。
- `models/` 中的人脸检测模型文件来自 [OpenCV](https://github.com/opencv/opencv)，采用 **Apache License 2.0**，许可文本见 [models/LICENSE-OpenCV.txt](models/LICENSE-OpenCV.txt)。

欢迎提交 Issue 和 Pull Request。
