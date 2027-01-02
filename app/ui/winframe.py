"""Window snapping on Windows for the main window, which draws its own title bar.

Windows only snaps (drag to an edge or a corner, Win+arrows, drag to the top to
maximize) windows that say they can be resized and maximized. A frameless Qt
window does not say so. This gives it those styles back and answers the
question they bring ("how much of the window is frame?") with "none", so it
looks exactly as before. Other systems and the test platform do nothing here.
"""

from __future__ import annotations

import sys
from typing import Any

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget

_WM_NCCALCSIZE = 0x0083
_WM_NCACTIVATE = 0x0086
_WM_NCLBUTTONDOWN = 0x00A1
_HTCAPTION = 2
_GWL_STYLE = -16
#: WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
_STYLES = 0x00C00000 | 0x00040000 | 0x00020000 | 0x00010000
#: SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED
_FRAME_CHANGED = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020
_MONITOR_NEAREST = 2
_ABM_GETAUTOHIDEBAREX = 11


def _user32() -> Any:
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    lib = ctypes.WinDLL("user32")
    pointer = ctypes.c_ssize_t
    lib.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    lib.GetWindowLongPtrW.restype = pointer
    lib.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, pointer]
    lib.SetWindowLongPtrW.restype = pointer
    lib.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
    lib.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, pointer, pointer]
    lib.GetCursorPos.argtypes = [ctypes.c_void_p]
    lib.IsZoomed.argtypes = [wintypes.HWND]
    lib.MonitorFromRect.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    lib.MonitorFromRect.restype = wintypes.HANDLE
    lib.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    lib.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, pointer, pointer]
    lib.DefWindowProcW.restype = pointer
    return lib


class SnapFrame:
    """Makes ``window`` snap like any other. ``attach`` on every show (Qt may
    have made a new native window), ``handle`` from its ``nativeEvent``."""

    def __init__(self, window: QWidget) -> None:
        self._window = window
        self._lib: Any = _user32() if QGuiApplication.platformName() == "windows" else None

    @property
    def active(self) -> bool:
        return self._lib is not None

    def attach(self) -> None:
        if self._lib is None:
            return
        hwnd = int(self._window.winId())
        style = self._lib.GetWindowLongPtrW(hwnd, _GWL_STYLE)
        if style & _STYLES == _STYLES:
            return
        self._lib.SetWindowLongPtrW(hwnd, _GWL_STYLE, style | _STYLES)
        self._lib.SetWindowPos(hwnd, None, 0, 0, 0, 0, _FRAME_CHANGED)

    def drag(self) -> bool:
        """Start moving a maximized window with the mouse button already down,
        as a press on a real title bar does: Windows shrinks it under the
        pointer. Qt's own system move leaves a maximized window where it is."""
        if self._lib is None or sys.platform != "win32" or not self._window.isMaximized():
            return False
        import ctypes
        from ctypes import wintypes

        at = wintypes.POINT()
        self._lib.GetCursorPos(ctypes.byref(at))
        where = (at.y & 0xFFFF) << 16 | (at.x & 0xFFFF)
        self._lib.ReleaseCapture()
        hwnd = int(self._window.winId())
        return bool(self._lib.PostMessageW(hwnd, _WM_NCLBUTTONDOWN, _HTCAPTION, where))

    def handle(self, message: Any) -> tuple[bool, int] | None:
        """The answer to a Windows message, or None to let Qt have it."""
        if self._lib is None or sys.platform != "win32":
            return None
        from ctypes import wintypes

        msg = wintypes.MSG.from_address(int(message))
        if msg.message == _WM_NCCALCSIZE and msg.wParam:
            if self._lib.IsZoomed(msg.hWnd):
                self._keep_on_monitor(wintypes.RECT.from_address(msg.lParam))
            return True, 0
        if msg.message == _WM_NCACTIVATE:
            # -1: do not draw the standard title bar over ours.
            return True, self._lib.DefWindowProcW(msg.hWnd, msg.message, msg.wParam, -1)
        return None

    def _keep_on_monitor(self, rect: Any) -> None:
        """A maximized window with a frame reaches past the screen's edges by
        the frame's width; ours has no frame to hide there."""
        if sys.platform != "win32":
            return
        import ctypes
        from ctypes import wintypes

        class _MonitorInfo(ctypes.Structure):
            _fields_ = (
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            )

        info = _MonitorInfo()
        info.cbSize = ctypes.sizeof(info)
        monitor = self._lib.MonitorFromRect(ctypes.byref(rect), _MONITOR_NEAREST)
        if not self._lib.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return
        work = info.rcWork
        rect.left, rect.top = max(rect.left, work.left), max(rect.top, work.top)
        rect.right, rect.bottom = min(rect.right, work.right), min(rect.bottom, work.bottom)
        # A taskbar that hides itself takes no space, but only comes back when
        # the pointer reaches an edge no window covers completely.
        for edge, side, step in (
            (0, "left", 2),
            (1, "top", 2),
            (2, "right", -2),
            (3, "bottom", -2),
        ):
            if self._hidden_taskbar_at(edge, info.rcMonitor):
                setattr(rect, side, getattr(rect, side) + step)

    @staticmethod
    def _hidden_taskbar_at(edge: int, monitor: Any) -> bool:
        if sys.platform != "win32":
            return False
        import ctypes
        from ctypes import wintypes

        class _AppBarData(ctypes.Structure):
            _fields_ = (
                ("cbSize", wintypes.DWORD),
                ("hWnd", wintypes.HWND),
                ("uCallbackMessage", wintypes.UINT),
                ("uEdge", wintypes.UINT),
                ("rc", wintypes.RECT),
                ("lParam", wintypes.LPARAM),
            )

        ask = ctypes.WinDLL("shell32").SHAppBarMessage
        ask.argtypes = [wintypes.DWORD, ctypes.c_void_p]
        ask.restype = ctypes.c_size_t
        data = _AppBarData()
        data.cbSize = ctypes.sizeof(data)
        data.uEdge = edge
        data.rc = monitor
        return bool(ask(_ABM_GETAUTOHIDEBAREX, ctypes.byref(data)))
