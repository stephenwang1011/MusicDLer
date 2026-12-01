"""Install Windows title-bar and taskbar icons at the window's native DPI."""

import ctypes
from ctypes import wintypes


def install_window_icons(root, path):
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.restype = wintypes.UINT
    user32.GetSystemMetricsForDpi.argtypes = [ctypes.c_int, wintypes.UINT]
    user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = wintypes.LPARAM
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    hwnd = user32.GetAncestor(root.winfo_id(), 2)
    dpi = user32.GetDpiForWindow(hwnd) or 96
    handles, sizes = [], {}
    try:
        for kind, metric, name in ((0, 49, "small"), (1, 11, "large")):
            size = user32.GetSystemMetricsForDpi(metric, dpi)
            handle = user32.LoadImageW(None, str(path), 1, size, size, 0x10)
            if not handle:
                raise ctypes.WinError(ctypes.get_last_error())
            handles.append(handle)
            sizes[name] = size
        for kind, handle in enumerate(handles):
            user32.SendMessageW(hwnd, 0x80, kind, handle)
    except Exception:
        for handle in handles:
            user32.DestroyIcon(handle)
        raise

    def release(event):
        if event.widget is root:
            for handle in handles:
                user32.DestroyIcon(handle)
            handles.clear()

    root.bind("<Destroy>", release, add="+")
    return {"dpi": dpi, **sizes}
