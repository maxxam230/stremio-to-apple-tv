"""Stremio to Apple TV: plays what you play in Stremio in VLC on an Apple TV. This file starts it.

Its window is a page that only this PC can open. Closing the window stops the program.
"""
import asyncio
import http.client
import logging
import os
import socket
import subprocess
import sys
import time
import urllib.request
import warnings
import webbrowser
from pathlib import Path

from aiohttp import web

import base
import media
import update
from base import without_links
from dlna import start_ssdp, watch_stremio
from keys import StremioKeys
from manager import Manager, watch_for_vlc
from server import make_app

NAME = "Stremio to Apple TV"  # the window's title ends with this


async def serve(ready):
    """Runs everything until the window is closed."""
    async with media.new_session() as session:
        manager = Manager(session)
        runner = web.AppRunner(make_app(manager), access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", base.PORT).start()
        if "--updated" in sys.argv:  # the window of the version before connects again
            asyncio.get_running_loop().call_later(6, lambda: manager.seen_window or ready())
        else:
            ready()
        ssdp, joining = await start_ssdp(manager.players)
        vlc_watch = await watch_for_vlc()
        keep = [joining, vlc_watch, asyncio.create_task(manager.phones.announce(vlc_watch[0])), asyncio.create_task(watch_stremio(manager, ssdp)), asyncio.create_task(manager.follower.run()), asyncio.create_task(manager.keep_ready()), asyncio.create_task(manager.updates.watch())]
        if sys.platform == "win32":
            StremioKeys(manager, asyncio.get_running_loop()).start()

        async def warm_up():
            await manager.refresh_addresses()
            await asyncio.gather(*(manager.warm_up(p) for p in manager.players))

        keep.append(asyncio.create_task(warm_up()))
        closed, started = 0, time.monotonic()
        # A reload closes the connection for a moment, so only stop once the window is really gone.
        while closed < 4:
            await asyncio.sleep(1)
            closed = closed + 1 if manager.seen_window and not manager.windows else 0
            if not manager.seen_window and time.monotonic() - started > 60:
                raise RuntimeError("its window did not open")
        await manager.release()
        os._exit(0)  # the window is closed, so stop right now instead of waiting for searches that are still running


def open_window():
    """Show the page in a window of its own with Edge, or else in the normal browser."""
    home = f"http://127.0.0.1:{base.PORT}/"
    size = base.CONFIG.get("window", {})
    shape = "--start-maximized" if size.get("big") else f"--window-size={size.get('width', 520)},{size.get('height', 860)}"
    for place in ("ProgramFiles(x86)", "ProgramFiles"):
        edge = Path(os.environ.get(place, "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if os.environ.get(place) and edge.exists():
            subprocess.Popen([str(edge), f"--app={home}", shape, "--no-first-run"])
            return
    webbrowser.open(home)


def show_window():
    """Bring the window that is already open to the front. Returns False when it isn't found."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    user32, found = ctypes.WinDLL("user32"), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(window, _):
        title = ctypes.create_unicode_buffer(500)
        user32.GetWindowTextW(window, title, 500)
        if user32.IsWindowVisible(window) and title.value.endswith(NAME):
            found.append(window)
        return True
    user32.EnumWindows(look, 0)
    if not found:
        return False
    if user32.IsIconic(wintypes.HWND(found[0])):
        user32.ShowWindow(wintypes.HWND(found[0]), 9)  # restore
    user32.SetForegroundWindow(wintypes.HWND(found[0]))
    return True


def look_again():
    """Ask the app that is already open to look for an update."""
    ask = urllib.request.Request(f"http://127.0.0.1:{base.PORT}/manage", b'{"do": "look"}', {"Content-Type": "application/json"})
    try:
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(ask, timeout=2).close()
    except (OSError, ValueError, http.client.HTTPException):
        pass  # it goes on by itself


def message(text):
    """A notice of Windows itself, for when there is no window."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "Stremio to Apple TV", 0x40)
    else:
        print(text)


def is_free(port):
    """Whether no other program listens on this port."""
    # Listening shows this at once. Connecting to a free port takes Windows seconds.
    with socket.socket() as s:
        if sys.platform == "win32":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def refresh_icon():
    """After an update, Windows may still show the icon of the version before."""
    try:
        import ctypes
        tell = ctypes.WinDLL("shell32").SHChangeNotify
        tell.argtypes = [ctypes.c_long, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_void_p]
        tell.restype = None
        tell(0x2000, 0x0005, str(update.program()), None)  # this file has changed
        tell(0x08000000, 0x0000, None, None)  # draw all icons again
    except (OSError, AttributeError):
        pass  # not on Windows


def is_this_app(port):
    """Whether the program behind this port is this app."""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/", timeout=2) as r:
            return b"<title>Stremio to Apple TV</title>" in r.read(4096)
    except (OSError, ValueError, http.client.HTTPException):
        return False


def choose_port():
    """The port to use, and whether the app is already open there. Other programs may use the first one."""
    ports = range(base.PORT, base.PORT + 5)
    for _ in range(80 if "--updated" in sys.argv else 1):  # after an update, the version before is still closing
        busy = [p for p in ports if not is_free(p)]
        ours = next((p for p in busy if is_this_app(p)), None)
        if ours is None:
            return next((p for p in ports if p not in busy), None), False
        time.sleep(0.25)
    return ours, True


def main():
    """Start, or show the app that is already open."""
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore", DeprecationWarning)  # pyatv renamed its volume buttons, the old ones do not wait for a reply
    port, already_open = choose_port()
    if port is None:
        return message("Other programs on this PC use the ports that this app needs (8787 to 8791). Close them and try again.")
    base.PORT = port
    if already_open:
        look_again()
        return show_window() or open_window()
    if update.program():
        update.places(update.program())[2].unlink(missing_ok=True)  # of an update that was interrupted
        if "--updated" in sys.argv:
            refresh_icon()
    try:
        asyncio.run(serve(open_window))
    except Exception as e:
        message(f"Stremio to Apple TV had to stop: {without_links(e) or type(e).__name__}")
    os._exit(0)  # don't wait for the keyboard thread


if __name__ == "__main__":
    main()
