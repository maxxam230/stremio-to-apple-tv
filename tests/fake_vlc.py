"""Stand-ins for the Apple TV, copied from how VLC 3.7.4 behaves (VLCPlayerControlWebSocket.m).

FakeVlc is VLC's websocket. FakeRemote does what Apple's Companion protocol would do with it.
"""
import asyncio
import json
import time
from urllib.parse import parse_qs, urlsplit

import aiohttp
from aiohttp import web

import appletv

HERE = "127.0.0.1"


class FakeVlc:
    LENGTH = 600_000
    KNOWS_LENGTH = 2  # seconds after the start. A skip before that crashes VLC.
    CLOSES = 1.2  # seconds. A video that comes sooner after the last one has sound but no picture.

    def __init__(self, crash="", menu=True, ignores=0, crashes=1, stop_takes=0):
        self.crash_on, self.menu_works = crash, menu  # crash: "", "seek" or "ended"
        self.ignores = ignores  # so many menu presses only hide what is on the screen
        self.crashes = crashes  # how often it quits on a skip
        self.front = True  # whether VLC is the app that the TV shows
        self.log = []  # what happened, as (word, value)
        self.sockets = set()
        self.open = True
        self.stop_takes = stop_takes  # seconds between closing a video and "ended": VLC waits for the network then
        self.media = False  # whether there has been a video since VLC opened. From then on it always answers.
        self.url, self.playing, self.at, self.stamp = None, False, 0, 0.0
        self.born = self.ended = 0.0
        self.away = False  # the network doesn't reach it
        self.dead = set()  # connections that look fine, but nothing gets through any more
        self.asks = 0  # seconds that the TV asks "Open in VLC?" before VLC gets a link
        self.ran_out = False  # the last video ended by itself. Then the next one has no picture.
        self.closing = None  # set while VLC closes its player screen
        self.screen = True  # without it, a video has sound but no picture, and menu leaves VLC

    async def start(self):
        app = web.Application()
        app.router.add_get("/", self.answer)
        self.runner = web.AppRunner(app, shutdown_timeout=0.1)
        await self.runner.setup()
        site = web.TCPSite(self.runner, HERE, 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        self.jobs = [asyncio.create_task(self.beat())]

    async def stop(self):
        for job in self.jobs:
            job.cancel()
        self.quit()
        await self.runner.cleanup()

    @property
    def url(self):
        return self._url

    @url.setter
    def url(self, url):
        self._url = url
        self.media = self.media or url is not None

    def count(self, word):
        return sum(entry[0] == word for entry in self.log)

    def now(self):
        return int(min(self.LENGTH, self.at + ((time.monotonic() - self.stamp) * 1000 if self.playing else 0)))

    def move(self, playing, at=None):
        self.at, self.stamp, self.playing = self.now() if at is None else at, time.monotonic(), playing

    # -- what happens on the TV ----------------------------------------------
    def quit(self):
        self.open, self.url, self.playing, self.media = False, None, False, False
        self.closing, self.screen, self.ran_out = None, True, False
        for ws in list(self.sockets):
            if ws._req.transport:
                ws._req.transport.abort()

    def lose(self):
        """The PC falls asleep: its connections die, but nobody notices until a moment after something is sent."""
        self.dead |= self.sockets
        self.sockets.clear()

    def crash(self, why):
        self.log.append(("crash", why))
        self.quit()

    async def launch(self):
        self.log.append(("launch", None))
        self.front = True
        if not self.open:
            await asyncio.sleep(1)
            self.open = True

    async def link(self, link):
        """A vlc-x-callback link, which can carry subtitles."""
        if self.asks:
            wait, self.asks = self.asks, 0
            self.jobs.append(asyncio.create_task(self.link_later(link, wait)))
            return
        query = parse_qs(urlsplit(link).query)
        if "sub" in query:
            async with aiohttp.ClientSession() as session, session.get(query["sub"][0]) as r:
                self.log.append(("subtitles", await r.text()))
        self.jobs.append(asyncio.create_task(self.show(query["url"][0])))

    async def link_later(self, link, seconds):
        await asyncio.sleep(seconds)
        await self.link(link)

    async def pause(self):
        """VLC pauses by itself."""
        self.move(False)
        await self.push(type="pause", currentTime=self.now())

    async def show(self, url):
        self.log.append(("open", url))
        async with aiohttp.ClientSession() as session, session.get(url, headers={"Range": "bytes=0-999"}) as r:
            self.log.append(("fetched", r.status))
        if not self.open:
            return
        # VLC says "play" as soon as it starts opening a link, before it knows whether there is a picture.
        # This is also the only moment that it opens its screen, but not while the last one is still closing.
        self.screen = not self.closing and not self.ran_out and time.monotonic() - self.ended >= self.CLOSES
        self.ran_out = False
        if not self.screen:
            self.log.append(("no picture", None))
        self.url = url
        self.move(False, 0)
        await self.push(type="play", currentTime=0)
        await asyncio.sleep(0.5)
        if self.url != url:
            return
        if r.status >= 400:
            return await self.close()
        self.born = time.monotonic()
        self.move(True, 0)

    async def close(self):
        """The video ends, or someone closes it with the remote."""
        if self.url:
            self.url, self.playing = None, False
            self.closing = this = object()
            await asyncio.sleep(self.stop_takes)
            if self.closing is not this:
                return  # it was closed in another way
            self.closing, self.ended = None, time.monotonic()
            self.log.append(("closed", None))
            await self.push(type="ended")

    async def press(self, button):
        """A button on the TV remote."""
        self.log.append(("button", button))
        if button == "home":
            self.front, self.closing, self.ended, self.ran_out = False, None, 0.0, False  # tvOS puts VLC to sleep, and its screens are gone
        elif button == "menu" and self.ignores:
            self.ignores -= 1
        elif button == "menu" and self.menu_works and self.open:  # after a crash, the TV is on its home screen
            if self.url and self.screen:
                self.jobs.append(asyncio.create_task(self.close()))  # the remote doesn't wait for it
            else:
                self.log.append(("left VLC", None))
                self.quit()
        elif button == "select" and self.url:  # in VLC's player this is play and pause
            await self.press("pause" if self.playing else "play")
        elif button in ("play", "pause") and self.url:
            self.move(button == "play")
            await self.push(type=button, currentTime=self.now())

    # -- the websocket -------------------------------------------------------
    async def push(self, **message):
        if self.media:  # also in its own menu, long after the video
            for ws in list(self.sockets):
                try:
                    await ws.send_bytes(json.dumps(message).encode())
                except ConnectionError:
                    pass

    async def beat(self):
        while True:
            await asyncio.sleep(0.25)
            if self.playing and self.now() >= self.LENGTH:
                self.log.append(("ran out", None))
                await self.close()
                self.ran_out = True
            elif self.playing:
                await self.push(type="seekTo", currentTime=self.now(), media={"id": "x"})

    async def answer(self, request):
        if not self.open or self.away:
            request.transport.abort()
            return web.Response(status=500)
        if request.headers.get("Upgrade", "").lower() != "websocket":
            return web.Response(text="<title>VLC</title>")
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.sockets.add(ws)
        try:
            async for message in ws:
                if ws in self.dead:
                    self.log.append(("into nothing", json.loads(message.data)["type"]))
                    asyncio.get_running_loop().call_later(0.5, request.transport and request.transport.abort)
                    continue
                await self.hear(json.loads(message.data))
        finally:
            self.sockets.discard(ws)
        return ws

    async def hear(self, m):
        kind, early = m["type"], time.monotonic() - self.born < self.KNOWS_LENGTH
        if kind == "playing":
            known = {"id": "x", "title": "t", "duration": 0 if early else self.LENGTH}
            return await self.push(**({"type": "playing", "currentTime": self.now(), "media": known} if self.playing else {}))
        self.log.append((kind, m.get("currentTime", m.get("url"))))
        if kind == "openURL":
            if not self.playing:
                self.jobs.append(asyncio.create_task(self.show(m["url"])))
        elif kind == "ended":
            if self.crash_on == "ended" and self.url:
                return self.crash(kind)
            self.jobs.append(asyncio.create_task(self.close()))
        elif self.url and kind in ("play", "pause"):
            self.move(kind == "play")
            await self.push(type=kind, currentTime=self.now())
        elif self.url and kind == "seekTo":
            if early or (self.crash_on == "seek" and self.count("crash") < self.crashes):
                return self.crash(kind)
            self.move(self.playing, m["currentTime"])
            await self.push(type="seekTo", currentTime=self.now())


class FakeRemote:
    """In place of appletv.Remote."""
    host, paired, atv, PATIENCE = HERE, True, None, 4
    slow = 0  # seconds to make a new connection

    def __init__(self, vlc):
        self.vlc, self.reachable = vlc, True

    def drop(self):
        self.atv = None

    async def connect(self):
        if not self.atv:
            await asyncio.sleep(self.slow)
            self.atv = self

    async def open(self, link):
        if not self.reachable:
            raise appletv.Unreachable("no answer")
        await self.vlc.launch()
        if "://" in link:
            await self.vlc.link(link)

    async def press(self, button):
        await self.connect()
        await self.vlc.press(button)
