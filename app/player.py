"""One Apple TV as a player: gets a video to it and moves, pauses or closes it."""
import asyncio
import time

import base
import media
from appletv import Remote, Unreachable, VLC_APP
from base import describe, hms, log, without_links
from links import Links, app_link, converted_link, from_cast
from vlc import Vlc


class RemoteOff(Exception):
    """VLC isn't open, or its Remote Playback is off."""


class KeepsClosing(Exception):
    """VLC quit twice within a minute."""


class Replaced(Exception):
    """Something else was asked for in the meantime."""


class Player:
    """One Apple TV as a player. Its state comes from what is being prepared and from what VLC does."""

    CONNECT = 12  # seconds for VLC to open
    NEAR = 20_000  # milliseconds before its end, the remote has to be connected
    ALMOST = 1500  # milliseconds before its end, a video closes. Long enough for the menu button to get there first.

    def __init__(self, session, tv):
        self.session = session
        self.tv = tv
        self.name = tv["name"]
        self.udn = f"uuid:{tv['id']}"
        self.remote = Remote(tv)
        self.vlc = Vlc(session, self.remote, tv)
        self.links = Links(session, self.remote, self.log)
        self.vlc.on_pause = self.heard
        self.vlc.on_quit = self.recover
        self.vlc.on_found = self.close_leftover
        self.uri = ""
        self.meta = ""
        self.offset = 0
        self.wanted = None  # the Video that should play now
        self.shown = None  # the Video that VLC has open
        self.burned = False  # whether Stremio converts the video, for its subtitles or audio track
        self.base = 0  # where a converted video begins
        self.goal = 0  # where the video that is loading should start
        self.lengths = {}  # video -> duration
        self.link_failures = 0
        self.prepared = 0.0
        self.opening = None  # the task that asks the TV to open VLC
        self.room = None  # the task that opens VLC and closes the last video, when that began before the next one was known
        self.opened = False  # whether this app opened VLC, so it also closes it
        self.no_picture = False  # someone says that VLC has sound but no picture
        self.quit = -99.0  # when VLC last quit after something that this PC asked for
        self.paused = False  # whether someone wants it paused. VLC can do something else for a moment.
        self.connecting = None  # the task that connects with the TV near the end of a video
        self.returning = None  # the task that finds out after a sleep whether VLC still has the video, and goes on
        self.asked = ""  # play or pause, whichever someone pressed last since that sleep
        self.insisting = None  # the task that repeats a command when VLC does the opposite
        self.changing = ""  # what is different about the video that opens again: audio or subtitles
        self.arrived = -99.0  # when the last video played at its place
        self.sent = -1  # the generation that VLC has a link of
        self.generation = 0  # goes up with every new video and every stop
        self.preparing = -1  # the generation of the video that is on its way
        self.stopping = None
        self.leaving = False  # whether VLC is closing, because the app closes or this PC was picked
        self.started = 0.0
        self.trouble, self.detail = "", ""  # what is wrong: unreachable, remote-off, reopening, keeps-closing, confirm, refused or failed

    def log(self, *parts):
        log(f"{self.name}:", *parts)

    def say(self, trouble, detail=""):
        """Something is wrong with this TV, or with an empty word not any more. The message comes from situation.py."""
        self.trouble, self.detail = trouble, without_links(detail)

    # -- commands from Stremio -----------------------------------------------
    def load(self, uri, meta):
        """The cast menu gives a video. It plays after cast()."""
        self.uri, self.meta, self.shown = uri, meta, None

    async def cast(self):
        """The cast menu starts the video."""
        if not self.uri:
            raise RuntimeError("Nothing to play")
        if self.state() == "paused" and self.shown:
            return await self.play()
        self.wish(False)
        self.log("Stremio started a cast")
        # Answer Stremio right away. Opening VLC can take longer than Stremio waits.
        video, start = from_cast(self.uri)
        self.offset = start
        asyncio.create_task(self.attempt(self.begin(), video, start))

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
        """Play a Video on the TV. Returns right away. An audio track means that Stremio may have to convert it."""
        self.uri, self.offset = "", 0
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
                kind = {Unreachable: "unreachable", RemoteOff: "remote-off", KeepsClosing: "keeps-closing", media.Refused: "refused"}.get(type(e), "failed")
                self.say(kind, describe(e))
                self.links.forget()

    async def _show(self, generation, video, start):
        """Every step from what someone asked for until it plays at its place. Between the steps, something else may be
        asked for. Then check() ends this one."""
        began = time.monotonic()
        if self.shown == video and self.vlc.connected and self.vlc.has_video and self.vlc.slept_at is None and not self.burned:
            return await self.jump(start)
        self.expect(video, start)
        subs = await self.links.subtitles_for(video)
        self.check(generation)
        following = await self.next_room()
        self.check(generation)
        if not following and not self.remote.paired:
            raise RemoteOff("VLC is not open, or its Remote Playback is off")
        await self.links.ask(video.link)
        self.check(generation)
        self.vlc.mark(self.goal)
        convert_audio = not await self.links.pick_track(video)
        self.check(generation)

        playing, link = False, ""
        # Only a link can carry a subtitle file, and only a link works without Remote Playback.
        if (subs and self.takes_links() and not convert_audio or not following) and self.remote.paired:
            playing = await self.send_link(generation, video, subs, following)
        if following and not playing:
            start = self.goal
            link = await self.send_directly(video, subs, convert_audio, start)
        self.shown = video
        if not following:
            return self.guess(start)
        await self.wait_for_picture(generation, link, start)
        await self.arrive(video, start)
        self.log(f"playing after {time.monotonic() - began:.1f}s")
        if self.paused:
            await self.order("pause")

    async def jump(self, start):
        """Skipping within the same video: move VLC instead of opening everything again."""
        self.preparing = -1
        await self.vlc.seek(start)
        await self.order("pause" if self.paused else "play")
        self.say("")
        self.log("skipped to", hms(start))

    def expect(self, video, start):
        """From now on this is the video, although VLC doesn't have it yet."""
        self.wanted, self.base, self.burned, self.shown = video, 0, False, None
        self.goal = start  # skipping while it loads changes this
        self.vlc.mark(start)
        self.links.shared.clear()

    async def next_room(self):
        """The room that make_ready already made, or else a new one. Returns whether this PC can follow VLC."""
        room, self.room = self.room, None
        return room and await room and self.vlc.connected and self.vlc.phase == "idle" or await self.make_room()

    def takes_links(self):
        """A TV that keeps refusing the link gets the drawn-in subtitles right away."""
        return not self.link_failures and self.tv.get("link_failures", 0) < 3

    async def send_link(self, generation, video, subs, following):
        """Let the Apple TV open the video in VLC, with its subtitles. Returns whether VLC took it."""
        launch = app_link(self.links.link(video.link), subs)
        self.say("confirm")
        self.sending()
        await self.remote.open(launch)
        self.log("sent the video", "with subtitles" if subs else "")
        playing = following and await self.confirm(generation)
        self.check(generation)
        if following:
            self.link_failures = 0 if playing else 1
            self.tv["link_failures"] = 0 if playing else self.tv.get("link_failures", 0) + 1
            base.save_config()
        return playing

    async def send_directly(self, video, subs, convert_audio, start):
        """Give the video to VLC over its own connection. That can't carry subtitles, so Stremio draws them into the
        picture. Returns the link that VLC got."""
        source = video.link
        if subs or convert_audio:
            self.log("Stremio converts the video", "for the audio track" if convert_audio else "to draw the subtitles into the picture")
            source, self.burned, self.base = converted_link(video.link, video.subs if subs else "", video.delay, video.audio, start), True, start
        self.say("")
        link = self.links.link(source, self.burned)
        await self.send_video(link, start)
        if start > 1000 and not self.burned:
            self.vlc.settled = time.monotonic() + 60  # it begins at 0:00, and moves to the right place in a moment
        self.log("sent the video to VLC", "(converted by Stremio)" if self.burned else "")
        return link

    def guess(self, start):
        """No Remote Playback: the video plays, but this PC can't follow or move it."""
        self.vlc.mark(0)
        self.offset, self.preparing = 0, -1
        self.vlc.turn("playing")
        self.log("Remote Playback is off in VLC, so the time in Stremio is a guess" + (" and the video starts at the beginning" if start > 5000 else ""))

    async def wait_for_picture(self, generation, link, start):
        """Wait until VLC really plays. With a link from send_directly, VLC gets it again when it quit or missed it."""
        try:
            tries, sent = 1, time.monotonic()
            for _ in range(90):
                self.check(generation)
                if self.vlc.why == "failed" and self.vlc.phase == "idle":
                    raise RuntimeError("VLC could not open this video")
                gone = not self.vlc.connected
                if link and tries < 4 and (gone or (not self.links.fetched and time.monotonic() - sent > 8)):
                    await self.send_again(generation, link, start, gone)
                    tries, sent = tries + 1, time.monotonic()
                if await self.vlc.starts():
                    break
            else:
                raise RuntimeError("VLC did not start the video")
            self.check(generation)
        except Replaced:
            raise
        except Exception:
            self.vlc.gone("app")
            raise

    async def send_again(self, generation, link, start, gone):
        """VLC quit, or was still busy closing the previous video and missed the new one."""
        self.log("VLC quit, so it opens again" if gone else "VLC did not react, so it gets the video again")
        if gone:
            self.count_quit()
        if not await self.prepare(True):
            raise RuntimeError("VLC could not be opened again")
        self.check(generation)
        self.vlc.mark(self.goal)
        await self.send_video(link, start)

    async def arrive(self, video, start):
        """It plays. Move it to its place, and stop preparing."""
        if self.burned:
            self.offset = 0
            if start > 5000 and self.vlc.time > start / 2:
                self.base = 0  # this VLC counts from the start of the original
        else:
            if self.vlc.duration:
                self.lengths[video.link] = self.vlc.duration
            if self.goal > 1000:
                await self.vlc.seek(self.goal)
        self.preparing, self.arrived = -1, time.monotonic()
        self.say("")

    def sending(self):
        """VLC gets a link now."""
        self.links.fetched, self.sent = False, self.generation
        self.vlc.turn("opening")
        self.keep_playing()

    async def send_video(self, link, start):
        """Give VLC a link over its own connection."""
        self.vlc.reset()
        self.vlc.mark(start)
        self.sending()
        if not await self.vlc.send(type="openURL", url=link):
            self.log("VLC was not there to receive the video")

    async def open_vlc(self):
        # By name, because the Apple TV asks for permission when an app is opened with a link.
        began = time.monotonic()
        try:
            await self.remote.open(VLC_APP)
            self.opened = True
            self.log(f"opened VLC ({time.monotonic() - began:.1f}s)")
            return True
        except Exception as e:
            self.log("could not open VLC automatically:", describe(e))
            return False

    async def prepare(self, again=False):
        """Make sure that VLC is open and in front. Returns whether this PC can follow it."""
        self.leaving = False
        again = again or self.vlc.slept_at is not None  # the TV can show something else by now
        if self.remote.paired and (again or not (self.vlc.connected and (self.vlc.has_video or time.monotonic() - self.prepared < 10))):
            self.opening = asyncio.create_task(self.open_vlc())
            await self.opening  # a VLC that answers can be in the background
        following = await self.vlc.connect(self.CONNECT if self.remote.paired else 0)
        if following and self.trouble in ("unreachable", "remote-off"):
            self.say("")
        elif not following:
            self.say("unreachable" if self.opening and self.opening.done() and not self.opening.result() else "remote-off")
        self.prepared = time.monotonic()
        return following

    async def make_ready(self):
        """Something is going to play, but not known yet with which subtitles. Use that time."""
        self.begin()
        self.shown, self.base = None, 0
        self.room = asyncio.create_task(self.make_room())
        await self.room

    async def make_room(self):
        """Open VLC and close the last video, so that the next one can be sent. Returns whether this PC can follow it."""
        return await self.prepare() and await self.close_video()

    async def close_video(self, following=True):
        """Close the video, and make sure that VLC stays open. Returns whether this PC can follow it. When no other video is
        following and VLC is gone already, it stays away: someone may be using the TV for something else."""
        menu, self.no_picture = not self.no_picture, False
        if self.vlc.slept_at is not None:
            await self.vlc.is_back()  # menu may only reach a VLC that still has the video
        if self.vlc.phase == "idle" and (self.vlc.connected or not following):
            await self.vlc.clear()  # it may still be busy closing one
            if not following:
                return self.vlc.connected
            if self.vlc.ran_out and self.remote.paired:
                await self.go_home()
                return await self.prepare(True)
            return await self.prepare()
        if await self.stop_blind():
            return False
        if self.opening:
            await self.opening  # menu has to reach VLC, not another app
        self.prepared = -99.0  # someone may press back on the TV too, so the next video looks again whether VLC is in front
        closed = await self.vlc.clear(menu)
        if not self.vlc.connected:
            self.log("VLC quit while closing the video, so it opens again")
        elif (not closed or self.vlc.ran_out) and self.remote.paired:
            await self.go_home()  # it hangs, or the video ran out just before menu got there
        elif closed and not self.vlc.forced:
            return True  # it closed the way it should, so it is still in front
        return await self.prepare(True)

    async def go_home(self):
        """On the home screen of the TV, VLC's old screen is gone. So then the next video gets a picture."""
        self.log("closing VLC, and opening it again")
        self.vlc.ran_out = False
        try:
            await self.remote.press("home")
            await asyncio.sleep(1)
        except Unreachable as e:
            self.log(e)

    async def stop_blind(self):
        """Without Remote Playback, the only way to stop a video is the button of the remote."""
        if self.vlc.connected or self.vlc.lost or self.vlc.phase != "playing":
            return False
        await self.remote.press("stop")
        self.vlc.reset()
        return True

    def count_quit(self):
        """VLC may quit once in a minute. After that, opening it again doesn't help."""
        before, self.quit = self.quit, time.monotonic()
        if self.quit - before < 60:
            raise KeepsClosing("VLC keeps closing")

    def recover(self):
        """VLC quit after something that this PC asked for: open it again, at the same spot."""
        if not self.shown or self.is_preparing or self.stopping:
            return
        try:
            self.count_quit()
        except KeepsClosing as e:
            self.shown = None
            self.log(e)
            return self.say("keeps-closing")
        self.open(self.shown, self.place())
        self.say("reopening")

    def close_leftover(self):
        """A video from before this app was restarted: nobody can control it any more."""
        if not self.shown and not self.is_preparing:
            self.log("closing the video from last time")
            asyncio.create_task(self.halt())

    async def leave(self):
        """The app closes, or this PC was picked. VLC closes too, unless someone uses something else, or a video is wanted
        here again in the meantime."""
        self.leaving = True
        if self.stopping:
            self.stopping.cancel()
            self.stopping = None
        if self.shown or self.is_preparing or self.vlc.ours:
            self.generation += 1
            self.shown = None
            self.wish(False)
            self.links.forget()
            if self.vlc.slept_at is not None and await self.vlc.connect(2):
                await self.vlc.is_back()  # menu may only reach a VLC that still has the video
            if not await self.stop_blind():
                # Not ended after 4 seconds: the next video has to wait until this one is really closed.
                await asyncio.wait({asyncio.create_task(self.vlc.clear())}, timeout=4)
        there = self.opened and not self.vlc.has_video and self.vlc.connected and await self.vlc.answers(self.remote.host, self.vlc.port)
        if there and self.leaving:
            self.opened, self.prepared = False, -99.0  # so the next video opens it again
            await self.remote.press("home")
        if self.leaving:
            self.say("")

    def place(self):
        """Where the video is, in the original."""
        return self.base + self.vlc.position()

    def length(self):
        """How long the original is, or 0 when that isn't known yet."""
        known = self.lengths.get(self.wanted.link) if self.wanted else None
        return known or (0 if self.burned else self.vlc.duration)

    async def go(self, ms):
        """Move to a point in the video."""
        end = self.length()
        ms = max(0, min(ms, end - 2000) if end else ms)
        if self.is_preparing and not self.burned:
            self.goal = ms  # it starts there
            self.vlc.mark(ms)
        elif self.burned and self.shown:
            self.open(self.shown, ms)  # Stremio has to convert it from there
        elif self.vlc.slept_at is not None:
            self.vlc.skipped = self.vlc.lost_at = ms  # it goes there once it plays
            self.vlc.mark(ms)
        elif self.vlc.connected and self.vlc.has_video:
            await self.vlc.seek(ms)
        elif self.vlc.lost and not self.burned:
            self.vlc.lost_at = ms  # it goes on there when VLC is back

    async def reload(self):
        """Sound but no picture: close the video and open it again at the same place."""
        if self.wanted:
            at = self.place()
            self.distrust()
            self.open(self.wanted, at)

    def distrust(self):
        """VLC may play without its screen, so the video has to be opened again, and not closed with the menu button."""
        self.shown, self.no_picture = None, True
        self.wish(False)

    async def halt(self):
        """Stop whatever VLC plays, also if it didn't come from this PC."""
        self.generation += 1
        self.shown = None
        self.wish(False)
        self.say("")
        if self.vlc.phase != "idle":
            await self.close_video(following=False)
            self.say("")
        self.links.forget()
        self.log("stopped")

    async def confirm(self, generation):
        """The Apple TV asks "Open in VLC?" after a link. Press the selected button once, but never when VLC already has the link."""
        for attempt in range(13):
            self.check(generation)
            if await self.vlc.starts():
                return True
            if self.links.fetched or self.vlc.has_video:  # still loading. In VLC's player, select would pause.
                return True
            if attempt == 2:
                try:
                    await self.remote.press("select")
                    self.log("confirmed the question on the Apple TV")
                except Exception as e:
                    self.log("could not confirm the question on the Apple TV:", describe(e))
        return False

    async def order(self, command):
        """Pause or play. Before VLC answers, act as if it already did."""
        if not self.vlc.has_video:
            return  # VLC keeps its last video after closing it, and "play" would start that again, without a screen
        if self.vlc.slept_at is not None:
            self.asked = command
            if not self.is_returning:
                self.returning = asyncio.create_task(self.go_on())
            return
        if not await self.vlc.send(type=command):
            await self.remote.press(command)
        if command == "pause" and self.vlc.phase in ("playing", "loading"):
            self.vlc.turn("paused")
        elif command == "play" and self.vlc.phase == "paused":
            self.vlc.turn("playing" if self.vlc.started.is_set() else "loading")

    def woke(self, asleep):
        """This PC was asleep. Drop the old connections. Nothing opens by itself, because someone may be using the TV."""
        self.remote.drop()
        self.vlc.woke(asleep)
        if self.vlc.slept_at is not None and not self.is_preparing:
            self.wish(True)

    @property
    def is_returning(self):
        return self.returning is not None and not self.returning.done()

    async def go_on(self):
        """Someone pressed play or pause after a sleep. First find out what became of the video. When VLC doesn't have it
        any more, it opens again at the same spot."""
        video, generation = self.shown, self.generation
        try:
            there = await self.vlc.is_back()
            if generation != self.generation:
                return
            if self.asked == "pause":
                for _ in range(4):
                    await self.vlc.send(type="playing")
                    await asyncio.sleep(0.25)
                    if self.vlc.phase == "playing":  # otherwise it is paused already
                        self.wish(True)
                        await self.order("pause")
                        break
                return
            if there and self.vlc.slept_at is not None:
                there = await self.plays_on(generation)
            if generation == self.generation and not there and video:
                self.log("VLC doesn't go on with the video, so it opens again")
                self.shown = None
                self.open(video, self.place())
        except Replaced:
            pass
        except Exception as e:
            self.log("could not go on:", describe(e))

    async def plays_on(self, generation):
        """Let VLC go on after a sleep. Returns whether it does, with the right video. One that closed in the meantime starts
        its last video at the beginning, with sound but no picture."""
        await self.prepare()
        self.check(generation)
        if self.paused:
            return True  # someone changed their mind
        was, at = self.vlc.slept_at, self.place() - self.base
        if was is None or not self.vlc.has_video:
            return self.vlc.has_video
        self.vlc.slept_at = None
        self.vlc.started.clear()
        await self.order("play")
        moves = await self.vlc.starts(8)
        self.check(generation)
        if self.paused:
            if self.vlc.phase != "paused":
                await self.order("pause")
            return True
        now = self.vlc.position()
        if moves and was > 10_000 and now > was - 3000:  # near the beginning, the two look the same
            if abs(at - was) > 1000:
                await self.vlc.seek(at)  # someone skipped in the meantime
            return True
        if moves:
            self.distrust()
        self.vlc.mark(at)
        return False

    def wish(self, paused):
        """Someone wants it paused or playing. What VLC does by itself never comes here."""
        self.paused = paused
        if self.insisting:
            self.insisting.cancel()
            self.insisting = None

    def heard(self, paused):
        """VLC paused or went on, and this PC didn't just ask for it."""
        if paused == self.paused:
            return
        if self.insisting and not self.insisting.done():  # it hears the command again
            if paused and self.settling():
                self.log(f"VLC paused by itself, {time.monotonic() - self.started:.1f}s after the video was asked for")
            return
        self.log("paused on the TV" if paused else "went on, on the TV")
        self.wish(paused)

    def insist(self, command, going):
        """For as long as this goes on, give the command again when VLC does the opposite, at most twice."""
        self.wish(command == "pause")
        if self.is_returning or self.is_preparing and (command == "pause" or self.sent != self.generation):
            return  # VLC doesn't have this video yet, and it pauses as soon as it plays
        self.insisting = asyncio.create_task(self._insist(command, going))

    async def _insist(self, command, going):
        times, sent = 0, 0.0
        while times < 2 and going():
            await asyncio.sleep(0.1)
            if self.vlc.phase == ("playing" if command == "pause" else "paused") and time.monotonic() - sent > self.vlc.LATE:
                times, sent = times + 1, time.monotonic()
                try:
                    await self.order(command)
                except Unreachable as e:
                    self.log(e)
        if self.vlc.phase in ("playing", "paused"):
            self.paused = self.vlc.phase == "paused"  # after that, the TV is right

    def settling(self):
        """While a video opens and jumps to its place, VLC sometimes pauses by itself."""
        return self.is_preparing or self.shown is not None and time.monotonic() - self.arrived < 5

    def keep_playing(self):
        """VLC can pause by itself while a video opens. Nobody asked for that, so play again."""
        if not self.paused and self.settling():
            self.insist("play", self.settling)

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

    async def volume(self, button):
        """The same volume buttons as on the Apple TV remote. Needs pairing, because VLC has no volume control."""
        if self.remote.paired:
            await self.remote.press(button)

    def stop(self):
        """Stremio stops before every skip, so wait a moment to see if a new start follows."""
        self.generation += 1
        self.wish(False)
        self.say("")
        if self.stopping:
            self.stopping.cancel()
        if self.shown or self.vlc.phase != "idle":
            self.stopping = asyncio.create_task(self._stop())

    async def _stop(self):
        await asyncio.sleep(1.5)
        self.stopping = None
        await self._close()

    def finish(self):
        """The video is almost over. Close it before it runs out, because after that VLC shows no picture of the next one."""
        self.generation += 1
        self.wish(False)
        asyncio.create_task(self._close())

    async def _close(self):
        self.shown, generation = None, self.generation
        try:
            await self.close_video(following=False)
        except Exception as e:
            self.log("could not stop VLC:", describe(e))
        if generation == self.generation:  # otherwise the next video is already loading
            self.links.forget()

    @property
    def is_preparing(self):
        return self.preparing == self.generation

    def state(self):
        """loading, playing, paused or stopped."""
        if self.is_preparing or self.is_returning:
            return "loading"
        if self.stopping:
            return "stopped"
        if self.vlc.lost:
            return "loading"
        if not self.vlc.ours:
            return "stopped"  # a video from somewhere else
        if self.vlc.phase == "paused" and not self.paused:
            return "loading"  # nobody asked for that, so it goes on in a moment
        return {"idle": "stopped", "closing": "stopped", "opening": "loading"}.get(self.vlc.phase, self.vlc.phase)

    def connect_in_time(self):
        """Near the end, the button that closes the video has to work at once. Connecting can take seconds."""
        left = self.vlc.remaining()
        if self.remote.paired and not self.remote.atv and left is not None and left < self.NEAR and (not self.connecting or self.connecting.done()):
            async def connect():
                try:
                    await self.remote.connect()
                except Exception as e:
                    self.log("could not connect:", describe(e))
                    await asyncio.sleep(3)
            self.connecting = asyncio.create_task(connect())

    def is_almost_over(self):
        """Whether it has to close now, before it runs out. Not when only VLC itself can close it, or when Stremio converts
        it, because then its length isn't sure."""
        left = self.vlc.remaining()
        return self.remote.paired and not self.burned and not self.is_preparing and left is not None and left < self.ALMOST

    def is_active(self):
        """Whether VLC has a video that came from here."""
        return self.shown is not None and self.state() in ("playing", "paused")

    def position(self):
        # Stremio adds the starting point itself, because it expects a converted video that begins there.
        return max(0, self.vlc.position() - self.offset)
