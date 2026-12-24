"""Windows file calls Python has no wrapper for: sparse files."""

from __future__ import annotations

import sys
from typing import IO

if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _FSCTL_SET_SPARSE = 0x000900C4
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.DeviceIoControl.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    _kernel32.DeviceIoControl.restype = wintypes.BOOL
    _kernel32.SetFilePointerEx.argtypes = [
        wintypes.HANDLE,
        ctypes.c_longlong,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    _kernel32.SetEndOfFile.argtypes = [wintypes.HANDLE]
    _kernel32.GetCompressedFileSizeW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.GetCompressedFileSizeW.restype = wintypes.DWORD

    def set_sparse(handle: IO[bytes], sparse: bool) -> bool:
        """Turn the sparse attribute of an open file on or off."""
        flag = ctypes.c_ubyte(1 if sparse else 0)
        returned = wintypes.DWORD(0)
        return bool(
            _kernel32.DeviceIoControl(
                msvcrt.get_osfhandle(handle.fileno()),
                _FSCTL_SET_SPARSE,
                ctypes.byref(flag),
                1,
                None,
                0,
                ctypes.byref(returned),
                None,
            )
        )

    def reserve_sparse(handle: IO[bytes], total: int) -> bool:
        """Give the file its full length without writing it.

        Python's ``truncate`` fills the new part with real zeros, so every large
        download first wrote the whole file once: a slow start and twice the
        disk wear. Marking the file sparse first matters just as much - without
        it NTFS zero-fills everything before the first write near the end, which
        is exactly where the last connection starts.
        """
        if not set_sparse(handle, True):
            # FAT/exFAT and some network drives. Leave the file short: it grows
            # as the segments arrive, and nothing needs its full length before.
            return True
        os_handle = msvcrt.get_osfhandle(handle.fileno())
        if _kernel32.SetFilePointerEx(os_handle, total, None, 0):
            _kernel32.SetEndOfFile(os_handle)
        handle.seek(0)
        return True

    def allocated_size(path: str) -> int:
        """Bytes the file occupies on disk; 0 when it cannot be read."""
        high = wintypes.DWORD(0)
        ctypes.set_last_error(0)
        low = int(_kernel32.GetCompressedFileSizeW(path, ctypes.byref(high)))
        if low == 0xFFFFFFFF and ctypes.get_last_error():
            return 0
        return (int(high.value) << 32) + low
