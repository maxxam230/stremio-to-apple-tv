"""The windows of programs on this PC."""
import sys


def stay_awake(on):
    """Keep Windows from putting this PC to sleep by itself, or not any more. The screen may still go off, and closing the
    lid still works. It only holds for the thread that asks, and ends with it."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x00000001 if on else 0))  # ES_CONTINUOUS, ES_SYSTEM_REQUIRED


def bring_to_front(right):
    """Show the first visible window for which right(title, process id) is true. Returns False when there is none."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    user32, found = ctypes.WinDLL("user32"), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(window, _):
        title, process = ctypes.create_unicode_buffer(500), wintypes.DWORD()
        user32.GetWindowTextW(wintypes.HWND(window), title, 500)
        user32.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(process))
        if user32.IsWindowVisible(wintypes.HWND(window)) and right(title.value, process.value):
            found.append(window)
        return True
    user32.EnumWindows(look, 0)
    if not found:
        return False
    window = wintypes.HWND(found[0])
    if user32.IsIconic(window):
        user32.ShowWindow(window, 9)  # restore
    user32.SetForegroundWindow(window)
    return True
