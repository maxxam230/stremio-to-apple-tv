"""A stand-in for the page of a phone (phone.js and watch.js): it reads the task from the status, and makes it true."""
import asyncio
import json
import time

from stage import HERE  # first: it locks the network and the settings file
import base


class FakePhone:
    LENGTH = 600_000

    def __init__(self, stage, page="one"):
        self.stage, self.page = stage, page
        self.key, self.task, self.status, self.jobs = "", None, {}, []
        self.needs_tap = False  # the browser wants a tap before it plays
        self.can, self.best = [], False
        self.cant = 0  # so many films that it can't play
        self.failed = False
        self.number, self.jumped, self.at, self.playing, self.stamp = 0, 0, 0, False, 0.0
        self.films = []  # the addresses that it opened

    @property
    def home(self):
        return f"http://{HERE}:{base.PORT}/phone/{self.key}/"

    async def open(self, key=""):
        """Open the page, with a key or by pairing."""
        s = self.stage
        if not key:
            code = (await s.manager.phones.invite())["link"].rsplit("/", 1)[1]
            async with s.session.post(f"http://{HERE}:{base.PORT}/phone/pair/{code}", headers={"User-Agent": "iPhone"}) as r:
                key = (await r.json())["key"]
        self.key = key
        await self.say()
        self.jobs = [asyncio.create_task(self.listen()), asyncio.create_task(self.beat())]
        s.jobs += self.jobs
        return self

    def sleep(self):
        """The screen goes off: the film stops, and nothing is said any more."""
        for job in self.jobs:
            job.cancel()
        self.move(False)

    async def wake(self):
        """The screen goes on. The page tells the PC that the film stopped, as watch.js does."""
        self.jobs = [asyncio.create_task(self.listen()), asyncio.create_task(self.beat())]
        self.stage.jobs += self.jobs
        await self.do("pause")

    @property
    def screen(self):
        return self.stage.manager.player(self.stage.manager.phones.phone_of(self.key)["id"])

    def now(self):
        return min(self.LENGTH, self.at + ((time.monotonic() - self.stamp) * 1000 if self.playing else 0))

    def move(self, playing, at=None):
        self.at, self.stamp, self.playing = self.now() if at is None else at, time.monotonic(), playing

    def state(self):
        t = self.task
        if not t:
            return ""
        if self.failed:
            return "failed"
        if self.needs_tap and not t["paused"]:
            return "tap"
        return "ended" if self.now() >= self.LENGTH else "playing" if self.playing else "paused"

    async def say(self, **other):
        m = {"page": self.page, "number": self.number, "state": self.state(), "time": self.now(), "jump": self.jumped, "best": self.best, "can": self.can, **other}
        async with self.stage.session.post(self.home + "playing", json=m) as r:
            return r.status

    async def do(self, command, **more):
        """A button on the page, or in the phone's own player."""
        async with self.stage.session.post(self.home + "controls/do", json={"do": command, **more}) as r:
            return r.status

    async def pick(self, id):
        async with self.stage.session.post(self.home + "target", json={"id": id}) as r:
            return r.status

    async def get(self, path):
        async with self.stage.session.get(self.home + path) as r:
            return r.status, await r.read()

    async def beat(self):
        while True:
            await asyncio.sleep(0.25)
            await self.say()

    async def listen(self):
        async with self.stage.session.get(self.home + f"window?page={self.page}") as r:
            async for line in r.content:
                if line.startswith(b"data:"):
                    self.status = json.loads(line[5:])
                    await self.follow(self.status["task"])

    async def follow(self, t):
        before, self.task = self.state(), t if t and t["page"] == self.page else None
        t = self.task
        if not t:
            self.move(False)
            self.number = 0
            return
        if t["number"] != self.number:
            self.number, self.jumped = t["number"], t["jump"]["number"]
            self.failed, self.cant = self.cant > 0, max(0, self.cant - 1)
            self.films.append(t["video"])
            self.move(False, t["jump"]["to"] if self.jumped else t["at"])
        if t["jump"]["number"] > self.jumped:
            self.jumped = t["jump"]["number"]
            self.move(self.playing, t["jump"]["to"])
        self.move(not t["paused"] and not self.needs_tap and not self.failed)
        if self.state() != before:
            await self.say()
