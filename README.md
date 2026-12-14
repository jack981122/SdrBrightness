# SdrBrightness — Windows HDR「SDR 内容亮度」桌面浮窗

[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078D4)](#)
[![Python](https://img.shields.io/badge/python-3.13%20%2B%20Pillow-3776AB)](#)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

![SdrBrightness 面板](assets/hero.png)

Windows 11 里「设置 → 系统 → 显示 → HDR → SDR 内容亮度」那个滑块的桌面小工具版本：
常驻右下角，快捷键随时调亮度；顺带解决 NVIDIA 显卡没有屏幕旋转快捷键的痛点。

> 专治 **OLED / QD-OLED / MiniLED 显示器在 HDR 模式下 SDR 内容过亮、刺眼** 的问题。不用再每次点进设置里翻三层菜单。

## 功能

- **实时亮度滑块**：拖动面板滑块直接改 SDR 内容亮度（0%~100%，对应 80~480 nits），跟手无延迟。
- **全局快捷键调亮度**：`Ctrl+Alt+PageUp` / `Ctrl+Alt+PageDown`，像笔记本亮度键一样，弹出亮度浮层 1.5 秒后自动淡出。
- **呼出面板**：`Ctrl+Alt+B`，或在托盘图标上单击。
- **屏幕旋转快捷键**：`Ctrl+Alt+↑ / → / ↓ / ←` 把光标所在显示器旋转为 0° / 90° / 180° / 270°。走系统 `ChangeDisplaySettingsExW`，不依赖显卡驱动，N 卡 / A 卡 / 核显都能用（NVIDIA App 没有这个快捷键）。
- **多显示器支持**：托盘菜单可切换要调节的显示器，面板脚注显示当前显示器型号。
- **托盘常驻**：默认收在任务栏「^」隐藏区，右键菜单可显示/隐藏、切换显示器、设置「双击复位」的目标亮度、开关开机自启、退出。
- **单文件 EXE**：内置 Python 3.13 + Pillow，约 16 MB，免安装、免管理员权限、不需要装 Python。
- **高 DPI 清晰**：2 倍超采样渲染，100% / 150% / 200% 缩放都清晰；换分辨率或拔插显示器后自动恢复位置和尺寸。
- **深色面板**：Pillow 自绘圆角 + 投影 + 渐变的原生分层窗口，带悬停/按压反馈。

## 快捷键

| 快捷键 | 作用 |
| --- | --- |
| `Ctrl+Alt+PageUp` / `Ctrl+Alt+PageDown` | 调高 / 调低 SDR 内容亮度（每次 1%） |
| `Ctrl+Alt+B` | 呼出 / 收起亮度面板 |
| `Ctrl+Alt+↑ / → / ↓ / ←` | 将光标所在显示器旋转为 0° / 90° / 180° / 270° |
| 面板上拖动滑块 | 连续调节亮度 |
| 双击面板滑块区域 | 复位到设定的默认亮度 |
| 拖动面板 | 移动位置（自动记忆） |

> 旋转热键与旧版独立工具 ScreenRotate 冲突，本程序已合并其功能，请勿同时运行 ScreenRotate.exe。

## 下载与使用

1. 到 [Releases](../../releases/latest) 下载 `SdrBrightness.exe`。
2. 双击运行，右下角托盘（可能在「^」隐藏区）出现橙色太阳图标。
3. **需要显示器开启 HDR**，SDR 白点亮度才有意义；面板脚注显示「HDR 未开启」时调不了。
4. 首次运行如果在另一个程序里双击，会同时打开小面板。

- 系统要求：Windows 10 / 11 x64（HDR SDR 白点功能需要 Windows 11）。
- 未签名的个人项目，首次运行可能触发 SmartScreen 提示，选择「更多信息 → 仍要运行」即可。
- 配置文件、日志在 `%APPDATA%\SdrBrightnessWidget\`。

## 常见问题

**调亮度没反应？** 确认显示器 HDR 已开启，面板脚注会提示 HDR 状态。

**热键失效？** 可能被其他软件占用（例如旧的 ScreenRotate.exe），退出冲突软件后重新启动本程序。

**旋转屏幕黑屏 / 没变化？** 旋转依赖系统 `ChangeDisplaySettingsExW`，部分显卡驱动或显示器组合会拒绝某些角度；旋转后如画面异常，可用 `Ctrl+Alt+↑` 转回 0°。

**面板不见了？** 按 `Ctrl+Alt+B`，或点托盘橙色太阳图标，或再运行一次 EXE。

## 技术原理

微软公开的 `DISPLAYCONFIG_DEVICE_INFO_TYPE` 只有「读」SDR 白点亮度（`GET_SDR_WHITE_LEVEL = 11`），没有「写」。
本项目使用未公开类型 `0xFFFFFFEE` 直接调用 `DisplayConfigSetDeviceInfo`，单次耗时 <1ms：

```c
struct DISPLAYCONFIG_SET_WHITE_LEVEL {
    DISPLAYCONFIG_DEVICE_INFO_HEADER header;  // type = 0xFFFFFFEE, size = 28
    UINT32 brightness;   // nits × 1000 / 80，合法 1000~6000（80~480 nits）
    BOOL   commit;       // 1 = 立即生效并持久化
};
```

百分比映射与系统设置完全一致：`raw = 1000 + 百分比 × 50`，`nits = raw × 80 / 1000`。
写入后由系统自行持久化，**不需要管理员权限，也不直接写注册表**。

界面不依赖 Qt/tkinter：用 Pillow 以 2 倍超采样绘制整张 RGBA 面板，再用 `ctypes` 调用 Win32 分层窗口（`UpdateLayeredWindow` + 每像素 alpha）显示。

更多踩坑与实现细节（Win11 托盘隐藏区浮出层处理、分层窗口防闪、DPI 自愈、打包方法等）见 [docs/README_AI.txt](docs/README_AI.txt)。

## 从源码运行 / 构建

```bash
pip install pillow pyinstaller
cd src
python sdr_widget.py          # 直接运行
```

打包单文件 EXE（需先把 `docs/README_AI.txt` 复制到 `src/`）：

```bat
python -m PyInstaller --noconfirm --onefile --noconsole ^
    --name SdrBrightness --icon icon.ico ^
    --exclude-module tkinter --exclude-module numpy ^
    --exclude-module unittest --exclude-module pydoc ^
    --add-data "sdr_widget.py;src" ^
    --add-data "sdr_core.py;src" ^
    --add-data "ui_render.py;src" ^
    --add-data "README_AI.txt;src" ^
    --add-data "build.txt;src" ^
    sdr_widget.py
```

源码文件：

| 文件 | 作用 |
| --- | --- |
| `src/sdr_widget.py` | 主程序：窗口、消息循环、托盘、热键、拖动、配置、屏幕旋转 |
| `src/sdr_core.py` | 底层：调用 DisplayConfig 读写 SDR 白点亮度 |
| `src/ui_render.py` | 界面：用 Pillow 把面板画成一张 RGBA 位图 |
| `src/build.txt` | 打包说明 |

EXE 还内置了 `--dump-source` 参数，可随时导出完整源码：

```bat
SdrBrightness.exe --dump-source [输出目录]
```

## 已知限制 / 免责声明

- 核心写亮度接口是 **Windows 未公开 API**，系统大版本更新后可能失效，届时需要等待适配。
- 屏幕截图拍不出 SDR 白点亮度变化（截图取的是 sRGB 合成结果，亮度映射在扫描输出阶段），属正常现象。
- 本工具只调「SDR 内容亮度」，不是显示器硬件亮度 / 背光控制；HDR 视频峰值亮度不受影响。
- 仅供个人使用，按 MIT 协议发布，作者不对使用后果承担责任。

## English

**SdrBrightness** is a tiny Windows tray widget for controlling the **SDR content brightness** level while HDR is enabled — the slider buried in *Settings → System → Display → HDR*. It keeps SDR apps comfortable on bright OLED/QD-OLED/MiniLED monitors in HDR mode and adds global hotkeys:

- `Ctrl+Alt+PageUp` / `Ctrl+Alt+PageDown` — adjust SDR content brightness (1% step, with OSD).
- `Ctrl+Alt+B` — toggle the brightness panel.
- `Ctrl+Alt+↑ / → / ↓ / ←` — rotate the monitor under the cursor to 0° / 90° / 180° / 270° (a handy replacement for missing NVIDIA rotate hotkeys).
- Tray menu: show/hide, pick monitor, reset-to-default brightness, auto-start, exit.
- Single-file EXE (embedded Python 3.13 + Pillow), per-monitor DPI aware, no admin rights required.

Download `SdrBrightness.exe` from Releases. Requires Windows 10/11 x64 with HDR enabled for the brightness control. The write path uses an undocumented DisplayConfig device info type (`0xFFFFFFEE`) and may break in future Windows versions.

## License

[MIT](LICENSE)
