"""VLC's Remote Playback connection: what VLC plays, and commands for it."""
import asyncio
import json
import time

import aiohttp

import base
from base import clock, log


class Vlc:
    """VLC's Remote Playback connection. Times are in milliseconds."""

    places = {}  # Bonjour name -> (host, port), shared by all Apple TVs
    CLOSING = 1.5  # seconds that VLC needs to close its player. A video sent sooner has sound but no picture.

    def __init__(self, session, remote, tv):
        self.session, self.remote, self.tv = session, remote, tv
        self.ws = None
        self.closed_at = 0.0
        self.connecting = asyncio.Lock()
        self.heard = 0.0  # when VLC last answered. It only answers while it has a video.
        self.sent = {}  # what this PC asked for, and when
        self.aim = self.left = 0
        self.seeker = None
        self.lost = 0.0  # since when the connection is gone during a video
        self.on_change = lambda: None
        self.on_remote = lambda text: None  # something was done with the TV remote
        self.reset()

    def reset(self):
        if self.seeker:
            self.seeker.cancel()
        self.playing = False
        self.active = False
        self.opening = False  # a video was sent, but it hasn't started yet
        self.waiting = False  # VLC is loading
        self.closing = False  # it was told to close the video
        self.settled = 0.0  # until then, old positions may still arrive after a skip
        self.lost = 0.0
        self.title = ""
        self.time = self.duration = 0  # VLC tells the duration a moment after it starts
        self.stamp = 0.0
        self.waiter = asyncio.Event()

    @property
    def connected(self):
        return self.ws is not None and not self.ws.closed

    def status(self):
        if not self.connected:
            return "loading" if self.lost else "off"
        if self.closing:
            return "idle"
        if self.opening or (self.active and self.waiting):
            return "loading"
        if not self.active:
            return "idle"
        return "playing" if self.playing else "paused"

    def candidates(self):
        host = self.remote.host
        ports = [p for h, p in self.places.values() if h == host] + [self.tv.get("port", 80), 80]
        return [(host, p) for p in dict.fromkeys(ports)]

    async def answers(self, host, port):
        try:
            async with self.session.get(f"http://{host}:{port}/", timeout=aiohttp.ClientTimeout(total=2)) as r:
                return "VLC" in await r.text()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, UnicodeDecodeError):
            return False

    async def connect(self, seconds=0.0):
        """Try to connect, for up to the given time. VLC only listens while it is open."""
        end = time.monotonic() + seconds
        while not self.connected:
            async with self.connecting:
                for host, port in self.candidates():
                    if self.connected or not await self.answers(host, port):
                        continue
                    try:
                        self.ws = await self.session.ws_connect(f"ws://{host}:{port}/", timeout=aiohttp.ClientWSTimeout(ws_close=2), max_msg_size=0)
                    except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
                        continue
                    if self.lost:  # go on where it was. If VLC has no video any more, it stays silent.
                        self.lost, self.heard = 0.0, time.monotonic()
                        self.sent.pop("seekTo", None)
                    else:
                        self.reset()
                        self.heard = 0.0
                    self.port = port
                    if self.tv.get("port") != port:
                        self.tv["port"] = port
                        base.save_config()
                    asyncio.create_task(self.listen(self.ws))
                    log(f"{self.tv['name']}: connected to VLC")
            if self.connected:
                break
            if time.monotonic() >= end:
                return False
            await asyncio.sleep(0.4)
        return True

    async def listen(self, ws):
        try:
            async for msg in ws:
                try:
                    self.receive(json.loads(msg.data))
                except (ValueError, TypeError, AttributeError):
                    continue
        finally:
            if self.ws is ws:
                self.drop()

    def drop(self):
        ws, self.ws = self.ws, None
        if self.active and not self.closing:
            # A busy VLC can lose the connection and still go on, so first try to get it back.
            self.mark(self.position())
            self.lost = time.monotonic()
            self.on_change()
            log(f"{self.tv['name']}: lost the connection to VLC, trying again")
        else:
            self.closed()
        if ws is not None and not ws.closed:
            asyncio.create_task(ws.close())

    def closed(self):
        self.lost = 0.0
        self.gone()
        log(f"{self.tv['name']}: VLC was closed")

    def gone(self):
        """VLC has no video any more."""
        if self.active or self.opening:
            self.closed_at = time.monotonic()
        self.playing = self.active = self.opening = self.waiting = False
        self.on_change()

    def asked(self, *kinds, within=2.5):
        """Whether this PC asked for this itself, just now."""
        return any(time.monotonic() - self.sent.get(k, -99) < within for k in kinds)

    def receive(self, m):
        self.heard = time.monotonic()
        kind, media = m.get("type"), m.get("media") or {}
        duration = media.get("duration") or 0
        if duration > 0:
            self.duration = duration
        if media.get("title"):
            self.title = str(media["title"])
        at, before = m.get("currentTime"), (self.active, self.playing, self.waiting, self.opening)
        busy = self.opening or self.closing or not self.active
        if kind in ("play", "playing", "pause", "seekTo") and isinstance(at, (int, float)):
            jump = at - self.position()
            if time.monotonic() > self.settled:
                since = time.monotonic() - self.sent.get("seekTo", -99)
                if since < 15 and abs(at - self.left - since * 1000) < 4000 and abs(self.aim - self.left) > 5000:
                    pass  # VLC is still loading the place to skip to
                else:
                    if abs(jump) > 5000 and not busy and not self.waiting and not (since < 15 and abs(at - self.aim) < 12000):
                        self.on_remote(f"Skipped to {clock(at)} with the TV remote")
                    self.mark(at)
            elif abs(jump) < 3000:
                self.mark(at)
        if kind in ("play", "playing"):
            if kind == "play" and not busy and not self.playing and not self.asked("play", "seekTo"):
                self.on_remote("Resumed with the TV remote")
            if not self.playing:
                self.mark(self.position())
            self.playing = self.active = True
            self.opening = self.waiting = False
            self.waiter.set()
        elif kind == "pause":
            if not busy and self.playing and not self.asked("pause", "seekTo"):
                self.on_remote("Paused with the TV remote")
            self.mark(self.position())
            self.active, self.playing, self.waiting = True, False, False
        elif kind == "ended":
            if not busy and not self.asked("ended", within=5):
                left = self.duration - self.position() if self.duration else 0
                self.on_remote("The video ended" if self.duration and left < 15000 else "Stopped with the TV remote")
            self.closed_at = time.monotonic()
            self.gone()
        elif not kind:  # it has a video, but isn't playing: loading, or paused before this PC connected
            if self.playing:
                self.mark(self.position())
                self.waiting = True
            elif not self.opening:
                self.active = True
        if (self.active, self.playing, self.waiting, self.opening) != before:
            self.on_change()

    async def watch(self):
        """Stay connected to VLC for as long as it is open, whoever started the video."""
        checked = 0.0
        while True:
            await asyncio.sleep(1)
            try:
                if not self.connected:
                    await self.connect()
                    if self.lost and time.monotonic() - self.lost > 4:
                        self.closed()
                    if not self.connected and not self.lost:
                        await asyncio.sleep(1)
                    continue
                await self.send(type="playing")
                silent = time.monotonic() - self.heard
                patience = 15 if self.waiting or self.asked("seekTo", within=20) else 5  # loading keeps it busy
                if self.active and silent > patience:
                    self.gone()
                if silent > patience + 2 and time.monotonic() - checked > 8:
                    checked = time.monotonic()
                    host = self.remote.host
                    if not await self.answers(host, self.port) and not await self.answers(host, self.port) and self.connected:
                        self.drop()
            except Exception as e:
                log(f"{self.tv['name']}: lost VLC:", e or type(e).__name__)
                self.ws = None
                self.gone()

    def mark(self, ms):
        if isinstance(ms, (int, float)):
            self.time, self.stamp = ms, time.monotonic()

    def position(self):
        t = self.time + (time.monotonic() - self.stamp) * 1000 if self.playing and self.stamp and not self.waiting else self.time
        return min(t, self.duration) if self.duration else t

    async def send(self, **message):
        if self.connected:
            self.sent[message["type"]] = time.monotonic()
            await self.ws.send_str(json.dumps(message))
            return True
        return False

    async def clear(self):
        """Close what is playing, and wait until VLC has really closed it."""
        # VLC can crash when its connection is used to close a video, but not when the remote's back button does it.
        if (self.active or self.opening) and self.connected and self.remote.paired:
            self.closing = True
            try:
                await asyncio.wait_for(self.remote.press("menu"), 3)
                await self.until_closed(1.5)
            except Exception as e:
                log(f"{self.tv['name']}: could not press back:", e or type(e).__name__)
        if (self.active or self.opening) and await self.send(type="ended"):
            self.closing = True
            await self.until_closed(3)
        rest = self.CLOSING - (time.monotonic() - self.closed_at)
        if rest > 0:
            await asyncio.sleep(rest)
        self.reset()

    async def until_closed(self, seconds):
        sent = time.monotonic()
        while time.monotonic() - sent < seconds:
            await asyncio.sleep(0.2)
            if not self.active and not self.opening:
                break
            await self.send(type="playing")
            if time.monotonic() - max(self.heard, sent) > 1:
                self.gone()  # no answer means no video
                break
        self.closed_at = time.monotonic()

    async def seek(self, ms):
        """Skip. The first press goes out right away, and quick presses after it become one jump."""
        if time.monotonic() > self.settled:
            self.left = self.position()  # where VLC still is until it gets there
        self.aim = ms
        self.mark(ms)
        self.settled = time.monotonic() + 3
        self.on_change()
        if self.seeker is None or self.seeker.done():
            if self.duration:
                await self.send(type="seekTo", currentTime=int(ms))
                self.seeker = asyncio.create_task(self.gather(ms))
            else:
                self.seeker = asyncio.create_task(self.wait_for_length())

    async def wait_for_length(self):
        """VLC divides by the length of the video when it skips. Before it knows the length, that ends the video or crashes it."""
        began = time.monotonic()
        while not self.duration:
            if not self.active or self.closing or time.monotonic() - began > 20:
                self.settled = 0.0
                return
            self.settled = time.monotonic() + 3
            await self.send(type="playing")
            await asyncio.sleep(0.2)
        sent = self.aim
        self.settled = time.monotonic() + 3
        await self.send(type="seekTo", currentTime=int(sent))
        await self.gather(sent)

    async def gather(self, sent):
        await asyncio.sleep(0.5)
        while self.aim != sent and self.active and not self.closing:
            last = None
            while last != self.aim:
                last = self.aim
                await asyncio.sleep(0.3)
            sent = last
            self.settled = time.monotonic() + 3
            await self.send(type="seekTo", currentTime=int(sent))
            await asyncio.sleep(0.5)
