"""Sends a video to the TV through this PC, and loads the next part in advance.

The TV asks for the video again at every skip. Without this, each of those requests went back to the add-on
and the debrid service. Now the PC remembers where the video really is, and mostly has that part already.
"""
import asyncio
import re
import string
import time
from collections import OrderedDict, deque
from urllib.parse import quote, urlsplit

import aiohttp
from aiohttp import web
from yarl import URL

import base

BLOCK = 256 * 1024
AHEAD = 256  # blocks to load in advance: 64 MB
KEEP = 768  # blocks to remember: 192 MB
START = 4  # blocks at the beginning that are always kept
CONTROL = 0x20  # a Matroska track type that players skip


class Refused(Exception):
    """The server behind a link doesn't give the video."""


def new_session():
    """For everything this app asks for. A link that another one leads to has to stay as it is too."""
    return aiohttp.ClientSession(requote_redirect_url=False)


def fetch(session, link, timeout, method="GET", headers=None):
    """Ask for a link of an add-on, the way Stremio's own player (mpv) does. aiohttp would tidy the link up and say that
    it is Python, and some servers refuse that. Only what can't be in a request at all is changed, such as a space."""
    exact = URL(quote(link, safe=string.punctuation), encoded=True)
    return session.request(method, exact, headers={"User-Agent": "libmpv", **(headers or {})}, timeout=timeout)


async def read_all(r, limit):
    """What a server sends, or None when that is more than so many bytes."""
    data = b""
    async for part in r.content.iter_chunked(65536):
        data += part
        if len(data) > limit:
            return None
    return data


class Source:
    """One video from the internet. Remembers where it really is, loads ahead, and sends it to the TV."""

    RETRY = 1, 3  # seconds before asking again when a server refuses, because that can pass

    def __init__(self, session, link, log=lambda *_: None):
        self.session, self.link, self.log = session, link, log
        self.direct = link  # where the link leads, so that the add-on isn't asked again at every skip
        self.refused = False  # whether the server still said no after trying again
        self.size = 0
        self.type = "video/x-matroska"
        self.plain = None  # True if the server can't start halfway a file
        self.blocks = OrderedDict()
        self.news = asyncio.Event()
        self.opening = asyncio.Lock()
        self.jobs = set()
        self.at = 0  # the byte that was sent last
        self.patches = {}  # byte position -> value
        self.audio = None  # what audio_tracks found
        self.stamp = time.monotonic()
        self.sent = deque()  # how much went out lately, as (when, bytes)

    # -- from the internet -------------------------------------------------------
    def request(self, start, end=""):
        return fetch(self.session, self.direct, headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"},
                     timeout=aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=30))

    def refuses(self, r):
        """Whether this answer is a no. The log tells who said it, without the link."""
        if r.status < 400:
            return False
        where = "this PC" if urlsplit(str(r.url)).hostname in ("127.0.0.1", "localhost") else "a server on the internet"
        self.log(f"the video was refused: {r.status} from {where},", "after being sent on" if r.history else "the first one that was asked")
        return True

    async def open(self):
        """Ask for the video for the first time, and find out where it really is. Raises Refused when the server keeps saying no."""
        async with self.opening:
            if self.plain is not None:
                return
            for wait in (*self.RETRY, None):
                if self.refused:
                    raise Refused("The server refused the video")
                async with self.request(0, START * BLOCK - 1) as r:
                    if not self.refuses(r):
                        return await self.begin(r)
                    self.refused = wait is None or not (r.status in (403, 429) or r.status >= 500)
                if not self.refused:
                    await asyncio.sleep(wait)
            raise Refused("The server refused the video")

    async def begin(self, r):
        """Keep the first part, and what the answer says about the whole."""
        total = re.match(r"bytes 0-\d+/(\d+)", r.headers.get("Content-Range", ""))
        if r.status != 206 or not total:
            self.plain = True
            return
        self.type = r.headers.get("Content-Type", self.type)
        if r.history:
            self.direct = str(r.url)
        data = await r.read()
        self.size = int(total[1])
        for i in range(0, len(data), BLOCK):
            part = data[i:i + BLOCK]
            if len(part) == self.length(i // BLOCK):
                self.store(i // BLOCK, part)
        self.plain = False

    def length(self, i):
        return min(BLOCK, self.size - i * BLOCK)

    def store(self, i, data):
        self.blocks[i] = data
        while len(self.blocks) > KEEP:
            self.blocks.pop(next(n for n in self.blocks if n >= START))
        self.news.set()
        self.news = asyncio.Event()

    async def fill(self, reader):
        """Load the blocks that this reader needs next, and those after them."""
        last, i, failed = (self.size - 1) // BLOCK, reader["at"], 0
        while i <= last:
            i = max(i, reader["at"])
            if i in self.blocks:
                self.blocks.move_to_end(i)
                i += 1
                continue
            if i > reader["at"] + AHEAD:
                await reader["moved"].wait()
                reader["moved"].clear()
                continue
            try:
                async with self.request(i * BLOCK) as r:
                    if r.status != 206:
                        if self.direct != self.link:
                            self.direct = self.link  # the direct link has expired
                            continue
                        raise RuntimeError(f"the video's server answered {r.status}")
                    if r.history:
                        self.direct = str(r.url)
                    while i <= last and i not in self.blocks:
                        self.store(i, await r.content.readexactly(self.length(i)))
                        failed = 0
                        i += 1
                        while i > reader["at"] + AHEAD:
                            await reader["moved"].wait()
                            reader["moved"].clear()
                        if i < reader["at"]:
                            break
            except (aiohttp.ClientError, asyncio.TimeoutError, asyncio.IncompleteReadError, OSError, RuntimeError) as e:
                failed += 1
                if failed >= 5:
                    self.log("the video's server stopped answering:", base.describe(e))
                    raise
                await asyncio.sleep(0.4 * failed)

    # -- to the TV ---------------------------------------------------------------
    async def read(self, start, end):
        """The bytes from start up to and including end."""
        reader = {"at": start // BLOCK, "moved": asyncio.Event()}
        job = asyncio.create_task(self.fill(reader))
        self.jobs.add(job)
        try:
            while start <= end:
                i = start // BLOCK
                if i != reader["at"]:
                    reader["at"] = i
                    reader["moved"].set()
                while i not in self.blocks:
                    if job.done():
                        self.jobs.discard(job)
                        job.result()  # raises what went wrong
                        job = asyncio.create_task(self.fill(reader))
                        self.jobs.add(job)
                    news = self.news
                    try:
                        await asyncio.wait_for(news.wait(), 1)
                    except asyncio.TimeoutError:
                        pass
                block = self.blocks[i]
                part = block[start - i * BLOCK:end + 1 - i * BLOCK]
                hits = [p for p in self.patches if start <= p < start + len(part)]
                if hits:
                    part = bytearray(part)
                    for p in hits:
                        part[p - start] = self.patches[p]
                yield bytes(part)
                start += len(part)
        finally:
            job.cancel()
            self.jobs.discard(job)

    async def bytes(self, start, count):
        out = bytearray()
        reader = self.read(start, min(start + count, self.size) - 1)
        try:
            async for part in reader:
                out += part
        finally:
            await reader.aclose()
        return bytes(out)

    async def send(self, request):
        """Answer the TV."""
        await self.open()
        if self.plain:
            return await relay(self.session, self.link, request)
        start, end, status = 0, self.size - 1, 200
        wanted = re.match(r"bytes=(\d*)-(\d*)$", request.headers.get("Range", ""))
        if wanted and (wanted[1] or wanted[2]):
            status = 206
            if wanted[1]:
                start, end = int(wanted[1]), min(int(wanted[2]) if wanted[2] else end, end)
            else:
                start = max(0, self.size - int(wanted[2]))
        if start > end:
            return web.Response(status=416, headers={"Content-Range": f"bytes */{self.size}"})
        headers = {"Content-Type": self.type, "Accept-Ranges": "bytes", "Content-Length": str(end - start + 1)}
        if status == 206:
            headers["Content-Range"] = f"bytes {start}-{end}/{self.size}"
        out = web.StreamResponse(status=status, headers=headers)
        await out.prepare(request)
        if request.method == "HEAD":
            return out
        reader, at = self.read(start, end), start
        try:
            async for part in reader:
                await out.write(part)
                at += len(part)
                self.at, self.stamp = at, time.monotonic()
                self.count(len(part))
        except (ConnectionError, asyncio.CancelledError):
            pass  # the TV skipped or stopped
        finally:
            await reader.aclose()
        return out

    WINDOW = 10  # seconds that the speed is taken over, because a player asks for a lot at once and then waits

    def count(self, size):
        now = time.monotonic()
        if self.sent and now - self.sent[-1][0] < 0.5:
            self.sent[-1][1] += size  # so that the list stays short
        else:
            self.sent.append([now, size])
        while now - self.sent[0][0] > self.WINDOW:
            self.sent.popleft()

    def rate(self):
        """How many bytes a second went out lately."""
        now = time.monotonic()
        return sum(size for when, size in self.sent if now - when <= self.WINDOW) / self.WINDOW

    def loaded(self):
        """How far the video is loaded without a gap, as a part of the whole file."""
        if not self.size:
            return 0
        i = self.at // BLOCK
        while i in self.blocks:
            i += 1
        return min(1, max(self.at, i * BLOCK) / self.size)

    def close(self):
        """Stop loading and give the memory back, except for the beginning."""
        self.refused = False  # next time, ask again
        for job in self.jobs:
            job.cancel()
        for i in [i for i in self.blocks if i >= START]:  # the beginning is small, and needed to start again
            del self.blocks[i]

    # -- another audio track -------------------------------------------------------
    async def only_audio(self, wanted):
        """Let the TV see just one audio track (1 is the first) by changing the type of the others in the header of an
        .mkv or .mp4. Everything keeps its place, so skipping works as usual. Returns False if this file can't do it."""
        self.patches = {}
        found = await self.audio_tracks()
        if not 1 <= wanted <= len(found):
            return False
        self.patches = {p: value for n, (hide, show, _) in enumerate(found, 1) for p, value in (show if n == wanted else hide).items()}
        return True

    async def prefers_other_audio(self):
        """Whether the file marks another audio track than the first one as its usual one."""
        usual = [default for *_, default in await self.audio_tracks()]
        return bool(usual) and not usual[0] and any(usual)

    async def audio_tracks(self):
        """For each audio track: which bytes to change to hide it or to show it, and whether it is marked as the usual one."""
        if self.audio is None:
            await self.open()
            if self.plain:
                return []
            head = await self.bytes(0, 8)
            self.audio = await self.mkv_audio() if head[:4] == b"\x1a\x45\xdf\xa3" else await self.mp4_audio() if head[4:] == b"ftyp" else []
        return self.audio

    async def mp4_audio(self):
        """The audio tracks in an .mp4."""
        at = 0
        while at + 8 <= self.size:
            head = await self.bytes(at, 16)
            size, skip = int.from_bytes(head[:4], "big"), 8
            if size == 1:
                size, skip = int.from_bytes(head[8:16], "big"), 16
            if size < skip:
                return []
            if head[4:8] == b"moov":
                break
            at += size
        else:
            return []
        if size > 64 * 1024 * 1024:
            return []
        data, found = await self.bytes(at + skip, size - skip), []
        for kind, start, end in boxes(data, 0, len(data)):
            if kind != b"trak":
                continue
            parts = {k: (s, e) for k, s, e in boxes(data, start, end)}
            inside = {k: (s, e) for k, s, e in boxes(data, *parts.get(b"mdia", (0, 0)))}
            handler = inside.get(b"hdlr", (0, 0))[0]
            if handler and data[handler + 8:handler + 12] == b"soun":
                header = parts.get(b"tkhd", (0, 0))[0]
                on = data[header + 3] if header else 1  # VLC leaves out a track that is switched off here
                show = {} if on & 1 else {at + skip + header + 3: on | 1}
                place = at + skip + start - 4  # the word "trak". Players skip parts that are called "free".
                found.append(({place + n: value for n, value in enumerate(b"free")}, show, bool(on & 1)))
        return found

    async def mkv_audio(self):
        """The audio tracks in an .mkv."""
        tracks = await self.find_tracks()
        if not tracks or not tracks[1]:
            return []
        start, data = tracks
        found = []
        for kind, at, size in elements(data):
            if kind != 0xAE:
                continue
            parts = {k: (at + p, n) for k, p, n in elements(data[at:at + size])}
            place, length = parts.get(0x83, (0, 0))
            if length == 1 and data[place] == 2:
                flag, length = parts.get(0x88, (0, 0))
                found.append(({start + place: CONTROL}, {}, bool(data[flag]) if length == 1 else True))
        return found

    async def find_tracks(self):
        """Where the list of tracks begins in an .mkv."""
        at = 0
        while at < min(self.size, 16 * 1024 * 1024):
            head = await self.bytes(at, 12)
            kind, skip, size = element(head)
            if kind in (0x1A45DFA3, 0x18538067):
                at += skip + (size if kind == 0x1A45DFA3 else 0)  # go into the segment
            elif kind == 0x1654AE6B:
                return at + skip, await self.bytes(at + skip, size) if size < 4 * 1024 * 1024 else None
            elif kind == 0x1F43B675 or size is None:
                return None
            else:
                at += skip + size
        return None


def boxes(data, at, end):
    """The parts of an .mp4: name, and where the contents begin and end."""
    while at + 8 <= end:
        size, skip = int.from_bytes(data[at:at + 4], "big"), 8
        if size == 1:
            size, skip = int.from_bytes(data[at + 8:at + 16], "big"), 16
        elif size == 0:
            size = end - at
        if size < skip or at + size > end:
            return
        yield data[at + 4:at + 8], at + skip, at + size
        at += size


def element(data):
    """The id, header length and size of the Matroska element that begins here."""
    n = 9 - data[0].bit_length()
    kind = int.from_bytes(data[:n], "big")
    m = 9 - data[n].bit_length()
    size = int.from_bytes(data[n:n + m], "big") & ((1 << (7 * m)) - 1)
    return kind, n + m, None if size == (1 << (7 * m)) - 1 else size


def elements(data):
    """The parts of a Matroska file, one after another."""
    at = 0
    while at + 2 <= len(data):
        if not data[at]:
            return
        kind, skip, size = element(data[at:at + 12])
        if size is None:
            return
        yield kind, at + skip, size
        at += skip + size


async def relay(session, link, request):
    """Pass a video on as it comes, for links that can't start halfway."""
    headers = {"Accept-Encoding": "identity"}
    if "Range" in request.headers:
        headers["Range"] = request.headers["Range"]
    async with fetch(session, link, aiohttp.ClientTimeout(total=None, sock_connect=15), request.method, headers) as r:
        keep = {h: r.headers[h] for h in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges") if h in r.headers}
        out = web.StreamResponse(status=r.status, headers=keep)
        await out.prepare(request)
        if request.method != "HEAD":
            try:
                async for chunk in r.content.iter_chunked(BLOCK):
                    await out.write(chunk)
            except ConnectionError:
                pass
        return out
