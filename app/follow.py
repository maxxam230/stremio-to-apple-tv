"""Lets the TV play whatever is played in Stremio, without the cast button.

Stremio for Windows is a web page in a window (WebView2). Started with a debugging port that only this
PC can reach, the page can be given bridge.js, which takes the place of the PC's own video player.
"""
import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import aiohttp
import psutil

import base
from media import Refused
from player import Video

SERVER = "http://127.0.0.1:11470"
APP_NAMES = ("stremio-shell-ng.exe", "stremio.exe")


def log(*parts):
    base.log("Stremio:", *parts)


def running():
    """Stremio's own processes, without its server."""
    # process_iter remembers the processes it saw before, which makes looking again cheap.
    return [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() in APP_NAMES]


def installed():
    """Where Stremio is installed, or None."""
    test = os.environ.get("STREMIO_EXE")
    if test:
        return Path(test)
    for process in running():
        try:
            return Path(process.exe())
        except (psutil.Error, OSError):
            continue
    places = []
    if sys.platform == "win32":
        import winreg
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for key in (r"Software\Classes\stremio\shell\open\command", r"Software\Classes\Stremio5.stremio\shell\open\command"):
                try:
                    command = winreg.QueryValue(root, key)
                except OSError:
                    continue
                m = re.match(r'"([^"]+\.exe)"|(\S+\.exe)', command, re.I)
                if m:
                    places.append(Path(m[1] or m[2]))
    for place in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        if os.environ.get(place):
            folder = Path(os.environ[place]) / ("Programs" if place == "LOCALAPPDATA" else "") / "Stremio"
            places += [folder / name for name in APP_NAMES]
    return next((p for p in places if p.name.lower() in APP_NAMES and p.exists()), None)


def start(exe, port):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}
    env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = f"--remote-debugging-port={port}"
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)  # Stremio must not load this program's own files
    subprocess.Popen([str(exe)], env=env, cwd=str(Path(exe).parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def original(link):
    """Stremio hands its player a converted playlist for some videos. VLC can play the original."""
    parts = urlsplit(link)
    return parse_qs(parts.query).get("mediaURL", [link])[0] if parts.path.startswith("/hlsv2/") else link


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@dataclass
class Session:
    """The video that Stremio plays on the TV. Times are in milliseconds."""
    id: int
    video: str
    at: float
    stage: str = "choosing"  # its subtitles and audio track, and then loading, playing or over
    paused: bool = False
    length: int = 0
    tracks: list | None = None  # audio tracks, once Stremio's server has found them
    audio: str = ""
    why: str = ""  # why it is over: ended, tv (someone stopped it there) or app


class Follower:
    current = None

    def __init__(self, manager):
        Follower.current = self
        self.manager = manager
        self.ws = None
        self.on = False  # connected to Stremio's page
        self.state = "closed"  # on, or why not: closed, restart, starting, failed, unsupported, cut (closed during a video) or reconnecting
        self.dropped = 0.0  # when the link was lost
        self.moving = False  # another Apple TV was chosen during a video
        self.answers, self.count = {}, 0
        self.launched = 0.0
        self.closing = False
        self.poke = asyncio.Event()  # the TV did something, so tell Stremio now
        self.clear()

    def clear(self):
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
        """The chosen Apple TV's id, "pc" for this PC, or None without Apple TVs."""
        chosen, ids = self.config.get("target"), [p.tv["id"] for p in self.manager.players]
        return chosen if chosen == "pc" or chosen in ids else ids[0] if ids else None

    def target_player(self):
        return next((p for p in self.manager.players if p.tv["id"] == self.target), None)

    async def choose(self, id):
        before, came = self.player, self.target
        self.config["target"] = id
        base.save_config()
        if id == "pc" and self.session and before:
            self.clear()
            try:  # Stremio first, because closing the video on the TV can take seconds
                await self.js("window.__tv && window.__tv.state({on: false, here: true})")
            finally:
                await before.halt()
            return
        if self.on and not self.session and came == "pc" and id != "pc":
            await self.js("window.__tv && window.__tv.state({on: true, id: null, move: true})")
            return
        if self.session and before:
            at, self.moving = before.place(), True
            await before.halt()
            self.player = self.target_player()
            self.show(at)  # go on there
        else:
            player = self.target_player()
            if player:
                asyncio.create_task(self.manager.warm_up(player))

    # -- starting Stremio ------------------------------------------------------
    async def launch(self):
        """Open Stremio so that it can be followed. A Stremio that is already open has to close first."""
        exe = await asyncio.to_thread(installed)
        if exe is None:
            raise RuntimeError("Stremio was not found on this PC. Open it yourself and try again.")
        self.state, self.launched = "starting", time.monotonic()

        def restart():
            old = running()
            for process in old:
                try:
                    process.terminate()
                except (psutil.Error, OSError):
                    pass
            psutil.wait_procs(old, timeout=5)
            if old:
                time.sleep(1.5)  # its server stops too
            start(exe, self.config["stremio_port"])

        self.config["stremio_port"] = free_port()
        base.save_config()
        log("starting")
        await asyncio.to_thread(restart)

    async def run(self):
        """Connect to Stremio whenever it is open."""
        tries = 0
        while True:
            try:
                page = await self.find_page()
                if page:
                    await self.follow(page)
                    tries = 0
            except Exception as e:
                log("lost the connection:", e or type(e).__name__)
            if self.on:
                self.on, self.dropped = False, time.monotonic()
                log("the link is gone")
            if not self.closing and (self.session or tries % 3 == 0):
                try:
                    await self.look()
                except Exception as e:  # this has to go on, or Stremio is never linked again
                    log("could not see what it does:", e or type(e).__name__)
            tries += 1
            await asyncio.sleep(1)

    async def look(self):
        """Find out what Stremio does while there is no link."""
        open_now = await asyncio.to_thread(running)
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
        if s and await self.js("window.__tv && window.__tv.load ? window.__tv.load.id : null") != s.id:
            await self.let_go()
        elif s and s.stage == "choosing":  # that was interrupted
            self.show(s.at)

    async def find_page(self):
        port = self.config.get("stremio_port")
        if not port:
            return None
        try:
            async with self.manager.session.get(f"http://127.0.0.1:{port}/json/list", timeout=aiohttp.ClientTimeout(total=2)) as r:
                pages = await r.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            return None
        pages = [p for p in pages if p.get("type") == "page" and p.get("webSocketDebuggerUrl") and re.match(os.environ.get("STREMIO_PAGE", r"https://[\w.]*(stremio\.com|strem\.io)/"), p.get("url", ""))]
        return pages[0]["webSocketDebuggerUrl"] if pages else None

    # -- the connection to the page --------------------------------------------
    async def ask(self, method, timeout=10, **params):
        self.count += 1
        number = self.count
        self.answers[number] = answer = asyncio.get_running_loop().create_future()
        try:
            await self.ws.send_str(json.dumps({"id": number, "method": method, "params": params}))
            return await asyncio.wait_for(answer, timeout)
        finally:
            self.answers.pop(number, None)

    async def js(self, code, wait=False, timeout=10):
        result = await self.ask("Runtime.evaluate", timeout, expression=code, returnByValue=True, awaitPromise=wait)
        return (result.get("result") or {}).get("value")

    async def follow(self, url):
        async with self.manager.session.ws_connect(url, max_msg_size=0) as ws:
            self.ws = ws
            jobs = [asyncio.create_task(self.set_up())]
            try:
                async for msg in ws:
                    m = json.loads(msg.data)
                    if m.get("id") in self.answers and not self.answers[m["id"]].done():
                        if "error" in m:
                            self.answers[m["id"]].set_exception(RuntimeError(m["error"].get("message")))
                        else:
                            self.answers[m["id"]].set_result(m.get("result") or {})
                    elif m.get("method") == "Runtime.bindingCalled" and m["params"].get("name") == "tvSend":
                        jobs.append(asyncio.create_task(self.hear(json.loads(m["params"]["payload"]))))
                        jobs = [j for j in jobs if not j.done()]
            finally:
                for job in jobs:
                    job.cancel()
                self.ws = None

    async def set_up(self):
        try:
            script = base.resource("bridge.js").read_text("utf-8")
            await self.ask("Runtime.enable")
            await self.ask("Page.enable")
            await self.ask("Runtime.addBinding", name="tvSend")
            await self.ask("Page.addScriptToEvaluateOnNewDocument", source=script)
            if await self.js("window.__tv ? !!window.__tv.works : null") is None:
                await self.ask("Page.reload")  # so that the bridge is there before Stremio looks for its player
            for _ in range(40):
                await asyncio.sleep(0.5)
                try:
                    works = await self.js("window.__tv && document.readyState !== 'loading' ? !!window.__tv.works : null")
                except (RuntimeError, asyncio.TimeoutError):
                    continue
                if works is not None:
                    break
            if not works:
                self.state = "unsupported"
                log("this version can't be followed, use the cast button")
                return
            await self.linked()
            await asyncio.gather(self.tell_loop(), self.info_loop())
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log("could not follow it:", e or type(e).__name__)
            if self.ws:
                await self.ws.close()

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
        if self.closing:
            return
        s, p = self.session, self.player
        state = {"on": self.target_player() is not None, "id": s.id if s else None}
        if s and p:
            does = p.state()
            if p.vlc.lost:
                s.at = p.place()
            if s.stage != "choosing" and does in ("playing", "paused"):
                s.stage, s.paused, s.at, self.moving = "playing", does == "paused", p.place(), False
            elif s.stage == "loading" and does == "stopped":
                s.stage, s.paused, self.moving = "over", True, False  # it could not start
            elif s.stage == "playing" and does == "stopped" and not p.stopping:
                s.stage, s.paused = "over", True
                length = p.length()
                ended = p.vlc.why in ("ended", "tv") and length > 0 and length - s.at < 15000
                log("the video ended" if ended else "the video was stopped" if p.vlc.why == "app" else "the video was stopped on the TV")
                s.why = "ended" if ended else "app" if p.vlc.why == "app" else "tv"
                p.forget()
            state.update(time=round(s.at), duration=round(p.length() or s.length), paused=s.paused, ended=ended, tracks=s.tracks,
                         loading=does == "loading" and s.stage != "choosing" and not s.paused)
        await self.js(f"window.__tv && window.__tv.state({json.dumps(state)})")

    async def info_loop(self):
        """Keep up with the title and the chosen subtitles."""
        last = None
        while True:
            await asyncio.sleep(0.2 if self.session and self.session.stage == "choosing" else 0.6)
            if not self.session:  # looking through Stremio's page takes it time, so only do that during a video
                last = None
                continue
            text = await self.js("window.__tv ? window.__tv.info() : null", wait=True)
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
            now = (subs.get("url") or "", subs.get("delay") or 0) if subs else ("", 0)
            # Wait until it is the same twice, because the delay buttons go in small steps.
            if now == last and now != self.subs:
                self.subs = now
                if s.stage in ("loading", "playing"):
                    log("other subtitles" if now[0] else "subtitles off")
                    self.show(self.player.place())
            last = now

    # -- what Stremio does -----------------------------------------------------
    def show(self, at):
        s = self.session
        s.stage, s.at, s.why = "loading", at, ""
        self.player.hold = s.paused
        self.player.open(Video(s.video, *self.subs, s.audio), at)

    async def hear(self, m):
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
                await self.manager.controls.do("pause" if m["value"] else "play", source=source)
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
            log(f"{kind}:", e or type(e).__name__)

    async def load(self, m):
        player = self.target_player()
        if player is None:
            return
        old = self.player
        self.clear()
        self.player = player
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
            await player.ask(video)
        except Refused:
            pass  # the player finds out too, and says so

    def choices(self):
        """The subtitles and audio tracks that can be picked in the window."""
        s = self.session
        return {"subs": self.latest.get("tracks") or [], "sub": (self.latest.get("subs") or {}).get("id"), "delay": self.subs[1] if self.subs[0] else 0,
                "audio": [{"id": t["id"], "lang": t["lang"], "title": t["title"]} for t in s.tracks or []],
                "track": next((t["id"] for t in s.tracks or [] if s.audio == f"0:{t['index']}"), 1)}

    async def pick(self, what, value):
        if self.on:
            await self.js(f"window.__tv && window.__tv.pick({json.dumps(what)}, {json.dumps(value)})")

    async def probe(self, s):
        """Ask Stremio's server for the length and the audio tracks."""
        try:
            async with self.manager.session.get(f"{SERVER}/hlsv2/probe", params={"mediaURL": s.video}, timeout=aiohttp.ClientTimeout(total=20)) as r:
                found = await r.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            return
        try:
            s.length = round((found["format"].get("duration") or 0) * 1000)
            if s.length and self.player:
                self.player.lengths[s.video] = s.length
            audio = [t for t in found["streams"] if t.get("track") == "audio"]
            if self.player:
                self.player.tracks[s.video] = [t["index"] for t in audio]
            s.tracks = [{"id": n + 1, "type": "audio", "lang": t.get("language") or f"Track {n + 1}", "title": t.get("title") or t.get("language") or "", "codec": t.get("codec"),
                            "demux-channel-count": t.get("channels"), "index": t["index"], "first": n == 0} for n, t in enumerate(audio)]
        except (KeyError, TypeError, AttributeError):
            return

    async def pause(self):
        self.session.paused = True
        if self.session.stage != "over":
            await self.player.pause()

    async def play(self):
        s = self.session
        s.paused = False
        if s.stage == "over":
            self.show(s.at)  # it was stopped on the TV
        else:
            await self.player.play()

    async def go(self, to):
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
            s.paused = s.paused and s.stage != "over"
            self.player.shown = None
            self.show(s.at)

    async def halt(self):
        s = self.session
        s.stage, s.paused, s.why = "over", True, "app"
        self.poke.set()
        await self.player.halt()

    async def next(self):
        if self.on:
            await self.js("window.__tv && window.__tv.next()", wait=True)

    async def release(self):
        """The app closes: Stremio plays on the PC again, once someone presses play."""
        self.closing = True
        if self.on:
            try:
                await self.js("window.__tv && window.__tv.state({on: false})", timeout=1)
            except Exception:
                pass
