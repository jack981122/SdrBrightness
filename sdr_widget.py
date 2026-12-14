# -*- coding: utf-8 -*-
"""
sdr_widget.py —— 右下角常驻的「SDR 内容亮度」小面板（原生 Win32 + Pillow 自绘）

- 拖动滑块 = 直接改 HDR 下 SDR 内容的亮度（0~100%，对应 80~480 nits）
- Ctrl+Alt+PageUp / PageDown = 像笔记本亮度键那样调节，弹出浮层，1.5 秒后自动淡出
- Ctrl+Alt+方向键 = 旋转光标所在显示器（↑ 0°、→ 90°、↓ 180°、← 270°）
- Ctrl+Alt+B = 呼出 / 收起面板；拖动面板本体 = 移动位置（自动吸附、记忆）
- 托盘图标：显示/隐藏、切换显示器、设置复位值、开机自启、退出
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import time
import traceback

import sdr_core
import ui_render as R

# ============================ Win32 绑定 ============================
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
shcore = ctypes.WinDLL("shcore", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, ctypes.c_size_t, ctypes.c_ssize_t)

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
CS_DBLCLKS = 0x0008
SW_SHOW = 5
SW_HIDE = 0
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

WM_DESTROY, WM_PAINT, WM_TIMER = 0x0002, 0x000F, 0x0113
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0200, 0x0201, 0x0202
WM_LBUTTONDBLCLK, WM_RBUTTONUP, WM_MOUSEWHEEL = 0x0203, 0x0205, 0x020A
WM_KEYDOWN, WM_NCHITTEST, WM_CLOSE, WM_NULL = 0x0100, 0x0084, 0x0010, 0x0000
WM_ACTIVATE, WM_HOTKEY = 0x0006, 0x0312
WA_INACTIVE = 0
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
HOTKEY_ID = 0xB001
HOTKEY_UP = 0xB002
HOTKEY_DOWN = 0xB003
HOTKEY_ROT = 0xB004  # 0xB004~0xB007：屏幕旋转（0°/90°/180°/270°）
VK_B = 0x42
WM_DPICHANGED, WM_DISPLAYCHANGE = 0x02E0, 0x007E
HTTRANSPARENT = -1
HTCLIENT = 1

VK_LEFT, VK_RIGHT, VK_UP, VK_DOWN, VK_ESCAPE = 0x25, 0x27, 0x26, 0x28, 0x1B
VK_PRIOR, VK_NEXT = 0x21, 0x22

ROT_HOTKEYS = {
    HOTKEY_ROT: (VK_UP, 0),       # DMDO_DEFAULT
    HOTKEY_ROT + 1: (VK_RIGHT, 1),  # DMDO_90
    HOTKEY_ROT + 2: (VK_DOWN, 2),   # DMDO_180
    HOTKEY_ROT + 3: (VK_LEFT, 3),   # DMDO_270
}

TIMER_POLL = 1
TIMER_OSD = 2
TIMER_TRAY = 3
TIMER_WATCH = 4          # 面板可见时轮询鼠标按下，检测“点击别处”
WATCH_MS = 20
# 托盘隐藏区浮出层：点里面的图标后它不会自动收起，留在面板底下会和面板抢
# 最顶层并挡住鼠标，呼出前趁它是前台窗口时按 Esc 把它收回去
FLYOUT_CLASSES = ("TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow",
                  "XamlExplorerHostIslandWindow", "Windows.UI.Core.CoreWindow")
KEYEVENTF_KEYUP = 2
VK_LBUTTON, VK_RBUTTON, VK_MBUTTON = 0x01, 0x02, 0x04
TRAY_RETRY_MAX = 20  # NIM_ADD 失败（资源管理器未就绪）时最多重试次数，每次间隔 3 秒
OSD_STEP = 1          # 每次按键调 1%
OSD_HOLD = 1.5        # 浮层停留秒数
SW_SHOWNOACTIVATE = 4
WM_TRAY = 0x8000 + 1
WM_SHOW = 0x8000 + 2

APP_TITLE = "SDR 内容亮度"
CLASS_NAME = "SdrBrightnessWidgetWnd"
MUTEX_NAME = "Local\\SdrBrightnessWidget_SingleInstance"
CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "SdrBrightnessWidget")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
ICON_PATH = os.path.join(CONFIG_DIR, "icon.ico")


def _dbg(msg):
    try:
        with open(os.path.join(CONFIG_DIR, "debug.log"), "a", encoding="utf-8") as f:
            f.write(f"{time.monotonic():.3f} {msg}\n")
    except Exception:
        pass



class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wt.LONG), ("cy", wt.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", RECT), ("rcWork", RECT),
                ("dwFlags", wt.DWORD), ("szDevice", wt.WCHAR * 32)]


class DEVMODEW(ctypes.Structure):
    _fields_ = [("dmDeviceName", wt.WCHAR * 32),
                ("dmSpecVersion", wt.WORD), ("dmDriverVersion", wt.WORD),
                ("dmSize", wt.WORD), ("dmDriverExtra", wt.WORD),
                ("dmFields", wt.DWORD),
                ("dmPositionX", wt.LONG), ("dmPositionY", wt.LONG),
                ("dmDisplayOrientation", wt.DWORD), ("dmDisplayFixedOutput", wt.DWORD),
                ("dmColor", wt.SHORT), ("dmDuplex", wt.SHORT), ("dmYResolution", wt.SHORT),
                ("dmTTOption", wt.SHORT), ("dmCollate", wt.SHORT),
                ("dmFormName", wt.WCHAR * 32), ("dmLogPixels", wt.WORD),
                ("dmBitsPerPel", wt.DWORD), ("dmPelsWidth", wt.DWORD),
                ("dmPelsHeight", wt.DWORD), ("dmDisplayFlags", wt.DWORD),
                ("dmDisplayFrequency", wt.DWORD), ("dmICMMethod", wt.DWORD),
                ("dmICMIntent", wt.DWORD), ("dmMediaType", wt.DWORD),
                ("dmDitherType", wt.DWORD), ("dmReserved1", wt.DWORD),
                ("dmReserved2", wt.DWORD), ("dmPanningWidth", wt.DWORD),
                ("dmPanningHeight", wt.DWORD)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wt.HWND), ("message", wt.UINT), ("wParam", ctypes.c_size_t),
                ("lParam", ctypes.c_ssize_t), ("time", wt.DWORD), ("pt", POINT)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", ctypes.c_void_p), ("hIcon", ctypes.c_void_p),
                ("hCursor", ctypes.c_void_p), ("hbrBackground", ctypes.c_void_p),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR),
                ("hIconSm", ctypes.c_void_p)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT),
                ("uFlags", wt.UINT), ("uCallbackMessage", wt.UINT), ("hIcon", ctypes.c_void_p),
                ("szTip", wt.WCHAR * 128), ("dwState", wt.DWORD), ("dwStateMask", wt.DWORD),
                ("szInfo", wt.WCHAR * 256), ("uVersion", wt.UINT),
                ("szInfoTitle", wt.WCHAR * 64), ("dwInfoFlags", wt.DWORD),
                ("guidItem", GUID), ("hBalloonIcon", ctypes.c_void_p)]


user32.CreateWindowExW.restype = wt.HWND
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p,
                                   ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
user32.LoadCursorW.restype = ctypes.c_void_p
user32.LoadCursorW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
user32.LoadImageW.restype = ctypes.c_void_p
user32.LoadImageW.argtypes = [ctypes.c_void_p, wt.LPCWSTR, wt.UINT, ctypes.c_int,
                              ctypes.c_int, wt.UINT]
user32.GetDC.restype = ctypes.c_void_p
user32.GetDC.argtypes = [ctypes.c_void_p]
user32.GetDpiForWindow.restype = wt.UINT
user32.GetDpiForWindow.argtypes = [wt.HWND]
user32.MonitorFromWindow.restype = ctypes.c_void_p
user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
shcore.GetDpiForMonitor.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                    ctypes.POINTER(wt.UINT), ctypes.POINTER(wt.UINT)]
user32.SetWindowPos.argtypes = [wt.HWND, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wt.UINT]
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(RECT)]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetForegroundWindow.restype = wt.HWND
user32.IsWindowVisible.restype = wt.BOOL
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.keybd_event.restype = None
user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.MonitorFromPoint.restype = ctypes.c_void_p
user32.MonitorFromPoint.argtypes = [POINT, wt.DWORD]
user32.GetMonitorInfoW.restype = wt.BOOL
user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
user32.EnumDisplaySettingsW.restype = wt.BOOL
user32.EnumDisplaySettingsW.argtypes = [wt.LPCWSTR, wt.DWORD, ctypes.c_void_p]
user32.ChangeDisplaySettingsExW.restype = wt.LONG
user32.ChangeDisplaySettingsExW.argtypes = [wt.LPCWSTR, ctypes.c_void_p,
                                            ctypes.c_void_p, wt.DWORD, ctypes.c_void_p]
user32.UpdateLayeredWindow.restype = wt.BOOL
user32.UpdateLayeredWindow.argtypes = [wt.HWND, ctypes.c_void_p, ctypes.POINTER(POINT),
                                       ctypes.POINTER(SIZE), ctypes.c_void_p,
                                       ctypes.POINTER(POINT), wt.DWORD,
                                       ctypes.POINTER(BLENDFUNCTION), wt.DWORD]
user32.SystemParametersInfoW.argtypes = [wt.UINT, wt.UINT, ctypes.c_void_p, wt.UINT]
user32.CreatePopupMenu.restype = ctypes.c_void_p
user32.SetCursor.argtypes = [ctypes.c_void_p]
user32.RegisterClassExW.restype = wt.WORD
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.GetMessageW.restype = ctypes.c_int
user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), ctypes.c_void_p, wt.UINT, wt.UINT]
user32.DispatchMessageW.restype = LRESULT
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.DestroyWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.ValidateRect.argtypes = [wt.HWND, ctypes.c_void_p]
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.AppendMenuW.argtypes = [ctypes.c_void_p, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
user32.TrackPopupMenu.restype = ctypes.c_int
user32.TrackPopupMenu.argtypes = [ctypes.c_void_p, wt.UINT, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, wt.HWND, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, ctypes.c_void_p]
user32.KillTimer.argtypes = [wt.HWND, ctypes.c_size_t]
user32.SetCapture.argtypes = [wt.HWND]
user32.ReleaseCapture.argtypes = []
user32.InvalidateRect.argtypes = [wt.HWND, ctypes.c_void_p, wt.BOOL]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
user32.DestroyMenu.argtypes = [ctypes.c_void_p]
user32.ScreenToClient.argtypes = [wt.HWND, ctypes.POINTER(POINT)]
user32.RegisterHotKey.restype = wt.BOOL
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateDIBSection.restype = ctypes.c_void_p
gdi32.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), wt.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, wt.DWORD]
gdi32.SelectObject.restype = ctypes.c_void_p
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
kernel32.CreateMutexW.restype = ctypes.c_void_p
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
user32.RegisterWindowMessageW.restype = wt.UINT
user32.RegisterWindowMessageW.argtypes = [wt.LPCWSTR]

SPI_GETWORKAREA = 0x0030
MONITOR_DEFAULTTONEAREST = 2
MDT_EFFECTIVE_DPI = 0
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NOTIFYICON_SETTINGS = r"Control Panel\NotifyIconSettings"
TRAY_PROMOTED = 0        # 0 = 托盘图标收进任务栏「^」隐藏区；1 = 常驻任务栏
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
MF_STRING, MF_SEPARATOR, MF_CHECKED, MF_GRAYED = 0x0, 0x800, 0x8, 0x1
TPM_RETURNCMD, TPM_RIGHTBUTTON, TPM_BOTTOMALIGN = 0x0100, 0x0002, 0x0020


# ============================ 配置 ============================
def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def make_icon(path):
    """生成托盘用的太阳图标 .ico"""
    try:
        import math
        from PIL import Image, ImageDraw
        S = 256
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        c = S / 2
        col = (255, 176, 84, 255)
        for i in range(8):
            a = math.radians(i * 45)
            dx, dy = math.cos(a), math.sin(a)
            d.line([(c + dx * S * 0.27, c + dy * S * 0.27),
                    (c + dx * S * 0.44, c + dy * S * 0.44)], fill=col, width=int(S * 0.075))
        d.ellipse([c - S * 0.18, c - S * 0.18, c + S * 0.18, c + S * 0.18], fill=col)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        im.save(path, format="ICO", sizes=[(16, 16), (20, 20), (24, 24), (32, 32),
                                           (40, 40), (48, 48), (64, 64)])
        return path
    except Exception:
        return None


def fmt_pct(p):
    return f"{p:.0f}" if abs(p - round(p)) < 0.05 else f"{p:.1f}"


# ============================ 屏幕旋转 ============================
ENUM_CURRENT_SETTINGS = -1
DM_DISPLAYORIENTATION, DM_PELSWIDTH, DM_PELSHEIGHT = 0x80, 0x80000, 0x100000
DISP_CHANGE_SUCCESSFUL = 0


def _device_under_cursor():
    pt = POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        return None
    hmon = user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
    if not hmon:
        return None
    mi = MONITORINFOEXW()
    mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
    if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return None
    return mi.szDevice


def rotate_screen(orientation):
    """把光标所在显示器设为 0/1/2/3 = 0°/90°/180°/270°，横竖切换时对调宽高。"""
    try:
        dev = _device_under_cursor()
        if not dev:
            return False
        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(DEVMODEW)
        if not user32.EnumDisplaySettingsW(dev, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
            return False
        if dm.dmDisplayOrientation == orientation:
            return True
        if (dm.dmDisplayOrientation in (1, 3)) != (orientation in (1, 3)):
            dm.dmPelsWidth, dm.dmPelsHeight = dm.dmPelsHeight, dm.dmPelsWidth
        dm.dmFields = DM_DISPLAYORIENTATION | DM_PELSWIDTH | DM_PELSHEIGHT
        dm.dmDisplayOrientation = orientation
        return user32.ChangeDisplaySettingsExW(dev, ctypes.byref(dm), None, 0, None) == DISP_CHANGE_SUCCESSFUL
    except Exception:
        return False


def is_frozen():
    return getattr(sys, "frozen", False)


SOURCE_FILES = ("sdr_widget.py", "sdr_core.py", "ui_render.py", "build.txt", "README_AI.txt")


def dump_source(target=None):
    """把打包时塞进 EXE 的原始源码原样导出，方便以后任何人（或 AI）接手修改。

    用法：SdrBrightness.exe --dump-source [输出目录]
    """
    import shutil
    if is_frozen():
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        default_out = os.path.join(os.path.dirname(sys.executable), "source")
    else:
        base = os.path.dirname(os.path.abspath(__file__))
        default_out = os.path.join(base, "source")

    for cand in (os.path.join(base, "src"), base):
        if os.path.isdir(cand) and any(os.path.exists(os.path.join(cand, f))
                                       for f in SOURCE_FILES):
            base = cand
            break

    out = os.path.abspath(target) if target else default_out
    os.makedirs(out, exist_ok=True)
    got = []
    for name in SOURCE_FILES:
        src = os.path.join(base, name)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(out, name))
            got.append(name)
    # 无控制台时没法看输出，落一个回执文件
    try:
        with open(os.path.join(out, "_导出完成.txt"), "w", encoding="utf-8") as f:
            f.write("已导出以下文件：\n" + "\n".join(got) + "\n\n")
            f.write("重新打包请见 build.txt。\n")
            f.write("----- README_AI.txt 摘录 -----\n")
            rd = os.path.join(out, "README_AI.txt")
            if os.path.exists(rd):
                with open(rd, "r", encoding="utf-8") as r:
                    f.write(r.read())
    except Exception:
        pass
    return out, got


def autostart_command():
    """打包成 exe 后就指向 exe；源码运行时指向 pythonw + 脚本。"""
    if is_frozen():
        return f'"{sys.executable}"'
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pyw):
        exe = pyw
    return f'"{exe}" "{os.path.abspath(__file__)}"'


# ============================ 主窗口 ============================
class Widget:
    def __init__(self):
        self.cfg = load_config()
        if "auto_hide" not in self.cfg:
            self.cfg["auto_hide"] = True
            save_config(self.cfg)
        self.display = None
        self.percent = 5.0
        self.name = ""
        self.hdr = False
        self.scale = 1.0
        self.hover_slider = False
        self.hover_close = False
        self.dragging_slider = False
        self.dragging_window = False
        self.visible = True
        self._menu_open = False
        self._alpha = 255          # 当前不透明度（浮层淡入淡出用）
        self._fade_target = 255
        self._osd_until = 0.0      # 浮层自动消失的时刻（monotonic）
        self._btn_prev = False     # 上一次轮询时鼠标键是否按下
        self._autohide_at = 0.0    # 最近一次因点击别处自动收起的时刻
        self._drag_cur = POINT()
        self._drag_win = (0, 0)
        self._dib_size = None
        self._hdc_mem = None
        self._hbmp = None
        self._bits = ctypes.c_void_p()

        self.hdc_screen = user32.GetDC(None)
        self.hinst = kernel32.GetModuleHandleW(None)
        self._wndproc_ref = WNDPROC(self._wndproc)
        # 必须在建窗口之前准备好：CreateWindowExW 期间 _wndproc 就会收到消息
        self.msg_taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        self._tray_retry = TRAY_RETRY_MAX

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = CS_DBLCLKS
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = self.hinst
        wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(32512))
        wc.lpszClassName = CLASS_NAME
        user32.RegisterClassExW(ctypes.byref(wc))

        self.hwnd = user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST, CLASS_NAME, APP_TITLE, WS_POPUP,
            -3000, -3000, 10, 10, None, None, self.hinst, None)
        if not self.hwnd:
            raise RuntimeError("创建窗口失败")

        dpi = user32.GetDpiForWindow(self.hwnd) or 96
        self.scale = dpi / 96.0
        self.win_w = round(R.TOTAL_W * self.scale)
        self.win_h = round(R.TOTAL_H * self.scale)

        self.cursors = {
            "arrow": user32.LoadCursorW(None, ctypes.c_void_p(32512)),
            "hand": user32.LoadCursorW(None, ctypes.c_void_p(32649)),
            "sizewe": user32.LoadCursorW(None, ctypes.c_void_p(32644)),
        }

        self.refresh_display()
        self.place(SWP_NOACTIVATE | SWP_SHOWWINDOW)
        self.apply_dpi()          # 窗口是按离屏位置创建的，这里按真正所在的显示器校正一次

        self.build_tray()
        self.sync_autostart()
        self.register_hotkey()
        self.paint()
        user32.SetTimer(self.hwnd, TIMER_POLL, 1200, None)
        self._btn_prev = self._mouse_down()
        user32.SetTimer(self.hwnd, TIMER_WATCH, WATCH_MS, None)

    # ---------------- 显示器 ----------------
    def refresh_display(self):
        key = self.cfg.get("target_key")
        d = sdr_core.pick_display(tuple(key) if key else None)
        if d is None:
            self.display = None
            self.name, self.hdr = "", False
            return False
        changed = (self.display is None or d.key() != self.display.key())
        self.display = d
        self.name, self.hdr = d.label, d.hdr
        if changed:
            self.cfg["target_key"] = list(d.key())
            save_config(self.cfg)
        pct = d.get_percent()
        if pct is not None:
            self.percent = pct
        if "default_percent" not in self.cfg:
            self.cfg["default_percent"] = round(self.percent, 1)
            save_config(self.cfg)
        return changed

    def sync(self):
        """跟随系统变化（在系统设置里拖动也会同步过来）。"""
        if self.dragging_slider:
            return
        self.apply_dpi()
        changed = self.refresh_display()
        if self.display:
            pct = self.display.get_percent()
            if pct is not None and abs(pct - self.percent) > 0.35:
                self.percent = pct
                changed = True
        if changed or not self.size_matches():
            self.paint()

    def size_matches(self):
        wr = RECT()
        user32.GetWindowRect(self.hwnd, ctypes.byref(wr))
        return (wr.right - wr.left, wr.bottom - wr.top) == (self.win_w, self.win_h)

    # ---------------- 位置 ----------------
    def work_area(self):
        rc = RECT()
        user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rc), 0)
        return rc

    def default_pos(self):
        rc = self.work_area()
        m = round(4 * self.scale)
        return rc.right - self.win_w - m, rc.bottom - self.win_h - m

    def clamp_pos(self, x, y):
        """保证窗口完整落在工作区内（换分辨率 / 拔副屏后不会跑到屏幕外）。"""
        rc = self.work_area()
        x = max(rc.left, min(int(x), rc.right - self.win_w))
        y = max(rc.top, min(int(y), rc.bottom - self.win_h))
        return x, y

    def place(self, flags=SWP_NOACTIVATE):
        """摆放窗口：手动拖过就记住位置（夹进工作区），没拖过就回右下角。

        关屏期间系统会退到小分辨率，位置被夹过再存回配置的话，开屏后就停在
        屏幕中间了；所以只有用户真的拖过（pos_custom）才认保存的位置。
        """
        pos = self.cfg.get("pos") if self.cfg.get("pos_custom") else None
        if pos and isinstance(pos, list) and len(pos) == 2:
            x, y = self.clamp_pos(int(pos[0]), int(pos[1]))
        else:
            x, y = self.default_pos()
        user32.SetWindowPos(self.hwnd, ctypes.c_void_p(-1), x, y, self.win_w, self.win_h, flags)

    def snap_and_save(self):
        rc = self.work_area()
        wr = RECT()
        user32.GetWindowRect(self.hwnd, ctypes.byref(wr))
        x, y = wr.left, wr.top
        m = round(22 * self.scale)
        if abs(x + self.win_w - rc.right) < m:
            x = rc.right - self.win_w
        if abs(y + self.win_h - rc.bottom) < m:
            y = rc.bottom - self.win_h
        if abs(x - rc.left) < m:
            x = rc.left
        if abs(y - rc.top) < m:
            y = rc.top
        x, y = self.clamp_pos(x, y)
        user32.SetWindowPos(self.hwnd, ctypes.c_void_p(-1), x, y, 0, 0,
                            SWP_NOSIZE | SWP_NOACTIVATE)
        self.cfg["pos"] = [x, y]
        self.cfg["pos_custom"] = True
        save_config(self.cfg)

    # ---------------- 绘制 ----------------
    def _ensure_dib(self, w, h):
        if self._dib_size == (w, h):
            return
        if self._hbmp:
            gdi32.SelectObject(self._hdc_mem, None)
            gdi32.DeleteDC(self._hdc_mem)
            gdi32.DeleteObject(self._hbmp)
            self._hbmp = self._hdc_mem = None
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        self._bits = ctypes.c_void_p()
        self._hbmp = gdi32.CreateDIBSection(self.hdc_screen, ctypes.byref(bmi), 0,
                                            ctypes.byref(self._bits), None, 0)
        self._hdc_mem = gdi32.CreateCompatibleDC(self.hdc_screen)
        gdi32.SelectObject(self._hdc_mem, self._hbmp)
        self._dib_size = (w, h)

    def paint(self):
        # 渲染结果按参数缓存：呼出时画面通常没变，省掉 40ms 的 Pillow 重绘
        key = (round(self.percent, 2), self.name, self.hdr, self.scale,
               self.hover_slider, self.hover_close, self.dragging_slider)
        if getattr(self, "_paint_key", None) != key or not getattr(self, "_paint_data", None):
            img = R.render(self.percent, self.name, self.hdr, scale=self.scale,
                           hover_slider=self.hover_slider, hover_close=self.hover_close,
                           pressing=self.dragging_slider)
            pm = R.premultiply(img)
            w, h = pm.size
            self._ensure_dib(w, h)
            if not self._bits:
                return
            self._paint_data = pm.tobytes("raw", "BGRA")
            self._paint_key = key
        w, h = self._dib_size
        ctypes.memmove(self._bits.value, self._paint_data, len(self._paint_data))
        self.upload()

    def upload(self):
        """把 DIB 内容送进分层窗口；alpha 用于淡入淡出，不重绘。

        pptDst 必须给：文档要求「改窗口尺寸时 pptDst 不能为 NULL」，
        给了之后窗口尺寸永远等于位图尺寸，不会出现大小对不上的残影。
        """
        if not self._bits or not self._dib_size:
            return
        w, h = self._dib_size
        size = SIZE(w, h)
        src = POINT(0, 0)
        wr = RECT()
        user32.GetWindowRect(self.hwnd, ctypes.byref(wr))
        dst = POINT(wr.left, wr.top)
        a = max(0, min(255, int(self._alpha)))
        bf = BLENDFUNCTION(0, 0, a, 1)
        user32.UpdateLayeredWindow(self.hwnd, self.hdc_screen, ctypes.byref(dst),
                                   ctypes.byref(size), self._hdc_mem, ctypes.byref(src), 0,
                                   ctypes.byref(bf), 2)

    # ---------------- 亮度的读写 ----------------
    def set_percent(self, pct, commit=True):
        pct = max(0.0, min(100.0, float(pct)))
        if abs(pct - self.percent) < 0.01:
            return
        self.percent = pct
        if self.display:
            self.display.set_percent(pct, commit=commit)
        self.paint()

    # ---------------- 命中测试（逻辑坐标） ----------------
    def to_logical(self, x, y):
        return x / self.scale, y / self.scale

    def hit(self, lx, ly):
        P = R.PAD
        if not (P <= lx <= P + R.W and P <= ly <= P + R.H):
            return "outside"
        cb = (P + R.W - 26, P + 25)
        if (lx - cb[0]) ** 2 + (ly - cb[1]) ** 2 <= 14 ** 2:
            return "close"
        if P + 21 - 8 <= lx <= P + R.W - 21 + 8 and P + 76 <= ly <= P + 106:
            return "slider"
        return "body"

    def percent_at(self, lx):
        P, W = R.PAD, R.W
        return max(0.0, min(100.0, (lx - (P + 21)) / (W - 42) * 100))

    # ---------------- 消息循环 ----------------
    def run(self):
        msg = MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_PAINT:
                user32.ValidateRect(hwnd, None)
                return 0
            if msg == WM_MOUSEMOVE:
                self.on_mouse_move(lparam)
                return 0
            if msg == WM_LBUTTONDOWN:
                self.on_lbutton_down(lparam)
                return 0
            if msg == WM_LBUTTONUP:
                self.on_lbutton_up()
                return 0
            if msg == WM_LBUTTONDBLCLK:
                self.on_double_click()
                return 0
            if msg == WM_RBUTTONUP:
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                self.show_menu(pt.x, pt.y)
                return 0
            if msg == WM_MOUSEWHEEL:
                self._osd_until = 0.0
                delta = ctypes.c_short((wparam >> 16) & 0xFFFF).value
                commit = abs(delta) >= 120
                self.set_percent(self.percent + (2 if delta > 0 else -2), commit=commit)
                self.cfg["percent"] = self.percent
                return 0
            if msg == WM_KEYDOWN:
                if wparam == VK_ESCAPE:
                    self.hide()
                elif wparam in (VK_LEFT, VK_DOWN):
                    self.set_percent(self.percent - 1)
                elif wparam in (VK_RIGHT, VK_UP):
                    self.set_percent(self.percent + 1)
                return 0
            if msg == WM_TIMER:
                if wparam == TIMER_POLL:
                    self.sync()
                elif wparam == TIMER_OSD:
                    self.tick_osd()
                elif wparam == TIMER_TRAY:
                    self.add_tray()
                elif wparam == TIMER_WATCH:
                    self.tick_outside()
                return 0
            if msg == WM_NCHITTEST:
                # lParam 是屏幕坐标。面板内必须返回 HTCLIENT(1)：
                # 返回 0(HTNOWHERE) 会让系统认为这里没有窗口，点击会被全部丢弃。
                sx = ctypes.c_short(lparam & 0xFFFF).value
                sy = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                wr = RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(wr))
                lx, ly = self.to_logical(sx - wr.left, sy - wr.top)
                return HTCLIENT if self.hit(lx, ly) != "outside" else HTTRANSPARENT
            if msg == WM_ACTIVATE:
                # 自动收起不再依赖激活状态：从托盘隐藏区呼出时浮出层关闭会收回焦点，
                # 那时并未点击别处；真正的“点击别处”由 tick_outside() 追踪鼠标按下
                _dbg(f"WM_ACTIVATE wparam={wparam:#x} visible={self.visible} menu={self._menu_open}")
                return 0
            if msg == WM_HOTKEY:
                if wparam == HOTKEY_ID:
                    self.toggle()
                elif wparam == HOTKEY_UP:
                    self.nudge(OSD_STEP)
                elif wparam == HOTKEY_DOWN:
                    self.nudge(-OSD_STEP)
                elif wparam in ROT_HOTKEYS:
                    rotate_screen(ROT_HOTKEYS[wparam][1])
                return 0
            if msg == WM_SHOW:
                self.show()
                return 0
            if msg == self.msg_taskbar_created:
                # 资源管理器重启后所有托盘图标都丢了，必须重新注册
                self._tray_retry = TRAY_RETRY_MAX
                self.add_tray()
                return 0
            if msg == WM_TRAY:
                ev = lparam & 0xFFFF
                _dbg(f"WM_TRAY ev={ev:#x}")
                if ev in (0x0202,):            # WM_LBUTTONUP
                    if not self.visible and time.monotonic() - self._autohide_at < 0.4:
                        # 这次点击的按下刚落下去就把面板自动收起了，抬起时别再当成“呼出”
                        _dbg("WM_TRAY skip: click just auto-hid panel")
                    else:
                        self.toggle()
                elif ev in (0x0205, 0x0204):   # 右键
                    pt = POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    self.show_menu(pt.x, pt.y)
                return 0
            if msg == WM_DPICHANGED:
                self.apply_dpi()
                return 0
            if msg == WM_DISPLAYCHANGE:
                self.apply_dpi()
                self.place()
                self.paint()
                return 0
            if msg == WM_CLOSE:
                self.quit()
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            with open(os.path.join(CONFIG_DIR, "error.log"), "a", encoding="utf-8") as f:
                f.write(traceback.format_exc() + "\n")
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def current_dpi(self):
        """窗口所在显示器当前的 DPI。

        显示器关掉再打开后，GetDpiForWindow 会一直返回旧值（只有手动挪动窗口
        才会刷新），所以必须以窗口所在显示器的实际 DPI 为准。
        """
        hmon = user32.MonitorFromWindow(self.hwnd, MONITOR_DEFAULTTONEAREST)
        if hmon:
            dx = wt.UINT(0)
            dy = wt.UINT(0)
            if shcore.GetDpiForMonitor(hmon, MDT_EFFECTIVE_DPI,
                                       ctypes.byref(dx), ctypes.byref(dy)) == 0 and dx.value:
                return dx.value
        return user32.GetDpiForWindow(self.hwnd) or 96

    def apply_dpi(self, dpi=None):
        """DPI 变了就按新比例重画，并把窗口尺寸对齐到位图尺寸。

        显示器关掉再打开时，WM_DPICHANGED 可能迟到甚至不来（只有手动挪动
        窗口才会触发一次），所以轮询和 WM_DISPLAYCHANGE 里也会查一遍。
        """
        if dpi is None:
            dpi = self.current_dpi()
        scale = dpi / 96.0
        if abs(scale - self.scale) < 1e-6:
            return False
        self.scale = scale
        self.win_w = round(R.TOTAL_W * scale)
        self.win_h = round(R.TOTAL_H * scale)
        self._dib_size = None
        self.place()
        self.paint()
        return True

    # ---------------- 鼠标 ----------------
    def on_mouse_move(self, lparam):
        x = ctypes.c_short(lparam & 0xFFFF).value
        y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
        lx, ly = self.to_logical(x, y)

        if self.dragging_slider:
            self.set_percent(self.percent_at(lx))
            return
        if self.dragging_window:
            cur = POINT()
            user32.GetCursorPos(ctypes.byref(cur))
            user32.SetWindowPos(self.hwnd, ctypes.c_void_p(-1),
                                self._drag_win[0] + cur.x - self._drag_cur.x,
                                self._drag_win[1] + cur.y - self._drag_cur.y,
                                0, 0, SWP_NOSIZE | SWP_NOACTIVATE)
            return

        zone = self.hit(lx, ly)
        hs, hc = zone == "slider", zone == "close"
        if hs != self.hover_slider or hc != self.hover_close:
            self.hover_slider, self.hover_close = hs, hc
            user32.SetCursor(self.cursors["hand"] if (hs or hc) else self.cursors["arrow"])
            self.paint()

    def on_lbutton_down(self, lparam):
        self._osd_until = 0.0          # 用户主动上手了，不要自动消失
        x = ctypes.c_short(lparam & 0xFFFF).value
        y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
        lx, ly = self.to_logical(x, y)
        zone = self.hit(lx, ly)
        if zone == "close":
            self.hide()
            return
        if zone == "slider":
            self.dragging_slider = True
            user32.SetCapture(self.hwnd)
            self.set_percent(self.percent_at(lx))
            return
        if zone == "body":
            self.dragging_window = True
            user32.SetCapture(self.hwnd)
            user32.GetCursorPos(ctypes.byref(self._drag_cur))
            wr = RECT()
            user32.GetWindowRect(self.hwnd, ctypes.byref(wr))
            self._drag_win = (wr.left, wr.top)

    def on_lbutton_up(self):
        if self.dragging_slider:
            if self.display:
                self.display.set_percent(self.percent, commit=True)
            self.cfg["percent"] = round(self.percent, 1)
            save_config(self.cfg)
        if self.dragging_window:
            self.dragging_window = False
            user32.ReleaseCapture()
            self.snap_and_save()
        if self.dragging_slider:
            self.dragging_slider = False
            user32.ReleaseCapture()
        self.paint()

    def on_double_click(self):
        self.dragging_slider = False
        self.dragging_window = False
        user32.ReleaseCapture()
        d = self.cfg.get("default_percent")
        if d is not None:
            self.set_percent(float(d), commit=True)
            self.paint()

    # ---------------- 显示/隐藏 ----------------
    def show(self, activate=True):
        _dbg(f"show(activate={activate})")
        self.sync()
        self.hover_slider = self.hover_close = self.dragging_slider = False
        self.dragging_window = False
        self._alpha = 0                 # 从全透明淡入
        self._fade_target = 255
        # 先在隐藏状态上传 alpha=0 的内容：UpdateLayeredWindow 的位图会一直保留，
        # 若先 ShowWindow，窗口会先闪出上次的旧画面，再被 paint 清掉变透明，最后才淡入
        self.paint()
        user32.ShowWindow(self.hwnd, SW_SHOW if activate else SW_SHOWNOACTIVATE)
        if activate:
            user32.SetForegroundWindow(self.hwnd)
        user32.SetWindowPos(self.hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        self.visible = True
        self._btn_prev = self._mouse_down()
        user32.SetTimer(self.hwnd, TIMER_OSD, 16, None)
        user32.SetTimer(self.hwnd, TIMER_WATCH, WATCH_MS, None)

    def hide(self, auto=False):
        if not self.visible:
            return
        _dbg("hide" if not auto else "hide (click outside)")
        if auto:
            self._autohide_at = time.monotonic()
        self.visible = False          # 先置位，避免 ShowWindow 引发的重入
        self._alpha = 0
        self._fade_target = 0
        self._osd_until = 0.0
        user32.KillTimer(self.hwnd, TIMER_OSD)
        user32.KillTimer(self.hwnd, TIMER_WATCH)
        user32.ShowWindow(self.hwnd, SW_HIDE)

    def _mouse_down(self):
        return any(user32.GetAsyncKeyState(vk) & 0x8000
                   for vk in (VK_LBUTTON, VK_RBUTTON, VK_MBUTTON))

    def _class_of(self, h):
        if not h:
            return ""
        buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(h, buf, 128)
        return buf.value

    def dismiss_flyout(self):
        """把托盘隐藏区的浮出层收回去。

        Win11 里点过隐藏区图标后浮出层不会自动关，留在面板后面既会和面板抢
        最顶层、又会挡住鼠标。此时它还是前台窗口，发 Esc 让它走正常关闭流程
        （任务栏「^」按钮会跟着恢复成向上箭头；直接 ShowWindow(SW_HIDE) 会
        绕过 XAML 状态，按钮停在展开态）。不在这里等它收完：发完 Esc 稍等它
        被输入队列取走就返回，toggle() 紧接着 show() 面板，面板立刻淡入，
        浮出层在后方同时收掉。
        """
        fg = user32.GetForegroundWindow()
        if not fg or self._class_of(fg) not in FLYOUT_CLASSES:
            return
        t0 = time.monotonic()
        user32.keybd_event(VK_ESCAPE, 0, 0, 0)
        user32.keybd_event(VK_ESCAPE, 0, KEYEVENTF_KEYUP, 0)
        # 留一点时间让注入的 Esc 路由给前台浮出层（而不是随后的 SetForegroundWindow
        # 抢走前台后把 Esc 投给面板自己）
        time.sleep(0.025)
        _dbg(f"flyout dismiss: Esc sent fg_still_flyout={user32.GetForegroundWindow() == fg} "
             f"visible={bool(user32.IsWindowVisible(fg))} "
             f"took={1000 * (time.monotonic() - t0):.1f}ms")

    def tick_outside(self):
        """面板可见时轮询鼠标：刚按下的键落在面板外就自动收起。

        只认鼠标键“刚按下”的上升沿，不看激活状态（呼出时焦点切换并不代表
        用户点了别处）；呼出它的那一下点击发生在面板显示之前，不会误触发。
        """
        down = self._mouse_down()
        rising = down and not self._btn_prev
        self._btn_prev = down
        if not (rising and self.visible and not self._menu_open
                and self.cfg.get("auto_hide", True)):
            return
        pt = POINT()
        if not user32.GetCursorPos(ctypes.byref(pt)):
            return
        wr = RECT()
        user32.GetWindowRect(self.hwnd, ctypes.byref(wr))
        lx, ly = self.to_logical(pt.x - wr.left, pt.y - wr.top)
        zone = self.hit(lx, ly)
        hide = (zone == "outside")
        _dbg(f"outside? cursor=({pt.x},{pt.y}) zone={zone} -> {'hide' if hide else 'keep'}")
        if hide:
            self.hide(auto=True)

    def register_hotkey(self):
        """Ctrl+Alt+B 呼出/收起；Ctrl+Alt+PageUp/PageDown 调节亮度（带浮层）；
        Ctrl+Alt+↑/→/↓/← 旋转光标所在显示器。"""
        self.hotkey_ok = user32.RegisterHotKey(self.hwnd, HOTKEY_ID,
                                               MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_B)
        # 翻页键不带 NOREPEAT：按住可连续加减
        user32.RegisterHotKey(self.hwnd, HOTKEY_UP, MOD_CONTROL | MOD_ALT, VK_PRIOR)
        user32.RegisterHotKey(self.hwnd, HOTKEY_DOWN, MOD_CONTROL | MOD_ALT, VK_NEXT)
        for hid, (vk, _) in ROT_HOTKEYS.items():
            user32.RegisterHotKey(self.hwnd, hid, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, vk)

    def nudge(self, delta):
        """热键调亮度：不抢焦点，弹出浮层，1.5 秒后自己淡出。"""
        if not self.visible:
            self.show(activate=False)
        self._osd_until = time.monotonic() + OSD_HOLD
        self._fade_target = 255
        self._alpha = 255
        self.upload()
        self.set_percent(self.percent + delta)
        self.cfg["percent"] = round(self.percent, 1)
        user32.SetTimer(self.hwnd, TIMER_OSD, 16, None)

    def tick_osd(self):
        """16ms 一帧：淡入 / 停留 / 淡出。"""
        now = time.monotonic()
        if self._osd_until and now >= self._osd_until:
            if not (self.dragging_slider or self.dragging_window):
                self._fade_target = 0
        a = self._alpha
        t = self._fade_target
        if a < t:
            a = min(t, a + 85)
        elif a > t:
            a = max(t, a - 85)
        if a != self._alpha:
            self._alpha = a
            self.upload()
        if a == t == 0:
            self.hide()
        elif a == t == 255 and not self._osd_until:
            user32.KillTimer(self.hwnd, TIMER_OSD)

    def toggle(self):
        if self.visible:
            self.hide()
        else:
            self.dismiss_flyout()
            self.show()

    # ---------------- 托盘 ----------------
    def build_tray(self):
        icon = make_icon(ICON_PATH)
        self.hicon = None
        if icon:
            self.hicon = user32.LoadImageW(None, icon, 1, 32, 32, 0x10)
        if not self.hicon:
            with open(os.path.join(CONFIG_DIR, "error.log"), "a", encoding="utf-8") as f:
                f.write("托盘图标加载失败，图标不会显示\n")
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self.hicon
        nid.szTip = f"{APP_TITLE}  ·  拖动滑块调节"
        self._nid = nid
        self.add_tray()

    def add_tray(self):
        """NIM_ADD。资源管理器还没起来时会失败，这时挂定时器重试。"""
        ok = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._nid)))
        if not ok and self._tray_retry > 0:
            self._tray_retry -= 1
            user32.SetTimer(self.hwnd, TIMER_TRAY, 3000, None)
            return False
        user32.KillTimer(self.hwnd, TIMER_TRAY)
        if ok:
            self.apply_tray_promotion()
        return ok

    def apply_tray_promotion(self):
        """把托盘图标钉在隐藏区 / 任务栏（注册表 IsPromoted）。

        改完值必须删掉图标再重新 NIM_ADD，资源管理器才会重新读；
        不需要重启 explorer。条目按「exe 路径 + UID」命名，首次运行可能还没生成，
        此时图标按系统默认走（也就是隐藏区）。
        """
        import winreg
        exe = os.path.normcase(sys.executable)
        try:
            root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, NOTIFYICON_SETTINGS)
        except OSError:
            return
        target = None
        i = 0
        while target is None:
            try:
                name = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            try:
                sk = winreg.OpenKey(root, name)
                path = winreg.QueryValueEx(sk, "ExecutablePath")[0]
                uid = winreg.QueryValueEx(sk, "UID")[0]
                winreg.CloseKey(sk)
            except OSError:
                continue
            if int(uid) == self._nid.uID and os.path.normcase(str(path)) == exe:
                target = name
        winreg.CloseKey(root)
        if not target:
            return
        try:
            sk = winreg.OpenKey(winreg.HKEY_CURRENT_USER, NOTIFYICON_SETTINGS + "\\" + target,
                                0, winreg.KEY_READ | winreg.KEY_SET_VALUE)
            try:
                cur = winreg.QueryValueEx(sk, "IsPromoted")[0]
            except FileNotFoundError:
                cur = 0
            if int(cur) == TRAY_PROMOTED:
                winreg.CloseKey(sk)
                return
            winreg.SetValueEx(sk, "IsPromoted", 0, winreg.REG_DWORD, TRAY_PROMOTED)
            winreg.CloseKey(sk)
        except OSError:
            return
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._nid))

    def remove_tray(self):
        try:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
        except Exception:
            pass

    def show_menu(self, x, y):
        hmenu = user32.CreatePopupMenu()
        displays = sdr_core.list_displays()
        cmd_base = 100
        cur_key = self.display.key() if self.display else None

        user32.AppendMenuW(hmenu, MF_STRING, 1, "显示 / 隐藏面板  (Ctrl+Alt+B)")
        user32.AppendMenuW(hmenu, MF_STRING | MF_GRAYED, 0, "调亮度：Ctrl+Alt+PageUp / PageDown")
        auto_hide_flags = MF_STRING | (MF_CHECKED if self.cfg.get("auto_hide", True) else 0)
        user32.AppendMenuW(hmenu, auto_hide_flags, 40, "点击别处自动收起")
        user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        for i, d in enumerate(displays):
            flags = MF_STRING | (MF_CHECKED if cur_key and d.key() == cur_key else 0)
            user32.AppendMenuW(hmenu, flags, cmd_base + i,
                               f"{d.label}  ({'HDR' if d.hdr else 'SDR'})")
        user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        ddef = self.cfg.get("default_percent")
        user32.AppendMenuW(hmenu, MF_STRING, 20,
                           f"把当前设为复位值（现为 {fmt_pct(ddef)}%）" if ddef is not None
                           else "把当前设为复位值")
        auto_flags = MF_STRING | (MF_CHECKED if self.cfg.get("autostart") else 0)
        user32.AppendMenuW(hmenu, auto_flags, 21, "开机自动启动")
        user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(hmenu, MF_STRING, 30, "退出")

        user32.SetForegroundWindow(self.hwnd)
        self._menu_open = True
        try:
            cmd = user32.TrackPopupMenu(hmenu, TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_BOTTOMALIGN,
                                        x, y, 0, self.hwnd, None)
        finally:
            self._menu_open = False
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(hmenu)

        if cmd == 1:
            self.toggle()
        elif cmd == 40:
            self.cfg["auto_hide"] = not self.cfg.get("auto_hide", True)
            save_config(self.cfg)
        elif cmd_base <= cmd < cmd_base + len(displays):
            d = displays[cmd - cmd_base]
            self.display = d
            self.name, self.hdr = d.label, d.hdr
            self.cfg["target_key"] = list(d.key())
            pct = d.get_percent()
            if pct is not None:
                self.percent = pct
            save_config(self.cfg)
            self.paint()
        elif cmd == 20:
            self.cfg["default_percent"] = round(self.percent, 1)
            save_config(self.cfg)
        elif cmd == 21:
            self.set_autostart(not self.cfg.get("autostart"))
        elif cmd == 30:
            self.quit()

    # ---------------- 开机自启 ----------------
    def sync_autostart(self):
        """读注册表，保证托盘菜单里的勾选状态与实际一致。"""
        import winreg
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                 r"Software\Microsoft\Windows\CurrentVersion\Run")
            try:
                winreg.QueryValueEx(key, "SdrBrightnessWidget")
                on = True
            except FileNotFoundError:
                on = False
            winreg.CloseKey(key)
            if on != bool(self.cfg.get("autostart")):
                self.cfg["autostart"] = on
                save_config(self.cfg)
        except Exception:
            pass

    def set_autostart(self, enable):
        import winreg
        path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0,
                                 winreg.KEY_READ | winreg.KEY_SET_VALUE)
            if enable:
                winreg.SetValueEx(key, "SdrBrightnessWidget", 0, winreg.REG_SZ,
                                  autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, "SdrBrightnessWidget")
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
            self.cfg["autostart"] = bool(enable)
            save_config(self.cfg)
        except Exception:
            pass

    def quit(self):
        self.remove_tray()
        user32.DestroyWindow(self.hwnd)
        user32.PostQuitMessage(0)


def main():
    # 源码导出通道：SdrBrightness.exe --dump-source [输出目录]
    argv = sys.argv[1:]
    for flag in ("--dump-source", "-dump-source", "/dump-source"):
        if flag in argv:
            i = argv.index(flag)
            target = argv[i + 1] if len(argv) > i + 1 and not argv[i + 1].startswith("-") else None
            dump_source(target)
            return

    # 单实例：已经在跑的话，就把已有窗口叫出来
    kernel32.CreateMutexW(None, True, MUTEX_NAME)
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        user32.FindWindowW.restype = wt.HWND
        user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
        h = user32.FindWindowW(CLASS_NAME, None)
        if h:
            user32.PostMessageW(h, WM_SHOW, 0, 0)
        return
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2
    except Exception:
        pass
    Widget().run()


if __name__ == "__main__":
    os.makedirs(CONFIG_DIR, exist_ok=True)
    try:
        main()
    except Exception:
        with open(os.path.join(CONFIG_DIR, "error.log"), "a", encoding="utf-8") as f:
            f.write(traceback.format_exc() + "\n")
        raise
