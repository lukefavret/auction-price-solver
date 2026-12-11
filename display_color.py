"""Read the HDR state and SDR reference white of the game's Windows monitor."""
import ctypes as ct
from ctypes import wintypes as wt

U = ct.c_uint32


class Luid(ct.Structure):
    _fields_ = [('low', U), ('high', ct.c_int32)]


class Source(ct.Structure):
    _fields_ = [('adapter', Luid), ('id', U), ('mode', U), ('flags', U)]


class Target(ct.Structure):
    _fields_ = [('adapter', Luid), ('id', U), ('mode', U), ('technology', U),
                ('rotation', U), ('scaling', U), ('refresh', U * 2), ('scanline', U),
                ('available', wt.BOOL), ('flags', U)]


class DisplayPath(ct.Structure):
    _fields_ = [('source', Source), ('target', Target), ('flags', U)]


class VideoSignal(ct.Structure):
    _fields_ = [('pixel_rate', ct.c_uint64), ('sync', U * 4), ('sizes', U * 4),
                ('standard', U), ('scanline', U)]


class Mode(ct.Structure):
    # VideoSignal is the largest member of DISPLAYCONFIG_MODE_INFO's union.
    _fields_ = [('type', U), ('id', U), ('adapter', Luid), ('signal', VideoSignal)]


class MonitorInfo(ct.Structure):
    _fields_ = [('size', U), ('monitor', wt.RECT), ('work', wt.RECT),
                ('flags', U), ('device', wt.WCHAR * 32)]


class InfoHeader(ct.Structure):
    _fields_ = [('type', U), ('size', U), ('adapter', Luid), ('id', U)]


class SourceName(ct.Structure):
    _fields_ = [('header', InfoHeader), ('name', wt.WCHAR * 32)]


class AdvancedColor(ct.Structure):
    _fields_ = [('header', InfoHeader), ('flags', U), ('encoding', U), ('bits', U)]


class AdvancedColor2(ct.Structure):
    _fields_ = [*AdvancedColor._fields_, ('mode', U)]


class SdrWhite(ct.Structure):
    _fields_ = [('header', InfoHeader), ('level', U)]


def monitor_color(hwnd):
    """Return (HDR active or unknown, SDR white in nits or unknown)."""
    user = ct.windll.user32
    user.MonitorFromWindow.argtypes = (wt.HWND, U)
    user.MonitorFromWindow.restype = wt.HMONITOR
    user.GetMonitorInfoW.argtypes = (wt.HMONITOR, ct.POINTER(MonitorInfo))
    user.GetDisplayConfigBufferSizes.argtypes = (U, ct.POINTER(U), ct.POINTER(U))
    user.QueryDisplayConfig.argtypes = (U, ct.POINTER(U), ct.POINTER(DisplayPath),
                                        ct.POINTER(U), ct.POINTER(Mode), ct.c_void_p)
    user.DisplayConfigGetDeviceInfo.argtypes = (ct.POINTER(InfoHeader),)
    monitor = user.MonitorFromWindow(hwnd, 2)
    info = MonitorInfo(size=ct.sizeof(MonitorInfo))
    if not monitor or not user.GetMonitorInfoW(monitor, ct.byref(info)):
        return None, None
    # The path count can change if a display is connected between the queries.
    active_paths = 2
    for _ in range(2):
        paths_count, modes_count = U(), U()
        if user.GetDisplayConfigBufferSizes(active_paths, ct.byref(paths_count), ct.byref(modes_count)):
            return None, None
        paths, modes = (DisplayPath * paths_count.value)(), (Mode * modes_count.value)()
        result = user.QueryDisplayConfig(active_paths, ct.byref(paths_count), paths,
                                         ct.byref(modes_count), modes, None)
        if result != 122:  # ERROR_INSUFFICIENT_BUFFER
            break
    if result:
        return None, None

    def query(kind, address, packet):
        data = packet()
        data.header = InfoHeader(kind, ct.sizeof(packet), address.adapter, address.id)
        return data if user.DisplayConfigGetDeviceInfo(ct.byref(data.header)) == 0 else None

    for path in paths[:paths_count.value]:
        name = query(1, path.source, SourceName)
        if name is None or name.name != info.device:
            continue
        color = query(15, path.target, AdvancedColor2)
        if color is not None:
            hdr = color.mode == 2  # DISPLAYCONFIG_ADVANCED_COLOR_MODE_HDR
        else:
            legacy = query(9, path.target, AdvancedColor)
            hdr = bool(legacy.flags & 2) if legacy is not None else None
        white = query(11, path.target, SdrWhite) if hdr is not False else None
        return hdr, white.level * .08 if white and white.level else None
    return None, None
