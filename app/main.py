"""Stremio to Apple TV: plays what you play in Stremio in VLC on an Apple TV. This file starts it.

It opens Stremio, and closes together with it. Its own window is a page that only this PC can open.
"""
import asyncio
import http.client
import json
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
import console
import desktop
import media
import shortcuts
import stremio
import update
from base import describe
from dlna import start_ssdp, watch_stremio
from keys import StremioKeys
from manager import Manager, watch_for_vlc
from server import make_app

NAME = "Stremio to Apple TV"  # the window's title ends with this


async def serve():
    """Runs everything until Stremio is closed."""
    async with media.new_session() as session:
        manager = Manager(session)
        manager.open_window = lambda: show_window() or open_window()
        opening = asyncio.create_task(manager.follower.begin("--updated" in sys.argv))  # first, because someone waits for it
        runner = web.AppRunner(make_app(manager), access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", base.PORT).start()
        if "--debug" in sys.argv or base.CONFIG.get("console"):
            manager.console.start()
        keep = [opening, *map(asyncio.create_task, (offer_cast(manager), manager.follower.run(), manager.keep_ready(), manager.watch_this_pc(), manager.updates.watch(), keep_icon(manager)))]

        async def join_network():
            await web.TCPSite(runner, "0.0.0.0", base.PORT).start()  # next to the one for this PC
            keep.append(asyncio.create_task(look_around(manager)))
        manager.join_network = join_network
        if sys.platform == "win32":
            StremioKeys(manager, asyncio.get_running_loop()).start()

        await opening
        await until_closed(manager)
        await manager.release()
        await asyncio.sleep(0.3)  # our window hears that it can close too
        os._exit(0)  # stop right now instead of waiting for searches that are still running


async def look_around(manager):
    """Where VLC listens, a name for the phones, and Apple TVs that got another address. Nobody has to wait for these."""
    try:
        network, _browser = await watch_for_vlc()
        await asyncio.gather(manager.phones.announce(network), manager.refresh_addresses())
    except Exception as e:
        base.log("could not look around on the network:", describe(e))
    await asyncio.Event().wait()  # keeps them


async def offer_cast(manager):
    """The backup for a Stremio that can't be linked: the Apple TVs in its own cast menu."""
    while manager.follower.state not in ("unsupported", "failed"):
        await asyncio.sleep(1)
    await manager.use_network()
    ssdp, _joining = await start_ssdp(manager.players)
    await watch_stremio(manager, ssdp)


async def keep_icon(manager):
    """Look at Stremio's shortcuts each time that it was opened."""
    while True:
        await manager.check_icon()
        for wanted in (False, True):
            while manager.follower.on != wanted:
                await asyncio.sleep(2)


async def until_closed(manager):
    """Wait until Stremio is closed, and open our window when something needs it. As long as Stremio didn't open yet or isn't
    linked, the app stops with our window: then nothing else shows that it runs."""
    asked, reason, since, closed, started, shown = set(), "", 0.0, 0, time.monotonic(), False
    while not manager.finished():
        now, last = time.monotonic(), reason
        reason = manager.needs_window()
        since = since if reason == last else now
        # Stremio needs a moment before it can be linked, so a reason has to stay for a while. Each one opens it once.
        if reason and reason not in asked and now - since >= 2:
            asked.add(reason)
            manager.windows or manager.open_window()
        unlinked = manager.follower.state in ("restart", "failed")
        shown = unlinked and (shown or manager.windows > 0)
        waits = not manager.follower.opened and not manager.follower.launched
        if (waits or shown) and manager.updates.progress is None:
            closed = closed + 1 if manager.seen_window and not manager.windows else 0  # a reload closes it for a moment
            if closed > 8:
                return
            if not manager.seen_window and now - started > 60:
                raise RuntimeError("its window did not open")
        await asyncio.sleep(0.5)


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
    return desktop.bring_to_front(lambda title, _: title.endswith(NAME))


def tell(port, what):
    """Tell the app that is already open that it was opened again, or that it has to stop. Returns what it says, or nothing
    for an older version."""
    ask = urllib.request.Request(f"http://127.0.0.1:{port}/manage", json.dumps({"do": what}).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(ask, timeout=12) as r:
            return json.load(r)
    except (OSError, ValueError, http.client.HTTPException):
        return {}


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
    """The port to use, and what the app that is already open there says, or None. Other programs may use the first one."""
    ports = range(base.PORT, base.PORT + 5)
    says = {}
    for _ in range(80):
        busy = [p for p in ports if not is_free(p)]
        ours = next((p for p in busy if is_this_app(p)), None)
        if ours is None:
            return next((p for p in ports if p not in busy), None), None
        # After an update, the version before is still closing. And so is an app whose Stremio was just closed.
        if "--updated" not in sys.argv:
            says = tell(ours, "again")
            if not says.get("closing"):
                break
        time.sleep(0.25)
    return ours, says


def stop_open_one():
    """Let the app that is open stop, and wait for it. For the installer."""
    for port in range(base.PORT, base.PORT + 5):
        if not is_free(port) and is_this_app(port):
            tell(port, "quit")
            for _ in range(80):
                if is_free(port):
                    break
                time.sleep(0.25)


def for_installer(words):
    """What the installer asks. Returns whether it asked something."""
    if any(w in words for w in ("--quit", "--uninstall", "--icon")):
        stop_open_one()  # also a single .exe, because that would write over the settings
    if "--icon" in words:
        base.CONFIG.update(base.load_config())
        base.CONFIG["stremio_icon"] = words[words.index("--icon") + 1] == "on"
        base.save_config()
        if base.CONFIG["stremio_icon"]:
            shortcuts.change(update.program())
    if "--uninstall" in words or "--icon" in words and not base.CONFIG["stremio_icon"]:
        shortcuts.put_back(update.program())
    return any(w in words for w in ("--quit", "--uninstall", "--icon"))


def main():
    """Start, or show what is already open."""
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore", DeprecationWarning)  # pyatv renamed its volume buttons, the old ones do not wait for a reply
    if "--console" in sys.argv:
        return console.follow(int(sys.argv[sys.argv.index("--console") + 1]))
    if update.installed() and for_installer(sys.argv):
        return
    port, says = choose_port()
    if port is None:
        return message("Other programs on this PC use the ports that this app needs (8787 to 8791). Close them and try again.")
    base.PORT = port
    if says is not None:
        # This program was just opened by someone, so only this one may put a window in front.
        if says.get("show") == "stremio":
            stremio.show()
        elif says.get("show") != "":
            show_window() or open_window()
        return
    if update.program():
        update.tidy()
        if "--updated" in sys.argv:
            refresh_icon()
    try:
        asyncio.run(serve())
    except Exception as e:
        message(f"Stremio to Apple TV had to stop: {describe(e)}")
    os._exit(0)  # don't wait for the keyboard thread


if __name__ == "__main__":
    main()
