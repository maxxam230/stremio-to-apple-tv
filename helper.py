"""Stremio to Apple TV.

Plays what you play in Stremio in the VLC app on an Apple TV:
  - follow.py starts Stremio, hears what it plays and lets its buttons control the TV.
  - VLC is opened over Apple's Companion protocol. VLC's own Remote Playback connection
    receives the video and handles pause, seek and position.
  - Without that link, each Apple TV is in Stremio's cast menu (as a DLNA renderer that only
    this PC can see).

Its window is a page that only this PC can open. Closing the window stops the program.
"""
import asyncio
import http.client
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
import warnings
import webbrowser
from collections import deque
from html import escape, unescape
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import aiohttp
from aiohttp import web
import ifaddr
import psutil
import pyatv
from pyatv.const import PowerState, Protocol
from zeroconf import ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf

PORT = int(os.environ.get("PORT", "8787"))
CONFIG_FILE = Path(os.environ.get("CONFIG") or Path(os.environ.get("APPDATA") or Path.home()) / "stremio-appletv.json")
VIDEO_EXT = re.compile(r"\.(mkv|mp4|avi|webm|mov|ts|m4v)$", re.I)


RECENT = deque(maxlen=200)  # shown in the window


LINK = re.compile(r"""(?:[a-z][a-z0-9+.-]*://|magnet:|www\.)[^\s'"<>]+|[^\s'"<>/]*(?:/|%2F)[^\s'"<>]{16,}""", re.I)


def without_links(text):
    """A link can hold a private key, for example of Real-Debrid. The log gets copied and shared, so keep them out."""
    return LINK.sub("(link)", str(text))


def log(*parts):
    line = without_links(" ".join(str(p) for p in (time.strftime("%H:%M:%S"), *parts)))
    RECENT.append(line)
    if sys.stdout:  # the app has no console
        print(line, flush=True)


def resource(name):
    return Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / name


def load_config():
    try:
        config = json.loads(CONFIG_FILE.read_text("utf-8"))
    except FileNotFoundError:
        config = {}
    except (OSError, ValueError):
        config = {}
        try:
            os.replace(CONFIG_FILE, CONFIG_FILE.with_suffix(".damaged"))  # saving would throw the pairing keys away
        except OSError:
            pass
    config.setdefault("tvs", [])  # each: id, name, identifier, address, and credentials once paired
    return config


CONFIG = load_config()


def save_config():
    new = CONFIG_FILE.with_suffix(".new")
    new.write_text(json.dumps(CONFIG, indent=2), "utf-8")
    os.replace(new, CONFIG_FILE)  # in one step, so that a crash never leaves half a file


def networks():
    """IPv4 networks of this PC, leaving out virtual adapters when there is a real one."""
    virtual = re.compile(r"vethernet|wsl|virtualbox|vmware|docker|hyper-v|tailscale|zerotier|vpn|wireguard|\btun|\btap", re.I)
    found = []
    for adapter in ifaddr.get_adapters():
        for ip in adapter.ips:
            if ip.is_IPv4 and not ip.ip.startswith(("127.", "169.254.")):
                found.append((bool(virtual.search(adapter.nice_name)), ipaddress.ip_interface(f"{ip.ip}/{ip.network_prefix}")))
    real = [n for is_virtual, n in found if not is_virtual]
    return real or [n for _, n in found]


def own_addresses():
    return {"127.0.0.1", "::1", "localhost"} | {ip.ip for a in ifaddr.get_adapters() for ip in a.ips if ip.is_IPv4}


def address_for(peer):
    """The address of this PC that the given device can reach."""
    nets = networks()
    try:
        for net in nets:
            if ipaddress.ip_address(peer) in net.network:
                return str(net.ip)
    except ValueError:
        pass
    return str(nets[0].ip) if nets else "127.0.0.1"


import update  # noqa: E402
import media  # noqa: E402
import phone  # noqa: E402
from version import VERSION  # noqa: E402
from follow import Follower  # noqa: E402 (needs log, resource and the settings above)

VLC_APP = "org.videolan.vlc-ios"


class Remote:
    """Apple's Companion protocol: wakes the Apple TV and opens VLC."""

    def __init__(self, tv):
        self.tv = tv
        self.atv = None
        self.lock = asyncio.Lock()

    @property
    def paired(self):
        return bool(self.tv.get("credentials"))

    @property
    def host(self):
        return self.tv.get("address")

    async def connect(self):
        async with self.lock:
            if self.atv:
                return self.atv
            loop = asyncio.get_running_loop()
            found = []
            if self.host:
                found = await pyatv.scan(loop, identifier=self.tv["identifier"], hosts=[self.host], timeout=3)
            if not found:
                found = await pyatv.scan(loop, identifier=self.tv["identifier"], timeout=5)
            if not found:
                raise RuntimeError("Apple TV not found on this network")
            device = found[0]
            device.set_credentials(Protocol.Companion, self.tv["credentials"])
            atv = await pyatv.connect(device, loop, protocol=Protocol.Companion)
            atv.listener = self
            self.atv = atv
            if str(device.address) != self.host:
                self.tv["address"] = str(device.address)
                save_config()
            return atv

    def connection_lost(self, _exc):
        self.atv = None

    def connection_closed(self):
        self.atv = None

    async def open(self, link):
        for attempt in (1, 2):
            atv = await self.connect()
            try:
                if atv.power.power_state == PowerState.Off:
                    await atv.power.turn_on()
                await atv.apps.launch_app(link)
                return
            except Exception:
                # The kept-open connection may have gone stale, so try once more with a new one.
                self.atv = None
                atv.close()
                if attempt == 2:
                    raise

    async def press(self, button):
        atv = await self.connect()
        await getattr(atv.remote_control, button)()


class Vlc:
    """VLC's Remote Playback connection. Times are in milliseconds."""

    places = {}  # Bonjour name -> (host, port), shared by all Apple TVs
    CLOSING = 1.5  # seconds that VLC needs to close its player. A video sent sooner has sound but no picture.

    def __init__(self, session, remote, tv):
        self.session, self.remote, self.tv = session, remote, tv
        self.ws = None
        self.closed_at = 0.0
        self.connecting = asyncio.Lock()
        self.heard = 0.0  # when VLC last answered. It only answers while it has a video.
        self.sent = {}  # what this PC asked for, and when
        self.aim = self.left = 0
        self.seeker = None
        self.lost = 0.0  # since when the connection is gone during a video
        self.on_change = lambda: None
        self.on_remote = lambda text: None  # something was done with the TV remote
        self.reset()

    def reset(self):
        if self.seeker:
            self.seeker.cancel()
        self.playing = False
        self.active = False
        self.opening = False  # a video was sent, but it hasn't started yet
        self.waiting = False  # VLC is loading
        self.closing = False  # it was told to close the video
        self.settled = 0.0  # until then, old positions may still arrive after a skip
        self.lost = 0.0
        self.title = ""
        self.time = self.duration = 0  # VLC tells the duration a moment after it starts
        self.stamp = 0.0
        self.waiter = asyncio.Event()

    @property
    def connected(self):
        return self.ws is not None and not self.ws.closed

    def status(self):
        if not self.connected:
            return "loading" if self.lost else "off"
        if self.closing:
            return "idle"
        if self.opening or (self.active and self.waiting):
            return "loading"
        if not self.active:
            return "idle"
        return "playing" if self.playing else "paused"

    def candidates(self):
        host = self.remote.host
        ports = [p for h, p in self.places.values() if h == host] + [self.tv.get("port", 80), 80]
        return [(host, p) for p in dict.fromkeys(ports)]

    async def answers(self, host, port):
        try:
            async with self.session.get(f"http://{host}:{port}/", timeout=aiohttp.ClientTimeout(total=2)) as r:
                return "VLC" in await r.text()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, UnicodeDecodeError):
            return False

    async def connect(self, seconds=0.0):
        """Try to connect, for up to the given time. VLC only listens while it is open."""
        end = time.monotonic() + seconds
        while not self.connected:
            async with self.connecting:
                for host, port in self.candidates():
                    if self.connected or not await self.answers(host, port):
                        continue
                    try:
                        self.ws = await self.session.ws_connect(f"ws://{host}:{port}/", timeout=aiohttp.ClientWSTimeout(ws_close=2), max_msg_size=0)
                    except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
                        continue
                    if self.lost:  # go on where it was. If VLC has no video any more, it stays silent.
                        self.lost, self.heard = 0.0, time.monotonic()
                        self.sent.pop("seekTo", None)
                    else:
                        self.reset()
                        self.heard = 0.0
                    self.port = port
                    if self.tv.get("port") != port:
                        self.tv["port"] = port
                        save_config()
                    asyncio.create_task(self.listen(self.ws))
                    log(f"{self.tv['name']}: connected to VLC")
            if self.connected:
                break
            if time.monotonic() >= end:
                return False
            await asyncio.sleep(0.4)
        return True

    async def listen(self, ws):
        try:
            async for msg in ws:
                try:
                    self.receive(json.loads(msg.data))
                except (ValueError, TypeError, AttributeError):
                    continue
        finally:
            if self.ws is ws:
                self.drop()

    def drop(self):
        ws, self.ws = self.ws, None
        if self.active and not self.closing:
            # A busy VLC can lose the connection and still go on, so first try to get it back.
            self.mark(self.position())
            self.lost = time.monotonic()
            self.on_change()
            log(f"{self.tv['name']}: lost the connection to VLC, trying again")
        else:
            self.closed()
        if ws is not None and not ws.closed:
            asyncio.create_task(ws.close())

    def closed(self):
        self.lost = 0.0
        self.gone()
        log(f"{self.tv['name']}: VLC was closed")

    def gone(self):
        """VLC has no video any more."""
        if self.active or self.opening:
            self.closed_at = time.monotonic()
        self.playing = self.active = self.opening = self.waiting = False
        self.on_change()

    def asked(self, *kinds, within=2.5):
        """Whether this PC asked for this itself, just now."""
        return any(time.monotonic() - self.sent.get(k, -99) < within for k in kinds)

    def receive(self, m):
        self.heard = time.monotonic()
        kind, media = m.get("type"), m.get("media") or {}
        duration = media.get("duration") or 0
        if duration > 0:
            self.duration = duration
        if media.get("title"):
            self.title = str(media["title"])
        at, before = m.get("currentTime"), (self.active, self.playing, self.waiting, self.opening)
        busy = self.opening or self.closing or not self.active
        if kind in ("play", "playing", "pause", "seekTo") and isinstance(at, (int, float)):
            jump = at - self.position()
            if time.monotonic() > self.settled:
                since = time.monotonic() - self.sent.get("seekTo", -99)
                if since < 15 and abs(at - self.left - since * 1000) < 4000 and abs(self.aim - self.left) > 5000:
                    pass  # VLC is still loading the place to skip to
                else:
                    if abs(jump) > 5000 and not busy and not self.waiting and not (since < 15 and abs(at - self.aim) < 12000):
                        self.on_remote(f"Skipped to {clock(at)} with the TV remote")
                    self.mark(at)
            elif abs(jump) < 3000:
                self.mark(at)
        if kind in ("play", "playing"):
            if kind == "play" and not busy and not self.playing and not self.asked("play", "seekTo"):
                self.on_remote("Resumed with the TV remote")
            if not self.playing:
                self.mark(self.position())
            self.playing = self.active = True
            self.opening = self.waiting = False
            self.waiter.set()
        elif kind == "pause":
            if not busy and self.playing and not self.asked("pause", "seekTo"):
                self.on_remote("Paused with the TV remote")
            self.mark(self.position())
            self.active, self.playing, self.waiting = True, False, False
        elif kind == "ended":
            if not busy and not self.asked("ended", within=5):
                left = self.duration - self.position() if self.duration else 0
                self.on_remote("The video ended" if self.duration and left < 15000 else "Stopped with the TV remote")
            self.closed_at = time.monotonic()
            self.gone()
        elif not kind:  # it has a video, but isn't playing: loading, or paused before this PC connected
            if self.playing:
                self.mark(self.position())
                self.waiting = True
            elif not self.opening:
                self.active = True
        if (self.active, self.playing, self.waiting, self.opening) != before:
            self.on_change()

    async def watch(self):
        """Stay connected to VLC for as long as it is open, whoever started the video."""
        checked = 0.0
        while True:
            await asyncio.sleep(1)
            try:
                if not self.connected:
                    await self.connect()
                    if self.lost and time.monotonic() - self.lost > 4:
                        self.closed()
                    if not self.connected and not self.lost:
                        await asyncio.sleep(1)
                    continue
                await self.send(type="playing")
                silent = time.monotonic() - self.heard
                patience = 15 if self.waiting or self.asked("seekTo", within=20) else 5  # loading keeps it busy
                if self.active and silent > patience:
                    self.gone()
                if silent > patience + 2 and time.monotonic() - checked > 8:
                    checked = time.monotonic()
                    host = self.remote.host
                    if not await self.answers(host, self.port) and not await self.answers(host, self.port) and self.connected:
                        self.drop()
            except Exception as e:
                log(f"{self.tv['name']}: lost VLC:", e or type(e).__name__)
                self.ws = None
                self.gone()

    def mark(self, ms):
        if isinstance(ms, (int, float)):
            self.time, self.stamp = ms, time.monotonic()

    def position(self):
        t = self.time + (time.monotonic() - self.stamp) * 1000 if self.playing and self.stamp and not self.waiting else self.time
        return min(t, self.duration) if self.duration else t

    async def send(self, **message):
        if self.connected:
            self.sent[message["type"]] = time.monotonic()
            await self.ws.send_str(json.dumps(message))
            return True
        return False

    async def clear(self):
        """Close what is playing, and wait until VLC has really closed it."""
        # VLC can crash when its connection is used to close a video, but not when the remote's back button does it.
        if (self.active or self.opening) and self.connected and self.remote.paired:
            self.closing = True
            try:
                await asyncio.wait_for(self.remote.press("menu"), 3)
                await self.until_closed(1.5)
            except Exception as e:
                log(f"{self.tv['name']}: could not press back:", e or type(e).__name__)
        if (self.active or self.opening) and await self.send(type="ended"):
            self.closing = True
            await self.until_closed(3)
        rest = self.CLOSING - (time.monotonic() - self.closed_at)
        if rest > 0:
            await asyncio.sleep(rest)
        self.reset()

    async def until_closed(self, seconds):
        sent = time.monotonic()
        while time.monotonic() - sent < seconds:
            await asyncio.sleep(0.2)
            if not self.active and not self.opening:
                break
            await self.send(type="playing")
            if time.monotonic() - max(self.heard, sent) > 1:
                self.gone()  # no answer means no video
                break
        self.closed_at = time.monotonic()

    async def seek(self, ms):
        """Skip. The first press goes out right away, and quick presses after it become one jump."""
        if time.monotonic() > self.settled:
            self.left = self.position()  # where VLC still is until it gets there
        self.aim = ms
        self.mark(ms)
        self.settled = time.monotonic() + 3
        self.on_change()
        if self.seeker is None or self.seeker.done():
            if self.duration:
                await self.send(type="seekTo", currentTime=int(ms))
                self.seeker = asyncio.create_task(self.gather(ms))
            else:
                self.seeker = asyncio.create_task(self.wait_for_length())

    async def wait_for_length(self):
        """VLC divides by the length of the video when it skips. Before it knows the length, that ends the video or crashes it."""
        began = time.monotonic()
        while not self.duration:
            if not self.active or self.closing or time.monotonic() - began > 20:
                self.settled = 0.0
                return
            self.settled = time.monotonic() + 3
            await self.send(type="playing")
            await asyncio.sleep(0.2)
        sent = self.aim
        self.settled = time.monotonic() + 3
        await self.send(type="seekTo", currentTime=int(sent))
        await self.gather(sent)

    async def gather(self, sent):
        await asyncio.sleep(0.5)
        while self.aim != sent and self.active and not self.closing:
            last = None
            while last != self.aim:
                last = self.aim
                await asyncio.sleep(0.3)
            sent = last
            self.settled = time.monotonic() + 3
            await self.send(type="seekTo", currentTime=int(sent))
            await asyncio.sleep(0.5)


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
        return f"http://{address_for(self.remote.host)}:{PORT}/share"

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
                    save_config()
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


def clock(ms):
    s = int(ms / 1000)
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


def hms(ms):
    s = max(0, int(ms // 1000))
    return f"{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}"


# ---------------------------------------------------------------- DLNA renderer
SERVICE = "urn:schemas-upnp-org:service:"
DEVICE = "urn:schemas-upnp-org:device:MediaRenderer:1"
SINK = ",".join(f"http-get:*:{t}:*" for t in ("video/mp4", "video/x-mkv", "video/x-matroska", "video/webm", "video/mpeg", "video/avi", "*"))
ACTIONS = {
    "AVTransport": {
        "SetAVTransportURI": ("InstanceID CurrentURI CurrentURIMetaData", ""),
        "Play": ("InstanceID Speed", ""), "Pause": ("InstanceID", ""), "Stop": ("InstanceID", ""),
        "Seek": ("InstanceID Unit Target", ""),
        "GetTransportInfo": ("InstanceID", "CurrentTransportState CurrentTransportStatus CurrentSpeed"),
        "GetPositionInfo": ("InstanceID", "Track TrackDuration TrackMetaData TrackURI RelTime AbsTime RelCount AbsCount"),
        "GetMediaInfo": ("InstanceID", "NrTracks MediaDuration CurrentURI CurrentURIMetaData NextURI NextURIMetaData PlayMedium RecordMedium WriteStatus"),
    },
    "RenderingControl": {
        "GetVolume": ("InstanceID Channel", "CurrentVolume"), "SetVolume": ("InstanceID Channel DesiredVolume", ""),
        "GetMute": ("InstanceID Channel", "CurrentMute"), "SetMute": ("InstanceID Channel DesiredMute", ""),
    },
    "ConnectionManager": {
        "GetProtocolInfo": ("", "Source Sink"),
        "GetCurrentConnectionIDs": ("", "ConnectionIDs"),
        "GetCurrentConnectionInfo": ("ConnectionID", "RcsID AVTransportID ProtocolInfo PeerConnectionManager PeerConnectionID Direction Status"),
    },
}
XML = '<?xml version="1.0" encoding="utf-8"?>'


async def act(player, action, a):
    vlc = player.vlc
    if action == "SetAVTransportURI":
        player.load(a["CurrentURI"], a["CurrentURIMetaData"])
    elif action == "Play":
        if Follower.current and Follower.current.on:
            raise RuntimeError("Already playing on the TV, no need to cast")
        await player.play()
    elif action == "Pause":
        await player.pause()
    elif action == "Stop":
        player.stop()
    elif action == "Seek":
        m = re.fullmatch(r"(\d+):(\d+):(\d+)(?:\.\d+)?", a["Target"])
        if not m:
            raise RuntimeError("Only seeking by time is supported")
        await vlc.seek(player.offset + ((int(m[1]) * 60 + int(m[2])) * 60 + int(m[3])) * 1000)
    elif action == "GetTransportInfo":
        return player.current_state(), "OK", 1
    elif action == "GetPositionInfo":
        t = hms(player.position())
        return int(bool(player.uri)), hms(vlc.duration), player.meta, player.uri, t, t, 0, 0
    elif action == "GetMediaInfo":
        return int(bool(player.uri)), hms(vlc.duration), player.uri, player.meta, "", "", "NETWORK", "NOT_IMPLEMENTED", "NOT_IMPLEMENTED"
    elif action == "GetVolume":
        return (100,)  # VLC on Apple TV has no volume control
    elif action == "GetMute":
        return (0,)
    elif action == "GetProtocolInfo":
        return "", SINK
    elif action == "GetCurrentConnectionIDs":
        return (0,)
    elif action == "GetCurrentConnectionInfo":
        return 0, 0, "", "", -1, "Input", "OK"
    return ()


def device_xml(player):
    base = f"/dlna/{player.tv['id']}"
    services = "".join(
        f"<service><serviceType>{SERVICE}{s}:1</serviceType><serviceId>urn:upnp-org:serviceId:{s}</serviceId><SCPDURL>{base}/{s}.xml</SCPDURL>"
        f"<controlURL>{base}/{s}/control</controlURL><eventSubURL>{base}/{s}/event</eventSubURL></service>" for s in ACTIONS)
    return (f'{XML}<root xmlns="urn:schemas-upnp-org:device-1-0"><specVersion><major>1</major><minor>0</minor></specVersion><device>'
            f"<deviceType>{DEVICE}</deviceType><friendlyName>{escape(player.name)}</friendlyName><manufacturer>Stremio to Apple TV helper</manufacturer>"
            f"<modelName>VLC on Apple TV</modelName><UDN>{player.udn}</UDN><serviceList>{services}</serviceList></device></root>")


def scpd_xml(service):
    names, actions = set(), ""
    for action, (ins, outs) in ACTIONS[service].items():
        args = ""
        for direction, words in (("in", ins), ("out", outs)):
            for n in words.split():
                names.add(n)
                args += f"<argument><name>{n}</name><direction>{direction}</direction><relatedStateVariable>A_ARG_TYPE_{n}</relatedStateVariable></argument>"
        actions += f"<action><name>{action}</name><argumentList>{args}</argumentList></action>"
    table = "".join(f'<stateVariable sendEvents="no"><name>A_ARG_TYPE_{n}</name><dataType>string</dataType></stateVariable>' for n in sorted(names))
    return (f'{XML}<scpd xmlns="urn:schemas-upnp-org:service-1-0"><specVersion><major>1</major><minor>0</minor></specVersion><actionList>{actions}</actionList>'
            f'<serviceStateTable>{table}<stateVariable sendEvents="yes"><name>LastChange</name><dataType>string</dataType></stateVariable></serviceStateTable></scpd>')


def make_app(manager):
    players = manager.players

    def xml(text, status=200):
        return web.Response(body=text.encode("utf-8"), status=status, headers={"Content-Type": 'text/xml; charset="utf-8"', "Ext": ""})

    @web.middleware
    async def guard(request, handler):
        # This PC and the paired phones may give commands, and only the Apple TVs that were added may fetch the shared links.
        if request.path.startswith("/share/"):
            if request.remote not in own_addresses() | {p.remote.host for p in players}:
                raise web.HTTPForbidden()
        elif request.path.startswith("/phone/"):
            phones = manager.phones
            if not phones.at_home(request.remote) or not phones.host_is_right(request.host):
                raise web.HTTPForbidden()
            if "key" in request.match_info and phones.phone_of(request.match_info["key"]) is None:
                raise web.HTTPForbidden()
        else:
            origin = request.headers.get("Origin")
            local = request.host in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")  # stops other websites from reaching the controls
            if request.remote not in own_addresses() or (origin and origin != f"http://{request.host}") or (not request.path.startswith("/dlna/") and not local):
                raise web.HTTPForbidden()
        return await handler(request)

    def player_of(request):
        for p in players:
            if p.tv["id"] == request.match_info["tv"]:
                return p
        raise web.HTTPNotFound()

    def active():
        """The Apple TV that the controls work on: the one Stremio plays on, or else one that plays."""
        follower = manager.follower
        if follower.session and follower.player:
            return follower.player
        return max(players, key=lambda p: (p.vlc.status() not in ("off", "idle"), p.is_active(), p.started), default=None)

    async def describe(request):
        player, name = player_of(request), request.match_info["name"]
        if name == "device":
            return xml(device_xml(player))
        if name not in ACTIONS:
            raise web.HTTPNotFound()
        return xml(scpd_xml(name))

    async def control(request):
        player = player_of(request)
        service = request.match_info["name"]
        action = re.search(r'#(\w+)"?\s*$', request.headers.get("SOAPAction", ""))
        spec = action and ACTIONS.get(service, {}).get(action[1])
        envelope = lambda inner: (f'{XML}<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
                                  f"<s:Body>{inner}</s:Body></s:Envelope>")
        fault = lambda code, text: xml(envelope(
            f'<s:Fault><faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring><detail><UPnPError xmlns="urn:schemas-upnp-org:control-1-0">'
            f"<errorCode>{code}</errorCode><errorDescription>{escape(text)}</errorDescription></UPnPError></detail></s:Fault>"), 500)
        if not spec:
            return fault(401, "Invalid Action")
        text, args = await request.text(), {}
        for n in spec[0].split():
            m = re.search(rf"<{n}(?:\s[^>]*)?>(.*?)</{n}>", text, re.S)
            args[n] = unescape(m[1]) if m else ""
        try:
            values = await act(player, action[1], args)
        except Exception as e:
            log(f"{action[1]}:", e or type(e).__name__)
            return fault(501, str(e))
        out = "".join(f"<{n}>{escape(str(v))}</{n}>" for n, v in zip(spec[1].split(), values))
        return xml(envelope(f'<u:{action[1]}Response xmlns:u="{SERVICE}{service}:1">{out}</u:{action[1]}Response>'))

    async def event(request):
        # Events are optional: Stremio also asks for the state itself.
        return web.Response(headers={"SID": request.headers.get("SID") or f"uuid:{uuid.uuid4()}", "TIMEOUT": "Second-1800"})

    async def share(request):
        token = request.match_info["token"]
        player = next((p for p in players if token in p.shared), None)
        if player is None:
            raise web.HTTPNotFound()
        player.fetched, item = True, player.shared[token]
        if isinstance(item, bytes):
            return web.Response(body=item, headers={"Content-Type": "text/plain; charset=utf-8"})
        if isinstance(item, media.Source):
            return await item.send(request)
        return await media.relay(app["manager"].session, item, request)

    async def controls(_request):
        return web.FileResponse(resource("window.html"), headers=phone.HEADERS)

    async def controls_do(request):
        body, player = await request.json(), active()
        if "key" in request.match_info:
            body = manager.phones.command(body)
        if body.get("tv"):
            player = next((p for p in players if p.tv["id"] == body["tv"]), None)
        if player is None:
            raise web.HTTPConflict()
        follower, do = manager.follower, body.get("do")
        try:
            if do == "pause":
                await player.pause()
            elif do == "play":
                await (follower.play() if follower.session and follower.player is player else player.resume())
            elif do == "skip":
                await player.skip(float(body["by"]))
            elif do in ("volume_up", "volume_down"):
                await player.volume(do)
            elif do == "seek":
                await player.go(float(body["to"]))
            elif do == "stop":
                await player.halt()
            elif do == "reload":
                await player.reload()
            elif do == "next":
                await follower.next()
            elif do in ("subs", "delay", "audio"):
                await follower.pick(do, body.get("value"))
        except Exception as e:
            log("Controls:", e or type(e).__name__)
            return web.json_response({"error": without_links(e)}, status=502)
        return web.json_response({})

    async def window_open(request):
        """The window keeps this request open for as long as it exists."""
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"})
        await response.prepare(request)
        key = request.match_info.get("key")
        if key is None:
            manager.windows += 1
            manager.seen_window = True
        try:
            shown, at, sent = None, 0, 0.0
            while True:
                status = manager.status()
                status.pop("log")
                if key is not None:
                    if manager.phones.phone_of(key) is None:
                        return response  # it was removed
                    status = manager.phones.status(status)
                now, clock_time = status["now"], time.monotonic()
                place = now.pop("time") if now else 0
                text = json.dumps(status)
                expected = at + (clock_time - sent) * 1000 * bool(now and now["state"] == "playing")
                if text != shown or abs(place - expected) > 400 or clock_time - sent > 5:
                    shown, at, sent = text, place, clock_time
                    if now:
                        now["time"] = place
                    await response.write(b"data: " + json.dumps(status).encode() + b"\n\n")
                await asyncio.sleep(0.1 if key is None else 0.2)
        except (ConnectionError, asyncio.CancelledError):
            return response
        finally:
            if key is None:
                manager.windows -= 1

    async def phone_target(request):
        id = (await request.json()).get("id")
        if id != "pc" and id not in [p.tv["id"] for p in players]:
            raise web.HTTPForbidden()
        await manager.follower.choose(id)
        return web.json_response({})

    async def status(_request):
        return web.json_response(manager.status(), headers={"Cache-Control": "no-store"})

    async def manage(request):
        body = await request.json()
        do = {"scan": manager.scan, "pair": manager.pair, "code": manager.code, "cancel": manager.cancel, "remove": manager.remove,
              "stremio": manager.follower.launch, "target": manager.follower.choose,
              "update": manager.update, "ignore_update": manager.ignore_update, "resize": manager.resize,
              "invite": manager.phones.invite, "cancel_invite": manager.phones.cancel_invite, "remove_phone": manager.phones.remove}.get(body.pop("do", None))
        if do is None:
            raise web.HTTPNotFound()
        try:
            return web.json_response(await do(**body) or {})
        except Exception as e:
            return web.json_response({"error": without_links(e) or type(e).__name__}, status=502)

    app = web.Application(middlewares=[guard])
    app["manager"] = manager
    app.router.add_get("/window", window_open)
    app.router.add_get("/status", status)
    app.router.add_post("/manage", manage)
    app.router.add_get("/", controls)
    app.router.add_post("/controls/do", controls_do)
    app.router.add_get("/phone/ping", manager.phones.ping)
    app.router.add_get("/phone/icon.png", manager.phones.icon)
    app.router.add_get("/icon.png", manager.phones.icon)
    app.router.add_get("/phone/pair/{code}", manager.phones.pair_page)
    app.router.add_post("/phone/pair/{code}", manager.phones.pair)
    app.router.add_get("/phone/{key}/", controls)
    app.router.add_get("/phone/{key}/window", window_open)
    app.router.add_post("/phone/{key}/controls/do", controls_do)
    app.router.add_post("/phone/{key}/target", phone_target)
    app.router.add_get("/phone/{key}/picture/{name}", manager.phones.show_picture)
    app.router.add_get("/dlna/{tv}/{name}.xml", describe)
    app.router.add_post("/dlna/{tv}/{name}/control", control)
    app.router.add_route("*", "/dlna/{tv}/{name}/event", event)
    app.router.add_get("/share/{token}/{file}", share)  # also answers HEAD
    return app


class Ssdp(asyncio.DatagramProtocol):
    """Answers Stremio's search for TVs. Only answers this PC, so other people's Stremio won't list it."""

    def __init__(self, players):
        self.players = players

    @property
    def answers(self):
        if Follower.current and Follower.current.on:
            return  # Stremio already plays on the TV by itself
        for p in self.players:
            place = f"/dlna/{p.tv['id']}/device.xml"
            yield p.udn, p.udn, place
            for t in ["upnp:rootdevice", DEVICE] + [f"{SERVICE}{s}:1" for s in ACTIONS]:
                yield t, f"{p.udn}::{t}", place

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        text = data.decode("utf-8", "replace")
        if not text.startswith("M-SEARCH") or addr[0] not in own_addresses():
            return
        m = re.search(r"^ST:\s*(.+?)\s*$", text, re.I | re.M)
        for t, usn, place in self.answers:
            if m and m[1] in ("ssdp:all", t):
                self.answer(t, usn, place, addr[0], addr)

    def answer(self, t, usn, place, ip, addr):
        self.transport.sendto((
            f"HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=1800\r\nEXT:\r\nLOCATION: http://{ip}:{PORT}{place}\r\n"
            f"SERVER: Windows/10 UPnP/1.0 StremioAppleTV/1.0\r\nST: {t}\r\nUSN: {usn}\r\n\r\n").encode(), addr)

    def tell_stremio(self):
        """Send the answers straight to Stremio on this PC, for when its search doesn't reach this program."""
        for process in psutil.process_iter(["name"]):
            try:
                if not (process.info["name"] or "").lower().startswith("stremio"):
                    continue
                connections = process.net_connections(kind="udp4")
            except (psutil.Error, OSError):
                continue
            for c in connections:
                if c.laddr and c.laddr.ip in own_addresses() | {"0.0.0.0"} and c.laddr.port not in (1900, 5353):
                    ip = address_for("0.0.0.0") if c.laddr.ip == "0.0.0.0" else c.laddr.ip
                    for t, usn, place in list(self.answers):
                        if t == DEVICE:
                            self.answer(t, usn, place, ip, (ip, c.laddr.port))


async def start_ssdp(players):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    sock.bind(("", 1900))
    sock.setblocking(False)
    joined = set()

    async def join():
        # Repeats, because the network can change when a laptop wakes up or switches Wi-Fi.
        while True:
            for ip in own_addresses() - {"::1", "localhost"} - joined:
                try:
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, struct.pack("4s4s", socket.inet_aton("239.255.255.250"), socket.inet_aton(ip)))
                    joined.add(ip)
                except OSError:
                    pass
            await asyncio.sleep(15)

    _, ssdp = await asyncio.get_running_loop().create_datagram_endpoint(lambda: Ssdp(players), sock=sock)
    return ssdp, asyncio.create_task(join())


async def watch_stremio(manager, ssdp):
    """Check whether Stremio lists the Apple TVs, help it along if not, and say so in the window."""
    session, players = manager.session, manager.players
    said, missing_since = None, None
    while True:
        if manager.follower.on:
            await asyncio.sleep(3)
            continue
        try:
            async with session.get("http://127.0.0.1:11470/casting/", timeout=aiohttp.ClientTimeout(total=3)) as r:
                listed = {d.get("id") for d in await r.json(content_type=None)}
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, AttributeError, TypeError):
            listed = None
        if listed is None:
            missing_since, now = None, "waiting for Stremio to start"
            manager.stremio = "off"
        elif not players:
            missing_since, now = None, None
            manager.stremio = "no-tvs"
        elif all(p.tv["id"] in listed for p in players):
            missing_since, now = None, "it lists " + ", ".join(p.name for p in players) + " in the cast menu"
            manager.stremio = "ok"
        else:
            missing_since = missing_since or time.monotonic()
            await asyncio.to_thread(ssdp.tell_stremio)
            manager.stremio = "looking" if time.monotonic() - missing_since < 20 else "missing"
            now = said if time.monotonic() - missing_since < 20 else "it does NOT see the Apple TVs. Restart Stremio, and turn off any VPN"
        if now and now != said:
            log("Stremio:", now)
            said = now
        await asyncio.sleep(3 if missing_since or not players else 6)


async def watch_for_vlc():
    """Keep track of where VLC listens, so connecting is quick."""
    zc = AsyncZeroconf()

    async def resolve(kind, name):
        info = AsyncServiceInfo(kind, name)
        if await info.async_request(zc.zeroconf, 3000):
            hosts = [a for a in info.parsed_addresses() if ":" not in a]
            if hosts:
                Vlc.places[name] = (hosts[0], info.port)

    def changed(zeroconf, service_type, name, state_change):
        if state_change is ServiceStateChange.Removed:
            Vlc.places.pop(name, None)
        else:
            asyncio.ensure_future(resolve(service_type, name))

    return zc, AsyncServiceBrowser(zc.zeroconf, "_http._tcp.local.", handlers=[changed])


class StremioKeys(threading.Thread):
    """Space and the arrow keys in the Stremio window control the TV during a cast.

    Uses Windows hotkeys for just these keys, and only holds them while a cast is running and
    Stremio is the active window. Nothing else that is typed reaches this program.
    """
    KEYS = {1: 0x20, 2: 0x25, 3: 0x27, 4: 0x26, 5: 0x28}  # space, left, right, up, down

    def __init__(self, players, loop):
        super().__init__(daemon=True)
        self.players, self.loop = players, loop

    def press(self, key):
        player = max(self.players, key=lambda p: (p.is_active(), p.started), default=None)
        if player is None:
            return
        if key in (4, 5):
            action = player.volume("volume_up" if key == 4 else "volume_down")
        else:
            action = player.toggle() if key == 1 else player.skip(-30000 if key == 2 else 30000)
        future = asyncio.run_coroutine_threadsafe(action, self.loop)
        future.add_done_callback(lambda f: f.exception() and log("Keys:", f.exception()))

    def run(self):
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32")
        kernel32 = ctypes.WinDLL("kernel32")
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        def stremio_is_active():
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
            handle = kernel32.OpenProcess(0x1000, False, pid.value) if pid.value else None  # name only
            if not handle:
                return False
            name, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            ok = kernel32.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size))
            kernel32.CloseHandle(handle)
            return bool(ok) and name.value.rsplit("\\", 1)[-1].lower().startswith("stremio")

        held, msg = [], wintypes.MSG()
        while True:
            wanted = not Follower.current.on and any(p.is_active() for p in list(self.players)) and stremio_is_active()
            if wanted and not held:
                held = [k for k, code in self.KEYS.items() if user32.RegisterHotKey(None, k, 0, code)]
            elif held and not wanted:
                for k in held:
                    user32.UnregisterHotKey(None, k)
                held = []
            while user32.PeekMessageW(ctypes.byref(msg), None, 0x0312, 0x0312, 1):  # WM_HOTKEY
                self.press(msg.wParam)
            time.sleep(0.05)


class Manager:
    """The list of Apple TVs, and everything the window can do with it."""

    def __init__(self, session):
        self.session = session
        self.players = [Player(session, tv) for tv in CONFIG["tvs"]]
        self.stremio = "off"
        self.windows, self.seen_window = 0, False
        self.found = {}  # identifier -> device, from the last search
        self.pairing = None  # (device, handler, session) while waiting for the code
        self.follower = Follower(self)
        self.phones = phone.Phones(self)
        self.watchers = {}
        self.newer, self.updating = None, None  # a newer version, and how much of it is downloaded (0 to 1)
        for p in self.players:
            self.watch(p)

    def watch(self, player):
        player.vlc.on_change = self.follower.poke.set
        self.watchers[player] = asyncio.create_task(player.vlc.watch())

    def is_playing(self):
        return self.follower.session is not None or any(p.vlc.status() not in ("off", "idle") or p.state == "TRANSITIONING" for p in self.players)

    async def look_for_update(self):
        try:
            self.newer = await update.check(self.session)
            log(f"version {VERSION},", f"{self.newer['version']} is ready to download" if self.newer else "the newest one")
        except Exception as e:
            log(f"version {VERSION}, could not look for a newer one:", e or type(e).__name__)

    async def resize(self, width, height, big):
        """Remember the size of the window."""
        CONFIG["window"] = {**CONFIG.get("window", {}), "big": bool(big), **({} if big else {"width": max(420, min(int(width), 8000)), "height": max(560, min(int(height), 8000))})}
        save_config()

    async def ignore_update(self):
        if self.newer:
            CONFIG["ignored_update"] = self.newer["version"]
            save_config()

    async def update(self):
        """Download the newer version, put it in place of this one and start it."""
        program = update.program()
        if self.newer is None or self.updating is not None:
            return
        if program is None:
            raise RuntimeError("only the .exe can update itself")
        if self.is_playing():
            raise RuntimeError("Stop the video first")
        self.updating = 0

        def progress(part):
            self.updating = round(part, 2)
        try:
            await update.download(self.session, self.newer, update.places(program)[2], progress)
            if self.is_playing():
                raise RuntimeError("Stop the video first, then try again")
            new = update.swap(program)
        except PermissionError:
            self.updating = None
            raise RuntimeError("Windows does not let the app change its own folder. Move the app to another folder, such as Documents")
        except BaseException:
            self.updating = None
            raise
        log(f"updated to {self.newer['version']}, starting it")
        await self.follower.release()
        update.restart(new)
        asyncio.get_running_loop().call_later(0.5, os._exit, 0)

    async def keep_ready(self):
        """Stay connected to the chosen Apple TV, also after it or this PC was asleep."""
        while True:
            await asyncio.sleep(45)
            player = self.follower.target_player()
            if player and player.remote.paired and not player.remote.atv:
                try:
                    await player.remote.connect()
                except Exception:
                    pass  # it is probably switched off

    def status(self):
        added = {p.tv["identifier"] for p in self.players}
        follower = self.follower
        playing = follower.player if follower.session else None
        busy = [p for p in self.players if (p.vlc.status() not in ("off", "idle") and not p.stopping) or p.state == "TRANSITIONING"]
        if playing is None or (playing not in busy and busy):
            playing = max(busy, key=lambda p: p.started, default=playing)
        now = None
        if playing:
            state = "loading" if playing.state == "TRANSITIONING" else playing.vlc.status()
            ours = follower.session is not None and follower.player is playing
            now = {"tv": playing.tv["id"], "name": playing.name, "state": "stopped" if state in ("off", "idle") else state, "time": int(playing.place()), "duration": int(playing.length()),
                   "volume": playing.remote.paired, "ours": ours, "info": follower.info if ours else {"name": playing.vlc.title}, "reload": bool(playing.wanted),
                   "activity": playing.activity[0] if time.monotonic() - playing.activity[1] < 8 else "",
                   "loaded": round(playing.source.loaded(), 2) if playing.source and playing.wanted and not playing.burned else 0,
                   "choices": follower.choices() if ours else None}
        return {
            "stremio": follower.state,
            "cast": self.stremio,
            "target": follower.target,
            "now": now,
            "tvs": [{"id": p.tv["id"], "name": p.name, "paired": p.remote.paired, "vlc": p.vlc.status()} for p in self.players],
            "found": [{"identifier": i, "name": d.name, "version": d.device_info.version, "address": str(d.address), "added": i in added} for i, d in self.found.items()],
            "version": VERSION, "updating": self.updating,
            "update": self.newer and {"version": self.newer["version"], "notes": self.newer["notes"], "ignored": CONFIG.get("ignored_update") == self.newer["version"]},
            "phones": [{"id": p["id"], "name": p["name"]} for p in self.phones.paired],
            "note": max(self.players, key=lambda p: p.started).note if self.players else ("", False),
            "log": list(RECENT),
        }

    async def scan(self):
        devices = await pyatv.scan(asyncio.get_running_loop(), timeout=5)
        self.found = {d.identifier: d for d in devices if d.identifier and "TV" in str(d.device_info.model_str)}
        return {"count": len(self.found)}

    def add(self, device):
        """Add an Apple TV right away, so casting works even if pairing fails."""
        for p in self.players:
            if p.tv["identifier"] in device.all_identifiers:
                p.tv["address"] = str(device.address)
                save_config()
                return p
        # Two Apple TVs with the same name would look the same in Stremio.
        same = any(p.name == device.name for p in self.players)
        tv = {"id": str(uuid.uuid4()), "identifier": device.identifier, "address": str(device.address),
              "name": f"{device.name} ({device.address})" if same else device.name}
        CONFIG["tvs"].append(tv)
        save_config()
        player = Player(self.session, tv)
        self.players.append(player)
        self.watch(player)
        log(f"{player.name}: added")
        return player

    async def pair(self, identifier):
        await self.cancel()
        device = self.found.get(identifier)
        if device is None:
            raise RuntimeError("Search again first")
        self.add(device)
        if device.get_service(Protocol.Companion) is None:
            raise RuntimeError("this Apple TV does not offer pairing")
        session = aiohttp.ClientSession()
        try:
            handler = await pyatv.pair(device, Protocol.Companion, asyncio.get_running_loop(), session=session)
        except BaseException:
            await session.close()
            raise
        self.pairing = (device, handler, session)
        try:
            await asyncio.wait_for(handler.begin(), 15)
        except Exception as e:
            await self.cancel()
            log(f"{device.name}: pairing did not start:", e or type(e).__name__)
            raise

    async def code(self, code):
        if self.pairing is None:
            raise RuntimeError("Start pairing again")
        device, handler, _ = self.pairing
        try:
            handler.pin(int(code))
            await asyncio.wait_for(handler.finish(), 15)
            if not handler.has_paired:
                raise RuntimeError("the Apple TV did not accept the code")
            player = self.add(device)
            player.tv["credentials"] = handler.service.credentials
            save_config()
            log(f"{player.name}: paired (tvOS {device.device_info.version})")
        except Exception as e:
            log(f"{device.name}: pairing failed:", e or type(e).__name__)
            raise
        finally:
            await self.cancel()
        asyncio.create_task(self.warm_up(player))

    async def cancel(self):
        if self.pairing:
            _, handler, session = self.pairing
            self.pairing = None
            try:
                await handler.close()
            finally:
                await session.close()

    async def remove(self, id):
        for p in list(self.players):
            if p.tv["id"] == id:
                if self.follower.player is p and self.follower.session:
                    await p.halt()
                    self.follower.clear()
                self.players.remove(p)
                self.watchers.pop(p).cancel()
                p.forget()
                if p.vlc.connected:
                    await p.vlc.ws.close()
                CONFIG["tvs"].remove(p.tv)
                save_config()
                if p.remote.atv:
                    p.remote.atv.close()
                log(f"{p.name}: removed")

    async def warm_up(self, player):
        """Stay connected, so that VLC opens faster later."""
        if player.remote.paired:
            try:
                await player.remote.connect()
                player.log("ready")
            except Exception as e:
                player.log("could not reach it yet:", e or type(e).__name__)

    async def refresh_addresses(self):
        """Routers sometimes give an Apple TV a new address."""
        if CONFIG["tvs"]:
            for device in await pyatv.scan(asyncio.get_running_loop(), identifier={t["identifier"] for t in CONFIG["tvs"]}, timeout=4):
                for tv in CONFIG["tvs"]:
                    if tv["identifier"] in device.all_identifiers:
                        tv["address"] = str(device.address)
            save_config()


async def serve(ready):
    async with aiohttp.ClientSession() as session:
        manager = Manager(session)
        runner = web.AppRunner(make_app(manager), access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", PORT).start()
        if "--updated" in sys.argv:  # the window of the version before connects again
            asyncio.get_running_loop().call_later(6, lambda: manager.seen_window or ready())
        else:
            ready()
        ssdp, joining = await start_ssdp(manager.players)
        vlc_watch = await watch_for_vlc()
        keep = [joining, vlc_watch, asyncio.create_task(manager.phones.announce(vlc_watch[0])), asyncio.create_task(watch_stremio(manager, ssdp)), asyncio.create_task(manager.follower.run()), asyncio.create_task(manager.keep_ready()), asyncio.create_task(manager.look_for_update())]
        if sys.platform == "win32":
            StremioKeys(manager.players, asyncio.get_running_loop()).start()

        async def warm_up():
            await manager.refresh_addresses()
            await asyncio.gather(*(manager.warm_up(p) for p in manager.players))

        keep.append(asyncio.create_task(warm_up()))
        closed, started = 0, time.monotonic()
        # A reload closes the connection for a moment, so only stop once the window is really gone.
        while closed < 4:
            await asyncio.sleep(1)
            closed = closed + 1 if manager.seen_window and not manager.windows else 0
            if not manager.seen_window and time.monotonic() - started > 60:
                raise RuntimeError("its window did not open")
        await manager.follower.release()
        os._exit(0)  # the window is closed, so stop right now instead of waiting for searches that are still running


def open_window():
    """Show the page in a window of its own with Edge, or else in the normal browser."""
    home = f"http://127.0.0.1:{PORT}/"
    size = CONFIG.get("window", {})
    shape = "--start-maximized" if size.get("big") else f"--window-size={size.get('width', 520)},{size.get('height', 860)}"
    for base in ("ProgramFiles(x86)", "ProgramFiles"):
        edge = Path(os.environ.get(base, "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if os.environ.get(base) and edge.exists():
            subprocess.Popen([str(edge), f"--app={home}", shape, "--no-first-run"])
            return
    webbrowser.open(home)


def message(text):
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "Stremio to Apple TV", 0x40)
    else:
        print(text)


def is_free(port):
    # Listening shows this at once. Connecting to a free port takes Windows seconds.
    with socket.socket() as s:
        if sys.platform == "win32":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def refresh_icon():
    """After an update, Windows may still show the icon of the version before."""
    try:
        import ctypes
        tell = ctypes.WinDLL("shell32").SHChangeNotify
        tell.argtypes = [ctypes.c_long, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_void_p]
        tell.restype = None
        tell(0x2000, 0x0005, str(update.program()), None)  # this file has changed
        tell(0x08000000, 0x0000, None, None)  # draw all icons again
    except (OSError, AttributeError):
        pass  # not on Windows


def is_this_app(port):
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/", timeout=2) as r:
            return b"<title>Stremio to Apple TV</title>" in r.read(4096)
    except (OSError, ValueError, http.client.HTTPException):
        return False


def choose_port():
    """The port to use, and whether the app is already open there. Other programs may use the first one."""
    ports = range(PORT, PORT + 5)
    for _ in range(80 if "--updated" in sys.argv else 1):  # after an update, the version before is still closing
        busy = [p for p in ports if not is_free(p)]
        ours = next((p for p in busy if is_this_app(p)), None)
        if ours is None:
            return next((p for p in ports if p not in busy), None), False
        time.sleep(0.25)
    return ours, True


def main():
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore", DeprecationWarning)  # pyatv renamed its volume buttons, the old ones do not wait for a reply
    global PORT
    port, already_open = choose_port()
    if port is None:
        return message("Other programs on this PC use the ports that this app needs (8787 to 8791). Close them and try again.")
    PORT = port
    if already_open:
        return open_window()
    if update.program():
        update.places(update.program())[2].unlink(missing_ok=True)  # of an update that was interrupted
        if "--updated" in sys.argv:
            refresh_icon()
    try:
        asyncio.run(serve(open_window))
    except Exception as e:
        message(f"Stremio to Apple TV had to stop: {without_links(e) or type(e).__name__}")
    os._exit(0)  # don't wait for the keyboard thread


if __name__ == "__main__":
    main()
