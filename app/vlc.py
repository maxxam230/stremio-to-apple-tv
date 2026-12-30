"""VLC's Remote Playback connection: what VLC plays, and commands for it."""
import asyncio
import json
import time

import aiohttp

import base
from base import describe, is_number, log


class Vlc:
    """VLC's Remote Playback connection. Times are in milliseconds.

    Its phase says what VLC does: idle, opening (a video was sent, but VLC hasn't reacted), loading, playing, paused,
    or closing. Only turn() changes it.

    After its first video, VLC answers {} for as long as it is open, also in its own menu. So {} never means that
    there is a video. It says "play" when it starts to open a link, also when that link turns out not to work.
    """

    places = {}  # Bonjour name -> (host, port), shared by all Apple TVs
    CLOSING = 1.5  # seconds that VLC needs to close its player. A video sent sooner has sound but no picture.

    PATIENCE = 12  # seconds to wait until VLC says that it closed a video
    BACK = 10  # seconds that VLC gets to answer again after this PC was asleep. Its network needs a moment too.
    LATE = 0.7  # seconds that an answer can be behind after a pause or play

    def __init__(self, session, remote, tv):
        self.session, self.remote, self.tv = session, remote, tv
        self.ws = None
        self.closed_at = self.closing_at = 0.0
        self.connecting = asyncio.Lock()
        self.clearing = asyncio.Lock()  # two at the same time would press menu twice, and that leaves VLC
        self.heard = 0.0  # when VLC last answered. It stays silent until its first video.
        self.sent = {}  # what this PC asked for, and when
        self.aim = self.left = 0
        self.ignored = False  # whether it said "pause" when that seemed to be a late answer
        self.seeker = None
        self.on_change = lambda: None
        self.on_pause = lambda paused: None  # it paused or went on, and this PC didn't just ask for that
        self.on_quit = lambda: None  # VLC closed right after something that this PC asked for
        self.on_found = lambda: None  # it has a video that this PC sent before
        self.before_look = lambda: None  # comes before every conclusion from how long something took
        self.remaining = lambda: self.duration - self.position() if self.duration else None
        self.phase, self.why = "idle", ""  # why the last video ended: ended, tv (someone stopped it), failed (it never had a picture), quit (VLC is gone) or app
        self.ours = False  # whether its video came from this PC
        self.time, self.stamp = 0, 0.0
        self.started = asyncio.Event()  # the video that this PC sent has a picture
        self.over = asyncio.Event()  # there is no video any more. Stays set until the next one.
        self.before = None  # the time in the last answer while loading. Once it moves, there is a picture.
        self.still = 0.0  # when it last said that it plays while it should close
        self.had_video = False  # whether this VLC ever had a video. One that did always answers, a new one stays silent.
        self.back_at = 0.0  # when the connection came back, until it is known whether it is still the same VLC
        self.slept_at = None  # where the video was when this PC fell asleep, until it is known whether VLC still has it
        self.skipped = None  # where someone wants to go since that sleep
        self.ran_out = False  # whether the last video ended by itself. Then its old screen hides the picture of the next one.
        self.forced = False  # whether the last video only closed after "ended". Then the menu button may have left VLC.
        self.reset()

    def reset(self):
        if self.seeker:
            self.seeker.cancel()
        self.turn("idle", "app")
        self.settled = 0.0  # until then, old positions may still arrive after a skip
        self.lost = 0.0  # since when the connection is gone during a video
        self.lost_at = 0  # where the video was then
        self.blamed = False  # whether this PC had just asked for something then
        self.title = ""
        self.time = self.duration = 0  # VLC tells the duration a moment after it starts
        self.stamp = 0.0

    def turn(self, phase, why=""):
        """The only place where the phase changes."""
        if phase == self.phase:
            return
        self.mark(self.position())  # only a playing video moves on by itself
        self.before = None
        if phase == "idle":
            self.over.set()
            self.closed_at = time.monotonic()
            self.why, self.ours, self.slept_at = why, False, None
            if why != "quit":
                self.remember(None)
        elif phase == "playing":
            self.started.set()
        elif phase == "opening":
            self.started.clear()
            self.ran_out = False
            self.ours, self.back_at = True, 0.0  # from now on a new VLC answers too
        elif phase == "closing":
            self.closing_at = time.monotonic()
        if phase != "idle":
            self.over.clear()
            self.had_video = True
        self.phase = phase
        self.on_change()

    def remember(self, length):
        """Keep in the settings that VLC has a video from this PC. After a crash of the app, it can still be closed."""
        before = self.tv.get("sent")
        if length is None:
            if self.tv.pop("sent", None) is not None:
                base.save_config()
        elif before is None or abs(length - before) > 60000:  # a converted video keeps getting longer
            self.tv["sent"] = length
            base.save_config()

    @property
    def has_video(self):
        return self.phase in ("loading", "playing", "paused")

    @property
    def connected(self):
        return self.ws is not None and not self.ws.closed

    def status(self):
        if not self.connected:
            return "loading" if self.lost else "off"
        return {"opening": "loading", "closing": "idle"}.get(self.phase, self.phase)

    def candidates(self):
        host = self.remote.host
        if self.lost:  # it was there a moment ago, so don't look anywhere else
            return [(host, self.port)]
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
                        self.mark(self.lost_at)
                        self.lost, self.heard = 0.0, time.monotonic()
                        self.sent.pop("seekTo", None)
                    elif self.phase == "playing":  # Remote Playback was off until now, so the time was a guess
                        self.heard = time.monotonic()
                    else:
                        self.reset()
                        self.heard = 0.0
                    self.port = port
                    if self.tv.get("port") != port:
                        self.tv["port"] = port
                        base.save_config()
                    asyncio.create_task(self.listen(self.ws))
                    log(f"{self.tv['name']}: connected to VLC")
                    self.back_at = time.monotonic() if self.had_video else 0.0
            if self.connected:
                break
            if time.monotonic() >= end:
                return False
            await asyncio.sleep(0.4)
        return True

    async def listen(self, ws):
        try:
            async for msg in ws:
                self.before_look()
                if self.ws is not ws:
                    break
                try:
                    self.receive(json.loads(msg.data))
                except (ValueError, TypeError, AttributeError):
                    continue
        finally:
            self.before_look()
            if self.ws is ws:
                self.drop()

    def drop(self):
        ws, self.ws = self.ws, None
        if self.has_video:
            # A busy VLC can lose the connection and still go on, so first try to get it back.
            self.blamed = self.asked("play", "pause", "seekTo", within=5)
            self.lost_at = self.position()
            self.lost = time.monotonic()
            self.on_change()
            log(f"{self.tv['name']}: lost the connection to VLC, trying again")
        else:
            self.closed()
        if ws is not None and not ws.closed:
            asyncio.create_task(ws.close())

    def woke(self, asleep):
        """This PC was asleep for so many seconds. The connection looks fine then, but can be dead, so make a new one. Until
        VLC says that it plays, the video waits: waking up is no person who pressed play."""
        if self.phase == "playing":
            self.stamp += asleep  # nobody saw it go on
        self.settled = 0.0  # a skip from before the sleep is over
        self.heard = time.monotonic()
        if self.has_video and (self.connected or self.lost):
            at = self.position()
            self.drop()
            self.turn("paused")
            self.slept_at, self.skipped = at, None
        elif self.connected:
            ws, self.ws = self.ws, None
            asyncio.create_task(ws.close())

    async def is_back(self):
        """After a sleep: wait until it is known whether VLC still has the video."""
        while self.has_video and (self.lost or self.back_at):
            await asyncio.sleep(0.1)
        return self.has_video

    def closed(self):
        lost, self.lost = self.lost, 0.0
        self.gone("quit")
        if lost:
            self.mark(self.lost_at)
        log(f"{self.tv['name']}: VLC was closed", self.last_asked())
        if lost and self.blamed:
            self.on_quit()

    def gone(self, why):
        """VLC has no video any more."""
        left = self.remaining()
        self.turn("idle", "ended" if why == "tv" and left is not None and left < 15000 else why)

    def asked(self, *kinds, within):
        """Whether this PC asked for this itself, just now."""
        return any(time.monotonic() - self.sent.get(k, -99) < within for k in kinds)

    def last_asked(self):
        """What VLC was asked last, for the log. The question what it plays goes out all the time, so that doesn't count."""
        kind, at = max(((k, t) for k, t in self.sent.items() if k != "playing"), key=lambda x: x[1], default=("", 0))
        return f"({time.monotonic() - at:.1f}s after {kind})" if kind else ""

    def is_same(self, same):
        """For the log: what it means that the connection came back."""
        self.back_at, self.had_video = 0.0, same
        log(f"{self.tv['name']}:", "it is the same VLC as before" if same else "it says nothing, so VLC was closed or crashed in between")

    def receive(self, m):
        self.heard = time.monotonic()
        if self.back_at:
            self.is_same(True)
        kind, media = m.get("type"), m["media"] if isinstance(m.get("media"), dict) else {}
        duration = media.get("duration")
        if is_number(duration) and duration > 0:
            self.duration = duration
        if media.get("title"):
            self.title = str(media["title"])
        at, before = m["currentTime"] if is_number(m.get("currentTime")) else None, self.phase
        if kind == "ended":
            if before == "opening":
                return  # that was the last video
            failed = self.ours and not self.started.is_set()
            left = self.remaining()
            self.ran_out = self.ran_out or before == "playing" and left is not None and left < 2000
            return self.gone("app" if before == "closing" or self.asked("ended", within=5) else "failed" if failed else "tv")
        if before == "closing":  # only the end counts now
            if kind == "playing":
                self.still = time.monotonic()
            return
        if before == "idle" and kind not in ("play", "playing"):
            return
        if kind in ("play", "playing", "pause", "seekTo") and at is not None:
            jump = at - self.position()
            if time.monotonic() > self.settled:
                since = time.monotonic() - self.sent.get("seekTo", -99)
                if since < 15 and abs(at - self.left - since * 1000) < 4000 and abs(self.aim - self.left) > 5000:
                    pass  # VLC is still loading the place to skip to
                else:
                    self.mark(at)
            elif abs(jump) < 3000:
                self.mark(at)
        ordered = max(("play", "pause"), key=lambda k: self.sent.get(k, -99))
        late = self.asked(ordered, within=self.LATE)
        if kind == "playing" and at is not None:
            if self.slept_at is not None and self.skipped is not None:
                asyncio.create_task(self.seek(self.skipped))
            self.slept_at = None  # it just went on
        if kind in ("play", "playing"):
            if late and ordered == "pause" and before == "paused":
                return
            self.ignored = False
            moves = kind == "playing" and self.before is not None and at is not None and at > self.before
            if before == "paused" and self.started.is_set() or moves:
                self.turn("playing")
            elif before != "playing":
                self.turn("loading")
                self.before = at
        elif kind == "pause" and before != "opening":
            self.ignored = late and ordered == "play" and before == "playing"
            if not self.ignored:
                self.turn("paused")
                if self.duration:
                    self.started.set()  # someone was very quick
        elif not kind and before == "playing":
            self.turn("paused" if self.ignored and not late else "loading" if not self.ignored else before)
        if self.ours and "paused" in (before, self.phase) and before != self.phase:
            self.on_pause(self.phase == "paused")
        if self.has_video and self.duration:
            if self.ours:
                self.remember(self.duration)
            elif abs(self.duration - self.tv.get("sent", -9999)) < 1500:
                self.ours = True  # it was silent for a while, or this app has restarted
                self.on_change()
                self.on_found()

    async def watch(self):
        """Stay connected to VLC for as long as it is open, whoever started the video."""
        checked = 0.0
        while True:
            await asyncio.sleep(1)
            self.before_look()
            try:
                if not self.connected:
                    await self.connect()
                    if self.lost and time.monotonic() - self.lost > (self.BACK if self.slept_at is not None else 1.5 if self.blamed else 4):
                        self.closed()
                    if not self.connected and not self.lost:
                        await asyncio.sleep(1)
                    continue
                await self.send(type="playing")
                if self.back_at and time.monotonic() - self.back_at > 3:
                    self.is_same(False)
                    if self.slept_at is not None:
                        self.gone("quit")
                silent = time.monotonic() - self.heard
                patience = 15 if self.phase == "loading" or self.asked("seekTo", within=20) else 5  # loading keeps it busy
                if self.has_video and silent > patience:
                    self.gone("tv")
                if silent > patience + 2 and time.monotonic() - checked > 8:
                    checked = time.monotonic()
                    host = self.remote.host
                    if not await self.answers(host, self.port) and not await self.answers(host, self.port) and self.connected:
                        self.drop()
            except Exception as e:
                log(f"{self.tv['name']}: lost VLC:", describe(e))
                self.ws = None
                self.gone("quit")

    def mark(self, ms):
        if isinstance(ms, (int, float)):
            self.time, self.stamp = ms, time.monotonic()

    def position(self):
        if self.lost:
            return self.lost_at
        t = self.time + (time.monotonic() - self.stamp) * 1000 if self.phase == "playing" and self.stamp else self.time
        return min(t, self.duration) if self.duration else t

    async def send(self, **message):
        if self.connected:
            self.sent[message["type"]] = time.monotonic()
            await self.ws.send_str(json.dumps(message))
            return True
        return False

    async def starts(self, seconds=0.5):
        """Ask VLC what it does, and wait a moment for the video to start."""
        for _ in range(round(seconds / 0.25)):
            await self.send(type="playing")
            if await happens(self.started, 0.25):
                return True
        return False

    async def clear(self, menu=True):
        """Close what is playing. Returns whether VLC said that it did, because a video that is sent sooner has sound but no
        picture. Without a picture there is no screen to close, and then the menu button would leave VLC."""
        async with self.clearing:
            return await self._clear(menu and self.remote.paired)

    async def back(self):
        """Press the back button of the remote, but not when the video ended while that was still connecting: then it would
        leave VLC."""
        await self.remote.connect()
        if self.over.is_set():
            self.ran_out = True
        else:
            await self.remote.press("menu")

    async def _clear(self, menu):
        closed, self.forced = True, False
        if self.phase == "opening" and self.connected:  # menu would leave VLC as long as it has no video
            for _ in range(10):
                if self.phase != "opening":
                    break
                await asyncio.sleep(0.2)
        if self.has_video and self.connected:
            closed = False
            self.turn("closing")
            # VLC can crash when its connection is used to close a video, but not when the remote's back button does it.
            # Press only once: when VLC takes long to close, a second press would leave it.
            if menu:
                try:
                    await asyncio.wait_for(self.back(), self.remote.PATIENCE)
                except Exception as e:
                    log(f"{self.tv['name']}: could not press back:", describe(e))
                closed = await self.until_closed(4)
            if not closed:
                if not menu or time.monotonic() - self.still < 1:  # it certainly still plays
                    self.forced = True
                    await self.send(type="ended")
                closed = await self.until_closed(self.PATIENCE - (4 if menu else 0))
            did = "quit while closing" if self.why == "quit" else "closed" if closed else "did not say that it closed"
            told = ", only after it was told to end" if self.forced and closed else ", also not after it was told to end" if self.forced else ""
            log(f"{self.tv['name']}: VLC {did} the last video ({time.monotonic() - self.closing_at:.1f}s{told})")
        rest = self.CLOSING - (time.monotonic() - self.closed_at)
        self.reset()  # before the pause, because someone may start something else during it
        if rest > 0:
            await asyncio.sleep(rest)
        return closed

    async def until_closed(self, seconds):
        """Wait for VLC to say that the video ended. Counts turns and not time, because this PC can stand still for a moment."""
        for _ in range(round(seconds / 0.2)):
            await self.send(type="playing")
            if await happens(self.over, 0.2):
                return True
        self.closed_at = time.monotonic()
        return False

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
            if not self.has_video or time.monotonic() - began > 20:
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
        while self.aim != sent and self.has_video:
            last = None
            while last != self.aim:
                last = self.aim
                await asyncio.sleep(0.3)
            sent = last
            self.settled = time.monotonic() + 3
            await self.send(type="seekTo", currentTime=int(sent))
            await asyncio.sleep(0.5)


async def happens(event, seconds):
    """Whether this happens within so many seconds."""
    try:
        return await asyncio.wait_for(event.wait(), seconds)
    except asyncio.TimeoutError:
        return False
