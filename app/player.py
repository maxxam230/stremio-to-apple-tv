"""One Apple TV as a player: gets a video to it and moves, pauses or closes it."""
import asyncio
import re
import secrets
import time
from collections import namedtuple
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import aiohttp

import base
import media
from appletv import Remote, Unreachable, VLC_APP
from base import address_for, hms, log, without_links
from vlc import Vlc


VIDEO_EXT = re.compile(r"\.(mkv|mp4|avi|webm|mov|ts|m4v)$", re.I)

Video = namedtuple("Video", "link subs delay audio", defaults=("", 0, ""))  # what to play, and how


class RemoteOff(Exception):
    """VLC isn't open, or its Remote Playback is off."""


class KeepsClosing(Exception):
    """VLC quit twice within a minute."""


class Replaced(Exception):
    """Something else was asked for in the meantime."""


class Player:
    """One Apple TV as a player. Its state comes from what is being prepared and from what VLC does."""

    CONNECT = 12  # seconds for VLC to open

    def __init__(self, session, tv):
        self.session = session
        self.tv = tv
        self.name = tv["name"]
        self.udn = f"uuid:{tv['id']}"
        self.remote = Remote(tv)
        self.vlc = Vlc(session, self.remote, tv)
        self.source = None  # the video that this PC loads in advance
        self.tracks = {}  # video -> numbers of its audio tracks in the file
        self.vlc.on_pause = self.heard
        self.vlc.on_quit = self.recover
        self.vlc.on_found = self.close_leftover
        self.shared = {}  # token -> link that only works on this PC, or prepared subtitles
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
        self.insisting = None  # the task that repeats a command when VLC does the opposite
        self.changing = ""  # what is different about the video that opens again: audio or subtitles
        self.arrived = -99.0  # when the last video played at its place
        self.sent = -1  # the generation that VLC has a link of
        self.generation = 0  # goes up with every new video and every stop
        self.preparing = -1  # the generation of the video that is on its way
        self.stopping = None
        self.started = 0.0
        self.fetched = False  # whether the Apple TV has asked this PC for something from the last link
        self.trouble, self.detail = "", ""  # what is wrong: unreachable, remote-off, reopening, keeps-closing, confirm, refused or failed

    def log(self, *parts):
        log(f"{self.name}:", *parts)

    def say(self, trouble, detail=""):
        self.trouble, self.detail = trouble, without_links(detail)

    # -- links ---------------------------------------------------------------
    def load_ahead(self, video):
        """Start loading this video on the PC."""
        if self.source is None or self.source.link != video:
            if self.source:
                self.source.close()
            self.source = media.Source(self.session, video, self.log)
        return self.source

    async def one_track(self, video, audio):
        """Let VLC see only the chosen audio track. Returns False if that takes a conversion."""
        source = self.load_ahead(video)
        source.patches = {}
        number = int(audio.split(":")[1])
        try:
            if number in self.tracks.get(video, []):
                return await asyncio.wait_for(source.only_audio(self.tracks[video].index(number) + 1), 12)
        except Exception as e:
            self.log("could not pick the audio track in the file:", e or type(e).__name__)
        return False

    async def usual_track(self, video):
        """Stremio starts with the first audio track, but VLC with the one that the file prefers. Make them agree."""
        source = self.load_ahead(video)
        source.patches = {}
        try:
            if len(self.tracks.get(video, [])) > 1 and await asyncio.wait_for(source.prefers_other_audio(), 2):
                await asyncio.wait_for(source.only_audio(1), 2)
        except Exception:
            source.patches = {}  # then VLC chooses

    async def ask(self, video):
        """A video that the server refuses must not go to VLC, which would close it again without saying why."""
        try:
            await asyncio.wait_for(self.load_ahead(video).open(), 12)
        except media.Refused:
            raise
        except Exception as e:  # a slow server may still answer when VLC asks
            self.log("the video can't be loaded yet:", without_links(e) or type(e).__name__)

    def forget(self):
        """Give the memory with the loaded part back."""
        if self.source:
            self.source.close()

    def address(self):
        return f"http://{address_for(self.remote.host)}:{base.PORT}/share"

    def link(self, url, converted=False):
        """A link to this PC, which passes the video on. Without the Apple TV asking for it, nothing is loaded."""
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            raise RuntimeError("Unsupported link")
        token = secrets.token_hex(12)
        self.shared[token] = url if converted else self.load_ahead(url)
        ext = VIDEO_EXT.search(parts.path)
        return f"{self.address()}/{token}/video{ext.group(0).lower() if ext else '.mkv'}"

    async def subtitles(self, url, delay_ms):
        """Fetch subtitles, turn them into UTF-8, apply Stremio's delay and serve them from here."""
        async with media.fetch(self.session, url, timeout=aiohttp.ClientTimeout(total=8)) as r:
            r.raise_for_status()
            raw = b""
            async for part in r.content.iter_chunked(65536):
                raw += part
                if len(raw) > 5_000_000:
                    raise RuntimeError("Subtitle file is too big")
        for encoding in ("utf-8-sig", "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "cp1252", "latin-1"):
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if "-->" not in text and "[Script Info]" not in text:
            raise RuntimeError("Unknown subtitle format")
        if delay_ms and "-->" in text:
            text = shift_subtitles(text, delay_ms)
        ext = "vtt" if text.lstrip().startswith("WEBVTT") else "ass" if "[Script Info]" in text else "srt"
        token = secrets.token_hex(12)
        self.shared[token] = text.encode("utf-8")
        return f"{self.address()}/{token}/subtitles.{ext}"

    # -- commands from Stremio -----------------------------------------------
    def load(self, uri, meta):
        self.uri, self.meta, self.shown = uri, meta, None

    async def cast(self):
        if not self.uri:
            raise RuntimeError("Nothing to play")
        if self.state() == "paused" and self.shown:
            return await self.play()
        self.wish(False)
        self.log("Stremio started a cast")
        # Answer Stremio right away. Opening VLC can take longer than Stremio waits.
        asyncio.create_task(self.attempt(self.begin(), *self.casting()))

    def casting(self):
        """What Stremio's cast button asks for."""
        # Stremio casts a converted version of the video. Its link names the original, which VLC plays better.
        query = parse_qs(urlsplit(self.uri).query) if "/transcode" in urlsplit(self.uri).path else {}
        first = lambda key: (query.get(key) or [""])[0]
        number = lambda key: float(first(key)) if re.fullmatch(r"-?\d+(\.\d+)?", first(key)) else 0.0
        self.offset = number("time") * 1000 if query else 0
        return Video(first("video") or self.uri, first("subtitles"), number("subtitlesDelay") * 1000), number("time") * 1000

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
        try:
            await self._show(generation, video, start)
        except Replaced:
            pass
        except Exception as e:  # shown in the window
            if generation == self.generation:
                self.preparing, self.shown = -1, None
                self.log("could not play:", e or type(e).__name__)
                kind = {Unreachable: "unreachable", RemoteOff: "remote-off", KeepsClosing: "keeps-closing", media.Refused: "refused"}.get(type(e), "failed")
                self.say(kind, e or type(e).__name__)
                self.forget()

    async def _show(self, generation, wanted, start):
        began = time.monotonic()
        video, subs, delay, audio = wanted

        # Skipping within the same video: move VLC instead of opening everything again.
        if self.shown == wanted and self.vlc.connected and self.vlc.has_video and not self.burned:
            self.preparing = -1
            await self.vlc.seek(start)
            await self.order("pause" if self.paused else "play")
            self.say("")
            self.log("skipped to", hms(start))
            return

        self.wanted, self.base, self.burned, self.shown = wanted, 0, False, None
        self.goal = start  # skipping while it loads changes this
        self.vlc.mark(start)
        self.shared.clear()
        sub_link = ""
        if subs:
            try:
                sub_link = await self.subtitles(subs, delay)
            except Exception as e:
                self.log("could not load the subtitles:", e or type(e).__name__)
        self.check(generation)
        room, self.room = self.room, None
        following = room and await room and self.vlc.connected and self.vlc.phase == "idle" or await self.make_room()
        self.check(generation)
        if not following and not self.remote.paired:
            raise RemoteOff("VLC is not open, or its Remote Playback is off")
        await self.ask(video)
        self.check(generation)
        self.vlc.mark(self.goal)

        convert_audio = False
        if audio:
            convert_audio = not await self.one_track(video, audio)
        else:
            await self.usual_track(video)
        self.check(generation)
        playing, link = False, ""
        if (sub_link and not self.link_failures and self.tv.get("link_failures", 0) < 3 and not convert_audio) or not following:
            # Only a link can carry a subtitle file, and only a link works without Remote Playback.
            if self.remote.paired:
                launch = f"vlc-x-callback://x-callback-url/stream?url={quote(self.link(video), safe='')}"
                if sub_link:
                    launch += f"&sub={quote(sub_link, safe='')}"
                self.say("confirm")
                self.sending()
                await self.remote.open(launch)
                self.log("sent the video", "with subtitles" if sub_link else "")
                playing = following and await self.confirm(generation)
                self.check(generation)
                if following:
                    # A TV that keeps refusing the link gets the drawn-in subtitles right away.
                    self.link_failures = 0 if playing else 1
                    self.tv["link_failures"] = 0 if playing else self.tv.get("link_failures", 0) + 1
                    base.save_config()
        if following and not playing:
            source, start = video, self.goal
            if sub_link or convert_audio:
                self.log("Stremio converts the video", "for the audio track" if convert_audio else "to draw the subtitles into the picture")
                source, self.burned, self.base = converted_link(video, subs if sub_link else "", delay, audio, start), True, start
            self.say("")
            link = self.link(source, self.burned)
            await self.send_video(link, start)
            if start > 1000 and not self.burned:
                self.vlc.settled = time.monotonic() + 60  # it begins at 0:00, and moves to the right place in a moment
            self.log("sent the video to VLC", "(converted by Stremio)" if self.burned else "")

        self.shown = wanted
        if not following:
            # No Remote Playback: the video plays, but this PC can't follow or move it.
            self.vlc.mark(0)
            self.offset, self.preparing = 0, -1
            self.vlc.turn("playing")
            self.log("Remote Playback is off in VLC, so the time in Stremio is a guess" + (" and the video starts at the beginning" if start > 5000 else ""))
            return
        try:
            tries, sent = 1, time.monotonic()
            for _ in range(90):
                self.check(generation)
                if self.vlc.why == "failed" and self.vlc.phase == "idle":
                    raise RuntimeError("VLC could not open this video")
                gone = not self.vlc.connected
                if link and tries < 4 and (gone or (not self.fetched and time.monotonic() - sent > 8)):
                    # It quit, or was still busy closing the previous video and missed the new one.
                    self.log("VLC quit, so it opens again" if gone else "VLC did not react, so it gets the video again")
                    if gone:
                        self.count_quit()
                    if not await self.prepare(True):
                        raise RuntimeError("VLC could not be opened again")
                    self.check(generation)
                    self.vlc.mark(self.goal)
                    await self.send_video(link, start)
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
        if self.burned:
            self.offset = 0
            if start > 5000 and self.vlc.time > start / 2:
                self.base = 0  # this VLC counts from the start of the original
        else:
            if self.vlc.duration:
                self.lengths[video] = self.vlc.duration
            if self.goal > 1000:
                await self.vlc.seek(self.goal)
        self.preparing, self.arrived = -1, time.monotonic()
        self.say("")
        self.log(f"playing after {time.monotonic() - began:.1f}s")
        if self.paused:
            await self.order("pause")

    def sending(self):
        """VLC gets a link now."""
        self.fetched, self.sent = False, self.generation
        self.vlc.turn("opening")
        self.keep_playing()

    async def send_video(self, link, start):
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
            self.log("could not open VLC automatically:", e or type(e).__name__)
            return False

    async def prepare(self, again=False):
        """Make sure that VLC is open and in front. Returns whether this PC can follow it."""
        if self.remote.paired and (again or not (self.vlc.connected and (self.vlc.has_video or time.monotonic() - self.prepared < 10))):
            self.opening = asyncio.create_task(self.open_vlc())
            # If VLC answers, it is open already. Then the TV only has to bring it to the front, in the meantime.
            if again or not self.vlc.connected or not await self.vlc.answers(self.remote.host, self.vlc.port):
                await self.opening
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

    async def close_video(self):
        """Close the video, and make sure that VLC stays open. Returns whether this PC can follow it."""
        menu, self.no_picture = not self.no_picture, False
        if self.vlc.phase == "idle" and self.vlc.connected:
            await self.vlc.clear()  # it may still be busy closing one
            return True
        if await self.stop_blind():
            return False
        if self.opening:
            await self.opening  # menu has to reach VLC, not another app
        closed = await self.vlc.clear(menu)
        if not self.vlc.connected:
            self.log("VLC quit while closing the video, so it opens again")
        elif not closed and self.remote.paired:
            # VLC hangs. On the home screen of the TV its old screen is gone, so then the next video gets a picture.
            self.log("closing VLC, and opening it again")
            try:
                await self.remote.press("home")
                await asyncio.sleep(1)
            except Unreachable as e:
                self.log(e)
        return await self.prepare(not closed or not self.vlc.connected)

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

    async def leave(self, home):
        """The app closes: this PC sends the video, so it can't go on. VLC closes too, unless someone uses something else."""
        if self.shown or self.is_preparing or self.vlc.ours:
            self.generation += 1
            if not await self.stop_blind():
                try:
                    await asyncio.wait_for(self.vlc.clear(), 4)
                except asyncio.TimeoutError:
                    pass  # it goes on closing by itself
        if home and self.opened and not self.vlc.has_video and self.vlc.connected and await self.vlc.answers(self.remote.host, self.vlc.port):
            await self.remote.press("home")

    def place(self):
        """Where the video is, in the original."""
        return self.base + self.vlc.position()

    def length(self):
        known = self.lengths.get(self.wanted[0]) if self.wanted else None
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
            await self.close_video()
            self.say("")
        self.forget()
        self.log("stopped")

    async def confirm(self, generation):
        """The Apple TV asks "Open in VLC?" after a link. Press the selected button once, but never when VLC already has the link."""
        for attempt in range(13):
            self.check(generation)
            if await self.vlc.starts():
                return True
            if self.fetched or self.vlc.has_video:  # still loading. In VLC's player, select would pause.
                return True
            if attempt == 2:
                try:
                    await self.remote.press("select")
                    self.log("confirmed the question on the Apple TV")
                except Exception as e:
                    self.log("could not confirm the question on the Apple TV:", e or type(e).__name__)
        return False

    async def order(self, command):
        """Pause or play. Before VLC answers, act as if it already did."""
        if not await self.vlc.send(type=command):
            await self.remote.press(command)
        if command == "pause" and self.vlc.phase in ("playing", "loading"):
            self.vlc.turn("paused")
        elif command == "play" and self.vlc.phase == "paused":
            self.vlc.turn("playing" if self.vlc.started.is_set() else "loading")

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
        if self.is_preparing and (command == "pause" or self.sent != self.generation):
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
        if not self.paused and self.settling():
            self.insist("play", self.settling)

    async def play(self):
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
        self.stopping, self.shown = None, None
        generation = self.generation
        try:
            await self.close_video()
        except Exception as e:
            self.log("could not stop VLC:", e or type(e).__name__)
        if generation == self.generation:  # otherwise the next video is already loading
            self.forget()

    @property
    def is_preparing(self):
        return self.preparing == self.generation

    def state(self):
        """loading, playing, paused or stopped."""
        if self.is_preparing:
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

    def is_active(self):
        """Whether VLC has a video that came from here."""
        return self.shown is not None and self.state() in ("playing", "paused")

    def position(self):
        # Stremio adds the starting point itself, because it expects a converted video that begins there.
        return max(0, self.vlc.position() - self.offset)


def converted_link(video, subs, delay, audio, start):
    """Stremio's own converter, which can draw subtitles into the picture and pick an audio track."""
    query = {"video": video, "time": round(start / 1000)}
    if subs:
        query.update(subtitles=subs, subtitlesDelay=delay / 1000)
    if audio:
        query["audioTrack"] = audio
    return "http://127.0.0.1:11470/casting/transcode.mp4?" + urlencode(query)


def shift_subtitles(text, ms):
    def move(m):
        h, mi, s, sep, f = int(m[1] or 0), int(m[2]), int(m[3]), m[4], int(m[5])
        t = max(0, ((h * 60 + mi) * 60 + s) * 1000 + f + int(ms))
        return f"{t // 3600000:02}:{t // 60000 % 60:02}:{t // 1000 % 60:02}{sep}{t % 1000:03}"
    return "\n".join(re.sub(r"(?:(\d+):)?(\d\d):(\d\d)([.,])(\d{3})", move, line) if "-->" in line else line for line in text.splitlines())
