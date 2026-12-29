"""The keyboard in the Stremio window during a cast."""
import asyncio
import threading
import time

from base import log
from follow import Follower


class StremioKeys(threading.Thread):
    """Space and the arrow keys in the Stremio window control the TV during a cast.

    Uses Windows hotkeys for just these keys, and only holds them while a cast is running and
    Stremio is the active window. Nothing else that is typed reaches this program.
    """
    KEYS = {1: 0x20, 2: 0x25, 3: 0x27, 4: 0x26, 5: 0x28}  # space, left, right, up, down

    def __init__(self, players, loop):
        super().__init__(daemon=True)
        self.players, self.loop = players, loop

    def press(self, key):
        player = max(self.players, key=lambda p: (p.is_active(), p.started), default=None)
        if player is None:
            return
        if key in (4, 5):
            action = player.volume("volume_up" if key == 4 else "volume_down")
        else:
            action = player.toggle() if key == 1 else player.skip(-30000 if key == 2 else 30000)
        future = asyncio.run_coroutine_threadsafe(action, self.loop)
        future.add_done_callback(lambda f: f.exception() and log("Keys:", f.exception()))

    def run(self):
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32")
        kernel32 = ctypes.WinDLL("kernel32")
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        def stremio_is_active():
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
            handle = kernel32.OpenProcess(0x1000, False, pid.value) if pid.value else None  # name only
            if not handle:
                return False
            name, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            ok = kernel32.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size))
            kernel32.CloseHandle(handle)
            return bool(ok) and name.value.rsplit("\\", 1)[-1].lower().startswith("stremio")

        held, msg = [], wintypes.MSG()
        while True:
            wanted = not Follower.current.on and any(p.is_active() for p in list(self.players)) and stremio_is_active()
            if wanted and not held:
                held = [k for k, code in self.KEYS.items() if user32.RegisterHotKey(None, k, 0, code)]
            elif held and not wanted:
                for k in held:
                    user32.UnregisterHotKey(None, k)
                held = []
            while user32.PeekMessageW(ctypes.byref(msg), None, 0x0312, 0x0312, 1):  # WM_HOTKEY
                self.press(msg.wParam)
            time.sleep(0.05)
