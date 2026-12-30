"""Everything around the app for one test: a stand-in for VLC, films, Stremio's server and Stremio's page."""
import only_this_pc  # noqa: F401  first: it locks the network and the settings file
import asyncio
import json
import re
import time
import unittest
import warnings
from unittest import mock

from aiohttp import web

import base
import links
import manager
import media
import player
import server
import stremio
from fake_vlc import HERE, FakeRemote, FakeVlc
from test_app import mkv

warnings.simplefilter("ignore", web.NotAppKeyWarning)


async def until(true, seconds=12, what=""):
    end = time.monotonic() + seconds
    while not true():
        if time.monotonic() > end:
            raise AssertionError(what() if callable(what) else what or "it took too long")
        await asyncio.sleep(0.02)


SIGNED = "/signed/a%28b%29.mkv?token=a%3D%3D&path=x%2Fy"
SIGNED_TOO = "/signed/c%28d%29.mkv?token=b%3D%3D&path=z%2Fy"


class Stage:
    def __init__(self, **vlc):
        self.vlc, self.runners, self.jobs, self.changes = FakeVlc(**vlc), [], [], []
        self.said = {}  # what the app last told Stremio's page
        self.ended = 0  # how often it said that the video ended
        self.subs, self.number, self.on_page = None, 0, None
        self.panel, self.placed = None, True  # what our controls in its page show, and whether they can be there
        self.moves = lambda: False  # what Stremio does with its video on the PC when a TV is picked
        self.on_pc = None  # what Stremio plays on this PC itself, as bridge.js says it
        self.pc_did = []  # what that player was asked
        self.converted = []  # what Stremio's converter was asked: which film, which piece and the question
        self.refuses, self.refused, self.asked = 99, [], []  # what the servers that are strict have seen

    async def serve(self, app):
        runner = web.AppRunner(app, shutdown_timeout=0.1)
        self.runners.append(runner)
        await runner.setup()
        site = web.TCPSite(runner, HERE, 0)
        await site.start()
        return site._server.sockets[0].getsockname()[1]

    def patch(self, *what):
        change = mock.patch.object(*what)
        change.start()
        self.changes.append(change)

    async def start(self):
        await self.vlc.start()
        film = mkv(1, 0) + b"\0" * 1_000_000

        async def send(request):
            asked = request.http_range
            part = film[asked]
            begin = asked.start or 0
            return web.Response(body=part, status=206 if asked.start is not None else 200, headers={"Content-Range": f"bytes {begin}-{begin + len(part) - 1}/{len(film)}"})

        async def refuse(request):
            """A server that refuses the first requests, or all of them."""
            self.refused.append(request.headers.get("User-Agent", ""))
            return web.Response(status=403) if len(self.refused) <= self.refuses else await send(request)

        async def signed(request):
            """A server that only takes a link exactly as it was made. It leads to another one that does the same."""
            self.asked.append(request.raw_path)
            if request.raw_path == SIGNED:
                return web.Response(status=302, headers={"Location": SIGNED_TOO})  # web.HTTPFound would tidy it up
            return await send(request) if request.raw_path == SIGNED_TOO else web.Response(status=403)

        async def probe(_request):
            return web.json_response({"format": {"duration": FakeVlc.LENGTH / 1000}, "streams": [{"track": "audio", "index": n, "language": lang} for n, lang in ((1, "eng"), (2, "fra"))]})

        async def subtitles(_request):
            return web.Response(text="1\n00:00:01,000 --> 00:00:02,000\nHello\n")

        async def convert(request):
            """Stremio's converter, which writes its whole question behind every address."""
            path, question = request.match_info["path"], request.query_string
            self.converted.append((request.match_info["id"], path, request.query.copy()))
            if path == "master.m3u8":
                text = "#EXTM3U\n" + "".join(f'#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",NAME="{n}",URI="audio{n}.m3u8?{question}"\n' for n in (0, 1)) + f"#EXT-X-STREAM-INF:BANDWIDTH=164000\nvideo0.m3u8?{question}"
                return web.Response(text=text)
            if path.endswith(".m3u8"):
                return web.Response(text=f'#EXTM3U\n#EXT-X-MAP:URI="video0/init.mp4?{question}"\n#EXTINF:6,\nvideo0/segment1.m4s?{question}\n#EXT-X-ENDLIST')
            return web.Response(body=b"..hev1.." if path.endswith("init.mp4") else b"piece")
        app = web.Application()
        app.router.add_get("/hlsv2/probe", probe)
        app.router.add_get("/hlsv2/{id}/{path:.+}", convert)
        app.router.add_get("/s.srt", subtitles)
        app.router.add_get("/refused.mkv", refuse)
        app.router.add_get("/signed/{film}", signed)
        app.router.add_get("/{film}.mkv", send)
        self.films = f"http://{HERE}:{await self.serve(app)}"
        self.patch(stremio, "SERVER", self.films)
        self.patch(links, "address_for", lambda _peer: HERE)
        self.patch(player, "Remote", lambda _tv: FakeRemote(self.vlc))
        self.patch(base, "CONFIG", {"tvs": [{"id": "tv", "name": "TV", "identifier": "i", "address": HERE, "port": self.vlc.port}]})
        self.session = media.new_session()
        self.manager = manager.Manager(self.session)
        self.player, self.follower = self.manager.players[0], self.manager.follower
        self.manager.on_network.set()
        self.follower.chosen = "tv"  # as if someone picked it. The app itself starts on this PC.
        self.patch(base, "PORT", await self.serve(server.make_app(self.manager)))

    async def stop(self):
        for job in [*self.jobs, *self.manager.watchers.values()]:
            job.cancel()
        self.manager.follower.closing = True
        self.player.generation += 1  # ends what is still being prepared
        self.player.links.forget()
        await self.session.close()
        await self.vlc.stop()
        for runner in self.runners:
            await runner.cleanup()
        for change in reversed(self.changes):
            change.stop()
        for word, what in (("left VLC", "menu was pressed without a video, and that leaves VLC"), ("no picture", "a video was sent too soon")):
            if self.vlc.count(word):  # in no test at all
                raise AssertionError(f"{what}: {self.vlc.log}")

    def film(self, name="one"):
        return f"{self.films}/{name}.mkv"

    def sleeps(self, seconds=3600):
        """The PC was asleep for so long, and wakes up now. Every clock jumped ahead, and the connections are dead."""
        self.vlc.lose()
        self.manager.looked -= seconds
        self.follower.dropped -= seconds
        self.player.arrived -= seconds
        v = self.player.vlc
        v.stamp, v.heard, v.sent = v.stamp - seconds, v.heard - seconds, {k: t - seconds for k, t in v.sent.items()}

    # -- the window ----------------------------------------------------------
    async def press(self, do, **more):
        """A button in the app's window."""
        async with self.session.post(f"http://{HERE}:{base.PORT}/controls/do", json={"do": do, **more}) as r:
            return await r.json(content_type=None) if r.status != 409 else {"error": "nothing plays"}

    async def manage(self, do, **more):
        async with self.session.post(f"http://{HERE}:{base.PORT}/manage", json={"do": do, **more}) as r:
            return await r.json()

    @property
    def message(self):
        return self.manager.message()

    @property
    def now(self):
        return self.manager.status()["now"] or {"state": "stopped", "time": 0}

    async def shows(self, state, near=None, seconds=12):
        await until(lambda: self.now["state"] == state and (near is None or abs(self.now["time"] - near) < 4000), seconds,
                    lambda: f"the window should show {state} {near or ''}, but shows {self.now}")

    async def plays(self, near=None, seconds=12):
        """Both VLC and the window say that it plays, at about this place."""
        await until(lambda: self.vlc.playing and (near is None or abs(self.vlc.now() - near) < 4000), seconds, f"VLC should play {near or ''}: {self.vlc.log[-6:]}")
        await self.shows("playing", near, seconds)

    async def settled(self):
        """The video plays for a while. From then on, a pause that this app didn't ask for comes from someone at the TV."""
        await until(lambda: not self.player.is_preparing)
        self.player.arrived = -99.0
        await asyncio.sleep(0.2)

    async def knows_length(self):
        await until(lambda: self.player.vlc.duration > 0)

    # -- Stremio's page ------------------------------------------------------
    def link_stremio(self):
        async def js(code, wait=False, timeout=10):
            if "__panel.show(" in code:
                if isinstance(self.placed, Exception):
                    raise self.placed
                self.panel = json.loads(code[code.index(".show(") + 6:code.rindex(") : false")])
                return self.placed
            elif ".state(" in code:
                said = json.loads(re.sub(r"(?<=[{ ])(\w+):", r'"\1":', code[code.index(".state(") + 7:-1]))
                self.ended += bool(said.get("ended"))
                self.said = said
            elif ".pcSays" in code:
                return json.dumps(self.on_pc) if self.on_pc else None
            elif ".pcDo(" in code or ".pick(" in code:
                self.pc_did.append(json.loads("[" + code[code.index("(") + 1:-1] + "]"))
            elif "tv.load" in code:
                return json.dumps(self.on_page) if self.on_page else None
            elif ".move(" in code:
                return self.moves()
            elif ".info()" in code:
                return json.dumps({"id": self.number, "chosen": True, "settled": self.subs is None, "subs": self.subs, "name": "A film"})
        self.follower.page.js, self.follower.on, self.follower.state = js, True, "on"
        self.jobs += [asyncio.create_task(self.manager.watch_this_pc()), asyncio.create_task(self.follower.tell_loop()), asyncio.create_task(self.follower.info_loop()), asyncio.create_task(self.follower.panel_loop())]

    async def stremio(self, type, **more):
        await self.follower.hear({"type": type, **more})

    def play_in_stremio(self, film="one", start=0):
        self.number += 1
        self.jobs.append(asyncio.create_task(self.stremio("load", id=self.number, url=self.film(film), start=start)))


class OnStage(unittest.IsolatedAsyncioTestCase):
    """A test with a stage of its own."""

    async def set(self, **vlc):
        self.stage = s = Stage(**vlc)
        await s.start()
        self.addAsyncCleanup(s.stop)
        return s


class FromStremio(OnStage):
    """A test in which Stremio plays the video."""

    async def playing(self, start=0, **vlc):
        s = await self.set(**vlc)
        s.link_stremio()
        s.play_in_stremio(start=start)
        await s.plays(start)
        await until(lambda: s.said.get("paused") is False and not s.said["loading"])
        return s

    def smooth(self, s):
        self.assertEqual([entry for entry in s.vlc.log if entry[0] in ("crash", "no picture", "left VLC")], [])
