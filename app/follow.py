"""Lets the TV play whatever is played in Stremio, without the cast button."""
import asyncio
import json
import time
from dataclasses import dataclass

import aiohttp

import base
import stremio
from base import is_text, is_yes_or_no
from links import Video, original
from media import Refused
from page import Page
from this_pc import ThisPc
from vlc import happens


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


# Everything that Stremio's page may say, and what has to be in it
SAYS = {"load": {"id": base.is_number, "url": is_text, "start": base.is_number}, "stop": {"id": base.is_number}, "pause": {"value": is_yes_or_no}, "seek": {"to": base.is_number},
        "skip": {"by": base.is_number}, "volume": {"up": is_yes_or_no}, "audio": {"track": base.is_number},
        "window": {"open": is_yes_or_no}, "choose": {"tv": is_text}, "again": {}, "fix": {"do": is_text}, "settings": {}, "phones": {}}
BUTTONS = ("choose", "again", "fix", "settings", "phones")  # of our controls in its page


def understood(m):
    """Whether this is something that the page may say, with values that can be right."""
    parts = SAYS.get(m.get("type")) if isinstance(m, dict) and is_text(m.get("type")) else None
    return parts is not None and base.fits(m, parts)


class Follower:
    """Follows what Stremio plays, gives it to the chosen Apple TV, and tells Stremio what the TV does."""

    current = None  # the only one there is, for the cast menu and the keyboard

    def __init__(self, manager):
        Follower.current = self
        self.manager = manager
        self.page = Page(manager.session)
        self.chosen = "pc"  # the id of an Apple TV, or pc. Every start of the app begins on this PC, so this isn't saved.
        self.on = False  # connected to Stremio's page
        self.state = "closed"  # on, or why not: closed, restart, starting, failed, unsupported, missing, cut (closed during a video) or reconnecting
        self.dropped = 0.0  # when the link was lost
        self.moving = False  # another Apple TV was chosen during a video
        self.halting = False  # and the one before still closes it
        self.launched, self.launching = 0.0, False
        self.hurry = asyncio.Event()  # Stremio is opening, so look for its page right now
        self.opened = False  # Stremio was open since the app started, or since it was opened again
        self.away = 0.0  # since when it is closed
        self.hidden = 0.0  # since when its window is hidden, which closing does when it may stay next to the clock
        self.panel = True  # whether our controls have a place in its page
        self.linked_at = 0.0
        self.closing = False
        self.taking = None  # the task that takes a video from Stremio's page
        self.this_pc = ThisPc(self)  # the film that Stremio plays here itself
        self.poke = asyncio.Event()  # the TV did something, so tell Stremio now
        self.clear()

    def clear(self):
        """Nothing from Stremio plays any more."""
        self.session = None
        self.player = None
        self.moving = False
        self.info = {}
        self.subs = ("", 0)
        self.latest = {}  # what Stremio last said about its player

    @property
    def config(self):
        return base.CONFIG

    # -- which TV --------------------------------------------------------------
    @property
    def target(self):
        """The id of the chosen Apple TV or phone, or "pc" for this PC. Only a person changes it, with choose()."""
        return self.chosen if self.manager.player(self.chosen) else "pc"

    def target_player(self):
        """The chosen Apple TV or phone, or None on this PC."""
        return self.manager.player(self.target)

    async def choose(self, id, who="the laptop"):
        """Someone picked an Apple TV, a phone or this PC. A video that plays moves along, and goes on at the same spot."""
        self.manager.notice_sleep()
        before, came = self.player, self.target
        if self.session and before and before is self.manager.player(id) and not self.halting:
            return  # it plays there already
        if id != "pc":
            await self.manager.use_network()
        self.chosen = id
        player = self.manager.player(id)
        log(player.name if player else "this PC", "picked on", who)
        if id == "pc":
            self.clear()
            try:  # Stremio first, because closing the video on the TV can take seconds
                if self.on:  # also when only Stremio's page still has a video
                    await self.page.js("window.__tv && window.__tv.state({on: false, here: true})")
            finally:
                await self.manager.leave_screens()
            return
        if self.on and not self.session and came == "pc" and await self.moves():
            return
        if self.halting and self.session:
            return  # the choice before this one still closes the video, and then goes to the TV that is chosen by then
        if self.session and before:
            s, at, paused, self.moving, self.halting = self.session, before.place(), before.paused, True, True
            try:
                await before.halt()
            finally:
                self.halting = False
            if self.session is not s:
                return  # it went back to this PC in the meantime, or to another video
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
    async def begin(self, updated=False):
        """The app starts, so Stremio opens. One that is already open only comes to the front when it can be linked.
        Otherwise it would have to restart, and our window asks that first. After an update of this app it always restarts."""
        if updated or not await asyncio.to_thread(stremio.running):
            try:
                await self.launch()
            except (RuntimeError, OSError) as e:
                log("could not open it:", base.describe(e))
        elif await self.page.find(self.config.get("stremio_port")):
            await asyncio.to_thread(stremio.show)

    async def launch(self):
        """Open Stremio so that it can be followed. A Stremio that is already open has to close first."""
        exe = await asyncio.to_thread(stremio.installed)
        if exe is None:
            self.state = "missing"
            raise RuntimeError("Stremio was not found on this PC. Open it yourself and try again.")
        self.state, self.launched = "starting", time.monotonic()
        self.config["stremio_port"] = stremio.free_port()
        base.save_config()
        log("starting")
        self.hurry.set()
        self.launching = True  # one that is open closes first, and that doesn't count
        try:
            await asyncio.to_thread(stremio.restart, exe, self.config["stremio_port"])
        finally:
            self.launching = False
        self.opened, self.away, self.hidden = False, 0.0, 0.0  # it counts as open once it is seen

    def is_starting(self):
        """Whether the app just opened Stremio, so that its page can come any moment."""
        return bool(self.launched) and time.monotonic() - self.launched < 30

    async def run(self):
        """Connect to Stremio whenever it is open."""
        tries, looked = 0, 0.0
        while True:
            # Its page is blank for less than a tenth of a second. Whoever finds it then doesn't have to load it again.
            starting = self.is_starting()
            try:
                page = await self.page.find(self.config.get("stremio_port"), 0.1 if starting else 2, blank=starting)
                if page:
                    await self.page.follow(page, self.set_up, self.hear)
                    tries = 0
            except Exception as e:
                log("lost the connection:", base.describe(e))
            if self.on:
                self.on, self.dropped, self.hidden = False, time.monotonic(), 0.0
                log("the link is gone")
            if not self.closing and (time.monotonic() - looked >= 1 if starting else self.session or self.opened or tries % 3 == 0):
                looked = time.monotonic()
                try:
                    await self.look()
                except Exception as e:  # this has to go on, or Stremio is never linked again
                    log("could not see what it does:", base.describe(e))
            tries += 1
            await happens(self.hurry, 0.02 if starting else 1)
            self.hurry.clear()

    async def look(self):
        """Find out what Stremio does while there is no link."""
        open_now = await asyncio.to_thread(stremio.running)
        self.manager.notice_sleep()  # a sleep is no lost link
        if open_now:
            self.opened, self.away = True, 0.0
        elif self.opened and not self.launching and (not self.away or await asyncio.to_thread(stremio.updating)):
            self.away = time.monotonic()
        if self.session:  # the TV plays on for a moment, because the link may come back
            if open_now and time.monotonic() - self.dropped < 10:
                self.state = "reconnecting"
                return
            await self.let_go()
            self.state = "restart" if open_now else "cut"
        elif self.is_starting():
            self.state = "starting"
        elif open_now:
            self.state = "failed" if self.launched else "restart"
        elif self.state not in ("cut", "missing") or self.launched:
            self.state, self.launched = "closed", 0.0

    def is_closed(self):
        """Whether someone closed Stremio. It gets a few seconds, because it may come back by itself after an update."""
        now = time.monotonic()
        return bool(self.hidden and self.on and now - self.hidden > 2 or self.away and now - self.away > 3)

    def woke(self):
        """This PC was asleep. The link gets its time again from now on."""
        if self.dropped and not self.on:
            self.dropped = time.monotonic()

    async def on_page(self):
        """The video that Stremio's page has for the TV, as it said it, but at the place where it is now. Or None."""
        text = await self.page.js("window.__tv && window.__tv.load ? window.__tv.now() : null")
        found = json.loads(text) if text else None
        return found if found and understood(found) else None

    async def take_up(self):
        """This app has no video. When Stremio's page still has one, go on with that, but wait until someone presses play."""
        if not self.taking or self.taking.done():
            self.taking = asyncio.create_task(self._take_up())
        await asyncio.wait({self.taking})

    async def _take_up(self):
        try:
            found = await self.on_page()
        except (RuntimeError, asyncio.TimeoutError, ConnectionError):
            return  # the page is just loading
        if found and not self.session:
            await self.load(found, waits=True)

    async def let_go(self):
        """The video isn't Stremio's any more, so it closes on the TV."""
        player = self.player
        self.clear()
        await player.halt()

    async def linked(self):
        """There is a link with Stremio's page, for the first time or again."""
        self.on, self.state, self.launched = True, "on", 0.0
        self.opened, self.away, self.linked_at = True, 0.0, time.monotonic()
        log("connected, what you play goes to the TV")
        s = self.session
        if not s:
            asyncio.create_task(self.take_up())  # Stremio has to hear from this app in the meantime
            return
        now = await self.on_page()
        if now and now["id"] != s.id:
            await self.hear(now)  # the next video began while there was no link
        elif not now:
            await self.let_go()
        elif s.stage == "choosing":  # that was interrupted
            self.show(s.at)

    async def set_up(self):
        """Runs for as long as there is a connection with the page."""
        found = time.monotonic() - self.launched
        try:
            works = await self.page.inject()
            if self.launched:
                log(f"found its page after {found:.1f}s", "and loaded it again" if self.page.again else "and didn't have to load it again")
            if not works:
                self.state = "unsupported"
                log("this version can't be followed, use the cast button")
                return
            await self.linked()
            await asyncio.gather(self.tell_loop(), self.info_loop(), self.panel_loop())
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
        self.manager.notice_sleep()  # otherwise the video seems to have gone on all that time, perhaps to its end
        s, p = self.session, self.player
        state = {"on": self.target_player() is not None, "id": s.id if s else None}
        if s and p:
            does = "loading" if self.halting else p.state()  # it stops there because it goes to another TV
            if p.lost:
                s.at = p.place()
            if s.stage != "choosing" and does in ("playing", "paused"):
                s.stage, s.at, self.moving = "playing", p.place(), False
                p.connect_in_time()
                if does == "playing" and p.is_almost_over():
                    log("the video ended")
                    s.stage, s.why, ended = "over", "ended", True
                    p.finish()
            elif s.stage == "loading" and does == "stopped":
                s.stage, self.moving = "over", False  # it could not start
            elif s.stage == "playing" and does == "stopped" and not p.stopping:
                s.stage = "over"
                length = p.length()
                ended = p.why in ("ended", "tv") and length > 0 and length - s.at < 15000
                log("the video ended" if ended else "the video was stopped" if p.why == "app" else "the video was stopped on the TV")
                s.why = "ended" if ended else "app" if p.why == "app" else "tv"
                p.links.forget()
            paused = p.paused or does == "paused" or s.stage == "over"
            state.update(time=round(s.at), duration=round(self.length()), paused=paused, ended=ended, tracks=s.tracks,
                         loading=does == "loading" and s.stage != "choosing" and not paused)
        await self.page.js(f"window.__tv && window.__tv.state({json.dumps(state)})")

    def length(self):
        """How long Stremio's video is. While Stremio still chooses, the player holds the last video, so that one doesn't count."""
        s, p = self.session, self.player
        return (p.length() if p.wanted and p.wanted.link == s.video else 0) or s.length

    async def panel_loop(self):
        """Keep our controls in Stremio's page up to date. The video never waits for this."""
        shown, sent = None, 0.0
        while True:
            text = json.dumps(self.manager.panel())
            if text != shown or time.monotonic() - sent > 2:  # again, because the page can be loaded again
                try:
                    self.placed(await self.page.js(f"window.__panel ? window.__panel.show({text}) : false"))
                except (RuntimeError, asyncio.TimeoutError):
                    self.placed(False)
                shown, sent = text, time.monotonic()
            await asyncio.sleep(0.2)

    def placed(self, works):
        """Whether our controls could be shown. While the page is still loading they can't, so that doesn't count."""
        if works:
            self.panel = True
        elif self.panel and time.monotonic() - self.linked_at > 15:
            self.panel = False
            log("the controls have no place in its page, so use the window of the app")

    @staticmethod
    def about(info):
        """The title and the pictures, from everything that Stremio's page said."""
        return {k: v for k, v in info.items() if k not in ("subs", "id", "page", "chosen", "tracks", "settled")}

    async def info_loop(self):
        """Keep up with the title and the chosen subtitles."""
        last = None
        while True:
            await asyncio.sleep(0.2 if self.session and self.session.stage == "choosing" else 0.6)
            await self.this_pc.look()
            if not self.session:  # looking through Stremio's page takes it time, so only do that during a video
                last = None
                continue
            text = await self.page.js("window.__tv ? window.__tv.info() : null", wait=True)
            info = json.loads(text) if text else {}
            s = self.session
            if not s or info.get("id") != s.id:
                last = None
                continue
            self.info = self.about(info)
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
        self.teach()
        self.player.open(Video(s.video, *self.subs, s.audio), at)

    async def hear(self, m):
        """Something happened in Stremio's page."""
        if not understood(m):
            return log("its page said something that this app doesn't know")
        kind = m["type"]
        if kind == "window":
            self.hidden = 0.0 if m["open"] else self.hidden or time.monotonic()
            return
        self.manager.notice_sleep()
        if not self.session and kind in ("pause", "seek", "skip"):
            await self.take_up()
        s, p = self.session, self.player
        # While Stremio still chooses, it also pauses and plays by itself.
        source = "stremio" if not s or s.stage == "choosing" else "laptop"
        try:
            if kind in BUTTONS:
                await self.pressed(m)
            elif kind == "load":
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
                if self.hears(s, m["track"]) and s.stage in ("loading", "playing"):
                    self.show(p.place())
            await self.tell()
        except Exception as e:
            log(f"{kind}:", base.describe(e))

    async def pressed(self, m):
        """A button of our controls in Stremio's page."""
        kind = m["type"]
        if kind == "choose" and (m["tv"] == "pc" or self.manager.player(m["tv"])):
            await self.choose(m["tv"])
        elif kind == "again" and self.session:
            await self.manager.controls.do("reload")
        elif kind == "fix":
            await self.manager.fix(m["do"])
        elif kind == "settings":
            self.manager.open_window()
        elif kind == "phones":
            await self.manager.phones.expect()

    def hears(self, s, id):
        """This audio track was chosen. Returns whether that is another one than before."""
        track = next((t for t in s.tracks or [] if t["id"] == id), None)
        audio = "" if track is None or track["first"] else f"0:{track['index']}"
        if audio == s.audio:
            return False
        s.audio = audio
        log("other audio track:", track["lang"] if track else "")
        return True

    async def load(self, m, waits=False):
        """Stremio starts a video. While it chooses subtitles and audio, VLC opens and the link is looked up. One that waits
        only does that once someone presses play."""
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
        if waits:
            log("Stremio still has a video, so it waits for", player.name)
            s.stage, s.why = "over", "tv"  # so the message has a button to go on
            player.wait_at(s.at)
            asyncio.create_task(self.probe(s))
            await self.until_chosen(s)
            self.hears(s, m.get("audio"))
            return
        log("playing on", player.name)
        # Open VLC now, and use that time for Stremio to choose its subtitles.
        ready = asyncio.create_task(player.make_ready())
        asyncio.create_task(self.probe(s))
        asyncio.create_task(self.warm(player, s.video))
        await self.until_chosen(s)
        if self.session is not s or s.stage != "choosing":
            return
        await ready
        if self.session is s and s.stage == "choosing":
            self.show(s.at)

    async def until_chosen(self, s):
        """Wait until it is known which subtitles and audio track Stremio picks for this video, but not too long."""
        began, stage, known = time.monotonic(), s.stage, None
        while time.monotonic() - began < 3.2:
            await asyncio.sleep(0.1)
            if self.session is not s or s.stage != stage:
                return
            if s.tracks is not None and known is None:
                known = time.monotonic()
                await self.tell()
            # Stremio picks its audio track a moment after it hears which ones there are.
            audio_done = known and (len(s.tracks) < 2 or time.monotonic() - known > 0.5)
            if audio_done and (self.subs[0] or self.latest.get("settled") and not self.latest.get("subs")):
                break

    async def warm(self, player, video):
        """Find out where the link leads while Stremio is still choosing."""
        try:
            await player.links.ask(video)
        except Refused:
            pass  # the player finds out too, and says so

    def choices(self):
        """The subtitles and audio tracks that can be picked in the window and on a phone, also for a film on this PC."""
        s, here = self.session, self.this_pc.video
        if s or not here:
            latest, tracks = self.latest, s.tracks or [] if s else []
            track, delay = next((t["id"] for t in tracks if s.audio == f"0:{t['index']}"), 1), self.subs[1] if self.subs[0] else 0
        else:
            latest, tracks, track = self.this_pc.latest, here["tracks"], here["track"]
            delay = (latest.get("subs") or {}).get("delay") or 0
        return {"subs": latest.get("tracks") or [], "sub": (latest.get("subs") or {}).get("id"), "delay": delay,
                "audio": [{"id": t["id"], "lang": t["lang"], "title": t["title"]} for t in tracks], "track": track}

    async def pick(self, what, value):
        """Choose subtitles or audio in Stremio itself, so that Stremio and the window show the same."""
        self.this_pc.asked = 0.0  # look again right away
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
            audio = [t for t in found["streams"] if t.get("track") == "audio"]
            s.tracks = [{"id": n + 1, "type": "audio", "lang": t.get("language") or f"Track {n + 1}", "title": t.get("title") or t.get("language") or "", "codec": t.get("codec"),
                            "demux-channel-count": t.get("channels"), "index": t["index"], "first": n == 0} for n, t in enumerate(audio)]
        except (KeyError, TypeError, AttributeError, ValueError, OverflowError):
            return
        finally:
            if self.session is s and self.player:
                self.teach()

    def teach(self):
        """Tell the screen what is known about this video. When it moves, the next screen doesn't know that yet."""
        s, p = self.session, self.player
        if s.length:
            p.lengths[s.video] = s.length
        if s.tracks is not None:
            p.links.tracks[s.video] = [t["index"] for t in s.tracks]

    async def pause(self):
        if self.session.stage == "choosing":
            self.player.wish(True)  # VLC doesn't have this video yet
        elif self.session.stage != "over":
            await self.player.pause()

    async def play(self):
        """Go on. A video that was stopped on the TV opens again."""
        s = self.session
        if s.stage == "over":
            if self.taking and not self.taking.done():
                await asyncio.wait({self.taking})  # its subtitles and audio track
                if self.session is not s:
                    return
            self.player.wish(False)
            self.show(s.at)  # it was stopped on the TV
        elif s.stage == "choosing":
            self.player.wish(False)  # Stremio says this right after every load. VLC would start its last video again.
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
                await self.page.js("window.__panel ? window.__panel.show(null) : false", timeout=1)
            except Exception:
                pass
