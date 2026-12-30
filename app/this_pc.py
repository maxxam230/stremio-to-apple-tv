"""The film that Stremio plays on this PC itself, for the phones, so that they stay a remote then too.

Stremio plays that one, not this app. bridge.js says what it hears from Stremio's own player, and passes a command on to it.
"""
import json
import time

import base
from base import is_number, is_text, is_yes_or_no

# What the page says about its film. Times are in milliseconds. touched counts what someone did in Stremio.
SAYS = {"time": is_number, "duration": is_number, "paused": is_yes_or_no, "loading": is_yes_or_no, "touched": is_number,
        "track": lambda v: v is None or is_number(v),
        "tracks": lambda v: isinstance(v, list) and all(isinstance(t, dict) and base.fits(t, {"id": is_number, "lang": is_text, "title": is_text}) for t in v)}


class ThisPc:
    """Stands in for a screen, for Controls. Everything it knows comes from Stremio's page."""

    id = kind = "pc"
    name = "This PC"
    SLOW = 2  # seconds between two looks for the title and the subtitles, because that takes Stremio's page time

    def __init__(self, follower):
        self.follower = follower
        self.video = None  # the last that the page said, or None when nothing plays here
        self.heard, self.asked = 0.0, 0.0
        self.info, self.latest = {}, {}
        self.touched = 0

    async def look(self):
        """Ask Stremio what it plays here. Only a phone wants to know, so a page that is just loading is no problem."""
        try:
            await self._look()
        except (RuntimeError, TimeoutError, ConnectionError):
            self.video = None

    async def _look(self):
        f = self.follower
        if not f.on or f.session or f.target != "pc" or not any(p.here for p in f.manager.phones.screens):
            self.video = None
            return
        text = await f.page.js("window.__tv && window.__tv.pcSays ? window.__tv.pcSays() : null")
        found = json.loads(text) if text else None
        if f.session or not isinstance(found, dict) or not base.fits(found, SAYS):
            self.video = None
            return
        if found["touched"] > self.touched and self.video:
            f.manager.controls.took_over()  # the laptop wins
        if not self.video:
            self.asked, self.info, self.latest = 0.0, {}, {}
        self.touched, self.video, self.heard = found["touched"], found, time.monotonic()
        if self.heard - self.asked > self.SLOW:
            self.asked = self.heard
            text = await f.page.js("window.__tv ? window.__tv.info() : null", wait=True)
            self.latest = json.loads(text) if text else {}
            self.info = f.about(self.latest)

    # -- what others want to know --------------------------------------------------
    def state(self):
        v = self.video
        return "stopped" if not v else "paused" if v["paused"] else "loading" if v["loading"] else "playing"

    def place(self):
        v = self.video
        if not v:
            return 0
        at = v["time"] + ((time.monotonic() - self.heard) * 1000 if self.state() == "playing" else 0)
        return min(at, v["duration"] or at)

    def now(self):
        """The same as Manager.status says about a TV, or None."""
        if not self.video:
            return None
        return {"tv": self.id, "name": self.name, "state": self.state(), "time": int(self.place()), "duration": int(self.video["duration"]), "ours": True,
                "info": self.info, "reload": False, "loaded": 0, "choices": self.follower.choices()}

    # -- commands ----------------------------------------------------------------------
    async def tell(self, what, value):
        await self.follower.page.js(f"window.__tv && window.__tv.pcDo({json.dumps(what)}, {json.dumps(value)})")

    async def hold(self, paused):
        if self.video:
            await self.tell("pause", paused)
            self.video = {**self.video, "time": self.place(), "paused": paused}  # until the page says it too
            self.heard = time.monotonic()

    async def pause(self):
        await self.hold(True)

    async def play(self):
        await self.hold(False)

    async def halt(self):
        """Stremio's player stays open, so this only pauses."""
        await self.hold(True)

    async def go(self, ms):
        if self.video:
            ms = max(0, min(ms, self.video["duration"] - 2000) if self.video["duration"] else ms)
            await self.tell("seek", ms)
            self.video, self.heard = {**self.video, "time": ms}, time.monotonic()

    async def skip(self, by):
        await self.go(self.place() + by)

    async def reload(self):
        """There is no VLC that has to open it again."""

    async def volume(self, command):
        """This PC has its own volume."""

    def insist(self, *_):
        """No TV remote can undo a command here."""
