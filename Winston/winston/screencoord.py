"""Shared logical, physical and active-monitor screen geometry."""
from __future__ import annotations

import ctypes
from dataclasses import dataclass


@dataclass(frozen=True)
class ScreenBounds:
    left: int
    top: int
    right: int
    bottom: int
    scale_x: float = 1.0
    scale_y: float = 1.0

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom


def virtual_bounds() -> ScreenBounds:
    import win32api
    import win32con

    left = win32api.GetSystemMetrics(win32con.SM_XVIRTUALSCREEN)
    top = win32api.GetSystemMetrics(win32con.SM_YVIRTUALSCREEN)
    width = win32api.GetSystemMetrics(win32con.SM_CXVIRTUALSCREEN)
    height = win32api.GetSystemMetrics(win32con.SM_CYVIRTUALSCREEN)
    return ScreenBounds(left, top, left + width, top + height)


def monitor_bounds() -> list[ScreenBounds]:
    import win32api

    screens = []
    for monitor, _, rect in win32api.EnumDisplayMonitors(None, None):
        info = win32api.GetMonitorInfo(monitor)
        bounds = info.get("Work") or rect
        scale = _monitor_dpi(monitor) / 96
        screens.append(ScreenBounds(*bounds, scale_x=scale, scale_y=scale))
    return screens


def active_monitor() -> ScreenBounds:
    import win32api
    import win32gui

    foreground = win32gui.GetForegroundWindow()
    rect = active_rect(win32api, win32gui, foreground)
    return _monitor_at((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)


def pointer_monitor() -> ScreenBounds:
    import win32api

    return _monitor_at(*win32api.GetCursorPos())


def _monitor_at(x: int, y: int) -> ScreenBounds:
    monitors = monitor_bounds()
    return next((screen for screen in monitors if screen.contains(x, y)), monitors[0])


def active_rect(win32api, win32gui, foreground):
    if foreground:
        return win32gui.GetWindowRect(foreground)
    primary = next(iter(win32api.EnumDisplayMonitors(None, None)))[2]
    return primary


def _window_dpi(hwnd) -> int:
    try:
        return int(ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(hwnd))) or 96
    except (AttributeError, OSError):
        return 96


def _monitor_dpi(monitor) -> int:
    dpi_x = ctypes.c_uint()
    dpi_y = ctypes.c_uint()
    try:
        result = ctypes.windll.shcore.GetDpiForMonitor(
            int(monitor), 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)
        )
        if result == 0 and dpi_x.value:
            return int(dpi_x.value)
    except (AttributeError, OSError):
        pass
    return _window_dpi(0)
