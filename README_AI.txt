SDR 内容亮度浮窗 —— 给后续接手的人 / AI 的说明
================================================================

一、这是什么
----------------------------------------------------------------
Windows 11 里「设置 → 系统 → 显示 → HDR → SDR 内容亮度」那个滑块的
桌面小工具版本。常驻屏幕右下角，也可以 Ctrl+Alt+PageUp/PageDown 像笔记本亮度键一样调。
2026-12-14 起还合并了原桌面 ScreenRotate.exe 的屏幕旋转功能：
Ctrl+Alt+↑/→/↓/← 把光标所在显示器设为 0°/90°/180°/270°（无提示、界面不变）。

单文件 EXE，内置 Python 3.13 运行时和 Pillow，不依赖系统装没装 Python。


二、怎么拿到源码（最省事的办法）
----------------------------------------------------------------
在命令行里执行：

    SdrBrightness.exe --dump-source

它会在 EXE 同目录生成 source\ 文件夹，里面是完整的原始源码：

    source\sdr_widget.py   主程序：窗口、消息循环、托盘、热键、拖动、配置
    source\sdr_core.py     底层：调用 displayconfig 改 SDR 白点亮度
    source\ui_render.py    界面：用 Pillow 把面板画成一张 RGBA 位图
    source\build.txt       当初打包用的完整命令

也可以指定输出目录：

    SdrBrightness.exe --dump-source D:\some\where

（--dump-source 不需要管理员权限，运行中的实例也不会被打扰，它导出完就退出。）

如果不想用这个参数，EXE 本身是 PyInstaller 单文件包，也能用
pyinstxtractor / pyi-archive_viewer 解出 .pyc 再反编译。但 Python 3.13 的
字节码反编译工具支持很差，不如上面那条命令直接。


三、核心原理（最容易踩坑的地方）
----------------------------------------------------------------
微软公开的 DISPLAYCONFIG_DEVICE_INFO_TYPE 只有「读」SDR 白点亮度
（GET_SDR_WHITE_LEVEL = 11），没有「写」。实际可用的是一个未公开类型
0xFFFFFFEE，结构 28 字节：

    struct DISPLAYCONFIG_SET_WHITE_LEVEL {
        DISPLAYCONFIG_DEVICE_INFO_HEADER header;  // type = 0xFFFFFFEE, size = 28
        UINT32 brightness;   // 尼特 × 1000 / 80，合法 1000~6000 即 80~480 nits
        BOOL   commit;       // 1 = 立即生效并持久化
    };

调用 DisplayConfigSetDeviceInfo 即可，系统会自己写进
HKLM\SYSTEM\CurrentControlSet\Control\GraphicsDrivers\MonitorDataStore\<屏>\SDRWhiteLevel
并实时改变输出，单次耗时 <1ms，可以跟手拖动。

滑块百分比与数值的映射（和系统设置面板完全一致）：
    raw = 1000 + 百分比 × 50        （0% → 1000，100% → 6000）
    nits = raw × 80 / 1000          （0% → 80 nits，100% → 480 nits）

注意：屏幕截图 / ImageGrab 拍不出这个亮度变化（截图取的是 sRGB 合成结果，
亮度映射发生在扫描输出阶段），所以验证要看寄存器值，不能靠对比截图。


四、界面为什么不用 Qt / tkinter
----------------------------------------------------------------
当时网络被限速到 7KB/s，装不了 PySide6，所以走零依赖方案：
Pillow 以 2 倍超采样画整张面板（圆角、渐变、自绘柔和投影、大字抗锯齿），
再用 ctypes 直接调用 Win32 分层窗口（UpdateLayeredWindow + 每像素 alpha）
显示出来。单帧渲染约 12ms@100% / 25ms@150% / 42ms@200% 缩放。

所有尺寸都以「逻辑像素」写，按 dpi_scale 放大绘制后缩小，因此在 150%、200%
缩放下文字依然清晰。改外观只需要动 ui_render.py 顶部的常量和 render()。


五、Win32 部分踩过的坑（改代码时注意）
----------------------------------------------------------------
1) WM_NCHITTEST 必须返回 HTCLIENT(1)，不能返回 0。返回 0 是 HTNOWHERE，
   系统认为「这里没有窗口」，所有点击都会被丢弃，表现为「点了没反应、
   鼠标像穿透过去」。面板外的阴影区域返回 HTTRANSPARENT(-1) 让点击穿透。
2) 用 PostMessage 投递鼠标消息测试，会绕过命中测试这一层，测试能过但真机
   点不动。务必用真实鼠标事件（SetCursorPos + mouse_event）验证。
3) 窗口位置必须 clamp 到工作区内，否则换分辨率 / 拔副屏后会跑到屏幕外，
   表现是「面板只露出一部分」。
4) WM_ACTIVATE 只记日志、不参与自动收起（WA_INACTIVE 不代表用户点了别处）；
   右键菜单打开时 _menu_open 挡住 tick_outside 的自动收起；hide() 里先置
   visible=False 防重入。
5) 单文件 EXE 自带一个引导进程，任务管理器里看到 2 个同名进程是正常的。
6) 开机自启在 HKCU\...\Run 的 SdrBrightnessWidget 值；打包成 EXE 后应指向
   EXE 本身（源码运行时才需要 pythonw + 脚本）。
7) 显示器关掉再打开后，面板会停在旧 DPI 的尺寸上（要手动拖一下才恢复）。两个原因：
   WM_DPICHANGED 可能迟到甚至不来；而且 GetDpiForWindow 会一直返回关屏期间的
   旧值（实测 200% 的屏上它仍报 120），只有挪动窗口才会刷新。所以 current_dpi()
   一律以「窗口所在显示器的实际 DPI」（MonitorFromWindow + GetDpiForMonitor）
   为准，1.2s 轮询 / WM_DISPLAYCHANGE / WM_DPICHANGED 都会走 apply_dpi() 自愈。
   另外 UpdateLayeredWindow 改窗口尺寸时必须同时给 pptDst（传当前窗口位置），
   否则窗口尺寸和位图尺寸可能对不上。
8) 托盘图标是常驻任务栏还是收进「^」隐藏区，由
   HKCU\Control Panel\NotifyIconSettings\<按 exe 路径 + UID 命名的键>\IsPromoted
   决定：1 = 常驻，0 或没有该值 = 隐藏区。改完必须 NIM_DELETE 再 NIM_ADD 才生效，
   不用重启 explorer。默认值由 sdr_widget.py 的 TRAY_PROMOTED 控制。
9) 从托盘「^」隐藏区点图标呼出面板的处理：
   a. 以前自动收起靠 WM_ACTIVATE(WA_INACTIVE)，呼出后焦点切换会被误判成
      “点击别处”而收起，所以现在完全不依赖激活状态；
   b. Win11 的隐藏区浮出层点完图标不会自动关，留在面板底下/后面，既和面板
      抢最顶层（看起来闪一下）又挡住鼠标。现在 toggle() 呼出前先调
      dismiss_flyout()：此时浮出层还是前台窗口，发 Esc（keybd_event）让它走
      正常关闭流程，任务栏「^」按钮会跟着恢复成向上箭头；不要用
      ShowWindow(SW_HIDE) 直接隐藏——那会绕过 XAML 状态，按钮停在展开态
      （V 形带高亮框）不恢复。发完 Esc 只等 25ms 让输入路由走，不等收起动画
      完成，紧接着 show() 面板立刻淡入，浮出层在后方同时收掉。
      呼出延迟优化：paint() 按 (percent, name, hdr, scale, hover/press 状态)
      缓存 Pillow 渲染结果，show() 时画面没变就不重绘，只 memmove+upload
      （原来 show 前重绘一次要 40ms@200%）；tick_osd 淡入每帧 +85（约 3 帧）。
   c. 自动收起（tick_outside，TIMER_WATCH 20ms 轮询鼠标键）：
      - 只认鼠标键“刚按下”的上升沿；呼出那一下点击发生在 show() 之前，
        且 show() 里重置 _btn_prev，不会误触发；
      - zone(命中测试) 为 outside 就 hide(auto=True)，没有保护期，呼出后
        马上点其他窗口立即收起；
      - 收起时记下 _autohide_at，WM_TRAY 的抬起事件在 0.4s 内不再当成
        “呼出”，否则点托盘图标收起会被立刻重新弹出。
   每次判定都会在 debug.log 写一行 "outside? cursor=... zone=... -> keep/hide"，
   以及 "flyout dismiss: Esc sent fg_still_flyout=... visible=..."，排查时先看它。
10) 呼出面板（热键/托盘都一样）会“闪一下”的真凶：分层窗口 UpdateLayeredWindow
   上传过的位图一直保留，show() 原来先 ShowWindow 再 paint()，于是窗口先以
   上一次的不透明旧画面出现（paint 渲染要 10~40ms），接着 alpha=0 变透明、
   再靠 TIMER_OSD 从 0 淡入——看到的就是“旧画面闪一下 → 空白 → 淡入”。
   现在 show() 先在隐藏状态 paint()（上传 alpha=0 的透明内容）再 ShowWindow，
   窗口从全透明开始平滑淡入，不再闪旧帧。


六、常用修改点
----------------------------------------------------------------
sdr_widget.py 顶部常量：
    OSD_STEP   = 1     每按一次热键调多少 %
    OSD_HOLD   = 1.5   浮层停留秒数
    HOTKEY_*           热键 ID（Ctrl+Alt+B 呼出，Ctrl+Alt+PageUp/PageDown 调节，
                       Ctrl+Alt+方向键旋转；ROT_HOTKEYS 里是方向键与角度的映射）
    rotate_screen()    屏幕旋转：EnumDisplaySettingsW + ChangeDisplaySettingsExW，
                       只作用于光标所在显示器，横竖切换时对调宽高
    TRAY_PROMOTED = 0  0 = 托盘图标进「^」隐藏区，1 = 常驻任务栏
ui_render.py 顶部常量：
    W, H, PAD, RADIUS  面板尺寸与圆角
    C_*                全部配色
    render() 里 t_h    轨道厚度；rad 圆点半径

改完重新打包：见 build.txt。打包前先杀掉正在跑的 SdrBrightness.exe，
否则文件被占用会写不进去。


七、排错
----------------------------------------------------------------
配置文件：%APPDATA%\SdrBrightnessWidget\config.json
            （target_key 显示器、pos 位置、default_percent 复位值、
              auto_hide 点别处收否、autostart 开机自启）
            pos 只有在 pos_custom 为真（用户手动拖过）时才生效，否则始终回右下角。
            关屏期间系统会退到小分辨率，位置被夹过再存回配置的话开屏后就停在
            屏幕中间了，所以显示切换时不再回写 pos。
错误日志：%APPDATA%\SdrBrightnessWidget\error.log
            （窗口过程里的异常都会写到这里；文件为空说明没出错）
调试日志：%APPDATA%\SdrBrightnessWidget\debug.log
            （WM_TRAY、WM_ACTIVATE、show/hide、自动收起判定 outside? 都记在这里）

面板不见了：Ctrl+Alt+B，或托盘里的橙色太阳图标，或再双击一次 EXE。
亮度没变化：先确认显示器 HDR 是开着的（SDR 白点只在 HDR 模式下有意义），
            再看面板脚注有没有显示「HDR 未开启」。
热键失效：   可能被别的软件占用。调亮度原为 Ctrl+Alt+方向键，和
            ScreenRotate.exe 的屏幕旋转热键撞了，已改成
            Ctrl+Alt+PageUp/PageDown；2026-12-14 起旋转也并进来了，
            Ctrl+Alt+方向键归本程序所有（全局唯一），请勿再同时运行
            ScreenRotate.exe，否则两边旋转热键都会注册失败。
            要换组合改 register_hotkey()。

彻底卸载：删 HKCU\Software\Microsoft\Windows\CurrentVersion\Run 里的
          SdrBrightnessWidget 值，退出程序，删掉整个目录和
          %APPDATA%\SdrBrightnessWidget 即可。不写系统其它位置，不留服务。
