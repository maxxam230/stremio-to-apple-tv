"""Lets the TV play whatever is played in Stremio, without the cast button."""
import asyncio
import json
import time
from dataclasses import dataclass

import aiohttp

import base
import stremio
from links import Video, original
from media import Refused
from page import Page


def log(*parts):
    base.log("Stremio:", *parts)


@dataclass
class Session:
    """The video that Stremio plays on the TV. Times are in milliseconds."""
    id: int
    video: str
    at: float
    stage: str = "choosing"  # its subtitles and audio track, and then loading, playing or over
    length: int = 0
    tracks: list | None = None  # audio tracks, once Stremio's server has found them
    audio: str = ""
    why: str = ""  # why it is over: ended, tv (someone stopped it there) or app


def is_text(value):
    return isinstance(value, str)


def is_yes_or_no(value):
    return isinstance(value, bool)


# Everything that Stremio's page may say, and what has to be in it
SAYS = {"load": {"id": base.is_number, "url": is_text, "start": base.is_number}, "stop": {"id": base.is_number}, "pause": {"value": is_yes_or_no}, "seek": {"to": base.is_number},
        "skip": {"by": base.is_number}, "volume": {"up": is_yes_or_no}, "audio": {"track": base.is_number}}


def understood(m):
    """Whether this is something that the page may say, with values that can be right."""
    parts = SAYS.get(m.get("type")) if isinstance(m, dict) and is_text(m.get("type")) else None
    return parts is not None and all(right(m.get(name)) for name, right in parts.items())


class Follower:
    """Follows what Stremio plays, gives it to the chosen Apple TV, and tells Stremio what the TV does."""

    current = None  # the only one there is, for the cast menu and the keyboard

    def __init__(self, manager):
        Follower.current = self
        self.manager = manager
        self.page = Page(manager.session)
        self.chosen = "pc"  # the id of an Apple TV, or pc. Every start of the app begins on this PC, so this isn't saved.
        self.on = False  # connected to Stremio's page
        self.state = "closed"  # on, or why not: closed, restart, starting, failed, unsupported, cut (closed during a video) or reconnecting
        self.dropped = 0.0  # when the link was lost
        self.moving = False  # another Apple TV was chosen during a video
        self.launched = 0.0
        self.closing = False
        self.poke = asyncio.Event()  # the TV did something, so tell Stremio now
        self.clear()

    def clear(self):
        """Nothing from Stremio plays any more."""
        self.session = None
        self.player = None
        self.info = {}
        self.subs = ("", 0)
        self.latest = {}  # what Stremio last said about its player

    @property
    def config(self):
        return base.CONFIG

    # -- which TV --------------------------------------------------------------
    @property
    def target(self):
        """The chosen Apple TV's id, or "pc" for this PC. Only a person changes it, with choose()."""
        return self.chosen if self.manager.player(self.chosen) else "pc"

    def target_player(self):
        """The chosen Apple TV, or None on this PC."""
        return self.manager.player(self.target)

    async def choose(self, id):
        """Someone picked an Apple TV or this PC. A video that plays moves along, and goes on at the same spot."""
        before, came = self.player, self.target
        self.chosen = id
        if id == "pc":
            plays = self.session is not None
            self.clear()
            try:  # Stremio first, because closing the video on the TV can take seconds
                if plays and self.on:
                    await self.page.js("window.__tv && window.__tv.state({on: false, here: true})")
            finally:
                await self.manager.leave_tvs()
            return
        if self.on and not self.session and came == "pc" and await self.moves():
            return
        if self.session and before:
            at, paused, self.moving = before.place(), before.paused, True
            await before.halt()
            self.player = self.target_player()
            self.player.wish(paused)
            self.show(at)  # go on there
        else:
            player = self.target_player()
            if player:
                asyncio.create_task(self.manager.warm_up(player))

    async def moves(self):
        """Whether Stremio gives its video on this PC to the TV that was just picked. Then VLC opens for that."""
        try:
            return await self.page.js("window.__tv && window.__tv.move()")
        except (RuntimeError, asyncio.TimeoutError, ConnectionError):
            return False  # the page is just loading

    # -- the link with Stremio -------------------------------------------------
    async def launch(self):
        """Open Stremio so that it can be followed. A Stremio that is already open has to close first."""
        exe = await asyncio.to_thread(stremio.installed)
        if exe is None:
            raise RuntimeError("Stremio was not found on this PC. Open it yourself and try again.")
        self.state, self.launched = "starting", time.monotonic()
        self.config["stremio_port"] = stremio.free_port()
        base.save_config()
        log("starting")
        await asyncio.to_thread(stremio.restart, exe, self.config["stremio_port"])

    async def run(self):
        """Connect to Stremio whenever it is open."""
        tries = 0
        while True:
            try:
                page = await self.page.find(self.config.get("stremio_port"))
                if page:
                    await self.page.follow(page, self.set_up, self.hear)
                    tries = 0
            except Exception as e:
                log("lost the connection:", base.describe(e))
            if self.on:
                self.on, self.dropped = False, time.monotonic()
                log("the link is gone")
            if not self.closing and (self.session or tries % 3 == 0):
                try:
                    await self.look()
                except Exception as e:  # this has to go on, or Stremio is never linked again
                    log("could not see what it does:", base.describe(e))
            tries += 1
            await asyncio.sleep(1)

    async def look(self):
        """Find out what Stremio does while there is no link."""
        open_now = await asyncio.to_thread(stremio.running)
        if self.session:  # the TV plays on for a moment, because the link may come back
            if open_now and time.monotonic() - self.dropped < 10:
                self.state = "reconnecting"
                return
            await self.let_go()
            self.state = "restart" if open_now else "cut"
        elif self.launched and time.monotonic() - self.launched < 30:
            self.state = "starting"
        elif open_now:
            self.state = "failed" if self.launched else "restart"
        elif self.state != "cut" or self.launched:
            self.state, self.launched = "closed", 0.0

    async def let_go(self):
        """The video isn't Stremio's any more, so it closes on the TV."""
        player = self.player
        self.clear()
        await player.halt()

    async def linked(self):
        """There is a link with Stremio's page, for the first time or again."""
        self.on, self.state, self.launched = True, "on", 0.0
        log("connected, what you play goes to the TV")
        s = self.session
        text = await self.page.js("window.__tv && window.__tv.load ? (({id, url, start}) => JSON.stringify({type: 'load', id, url, start}))(window.__tv.load) : null") if s else None
        now = json.loads(text) if text else None
        if s and now and now["id"] != s.id:
            await self.hear(now)  # the next video began while there was no link
        elif s and not now:
            await self.let_go()
        elif s and s.stage == "choosing":  # that was interrupted
            self.show(s.at)

    async def set_up(self):
        """Runs for as long as there is a connection with the page."""
        try:
            if not await self.page.inject():
                self.state = "unsupported"
                log("this version can't be followed, use the cast button")
                return
            await self.linked()
            await asyncio.gather(self.tell_loop(), self.info_loop())
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log("could not follow it:", base.describe(e))
            await self.page.close()

    # -- telling Stremio what the TV does --------------------------------------
    async def tell_loop(self):
        """Tell Stremio what the TV does."""
        while True:
            self.poke.clear()
            await self.tell()
            try:
                await asyncio.wait_for(self.poke.wait(), 0.5)
            except asyncio.TimeoutError:
                pass

    async def tell(self, ended=False):
        """Tell Stremio once what the TV does, and notice that a video began or ended."""
        if self.closing:
            return
        s, p = self.session, self.player
        state = {"on": self.target_player() is not None, "id": s.id if s else None}
        if s and p:
            does = p.state()
            if p.vlc.lost:
                s.at = p.place()
            if s.stage != "choosing" and does in ("playing", "paused"):
                s.stage, s.at, self.moving = "playing", p.place(), False
            elif s.stage == "loading" and does == "stopped":
                s.stage, self.moving = "over", False  # it could not start
            elif s.stage == "playing" and does == "stopped" and not p.stopping:
                s.stage = "over"
                length = p.length()
                ended = p.vlc.why in ("ended", "tv") and length > 0 and length - s.at < 15000
                log("the video ended" if ended else "the video was stopped" if p.vlc.why == "app" else "the video was stopped on the TV")
                s.why = "ended" if ended else "app" if p.vlc.why == "app" else "tv"
                p.links.forget()
            paused = p.paused or s.stage == "over"
            state.update(time=round(s.at), duration=round(p.length() or s.length), paused=paused, ended=ended, tracks=s.tracks,
                         loading=does == "loading" and s.stage != "choosing" and not paused)
        await self.page.js(f"window.__tv && window.__tv.state({json.dumps(state)})")

    async def info_loop(self):
        """Keep up with the title and the chosen subtitles."""
        last = None
        while True:
            await asyncio.sleep(0.2 if self.session and self.session.stage == "choosing" else 0.6)
            if not self.session:  # looking through Stremio's page takes it time, so only do that during a video
                last = None
                continue
            text = await self.page.js("window.__tv ? window.__tv.info() : null", wait=True)
            info = json.loads(text) if text else {}
            s = self.session
            if not s or info.get("id") != s.id:
                last = None
                continue
            self.info = {k: v for k, v in info.items() if k not in ("subs", "id", "page", "chosen", "tracks", "settled")}
            self.latest = info
            if not info.get("chosen"):
                continue
            subs = info.get("subs") or {}
            now = (str(subs.get("url") or ""), subs["delay"] if base.is_number(subs.get("delay")) else 0) if subs else ("", 0)
            # Wait until it is the same twice, because the delay buttons go in small steps.
            if now == last and now != self.subs:
                self.subs = now
                if s.stage in ("loading", "playing"):
                    log("other subtitles" if now[0] else "subtitles off")
                    self.show(self.player.place())
            last = now

    # -- what Stremio does -----------------------------------------------------
    def show(self, at):
        """Play the video of this session from here, with the subtitles and audio track that were chosen."""
        s = self.session
        s.stage, s.at, s.why = "loading", at, ""
        self.player.open(Video(s.video, *self.subs, s.audio), at)

    async def hear(self, m):
        """Something happened in Stremio's page."""
        if not understood(m):
            return log("its page said something that this app doesn't know")
        kind, s, p = m["type"], self.session, self.player
        # While Stremio still chooses, it also pauses and plays by itself.
        source = "stremio" if not s or s.stage == "choosing" else "laptop"
        try:
            if kind == "load":
                await self.load(m)
            elif not s or not p:
                return
            elif kind == "stop" and m["id"] == s.id:
                if source == "laptop":
                    self.manager.controls.took_over()
                self.clear()
                p.stop()  # waits a moment, because the next episode may follow
            elif kind == "pause":
                await self.manager.controls.do("pause" if m["value"] else "play", source=source, who="Stremio")
            elif kind in ("seek", "skip"):
                await self.manager.controls.do(kind, m["to" if kind == "seek" else "by"], source=source)
            elif kind == "volume":
                await self.manager.controls.do("volume_up" if m["up"] else "volume_down")
            elif kind == "audio":
                track = next((t for t in s.tracks or [] if t["id"] == m["track"]), None)
                audio = "" if track is None or track["first"] else f"0:{track['index']}"
                if audio != s.audio:
                    s.audio = audio
                    log("other audio track:", track["lang"] if track else "")
                    if s.stage in ("loading", "playing"):
                        self.show(p.place())
            await self.tell()
        except Exception as e:
            log(f"{kind}:", base.describe(e))

    async def load(self, m):
        """Stremio starts a video. While it chooses subtitles and audio, VLC opens and the link is looked up."""
        player = self.target_player()
        if player is None:
            return
        old = self.player
        self.clear()
        self.player = player
        player.wish(False)
        self.session = s = Session(m["id"], original(m["url"]), m["start"])
        if old and old is not player:
            await old.halt()
        log("playing on", player.name)
        began = time.monotonic()
        # Open VLC now, and use that time for Stremio to choose its subtitles.
        ready = asyncio.create_task(player.make_ready())
        asyncio.create_task(self.probe(s))
        asyncio.create_task(self.warm(player, s.video))
        known = None
        while time.monotonic() - began < 3.2:
            await asyncio.sleep(0.1)
            if self.session is not s or s.stage != "choosing":
                return
            if s.tracks is not None and known is None:
                known = time.monotonic()
                await self.tell()
            # Stremio picks its audio track a moment after it hears which ones there are.
            audio_done = known and (len(s.tracks) < 2 or time.monotonic() - known > 0.5)
            if audio_done and (self.subs[0] or self.latest.get("settled")):
                break
        await ready
        if self.session is s and s.stage == "choosing":
            self.show(s.at)

    async def warm(self, player, video):
        """Find out where the link leads while Stremio is still choosing."""
        try:
            await player.links.ask(video)
        except Refused:
            pass  # the player finds out too, and says so

    def choices(self):
        """The subtitles and audio tracks that can be picked in the window."""
        s = self.session
        tracks = s.tracks or [] if s else []
        return {"subs": self.latest.get("tracks") or [], "sub": (self.latest.get("subs") or {}).get("id"), "delay": self.subs[1] if self.subs[0] else 0,
                "audio": [{"id": t["id"], "lang": t["lang"], "title": t["title"]} for t in tracks],
                "track": next((t["id"] for t in tracks if s.audio == f"0:{t['index']}"), 1)}

    async def pick(self, what, value):
        """Choose subtitles or audio in Stremio itself, so that Stremio and the window show the same."""
        if self.on:
            await self.page.js(f"window.__tv && window.__tv.pick({json.dumps(what)}, {json.dumps(value)})")

    async def probe(self, s):
        """Ask Stremio's server for the length and the audio tracks."""
        try:
            async with self.manager.session.get(f"{stremio.SERVER}/hlsv2/probe", params={"mediaURL": s.video}, timeout=aiohttp.ClientTimeout(total=20)) as r:
                found = await r.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            return
        try:
            s.length = round((found["format"].get("duration") or 0) * 1000)
            if s.length and self.player:
                self.player.lengths[s.video] = s.length
            audio = [t for t in found["streams"] if t.get("track") == "audio"]
            if self.player:
                self.player.links.tracks[s.video] = [t["index"] for t in audio]
            s.tracks = [{"id": n + 1, "type": "audio", "lang": t.get("language") or f"Track {n + 1}", "title": t.get("title") or t.get("language") or "", "codec": t.get("codec"),
                            "demux-channel-count": t.get("channels"), "index": t["index"], "first": n == 0} for n, t in enumerate(audio)]
        except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
            return

    async def pause(self):
        if self.session.stage != "over":
            await self.player.pause()

    async def play(self):
        """Go on. A video that was stopped on the TV opens again."""
        s = self.session
        if s.stage == "over":
            self.player.wish(False)
            self.show(s.at)  # it was stopped on the TV
        else:
            await self.player.play()

    async def go(self, to):
        """Move to this place."""
        s = self.session
        s.at = max(0, to)
        if s.stage in ("loading", "playing"):  # otherwise it starts there
            await self.player.go(s.at)

    async def skip(self, by):
        await self.go((self.player.place() if self.session.stage == "playing" else self.session.at) + by)

    async def reload(self):
        """Close the video and open it again at the same place."""
        s = self.session
        if s.stage != "choosing":
            self.player.distrust()
            self.show(s.at)

    async def halt(self):
        """Stop on the TV, but keep the video, so that it can go on."""
        s = self.session
        s.stage, s.why = "over", "app"
        self.poke.set()
        await self.player.halt()

    async def next(self):
        """Let Stremio go to the next episode."""
        if self.on:
            await self.page.js("window.__tv && window.__tv.next()", wait=True)

    async def release(self):
        """The app closes: Stremio plays on the PC again, once someone presses play."""
        self.closing = True
        if self.on:
            try:
                await self.page.js("window.__tv && window.__tv.state({on: false})", timeout=1)
            except Exception:
                pass
