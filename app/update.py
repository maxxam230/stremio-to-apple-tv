"""Updates: looks on the app's own GitHub page for a newer version when the app opens, and every hour after that.

Nothing is downloaded before the user says yes. The file is only used when its size and SHA-256 are
the ones that GitHub lists for it. There are two kinds of this app. The single .exe puts the new one in its place, and
keeps the version before next to it as "... (previous).exe". The installed one is a folder, because that starts faster. It
runs the new installer, which asks nothing then.
"""
import asyncio
import hashlib
import os
import re
import ssl
import shutil
import subprocess
import sys
import tempfile
import time
from asyncio import sleep
from pathlib import Path

import aiohttp

import base
from base import log
from version import REPO, VERSION

LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
FILE = "Stremio-to-Apple-TV.exe"
SETUP = "Stremio-to-Apple-TV-Setup.exe"
FOLDER = "stremio-to-apple-tv-setup-"  # where an installer is downloaded to, in the folder for temporary files
QUIET = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1")
PREVIOUS = " (previous)"
MAX_SIZE = 200 * 1024 * 1024


def number(text):
    """A version as numbers, so that they can be compared."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(map(int, m.groups())) if m else None


def genuine_host(url):
    """Whether this address is GitHub's."""
    host = url.host or ""
    return url.scheme == "https" and (host == "github.com" or host.endswith(".githubusercontent.com"))


def tls():
    """The certificates to check GitHub with."""
    context = ssl.create_default_context()
    try:
        import certifi
        context.load_verify_locations(certifi.where())  # Windows only knows the certificates it used before
    except (ImportError, OSError):
        pass
    return context


def read_release(release, file=FILE, same=False):
    """The newer version that GitHub describes, or None. Or this same version, to install it."""
    new, mine = number(release.get("tag_name")), number(VERSION)
    if new is None or new < mine or (new == mine) != same or release.get("draft") or release.get("prerelease"):
        return None
    version = ".".join(map(str, new))
    for asset in release.get("assets", []):
        digest = re.fullmatch(r"sha256:([0-9a-f]{64})", asset.get("digest") or "")
        link, size = asset.get("browser_download_url", ""), asset.get("size", 0)
        if asset.get("name") == file and digest and link == f"{DOWNLOADS}{release['tag_name']}/{file}" and 0 < size <= MAX_SIZE:
            return {"version": version, "notes": (release.get("body") or "").replace("\r", "").strip()[:1500], "link": link, "size": size, "sha256": digest[1]}
    return None


async def check(session):
    """Ask GitHub for the newest release."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "stremio-to-apple-tv"}
    async with session.get(LATEST, headers=headers, ssl=tls(), timeout=aiohttp.ClientTimeout(total=15)) as r:
        if r.status == 404:  # nothing published yet
            return {}
        r.raise_for_status()
        return await r.json()


def places(program):
    """The program itself, the version before, and where a new one is downloaded to. All in one folder."""
    stem = program.stem.removesuffix(PREVIOUS)
    return program.with_name(stem + ".exe"), program.with_name(stem + PREVIOUS + ".exe"), program.with_name(stem + ".download")


async def download(session, release, to, progress=lambda part: None):
    """Download the file and make sure it is the one that GitHub lists."""
    done, digest = 0, hashlib.sha256()
    try:
        with open(to, "wb") as f:
            timeout = aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=30)
            async with session.get(release["link"], headers={"User-Agent": "stremio-to-apple-tv"}, ssl=tls(), timeout=timeout) as r:
                r.raise_for_status()
                if not all(genuine_host(step.url) for step in (*r.history, r)):
                    raise RuntimeError("the download did not come from GitHub")
                async for block in r.content.iter_chunked(256 * 1024):
                    done += len(block)
                    if done > release["size"]:
                        break
                    digest.update(block)
                    f.write(block)
                    progress(done / release["size"])
        if done != release["size"] or digest.hexdigest() != release["sha256"]:
            raise RuntimeError("the download is damaged or not genuine, so it was thrown away")
    except BaseException:
        Path(to).unlink(missing_ok=True)
        raise


def swap(program):
    """Put the downloaded file in place. Windows lets a running program be renamed, not overwritten."""
    main, previous, new = places(program)
    if program == previous:  # the user went back to it, so keep it
        os.replace(new, main)
        return main
    os.replace(program, previous)
    try:
        os.replace(new, main)
    except OSError:
        os.replace(previous, program)
        raise
    return main


def restart(program, *words, sha256=""):
    """Start this version of the program, or its installer. An installer is checked once more, right before it starts."""
    if sha256 and hashlib.sha256(Path(program).read_bytes()).hexdigest() != sha256:
        raise RuntimeError("the installer was changed after it was downloaded")
    # The setting tells PyInstaller that this is a new start, not a part of the running program.
    try:
        subprocess.Popen([str(program), *(words if sha256 else ["--updated"])], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}, close_fds=True)
    except OSError as e:
        raise RuntimeError(f"Windows did not start it ({base.describe(e)})")


def program():
    """The .exe that runs now, or None when it runs from the code."""
    return Path(sys.executable) if getattr(sys, "frozen", False) else None


def installed():
    """Whether this is the installed app. That one has its files in a folder next to it."""
    return program() is not None and Path(getattr(sys, "_MEIPASS", "")) == program().parent / "_internal"


def tidy():
    """Throw away what an earlier update left."""
    if program() and not installed():
        places(program())[2].unlink(missing_ok=True)
    for old in Path(tempfile.gettempdir()).glob(FOLDER + "*"):
        shutil.rmtree(old, ignore_errors=True)  # an installer that is still busy stays for the next time


def reason(e):
    """Why GitHub could not be reached, in plain words."""
    if isinstance(e, aiohttp.ClientResponseError):
        return "it gets too many questions now, try again in an hour" if e.status in (403, 429) else "it has a problem"
    if isinstance(e, asyncio.TimeoutError):
        return "it takes too long"
    if isinstance(e, (aiohttp.ClientConnectionError, OSError)):
        return "is there internet?"
    return "it gave a strange answer"


class Updates:
    """Looks for a newer version and installs it."""

    def __init__(self, session, is_playing, stop_video, start):
        self.session, self.is_playing, self.stop_video, self.start = session, is_playing, stop_video, start
        self.newer = None  # the newer version, as read_release gives it
        self.setup = None  # the installer of this version, when this is the single .exe
        self.reached, self.reached_at = None, ""  # whether GitHub answered the last time, and when that was
        self.progress = None  # how much of it is downloaded, from 0 to 1

    def status(self):
        n, old = self.newer, base.CONFIG.get("old_exe")
        return {"version": VERSION, "setup": self.setup and {"asked": bool(base.CONFIG.get("setup_asked"))},
                "old": old if old and installed() and Path(old).exists() else None, "updating": self.progress,
                "update": n and {"version": n["version"], "notes": n["notes"], "ignored": base.CONFIG.get("ignored_update") == n["version"]}}

    def waiting(self):
        """Whether there is a newer version that nobody said no to."""
        return bool(self.newer) and base.CONFIG.get("ignored_update") != self.newer["version"]

    async def look(self):
        """Look now. Always gives an answer in words."""
        try:
            release = await check(self.session)
            self.newer = read_release(release, SETUP if installed() else FILE)
            self.setup = read_release(release, SETUP, same=True) if program() and not installed() else None
            text = f"Version {self.newer['version']} is ready" if self.newer else "You have the newest version"
        except Exception as e:
            text = f"Could not reach GitHub: {reason(e)}"
        self.reached, self.reached_at = not text.startswith("Could not"), time.strftime("%H:%M")
        log(f"version {VERSION}.", text)
        return {"text": text}

    async def watch(self):
        """At the start, soon again if that fails, and every hour. GitHub allows 60 questions an hour."""
        soon = [60, 300, 900]
        while True:
            failed = (await self.look())["text"].startswith("Could not")
            soon = soon if failed else []
            await sleep(soon.pop(0) if soon else 3600)

    async def ignore(self):
        """Don't ask again about this version."""
        if self.newer:
            base.CONFIG["ignored_update"] = self.newer["version"]
            base.save_config()

    async def no_setup(self):
        """Don't ask again whether to install it."""
        base.CONFIG["setup_asked"] = True
        base.save_config()

    async def install(self, stop=False, setup=False):
        """Download the newer version, put it in place of this one and start it. Or install this version as a normal program."""
        exe, wanted = program(), self.setup if setup else self.newer
        if wanted is None or self.progress is not None:
            return
        if exe is None:
            raise RuntimeError("only the .exe can update itself")
        if self.is_playing() and not stop:
            raise RuntimeError("Stop the video first")
        self.progress = 0

        def progress(part):
            self.progress = round(part, 2)
        try:
            if self.is_playing():
                await self.stop_video()
            with_setup = setup or installed()
            to = Path(tempfile.mkdtemp(prefix=FOLDER)) / SETUP if with_setup else places(exe)[2]
            await download(self.session, wanted, to, progress)
            if self.is_playing():
                raise RuntimeError("Stop the video first, then try again")
            if setup:
                base.CONFIG["old_exe"] = str(exe)  # the installed app says that this one can go
                await self.no_setup()
            if with_setup:
                log("starting the installer of", wanted["version"])
                return await self.start(to, *(() if setup else QUIET), sha256=wanted["sha256"])
            new = swap(exe)
            log(f"updated to {wanted['version']}, starting it")
            await self.start(new)
        except PermissionError:
            self.progress = None
            raise RuntimeError("Windows does not let the app change its own folder. Move the app to another folder, such as Documents")
        except BaseException:
            self.progress = None
            raise
