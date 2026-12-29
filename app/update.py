"""Updates: looks on the app's own GitHub page for a newer version when the app opens.

Nothing is downloaded before the user says yes. The file is only used when its size and SHA-256 are
the ones that GitHub lists for it. The version before stays next to it as "... (previous).exe".
"""
import hashlib
import os
import re
import ssl
import subprocess
import sys
from pathlib import Path

import aiohttp

from version import REPO, VERSION

LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
FILE = "Stremio-to-Apple-TV.exe"
PREVIOUS = " (previous)"
MAX_SIZE = 200 * 1024 * 1024


def number(text):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(map(int, m.groups())) if m else None


def genuine_host(url):
    host = url.host or ""
    return url.scheme == "https" and (host == "github.com" or host.endswith(".githubusercontent.com"))


def tls():
    context = ssl.create_default_context()
    try:
        import certifi
        context.load_verify_locations(certifi.where())  # Windows only knows the certificates it used before
    except (ImportError, OSError):
        pass
    return context


def read_release(release):
    """The newer version that GitHub describes, or None."""
    new = number(release.get("tag_name"))
    if new is None or new <= number(VERSION) or release.get("draft") or release.get("prerelease"):
        return None
    version = ".".join(map(str, new))
    for asset in release.get("assets", []):
        digest = re.fullmatch(r"sha256:([0-9a-f]{64})", asset.get("digest") or "")
        link, size = asset.get("browser_download_url", ""), asset.get("size", 0)
        if asset.get("name") == FILE and digest and link == f"{DOWNLOADS}{release['tag_name']}/{FILE}" and 0 < size <= MAX_SIZE:
            return {"version": version, "notes": (release.get("body") or "").replace("\r", "").strip()[:1500], "link": link, "size": size, "sha256": digest[1]}
    return None


async def check(session):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "stremio-to-apple-tv"}
    async with session.get(LATEST, headers=headers, ssl=tls(), timeout=aiohttp.ClientTimeout(total=15)) as r:
        if r.status == 404:  # nothing published yet
            return None
        r.raise_for_status()
        return read_release(await r.json())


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


def restart(program):
    # The first setting tells PyInstaller that this is a new start, not a part of the running program.
    subprocess.Popen([str(program), "--updated"], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}, close_fds=True)


def program():
    return Path(sys.executable) if getattr(sys, "frozen", False) else None
