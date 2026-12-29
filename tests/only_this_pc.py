"""Keeps the tests on this PC: they can never reach a real Apple TV or change the real settings.

Import this before anything from app/. Whatever tries to leave this PC gets NotAllowed.
"""
import asyncio
import ipaddress
import os
import sys
import tempfile
from pathlib import Path

folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["CONFIG"] = str(Path(folder.name) / "settings.json")  # the real one knows the paired Apple TVs
sys.path.insert(0, str(Path(__file__).parent.parent / "app"))

import pyatv  # noqa: E402
import zeroconf.asyncio  # noqa: E402


class NotAllowed(Exception):
    """Not an OSError, because the app takes those for a TV that is switched off."""


def check(address):
    if isinstance(address, tuple) and address[0] != "localhost" and not ipaddress.ip_address(address[0]).is_loopback:
        raise NotAllowed("The tests may only connect to this PC")


def refuse(*_args, **_kwargs):
    raise NotAllowed("The tests may not look for Apple TVs")


def checked(original, place):
    """The same method, but the address at this place in its arguments has to be on this PC."""
    def method(*args, **kwargs):
        check(kwargs.get("addr", args[place] if len(args) > place else None))
        return original(*args, **kwargs)
    return method


pyatv.scan = pyatv.connect = pyatv.pair = refuse
zeroconf.asyncio.AsyncZeroconf = refuse
sys.addaudithook(lambda event, args: check(args[1]) if event in ("socket.connect", "socket.sendto") else None)
if sys.platform == "win32":  # asyncio has its own way to connect on Windows, which the line above doesn't see
    proactor = asyncio.IocpProactor
    proactor.connect = checked(proactor.connect, 2)
    proactor.sendto = checked(proactor.sendto, 4)
