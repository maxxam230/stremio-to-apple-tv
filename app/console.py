"""A console that follows the log, for whoever looks for a problem. It is a program of its own, so that closing it doesn't
stop the app. It only reads, and gets nothing that isn't in "Copy text" too."""
import http.client
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import psutil

import base

TITLE = "Stremio to Apple TV: log"  # our own window is found by how its title ends, so this one has to end differently


def new_lines(status, seen):
    """The lines that weren't printed yet."""
    count = status["logged"] - seen
    return status["log"][-count:] if count > 0 else []


class Console:
    """Opens and closes the console."""

    def __init__(self):
        self.process = None

    def start(self):
        if sys.platform != "win32" or self.process and self.process.poll() is None:
            return
        program = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(Path(__file__).with_name("main.py"))]
        self.process = subprocess.Popen([*program, "--console", str(base.PORT)], creationflags=subprocess.CREATE_NEW_CONSOLE)

    def stop(self):
        if self.process and self.process.poll() is None:
            for process in [*psutil.Process(self.process.pid).children(), self.process]:  # the single .exe is two of them
                process.terminate()
        self.process = None


def follow(port):
    """Runs in the console itself, until the app stops."""
    import ctypes
    ctypes.windll.kernel32.AllocConsole()  # the .exe has none of its own
    ctypes.windll.kernel32.SetConsoleTitleW(TITLE)
    out = open("CONOUT$", "w", encoding="utf-8", errors="replace")
    ask, seen, missed = urllib.request.build_opener(urllib.request.ProxyHandler({})), 0, 0
    while missed < 5:
        try:
            with ask.open(f"http://127.0.0.1:{port}/status", timeout=3) as r:
                status = json.load(r)
            for line in new_lines(status, seen):
                print(line, file=out, flush=True)
            seen, missed = status["logged"], 0
        except (OSError, ValueError, KeyError, http.client.HTTPException):
            missed += 1
        time.sleep(0.5)
    print("The app has stopped. This closes by itself in a minute.", file=out, flush=True)
    time.sleep(60)
