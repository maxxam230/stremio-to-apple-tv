"""What every screen has in common that can show Stremio's video: an Apple TV (player.py) or a phone (phone_player.py)."""
import asyncio
import time

import media
from base import describe, log, without_links
from links import Links


class Replaced(Exception):
    """Something else was asked for in the meantime."""


class Screen:
    """A screen that plays videos. Its state is worked out from what is being prepared and from what the screen does."""

    kind = "tv"
    TROUBLES = {media.Refused: "refused"}  # what went wrong -> the word for the message

    def __init__(self, session, id, name, remote):
        self.session, self.id, self.name = session, id, name
        self.links = Links(session, remote, self.log)
        self.wanted = None  # the Video that should play now
        self.shown = None  # the Video that the screen has open
        self.burned = False  # whether Stremio draws something into the picture, so that a skip opens the video again
        self.lengths = {}  # video -> duration
        self.paused = False  # whether someone wants it paused. The screen can do something else for a moment.
        self.changing = ""  # what is different about the video that opens again: audio or subtitles
        self.generation = 0  # goes up with every new video and every stop
        self.preparing = -1  # the generation of the video that is on its way
        self.started = 0.0
        self.stopping = None
        self.trouble, self.detail = "", ""  # what is wrong, for situation.py

    def log(self, *parts):
        log(f"{self.name}:", *parts)

    def say(self, trouble, detail=""):
        """Something is wrong with this screen, or with an empty word not any more. The message comes from situation.py."""
        self.trouble, self.detail = trouble, without_links(detail)

    # -- a new video -------------------------------------------------------------
    def begin(self):
        """Something new is going to play. Returns its generation."""
        if self.stopping:
            self.stopping.cancel()
            self.stopping = None
        self.generation += 1
        self.preparing = self.generation
        self.started = time.monotonic()
        self.changing = ""
        self.wish(self.paused)  # what was repeated for the last video is over
        self.say("")
        return self.generation

    def check(self, generation):
        """End the work for a video that was replaced in the meantime."""
        if generation != self.generation:
            raise Replaced

    def open(self, video, start=0):
        """Play a Video. Returns right away."""
        now = self.shown or (self.wanted if self.is_preparing else None)
        generation = self.begin()
        if now and now.link == video.link and now != video:
            self.changing = "audio" if now.audio != video.audio else "subtitles"
        asyncio.create_task(self.attempt(generation, video, start))

    async def attempt(self, generation, video, start):
        """Show the video, and turn what goes wrong into a word for the window."""
        try:
            await self._show(generation, video, start)
        except Replaced:
            pass
        except Exception as e:  # shown in the window
            if generation == self.generation:
                self.preparing, self.shown = -1, None
                self.log("could not play:", describe(e))
                self.say(self.TROUBLES.get(type(e), "failed"), describe(e))
                self.links.forget()

    @property
    def is_preparing(self):
        return self.preparing == self.generation

    def is_active(self):
        """Whether it has a video that came from here."""
        return self.shown is not None and self.state() in ("playing", "paused")

    def length(self):
        """How long the original is, or 0 when that isn't known yet."""
        return self.lengths.get(self.wanted.link, 0) if self.wanted else 0

    # -- commands ------------------------------------------------------------------
    def wish(self, paused):
        """Someone wants it paused or playing. What a screen does by itself never comes here."""
        self.paused = paused

    def insist(self, command, going):
        """The laptop wins. A screen that can be told the opposite by its own remote repeats the command."""

    def keep_playing(self):
        """For a screen that can pause by itself."""

    async def play(self):
        """Go on, or try again after a problem."""
        again = self.trouble and self.wanted and not self.shown and not self.is_preparing
        self.wish(False)
        if again:
            self.open(self.wanted, self.place())
        elif not self.is_preparing:
            await self.order("play")
        self.keep_playing()

    async def pause(self):
        self.wish(True)
        if not self.is_preparing:  # otherwise it pauses as soon as it plays
            await self.order("pause")

    async def skip(self, ms):
        """Skips count from the latest position, so quick presses add up."""
        await self.go(self.place() + ms)

    def distrust(self):
        """The video has to be opened again, because something is wrong with it."""
        self.shown = None
        self.wish(False)

    async def reload(self):
        """Close the video and open it again at the same place."""
        if self.wanted:
            at = self.place()
            self.distrust()
            self.open(self.wanted, at)

    def connect_in_time(self):
        """For a screen that has to do something right before the end."""

    def is_almost_over(self):
        """Whether the video has to close before it runs out."""
        return False

    def is_fed(self):
        """Whether this PC sends it a video. Then the PC can't go to sleep."""
        return self.is_busy()

    async def volume(self, button):
        """Louder or softer, for a screen that can do that from here."""

    # -- stopping --------------------------------------------------------------------
    async def halt(self):
        """Stop whatever it plays, also if it didn't come from this PC."""
        self.generation += 1
        self.shown = None
        self.wish(False)
        self.say("")
        if self.is_busy():
            await self.close_video(following=False)
            self.say("")
        self.links.forget()
        self.log("stopped")

    def stop(self):
        """Stremio stops before every skip, so wait a moment to see if a new start follows."""
        self.generation += 1
        self.wish(False)
        self.say("")
        if self.stopping:
            self.stopping.cancel()
        if self.shown or self.is_busy():
            self.stopping = asyncio.create_task(self._stop())

    async def _stop(self):
        await asyncio.sleep(1.5)
        self.stopping = None
        await self._close()

    def finish(self):
        """The video is over, or almost. Close it."""
        self.generation += 1
        self.wish(False)
        asyncio.create_task(self._close())

    async def _close(self):
        self.shown, generation = None, self.generation
        try:
            await self.close_video(following=False)
        except Exception as e:
            self.log("could not stop the video:", describe(e))
        if generation == self.generation:  # otherwise the next video is already loading
            self.links.forget()
