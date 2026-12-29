"""One Apple TV as a player: gets a video to it and moves, pauses or closes it."""
import asyncio
import re
import secrets
import time
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import aiohttp

import base
import media
from appletv import Remote, VLC_APP
from base import address_for, hms, log, without_links
from vlc import Vlc


VIDEO_EXT = re.compile(r"\.(mkv|mp4|avi|webm|mov|ts|m4v)$", re.I)


class Player:
    """What Stremio is casting now, and how it gets to the TV."""

    def __init__(self, session, tv):
        self.session = session
        self.tv = tv
        self.name = tv["name"]
        self.udn = f"uuid:{tv['id']}"
        self.remote = Remote(tv)
        self.vlc = Vlc(session, self.remote, tv)
        self.source = None  # the video that this PC loads in advance
        self.tracks = {}  # video -> numbers of its audio tracks in the file
        self.activity = ("", 0.0)  # what was done on the TV itself, and when
        self.vlc.on_remote = self.noticed
        self.shared = {}  # token -> link that only works on this PC, or prepared subtitles
        self.uri = ""
        self.meta = ""
        self.state = "NO_MEDIA_PRESENT"
        self.offset = 0
        self.showing = None  # (video, subtitles, delay, audio track) that VLC has open
        self.wanted = None  # the same, for what should play now
        self.burned = False  # whether Stremio converts the video, for its subtitles or audio track
        self.base = 0  # where a converted video begins
        self.goal = 0  # where the video that is loading should start
        self.halted = False  # stopped from the app
        self.lengths = {}  # video -> duration
        self.link_failures = 0
        self.prepared = 0.0
        self.hold = False  # pause as soon as it plays
        self.generation = 0
        self.stopping = None
        self.started = 0.0
        self.fetched = False  # whether the Apple TV has asked this PC for something from the last link
        self.note = ("", False)  # what the window shows, and whether it is a problem

    def log(self, *parts):
        log(f"{self.name}:", *parts)

    def say(self, text, problem=False):
        self.note = (without_links(text), problem)

    def noticed(self, text):
        self.activity = (text, time.monotonic())
        self.log(text)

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
        async with self.session.get(url, timeout=aiohttp.ClientTimeout(total=8)) as r:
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
        self.uri, self.meta = uri, meta
        self.state = "STOPPED"

    async def play(self):
        if not self.uri:
            raise RuntimeError("Nothing to play")
        if self.current_state() == "PAUSED_PLAYBACK":
            return await self.resume()
        if self.stopping:
            self.stopping.cancel()
            self.stopping = None
        self.generation += 1
        self.started = time.monotonic()
        self.state = "TRANSITIONING"
        self.log("Stremio started a cast")
        self.say(f"Preparing the video for {self.name}…")
        # Answer Stremio right away. Opening VLC can take longer than Stremio waits.
        asyncio.create_task(self.attempt(self.generation, *self.casting()))

    def casting(self):
        """What Stremio's cast button asks for."""
        # Stremio casts a converted version of the video. Its link names the original, which VLC plays better.
        query = parse_qs(urlsplit(self.uri).query) if "/transcode" in urlsplit(self.uri).path else {}
        first = lambda key: (query.get(key) or [""])[0]
        number = lambda key: float(first(key)) if re.fullmatch(r"-?\d+(\.\d+)?", first(key)) else 0.0
        self.offset = number("time") * 1000 if query else 0
        return first("video") or self.uri, first("subtitles"), number("subtitlesDelay") * 1000, "", number("time") * 1000

    def open(self, video, subs="", delay=0, audio="", start=0):
        """Play a video on the TV. Returns right away. An audio track means that Stremio has to convert the video."""
        if self.stopping:
            self.stopping.cancel()
            self.stopping = None
        self.generation += 1
        self.uri, self.offset = "", 0
        self.started = time.monotonic()
        self.state, self.halted = "TRANSITIONING", False
        self.say(f"Preparing the video for {self.name}…")
        asyncio.create_task(self.attempt(self.generation, video, subs, delay, audio, start))

    async def attempt(self, generation, *what):
        try:
            await self._show(generation, *what)
        except Exception as e:  # shown in the window
            if generation == self.generation:
                self.state = "STOPPED"
                self.showing = None
                self.log("could not play:", e or type(e).__name__)
                self.say(f"Could not play on {self.name}: {e or type(e).__name__}", True)

    async def _show(self, generation, video, subs, delay, audio, start):
        began = time.monotonic()
        wanted = (video, subs, delay, audio)

        # Skipping within the same video: move VLC instead of opening everything again.
        if self.showing == wanted and self.vlc.connected and self.vlc.active and not self.burned:
            await self.vlc.seek(start)
            await self.vlc.send(type="play")
            self.state = "PLAYING"
            self.say("")
            self.log("skipped to", hms(start))
            return

        self.wanted, self.base, self.burned, self.showing = wanted, 0, False, None
        self.goal = start  # skipping while it loads changes this
        self.vlc.mark(start)
        self.shared.clear()
        sub_link = ""
        if subs:
            try:
                sub_link = await self.subtitles(subs, delay)
            except Exception as e:
                self.log("could not load the subtitles:", e or type(e).__name__)
        if generation != self.generation:
            return
        following = await self.prepare()
        if generation != self.generation:
            return
        if not following and not self.remote.paired:
            raise RuntimeError("open VLC on it and switch on Remote Playback, then try again")
        if following:
            following = await self.close_video()
        self.vlc.mark(self.goal)
        if generation != self.generation:
            return

        convert_audio = False
        if audio:
            convert_audio = not await self.one_track(video, audio)
            if generation != self.generation:
                return
        else:
            await self.usual_track(video)
            if generation != self.generation:
                return
        playing, link = False, ""
        if (sub_link and not self.link_failures and self.tv.get("link_failures", 0) < 3 and not convert_audio) or not following:
            # Only a link can carry a subtitle file, and only a link works without Remote Playback.
            if self.remote.paired:
                launch = f"vlc-x-callback://x-callback-url/stream?url={quote(self.link(video), safe='')}"
                if sub_link:
                    launch += f"&sub={quote(sub_link, safe='')}"
                self.fetched = False
                self.say(f"If {self.name} asks to open VLC, choose Open.")
                self.vlc.opening = True
                await self.remote.open(launch)
                self.log("sent the video", "with subtitles" if sub_link else "")
                playing = following and await self.confirm(generation)
                if generation != self.generation:
                    return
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
            self.say(f"Starting the video on {self.name}…")
            link = self.link(source, self.burned)
            await self.send_video(link, start)
            if start > 1000 and not self.burned:
                self.vlc.settled = time.monotonic() + 60  # it begins at 0:00, and moves to the right place in a moment
            self.log("sent the video to VLC", "(converted by Stremio)" if self.burned else "")

        self.showing = wanted
        if not following:
            # No Remote Playback: the video plays, but this PC can't follow or move it.
            self.vlc.opening = False
            self.vlc.mark(0)
            self.offset = 0
            self.vlc.playing = True
            self.state = "PLAYING"
            self.log("Remote Playback is off in VLC, so the time in Stremio is a guess" + (" and the video starts at the beginning" if start > 5000 else ""))
            return
        try:
            tries, sent = 1, time.monotonic()
            for _ in range(90):
                if generation != self.generation:
                    return
                gone = not self.vlc.connected
                if link and tries < 4 and (gone or (not self.fetched and time.monotonic() - sent > 8)):
                    # It quit, or was still busy closing the previous video and missed the new one.
                    self.log("VLC quit, so it opens again" if gone else "VLC did not react, so it gets the video again")
                    if not await self.prepare(True):
                        raise RuntimeError("VLC could not be opened again")
                    if generation != self.generation:
                        return
                    self.vlc.mark(self.goal)
                    await self.send_video(link, start)
                    tries, sent = tries + 1, time.monotonic()
                await self.vlc.send(type="playing")
                try:
                    await asyncio.wait_for(self.vlc.waiter.wait(), 0.5)
                    break
                except asyncio.TimeoutError:
                    pass
            else:
                raise RuntimeError("VLC did not start the video")
        except Exception:
            self.vlc.opening = False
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
        self.state = "PLAYING"
        self.say("")
        self.log(f"playing after {time.monotonic() - began:.1f}s")
        if self.hold:
            self.hold = False
            await self.pause()

    async def send_video(self, link, start):
        self.vlc.reset()
        self.vlc.mark(start)
        self.vlc.opening, self.fetched = True, False
        if not await self.vlc.send(type="openURL", url=link):
            self.log("VLC was not there to receive the video")

    async def prepare(self, again=False):
        """Open VLC. Returns whether this PC can follow it."""
        if self.remote.paired and (again or not (self.vlc.connected and (self.vlc.active or time.monotonic() - self.prepared < 10))):
            # By name, because the Apple TV asks for permission when an app is opened with a link.
            self.say(f"Opening VLC on {self.name}…")
            began = time.monotonic()
            try:
                await self.remote.open(VLC_APP)
                self.log(f"opened VLC ({time.monotonic() - began:.1f}s)")
            except Exception as e:
                self.log("could not open VLC automatically:", e or type(e).__name__)
        following = await self.vlc.connect(12 if self.remote.paired else 0)
        self.prepared = time.monotonic()
        return following

    async def make_ready(self):
        """Open VLC and close the previous video, before the next one can be sent."""
        self.generation += 1
        self.state, self.showing, self.halted, self.base = "TRANSITIONING", None, False, 0
        if await self.prepare():
            await self.close_video()

    async def close_video(self):
        """Close the previous video, and make sure that VLC is still there for the next one."""
        closes = self.vlc.active or self.vlc.opening
        await self.vlc.clear()
        if not self.vlc.connected:
            self.log("VLC quit while closing the previous video, so it opens again")
        return await self.prepare(True) if closes or not self.vlc.connected else True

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
        if self.state == "TRANSITIONING" and not self.burned:
            self.goal = ms  # it starts there
            self.vlc.mark(ms)
        elif self.burned and self.showing:
            self.open(*self.showing, ms)  # Stremio has to convert it from there
        elif self.vlc.connected and (self.vlc.active or self.vlc.opening):
            await self.vlc.seek(ms)
        elif self.vlc.lost and not self.burned:
            self.vlc.mark(ms)  # it goes on there when VLC is back

    async def reload(self):
        """Close the video and open it again at the same place."""
        if self.wanted:
            at, self.showing = self.place(), None
            self.open(*self.wanted, at)

    async def halt(self):
        """Stop whatever VLC plays, also if it didn't come from this PC."""
        self.generation += 1
        self.state, self.showing, self.hold, self.halted = "STOPPED", None, False, True
        self.say("")
        if self.vlc.connected:
            await self.vlc.clear()
        elif self.remote.paired:
            await self.remote.press("stop")
            self.vlc.reset()
        self.forget()
        self.log("stopped")

    async def confirm(self, generation):
        """The Apple TV asks "Open in VLC?" after a link. Press the selected button once, but never when VLC already has the link."""
        for attempt in range(13):
            if generation != self.generation:
                return False
            await self.vlc.send(type="playing")
            try:
                await asyncio.wait_for(self.vlc.waiter.wait(), 0.5)
                return True
            except asyncio.TimeoutError:
                pass
            if self.fetched:
                return True  # still loading
            if attempt == 2 and not self.vlc.active:
                try:
                    await self.remote.press("select")
                    self.log("confirmed the question on the Apple TV")
                except Exception as e:
                    self.log("could not confirm the question on the Apple TV:", e or type(e).__name__)
        return False

    async def resume(self):
        if not await self.vlc.send(type="play"):
            await self.remote.press("play")
            self.vlc.mark(self.vlc.position())
        self.vlc.playing = True
        self.state = "PLAYING"

    async def toggle(self):
        await (self.pause() if self.current_state() == "PLAYING" else self.resume())

    async def skip(self, ms):
        """Skips count from the latest position, so quick presses add up."""
        await self.go(self.place() + ms)

    async def volume(self, button):
        """The same volume buttons as on the Apple TV remote. Needs pairing, because VLC has no volume control."""
        if self.remote.paired:
            await self.remote.press(button)

    async def pause(self):
        if not await self.vlc.send(type="pause"):
            await self.remote.press("pause")
            self.vlc.mark(self.vlc.position())
        self.vlc.playing = False
        self.state = "PAUSED_PLAYBACK"

    def stop(self):
        """Stremio stops before every skip, so wait a moment to see if a new start follows."""
        self.generation += 1
        self.state = "STOPPED"
        if not self.note[1]:
            self.say("")
        if self.stopping:
            self.stopping.cancel()
        if self.showing or self.vlc.active or self.vlc.opening:
            self.stopping = asyncio.create_task(self._stop())

    async def _stop(self):
        await asyncio.sleep(1.5)
        self.stopping = None
        self.showing = None
        if self.vlc.connected:
            await self.vlc.clear()
        elif self.remote.paired:
            try:
                await self.remote.press("stop")
            except Exception as e:
                self.log("could not stop VLC:", e or type(e).__name__)
            self.vlc.reset()
        self.forget()

    def is_active(self):
        return self.current_state() in ("PLAYING", "PAUSED_PLAYBACK")

    def current_state(self):
        if self.state in ("PLAYING", "PAUSED_PLAYBACK") and self.vlc.connected:
            if not self.vlc.active:
                return "STOPPED"
            return "PLAYING" if self.vlc.playing else "PAUSED_PLAYBACK"
        return self.state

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
