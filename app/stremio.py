"""Stremio as a program on this PC: where it is, whether it runs, and opening it so that it can be linked."""
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import psutil

import base
import desktop

SERVER = "http://127.0.0.1:11470"  # Stremio's own server, which runs next to it
APP_NAMES = ("stremio-shell-ng.exe", "stremio.exe")


def running():
    """Stremio's own processes, without its server."""
    # process_iter remembers the processes it saw before, which makes looking again cheap.
    return [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() in APP_NAMES]


def updating():
    """Whether Stremio's own installer is busy. It closes Stremio and opens it again."""
    names = ((p.info["name"] or "").lower() for p in psutil.process_iter(["name"]))
    return any(n.startswith("stremio") and "apple" not in n and ("setup" in n or "install" in n) for n in names)


def installed():
    """Where Stremio is installed, or None."""
    test = os.environ.get("STREMIO_EXE")
    if test:
        return Path(test)
    for process in running():
        try:
            return Path(process.exe())
        except (psutil.Error, OSError):
            continue
    places = []
    if sys.platform == "win32":
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for key in (r"Software\Classes\stremio\shell\open\command", r"Software\Classes\Stremio5.stremio\shell\open\command"):
                try:
                    command = winreg.QueryValue(root, key)
                except OSError:
                    continue
                m = re.match(r'"([^"]+\.exe)"|(\S+\.exe)', command, re.I)
                if m:
                    places.append(Path(m[1] or m[2]))
    for place in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        if os.environ.get(place):
            folder = Path(os.environ[place]) / ("Programs" if place == "LOCALAPPDATA" else "") / "Stremio"
            places += [folder / name for name in APP_NAMES]
    if base.CONFIG.get("stremio_exe"):
        places.append(Path(base.CONFIG["stremio_exe"]))  # where its own shortcut said that it is
    return next((p for p in places if p.name.lower() in APP_NAMES and p.exists()), None)


def start(exe, port):
    """Open Stremio with a debugging port that only this PC can reach. Through that port its page can be linked. Without one,
    this only wakes the Stremio that is already open."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
    if port:
        env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = f"--remote-debugging-port={port}"
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)  # Stremio must not load this program's own files
    subprocess.Popen([str(exe)], env=env, cwd=str(Path(exe).parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def show():
    """Bring the Stremio that is open to the front. Returns whether there was one."""
    ours = {p.pid for p in running()}
    if not ours:
        return False
    if not desktop.bring_to_front(lambda title, process: process in ours and title == "Stremio"):
        start(installed(), None)  # it is hidden next to the clock, and a second start shows it
    return True


def restart(exe, port):
    """Open Stremio with this debugging port. One that is already open has to close first. Takes seconds."""
    old = running()
    for process in old:
        try:
            process.terminate()
        except (psutil.Error, OSError):
            pass
    psutil.wait_procs(old, timeout=5)
    if old:
        time.sleep(1.5)  # its server stops too
    start(exe, port)


def free_port():
    """A port that no program uses, different every time."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
