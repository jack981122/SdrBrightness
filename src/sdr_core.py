# -*- coding: utf-8 -*-
"""
sdr_core.py —— Windows HDR "SDR 内容亮度" 底层控制

原理
----
微软公开的 DISPLAYCONFIG_DEVICE_INFO_TYPE 只有 GET_SDR_WHITE_LEVEL(11)，
没有 SET。但 displayconfig 内核接口实际支持一个未公开类型 0xFFFFFFEE：

    struct DISPLAYCONFIG_SET_WHITE_LEVEL {   // 28 bytes
        DISPLAYCONFIG_DEVICE_INFO_HEADER header;  // type = 0xFFFFFFEE
        UINT32 brightness;   // 尼特 × 1000 / 80，合法范围 1000~6000 即 80~480 尼特
        BOOL   flag;         // 1 = 立即生效并持久化（与系统设置面板行为一致）
    };

调用后 Windows 会自己把值写进
HKLM\\SYSTEM\\CurrentControlSet\\Control\\GraphicsDrivers\\MonitorDataStore\\<显示器>\\SDRWhiteLevel，
并实时改变合成器输出，实测单次耗时 <1ms。

滑块百分比 map：0% -> 1000（80 nit），100% -> 6000（480 nit），与系统设置面板完全一致。
"""
import ctypes
import ctypes.wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)

# ---- 常量 ----
RAW_MIN = 1000      # 80 nits
RAW_MAX = 6000      # 480 nits
NITS_PER_RAW = 80.0 / 1000.0
TYPE_GET_SDR_WHITE = 11
TYPE_GET_TARGET_NAME = 2
TYPE_GET_ADVANCED_COLOR = 9
TYPE_SET_SDR_WHITE_PRIVATE = 0xFFFFFFEE


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wt.DWORD), ("HighPart", ctypes.c_long)]


class RATIONAL(ctypes.Structure):
    _fields_ = [("Numerator", ctypes.c_uint32), ("Denominator", ctypes.c_uint32)]


class PATH_SOURCE_INFO(ctypes.Structure):
    _fields_ = [("adapterId", LUID), ("id", ctypes.c_uint32),
                ("modeInfoIdx", ctypes.c_uint32), ("statusFlags", ctypes.c_uint32)]


class PATH_TARGET_INFO(ctypes.Structure):
    _fields_ = [("adapterId", LUID), ("id", ctypes.c_uint32), ("modeInfoIdx", ctypes.c_uint32),
                ("outputTechnology", ctypes.c_uint32), ("rotation", ctypes.c_uint32),
                ("scaling", ctypes.c_uint32), ("refreshRate", RATIONAL),
                ("scanLineOrdering", ctypes.c_uint32), ("targetAvailable", wt.BOOL),
                ("statusFlags", ctypes.c_uint32)]


class PATH_INFO(ctypes.Structure):
    _fields_ = [("sourceInfo", PATH_SOURCE_INFO), ("targetInfo", PATH_TARGET_INFO),
                ("flags", ctypes.c_uint32)]


class MODE_INFO(ctypes.Structure):
    _fields_ = [("infoType", ctypes.c_uint32), ("id", ctypes.c_uint32),
                ("adapterId", LUID), ("_opaque", ctypes.c_byte * 48)]


class DEVICE_INFO_HEADER(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("size", ctypes.c_uint32),
                ("adapterId", LUID), ("id", ctypes.c_uint32)]


class SDR_WHITE_LEVEL(ctypes.Structure):
    _fields_ = [("header", DEVICE_INFO_HEADER), ("level", ctypes.c_ulong)]


class SET_WHITE_LEVEL(ctypes.Structure):
    _fields_ = [("header", DEVICE_INFO_HEADER), ("level", ctypes.c_uint32),
                ("commit", ctypes.c_byte), ("_pad", ctypes.c_byte * 3)]


class TARGET_DEVICE_NAME(ctypes.Structure):
    _fields_ = [("header", DEVICE_INFO_HEADER), ("flags", ctypes.c_uint32),
                ("outputTechnology", ctypes.c_uint32), ("edidManufactureId", ctypes.c_ushort),
                ("edidProductCodeId", ctypes.c_ushort), ("connectorInstance", ctypes.c_uint32),
                ("monitorFriendlyDeviceName", ctypes.c_wchar * 64),
                ("monitorDevicePath", ctypes.c_wchar * 128)]


class ADVANCED_COLOR_INFO(ctypes.Structure):
    _fields_ = [("header", DEVICE_INFO_HEADER), ("value", ctypes.c_uint32),
                ("colorEncoding", ctypes.c_uint32), ("bitsPerColorChannel", ctypes.c_uint32)]


class Display:
    """一块显示器 + 它的 SDR 白点亮度。"""

    def __init__(self, target, label, device_path, hdr, bits):
        self.adapter_luid = target.adapterId
        self.target_id = target.id
        self.label = label or "显示器"
        self.device_path = device_path
        self.hdr = hdr
        self.bits = bits

    # ---- 读 ----
    def raw_level(self):
        s = SDR_WHITE_LEVEL()
        s.header.type = TYPE_GET_SDR_WHITE
        s.header.size = ctypes.sizeof(SDR_WHITE_LEVEL)
        s.header.adapterId = self.adapter_luid
        s.header.id = self.target_id
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(s)) != 0:
            return None
        return int(s.level)

    # ---- 写 ----
    def set_raw_level(self, raw, commit=True):
        raw = max(RAW_MIN, min(RAW_MAX, int(round(raw))))
        st = SET_WHITE_LEVEL()
        st.header.type = TYPE_SET_SDR_WHITE_PRIVATE
        st.header.size = ctypes.sizeof(SET_WHITE_LEVEL)
        st.header.adapterId = self.adapter_luid
        st.header.id = self.target_id
        st.level = raw
        st.commit = 1 if commit else 0
        return user32.DisplayConfigSetDeviceInfo(ctypes.byref(st)) == 0

    # ---- 百分比 <-> 尼特 ----
    def get_percent(self):
        raw = self.raw_level()
        if raw is None:
            return None
        return max(0.0, min(100.0, (raw - RAW_MIN) * 100.0 / (RAW_MAX - RAW_MIN)))

    def set_percent(self, pct, commit=True):
        pct = max(0.0, min(100.0, float(pct)))
        return self.set_raw_level(RAW_MIN + pct * (RAW_MAX - RAW_MIN) / 100.0, commit)

    def nits(self):
        raw = self.raw_level()
        return None if raw is None else raw * NITS_PER_RAW

    def nits_for_percent(self, pct):
        pct = max(0.0, min(100.0, float(pct)))
        return (RAW_MIN + pct * (RAW_MAX - RAW_MIN) / 100.0) * NITS_PER_RAW

    def key(self):
        return (self.adapter_luid.HighPart, self.adapter_luid.LowPart, self.target_id)


def _enum_active_paths():
    n_path, n_mode = wt.UINT(), wt.UINT()
    flags = 0x02 | 0x10  # QDC_ONLY_ACTIVE_PATHS | QDC_VIRTUAL_MODE_AWARE
    if user32.GetDisplayConfigBufferSizes(flags, ctypes.byref(n_path), ctypes.byref(n_mode)) != 0:
        return []
    for _ in range(4):
        paths = (PATH_INFO * n_path.value)()
        modes = (MODE_INFO * n_mode.value)()
        ret = user32.QueryDisplayConfig(flags, ctypes.byref(n_path), paths,
                                        ctypes.byref(n_mode), modes, None)
        if ret == 0:
            return [paths[i] for i in range(n_path.value)]
        if ret != 122:  # ERROR_INSUFFICIENT_BUFFER
            return []
        user32.GetDisplayConfigBufferSizes(flags, ctypes.byref(n_path), ctypes.byref(n_mode))
    return []


def _target_name(target):
    t = TARGET_DEVICE_NAME()
    t.header.type = TYPE_GET_TARGET_NAME
    t.header.size = ctypes.sizeof(TARGET_DEVICE_NAME)
    t.header.adapterId = target.adapterId
    t.header.id = target.id
    if user32.DisplayConfigGetDeviceInfo(ctypes.byref(t)) == 0:
        return t.monitorFriendlyDeviceName, t.monitorDevicePath
    return "", ""


def _advanced_color(target):
    a = ADVANCED_COLOR_INFO()
    a.header.type = TYPE_GET_ADVANCED_COLOR
    a.header.size = ctypes.sizeof(ADVANCED_COLOR_INFO)
    a.header.adapterId = target.adapterId
    a.header.id = target.id
    if user32.DisplayConfigGetDeviceInfo(ctypes.byref(a)) == 0:
        return bool((a.value >> 1) & 1), a.bitsPerColorChannel
    return False, 8


def list_displays():
    """列出所有活动显示器。"""
    out = []
    for p in _enum_active_paths():
        tgt = p.targetInfo
        if not tgt.targetAvailable:
            continue
        name, path = _target_name(tgt)
        hdr, bits = _advanced_color(tgt)
        out.append(Display(tgt, name, path, hdr, bits))
    return out


def pick_display(prefer_key=None):
    """优先选已开启 HDR 的屏；否则返回第一块。"""
    displays = list_displays()
    if prefer_key:
        for d in displays:
            if d.key() == prefer_key:
                return d
    for d in displays:
        if d.hdr:
            return d
    return displays[0] if displays else None


def hdr_display_count():
    return sum(1 for d in list_displays() if d.hdr)


if __name__ == "__main__":
    for d in list_displays():
        print(f"{d.label!r:30} hdr={d.hdr} bits={d.bits} raw={d.raw_level()} "
              f"nits={d.nits():.1f} pct={d.get_percent():.1f}%")
