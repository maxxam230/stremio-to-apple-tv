"""One phone as a player. The film plays in the page of that phone.

This PC writes down what should play: the task. The phone reads it with everything else that its page shows, and makes it
true. A phone loses its connection all the time, for example when its screen goes off. When it is back, it reads the same
task again, so nothing gets lost.
"""
import asyncio
import secrets
import time
from types import SimpleNamespace

import base
from base import hms, is_number, is_text, is_yes_or_no
from converter import SOUND, VIDEO, Converter
from screen import Screen

STATES = ("loading", "playing", "paused", "ended", "failed", "tap")  # tap: the browser only starts after a tap
# What a phone says about itself and its film
SAYS = {"page": is_text, "number": is_number, "state": lambda v: v == "" or v in STATES, "time": is_number, "jump": is_number, "best": is_yes_or_no,
        "can": lambda v: isinstance(v, list) and len(v) < 20 and all(is_text(c) for c in v)}


class PhonePlayer(Screen):
    """One phone as a player. Its state comes from the task and from the last thing that the phone said."""

    kind = "phone"
    HERE = 12  # seconds without a word before the page is closed. It says something every 4 seconds.
    SILENT = 5  # seconds without a word while it plays. Then it says something every second.
    SLOW = 15  # seconds of loading before the message says that it may be too heavy

    def __init__(self, session, phone):
        super().__init__(session, phone["id"], phone["name"], SimpleNamespace(host="127.0.0.1"))  # Stremio's server on this PC gets the video
        self.task = None  # what the phone should play
        self.said, self.said_at = None, 0.0  # the last that it said about that
        self.heard = -99.0  # when it last said anything
        self.pages = []  # the pages that this phone has open, the newest last
        self.can, self.best, self.simple = set(), False, False  # what it can play, and whether this film has to be the simplest kind
        self.at = 0  # where the last video was
        self.why = ""  # why it ended: ended or app
        self.since = 0.0  # when it began to load
        self.converter = None
        self.subtitles = {}  # token -> text
        self.on_change = lambda: None

    # -- what others want to know --------------------------------------------------
    @property
    def here(self):
        """Whether its page is open."""
        return time.monotonic() - self.heard < self.HERE

    @property
    def lost(self):
        """Whether it is gone during a video. The film waits then, at the same spot."""
        if not self.task:
            return False
        return time.monotonic() - self.heard > (self.SILENT if self.said and self.said["state"] == "playing" else self.HERE)

    title = ""

    def row(self):
        return {"id": self.id, "name": self.name, "kind": self.kind, "vlc": None}

    def tell(self, facts):
        facts.gone = self.lost or not self.here and self.is_preparing
        facts.slow = self.state() == "loading" and self.task is not None and time.monotonic() - self.since > self.SLOW

    def is_busy(self):
        return self.task is not None

    def state(self):
        """loading, playing, paused or stopped."""
        if self.is_preparing:
            return "loading"
        if not self.task or self.stopping:
            return "stopped"
        if self.lost:
            return "paused"
        does = self.said["state"] if self.said else "loading"
        if self.paused and does != "tap":
            return "paused"
        return "playing" if does == "playing" else "loading"  # when it is paused and nobody asked for that, it goes on in a moment

    def settling(self):
        return self.state() == "loading"

    def place(self):
        """Where the video is."""
        t, s = self.task, self.said
        if not t:
            return self.at
        if t["jump"]["number"] and (not s or s["jump"] < t["jump"]["number"]):
            return t["jump"]["to"]  # it is still on its way there
        if not s:
            return t["at"]
        at = s["time"] + ((time.monotonic() - self.said_at) * 1000 if self.state() == "playing" else 0)
        return min(at, self.length() or at)

    def order_for(self, page):
        """The task as the phone gets it. With two pages open, only the newest one plays."""
        return {**self.task, "paused": self.paused, "page": self.pages[-1] if self.pages else page} if self.task else None

    # -- a new video -----------------------------------------------------------------
    async def make_ready(self):
        """Something is going to play, but not known yet with which subtitles."""
        self.begin()
        self.shown = None
        await self.close_video()

    def open(self, video, start=0):
        """Play a Video. Other subtitles don't open it again, because the phone draws those itself."""
        if self.task and self.shown and (self.shown.link, self.shown.audio) == (video.link, video.audio):
            asyncio.create_task(self.change_subtitles(video))
            if abs(start - self.place()) > 3000:
                self.move(start)
            return
        if not self.wanted or self.wanted.link != video.link:
            self.simple = False
        super().open(video, start)

    async def _show(self, generation, video, start):
        self.wanted, self.shown, self.at = video, None, start
        await self.close_video()
        self.links.shared.clear()
        subs = await self.subtitles_for(video)
        self.check(generation)
        await self.links.ask(video.link)
        self.check(generation)
        self.converter = Converter(self.session, self.links.link(video.link), () if self.simple else self.can, self.best, self.track(video))
        self.task = {"number": generation, "video": f"video/{self.converter.token}/master.m3u8", "subs": subs, "at": self.at, "jump": {"number": 0, "to": 0}}
        self.said, self.since, self.why = None, time.monotonic(), ""
        self.shown, self.preparing = video, -1
        self.log("got the video", "in the simplest kind" if self.simple else "")
        self.on_change()

    def track(self, video):
        """Which audio track was chosen: 0 is the first."""
        number, tracks = int(video.audio.split(":")[1]) if video.audio else 0, self.links.tracks.get(video.link, [])
        return tracks.index(number) if video.audio and number in tracks else 0

    async def subtitles_for(self, video):
        """The address of the subtitles for the phone's page, or nothing."""
        self.subtitles.clear()
        text = await self.links.webvtt_for(video)
        if not text:
            return ""
        token = secrets.token_hex(12)
        self.subtitles[token] = text
        return f"subs/{token}"

    async def change_subtitles(self, video):
        task, self.wanted, self.shown = self.task, video, video
        subs = await self.subtitles_for(video)
        if self.task is task and self.shown is video:
            task["subs"] = subs
            self.on_change()

    async def close_video(self, following=True):
        """The phone stops, and so does the converter."""
        if self.task:
            self.at, self.why = self.place(), self.why or "app"
        self.task, self.said = None, None
        self.on_change()
        converter, self.converter = self.converter, None
        if converter:
            await converter.stop()

    async def leave(self):
        """The app closes, or this PC was picked."""
        if self.task or self.is_preparing:
            await self.halt()

    # -- commands ----------------------------------------------------------------------
    async def order(self, command):
        """Pause or play. The phone reads that with its task."""
        self.on_change()

    async def go(self, ms):
        """Move to a point in the video."""
        end = self.length()
        ms = max(0, min(ms, end - 2000) if end else ms)
        if self.is_preparing:
            self.at = ms  # it starts there
        elif self.task:
            self.move(ms)
            self.log("skipped to", hms(ms))

    def move(self, ms):
        self.task["jump"] = {"number": self.task["jump"]["number"] + 1, "to": round(ms)}
        self.on_change()

    # -- what the phone says -------------------------------------------------------------
    def hear(self, m):
        """The phone's page says how it is going. This was checked with SAYS."""
        self.heard = time.monotonic()
        if m["page"] not in self.pages:
            self.pages = [*self.pages[-4:], m["page"]]
        if m["page"] != self.pages[-1]:
            return  # another page of this phone was opened after it
        self.can, best = {c for c in m["can"] if c in VIDEO + SOUND}, m["best"]
        if best != self.best:
            self.best = best
            if self.task:  # the same film, in the other quality
                return self.open_again()
        if not self.task or m["number"] != self.task["number"]:
            return  # about a video that was replaced
        before, self.said, self.said_at = self.said["state"] if self.said else "loading", m, self.heard
        if m["state"] == "loading" and before != "loading":
            self.since = self.heard
        if m["state"] == "tap" or self.trouble == "tap":
            self.say("tap" if m["state"] == "tap" else "")
        if m["state"] == "playing":
            self.changing = ""
        elif m["state"] == "ended":
            self.over("ended")
        elif m["state"] == "failed":
            self.failed()
        if m["state"] != before:
            self.on_change()

    def bye(self, page):
        """A page was closed. The one that was open before it can play again."""
        self.pages = [p for p in self.pages if p != page]
        if not self.pages:
            self.heard = -99.0
            self.on_change()

    def over(self, why):
        """The phone has no use for this video any more."""
        self.at, self.why = self.length() if why == "ended" else self.place(), why
        self.task = None  # whatever the phone still says about it is too late
        self.finish()

    def wait_at(self, ms):
        """Stremio still has a video, and this phone shows where it will go on."""
        self.at = self.at if self.task else ms

    def woke(self, asleep):
        """This PC was asleep. The phone can't have gone on for long, and now it waits for someone who presses play."""
        if self.task:
            self.said_at += asleep
            self.wish(True)
            self.on_change()

    def open_again(self):
        """The same video at the same place, made in another way. Whether it is paused stays as it was."""
        video, at = self.wanted, self.place()
        self.shown = None
        self.open(video, at)

    def failed(self):
        """The phone can't play it. First try the kind that every phone can play."""
        if not self.simple:
            self.simple = True
            self.log("can't play it like this, so it gets the simplest kind")
            return self.open_again()
        self.log("can't play this video")
        self.over("app")
        self.say("cannot")
