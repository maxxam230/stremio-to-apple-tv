"""Stremio's own shortcuts. When the owner wants that, they open this app, which opens Stremio. Name and picture stay the same.

Only shortcuts of this user that point to Stremio's own program are changed. What they were is kept in the settings, so that
they can be put back exactly.
"""
import base64
import contextlib
import ctypes
import os
import uuid
from ctypes import wintypes
from pathlib import Path

import base
import stremio

SHELL_LINK, I_SHELL_LINK, I_PERSIST_FILE = (uuid.UUID(u).bytes_le for u in (
    "00021401-0000-0000-c000-000000000046", "000214f9-0000-0000-c000-000000000046", "0000010b-0000-0000-c000-000000000046"))


def call(thing, number, *args):
    """Call this method of a Windows object. Each has its own number."""
    table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *(type(a) for a in args))(table[number])(thing, *args)


class Link:
    """One shortcut that is open."""

    def __init__(self, link, file, path):
        self.link, self.file, self.path = link, file, path

    def ask(self, number, *more):
        text = ctypes.create_unicode_buffer(1024)
        call(self.link, number, ctypes.cast(text, wintypes.LPWSTR), ctypes.c_int(1024), *more)
        return Path(os.path.expandvars(text.value)) if text.value else None

    @property
    def target(self):
        return self.ask(3, ctypes.c_void_p(), wintypes.DWORD(0))

    @target.setter
    def target(self, program):
        call(self.link, 20, wintypes.LPCWSTR(str(program)))

    @property
    def icon(self):
        return self.ask(16, ctypes.pointer(ctypes.c_int()))

    @icon.setter
    def icon(self, program):
        call(self.link, 17, wintypes.LPCWSTR(str(program)), ctypes.c_int(0))

    def save(self):
        call(self.file, 6, wintypes.LPCWSTR(str(self.path)), wintypes.BOOL(True))


@contextlib.contextmanager
def opened(path, new=False):
    """A shortcut, to read or change it."""
    ole, link, file = ctypes.OleDLL("ole32"), ctypes.c_void_p(), ctypes.c_void_p()
    ole.CoInitializeEx(None, 2)
    try:
        ole.CoCreateInstance(SHELL_LINK, None, 1, I_SHELL_LINK, ctypes.byref(link))
        call(link, 0, ctypes.c_char_p(I_PERSIST_FILE), ctypes.pointer(file))
        if not new:
            call(file, 5, wintypes.LPCWSTR(str(path)), wintypes.DWORD(0))
        yield Link(link, file, path)
    finally:
        for thing in (file, link):
            if thing:
                call(thing, 2)
        ole.CoUninitialize()


def folder(number):
    """One of this user's own folders. The desktop can be somewhere else, for example in OneDrive."""
    path = ctypes.create_unicode_buffer(260)
    ctypes.OleDLL("shell32").SHGetFolderPathW(None, number, None, 0, path)
    return Path(path.value)


def folders():
    return [folder(2), folder(16)]  # the Start menu and the desktop


def taskbar():
    return Path(os.environ["APPDATA"]) / "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar"


def is_stremio(program):
    return program is not None and program.name.lower() in stremio.APP_NAMES


def all_in(places):
    """The shortcuts in these folders that have to do with Stremio: (path, target, picture)."""
    for place in places:
        for path in place.rglob("*.lnk") if place != folder(16) else place.glob("*.lnk"):
            try:
                content = path.read_bytes().lower()  # most are of other programs, and this is much faster than opening them
                if b"stremio" in content or "stremio".encode("utf-16-le") in content:
                    with opened(path) as link:
                        yield path, link.target, link.icon
            except OSError:
                continue  # damaged, or busy


def pinned():
    """Whether Stremio is pinned to the taskbar. Windows guards those, so they are left alone."""
    return any(is_stremio(target) for _, target, _ in all_in([taskbar()]))


def each(places, work):
    """Do this with every shortcut that has to do with Stremio. One that is busy doesn't stop the rest."""
    for path, target, icon in list(all_in(places)):
        try:
            work(path, target, icon)
        except OSError as e:
            base.log("could not change a shortcut of Stremio:", base.describe(e))


def change(program):
    """Let Stremio's shortcuts open this program. Also after an update of Stremio, which makes them new."""
    def one(path, target, _icon):
        if not is_stremio(target):
            return
        base.CONFIG["shortcuts"] = {**base.CONFIG.get("shortcuts", {}), str(path): base64.b64encode(path.read_bytes()).decode()}
        base.CONFIG["stremio_exe"] = str(target)
        base.save_config()  # first, so that it can always be put back
        with opened(path) as link:
            if link.icon is None:
                link.icon = target
            link.target = program
            link.save()
    each(folders(), one)


def put_back(program):
    """Let them open Stremio again. Also one on the taskbar, which was pinned there while it opened this program."""
    known = base.CONFIG.pop("shortcuts", {})

    def one(path, target, icon):
        old = known.get(str(path))
        if target != program or not (old or is_stremio(icon)):
            return  # it was changed by someone else, or it is the app's own
        if old:
            path.write_bytes(base64.b64decode(old))
        with opened(path) as link:
            was = link.target if old else icon
            if not was.exists():
                was = stremio.installed() or was  # Stremio moved in the meantime
            if link.target != was:
                link.target = was
                link.save()
    each([*folders(), taskbar()], one)
    base.save_config()
