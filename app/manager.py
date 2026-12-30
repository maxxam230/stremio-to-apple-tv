"""Everything the app has: the Apple TVs, the phones, Stremio and updates."""
import asyncio
import os
import time
import uuid
from asyncio import sleep

import aiohttp
import pyatv
from pyatv.const import Protocol
from zeroconf import ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf

import base
import connections
import desktop
import phone
import shortcuts
import stremio
import update
from base import RECENT, describe, log
from console import Console
from controls import Controls
from follow import Follower
from player import Player
from situation import Facts, message
from vlc import Vlc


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


class Manager:
    """The list of Apple TVs, and everything the window can do with it."""

    ASLEEP = 5  # seconds that everything stood still. A busy PC doesn't take that long.

    def __init__(self, session):
        self.session = session
        self.players = [Player(session, tv) for tv in base.CONFIG["tvs"]]
        self.stremio = "off"
        self.windows, self.seen_window = 0, False
        self.open_window = lambda: None  # main puts the real one here
        self.on_network, self.joining = asyncio.Event(), asyncio.Lock()
        self.began, self.closing, self.quitting, self.released = time.monotonic(), False, False, False
        self.looked = time.monotonic()  # when it was last seen that this PC is awake
        self.kind, self.kind_at = "", -99.0  # how this PC is on the network
        self.awake = False  # whether Windows was asked to stay awake
        self.pinned = False  # whether Stremio is pinned to the taskbar, where its shortcut can't be changed
        self.console = Console()
        self.found = {}  # identifier -> device, from the last search
        self.pairing = None  # (device, handler, session) while waiting for the code
        self.follower = Follower(self)
        self.controls = Controls(self)
        self.phones = phone.Phones(self)
        self.watchers = {}
        self.updates = update.Updates(session, self.is_playing, lambda: self.controls.do("stop"), self.restart)
        for p in self.players:
            self.watch(p)

    async def join_network(self):
        """Let the TV and phones reach this app, and look for them. main puts the real one here."""

    async def use_network(self):
        """Someone wants to use a TV or a phone. Until then the app only talks to this PC, so that Windows doesn't ask
        about the network when nothing goes to a TV. After that it stays on the network until it closes."""
        async with self.joining:
            if not self.on_network.is_set():
                await self.join_network()
                self.on_network.set()

    def watch(self, player):
        """Follow VLC on this Apple TV for as long as the app is open."""
        async def follow_vlc():
            await self.on_network.wait()
            await player.vlc.watch()
        player.vlc.on_change = self.follower.poke.set
        player.vlc.before_look = self.notice_sleep
        self.watchers[player] = asyncio.create_task(follow_vlc())

    def screens(self):
        """Everything that Stremio's video can go to: the Apple TVs and the paired phones, also a phone that isn't here now."""
        return [*self.players, *self.phones.screens]

    def listed(self, own=None):
        """The screens that can be picked. A phone only while its page is open, and on its own page not the other phones.
        The one that is picked always stays in the list."""
        target = self.follower.target
        return [*self.players, *(p for p in self.phones.screens if p.id == target or p.here and own in (None, p.id))]

    def player(self, id):
        """The screen with this id, or None."""
        return next((p for p in self.screens() if p.id == id), None)

    def playing(self):
        """The screen that plays something, or None. With several, the one that started last."""
        return max((p for p in self.screens() if p.state() != "stopped"), key=lambda p: (p.is_active(), p.started), default=None)

    def is_playing(self):
        """Whether an update would interrupt something."""
        s = self.follower.session
        return bool(s and s.stage != "over") or self.playing() is not None

    async def resize(self, width, height, big):
        """Remember the size of the window."""
        base.CONFIG["window"] = {**base.CONFIG.get("window", {}), "big": bool(big), **({} if big else {"width": max(420, min(int(width), 8000)), "height": max(560, min(int(height), 8000))})}
        base.save_config()

    async def restart(self, program, *words, sha256=""):
        """Go on as this newer version, or let its installer do that. It starts first, and waits for this one to stop. When
        it can't start, this one just goes on."""
        update.restart(program, *words, sha256=sha256)
        await self.release(again=not sha256 or bool(words))
        asyncio.get_running_loop().call_later(0.5, os._exit, 0)

    async def keep_ready(self):
        """Stay connected to the chosen Apple TV, also after it or this PC was asleep."""
        while True:
            await sleep(45)
            player = self.follower.target_player()
            if player in self.players and player.remote.paired and not player.remote.atv:
                try:
                    await player.remote.connect()
                    if player.trouble == "unreachable":
                        player.say("")  # but don't open VLC, because someone may be watching something else
                except Exception:
                    pass  # it is probably switched off

    async def watch_this_pc(self):
        """Notice that this PC was asleep, and keep it awake while a TV or phone gets a video from it. Stremio itself plays nothing
        then, so Windows would think that nothing happens."""
        while True:
            self.notice_sleep()
            wanted = not self.released and any(p.is_fed() and p.state() in ("loading", "playing") for p in self.screens())
            if wanted != self.awake:
                self.awake = wanted
                desktop.stay_awake(wanted)
            await sleep(1)

    def notice_sleep(self):
        """After a sleep, all clocks jump ahead and every connection can be dead. Whoever draws a conclusion from how long
        something took asks this first, because after waking up everything runs at once."""
        before, self.looked = self.looked, time.monotonic()
        asleep = self.looked - before
        if asleep > self.ASLEEP:
            log(f"this PC was asleep for {asleep:.0f}s")
            self.follower.woke()
            for p in self.screens():
                p.woke(asleep)

    def message(self, phone=""):
        """What is going on, in words. A phone, given by its id, gets the same without what only the PC can do."""
        f, s = self.follower, self.follower.session
        cast = self.playing() if not s else None
        player = f.player if s else cast or f.target_player()
        facts = Facts(screens=bool(self.screens()), stremio=f.state, cast=cast is not None, moving=f.moving, why=s.why if s else "")
        if player:
            facts.name, facts.kind, facts.state = "this phone" if player.id == phone else player.name, player.kind, player.state()
            facts.trouble, facts.detail = player.trouble, player.detail
            facts.changing = player.changing if player.settling() else ""
            player.tell(facts)
        elif phone and f.this_pc.video:
            facts.name, facts.kind, facts.state = "the PC", "pc", f.this_pc.state()
        return message(facts, bool(phone))

    async def fix(self, what):
        """The button of the message, unless there is another message by now."""
        if what != self.message()["do"]:
            return
        if what == "play":
            await self.controls.do("play")
        elif what in ("retry", "close_other"):
            await getattr(self, what)()
        elif what == "stremio":
            await self.follower.launch()
        else:
            self.open_window()

    async def again(self):
        """The app was opened a second time. Says what should come to the front."""
        if self.closing:
            return {"closing": True, "show": ""}  # it waits, and starts by itself
        asyncio.create_task(self.updates.look())
        if not await asyncio.to_thread(stremio.running):
            await self.follower.launch()
            return {"closing": False, "show": ""}
        return {"closing": False, "show": "stremio" if self.follower.on else "window"}

    def needs_window(self):
        """Why our own window has to open by itself, or nothing."""
        f = self.follower
        if f.away or time.monotonic() - f.dropped < 6:
            return ""  # Stremio was closed or is just closing, so everything closes in a moment
        if not self.screens():
            return "tvs"
        if f.state in ("restart", "failed", "unsupported", "missing", "closed"):
            return f.state
        if f.on and not f.panel:
            return "panel"
        # Later someone may be watching on the PC, and then the switch in Stremio only gets a dot.
        if self.updates.waiting() and not self.is_playing() and time.monotonic() - self.began < 20:
            return "update"
        if self.updates.setup and not base.CONFIG.get("setup_asked") and not self.is_playing() and time.monotonic() - self.began < 20:
            return "setup"
        return ""

    async def quit(self):
        """The installer wants to replace or remove this app."""
        self.quitting = not self.released  # otherwise it is stopping already

    def finished(self):
        """Whether Stremio was closed. Then everything closes."""
        return self.quitting or self.updates.progress is None and self.follower.is_closed()

    async def show_icon(self, on):
        """Let Stremio's own icon open this app too, or not any more."""
        base.CONFIG["stremio_icon"] = bool(on)
        base.save_config()
        await self.check_icon()

    async def check_icon(self):
        """An update of Stremio makes its shortcuts new, so they are looked at every time that it opened."""
        if not update.installed():
            return  # a single .exe can be moved or thrown away, and then Stremio wouldn't open any more
        try:
            if base.CONFIG.get("stremio_icon"):
                await asyncio.to_thread(shortcuts.change, update.program())
                self.pinned = await asyncio.to_thread(shortcuts.pinned)
            elif base.CONFIG.get("shortcuts"):
                await asyncio.to_thread(shortcuts.put_back, update.program())
        except Exception as e:
            log("could not change the shortcuts of Stremio:", describe(e))

    async def show_console(self, on):
        """Switch the console on or off, also for the next time."""
        base.CONFIG["console"] = bool(on)
        base.save_config()
        self.console.start() if on else self.console.stop()

    async def retry(self):
        """Try to reach the Apple TV again, and go on with the video if there was one."""
        if self.follower.session:
            await self.controls.do("play")
        elif self.follower.target_player():
            await self.warm_up(self.follower.target_player())

    async def close_other(self):
        """Close a video in VLC that came from somewhere else."""
        for p in self.players:
            if p.vlc.has_video and not p.vlc.ours:
                await p.halt()

    def panel(self):
        """What our controls in Stremio's page show. Nothing private may be in here."""
        f, message = self.follower, self.message()
        info = f.info if f.session else None
        return {"tvs": [{"id": p.id, "name": p.name, "kind": p.kind} for p in self.listed()], "target": f.target, "message": message, "phones": self.phones.offer(),
                "video": None if info is None else {k: info.get(k) for k in ("name", "season", "episode", "episodeTitle", "background")},
                "again": bool(f.session and f.session.stage in ("loading", "playing")), "update": self.updates.waiting()}

    def network_kind(self):
        """Wi-Fi or cable. Windows needs a moment to say that, and the window asks ten times a second."""
        now = time.monotonic()
        if now - self.kind_at > 5:
            self.kind, self.kind_at = base.network_kind(), now
        return self.kind

    def status(self):
        """Everything the window draws. Phones get a part of it, through Phones.status."""
        added = {p.tv["identifier"] for p in self.players}
        follower = self.follower
        playing = follower.player if follower.session else None
        if playing is None or playing.state() == "stopped":
            playing = self.playing() or playing
        now = None
        if playing:
            ours = follower.session is not None and follower.player is playing
            now = {"tv": playing.id, "name": playing.name, "state": playing.state(), "time": int(playing.place()), "duration": int(follower.length() if ours else playing.length()),
                   "ours": ours, "info": follower.info if ours else {"name": playing.title}, "reload": bool(playing.wanted),
                   "loaded": round(playing.links.source.loaded(), 2) if playing.links.source and playing.wanted and not playing.burned else 0,
                   "choices": follower.choices() if ours else None}
        return {
            "message": self.message(),
            "cast": self.stremio,
            "target": follower.target,
            "now": now,
            "tvs": [p.row() for p in self.players],
            "found": [{"identifier": i, "name": d.name, "version": d.device_info.version, "address": str(d.address), "added": i in added} for i, d in self.found.items()],
            **self.updates.status(),
            "phones": [{"id": p.id, "name": p.name, "here": p.here} for p in self.phones.screens],
            "connections": connections.rows(self),
            "log": list(RECENT),
            "logged": base.logged,
            "panel": follower.panel,
            "console": bool(base.CONFIG.get("console")),
            "closing": self.closing,
            "icon": bool(base.CONFIG.get("stremio_icon")) if update.installed() else None,
            "pinned": self.pinned,
        }

    async def scan(self):
        """Look for Apple TVs on the network."""
        devices = await pyatv.scan(asyncio.get_running_loop(), timeout=5)
        self.found = {d.identifier: d for d in devices if d.identifier and "TV" in str(d.device_info.model_str)}
        return {"count": len(self.found)}

    def add(self, device, proven=False):
        """Add an Apple TV right away, so casting works even if pairing fails. Proven means that it was just paired."""
        for p in self.players:
            if p.tv["identifier"] in device.all_identifiers:
                if p.remote.paired and not proven:
                    return p
                p.tv["address"] = str(device.address)
                base.save_config()
                return p
        # Two Apple TVs with the same name would look the same in Stremio.
        same = any(p.name == device.name for p in self.players)
        tv = {"id": str(uuid.uuid4()), "identifier": device.identifier, "address": str(device.address),
              "name": f"{device.name} ({device.address})" if same else device.name}
        base.CONFIG["tvs"].append(tv)
        base.save_config()
        player = Player(self.session, tv)
        self.players.append(player)
        self.watch(player)
        log(f"{player.name}: added")
        return player

    async def pair(self, identifier):
        """Add this Apple TV and let it show a code."""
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
            log(f"{device.name}: pairing did not start:", describe(e))
            raise

    async def code(self, code):
        """The code that the TV shows was typed in."""
        if self.pairing is None:
            raise RuntimeError("Start pairing again")
        device, handler, _ = self.pairing
        try:
            handler.pin(int(code))
            await asyncio.wait_for(handler.finish(), 15)
            if not handler.has_paired:
                raise RuntimeError("the Apple TV did not accept the code")
            player = self.add(device, proven=True)
            player.tv["credentials"] = handler.service.credentials
            base.save_config()
            log(f"{player.name}: paired (tvOS {device.device_info.version})")
        except Exception as e:
            log(f"{device.name}: pairing failed:", describe(e))
            raise
        finally:
            await self.cancel()
        asyncio.create_task(self.warm_up(player))

    async def cancel(self):
        """Stop pairing."""
        if self.pairing:
            _, handler, session = self.pairing
            self.pairing = None
            try:
                await handler.close()
            finally:
                await session.close()

    async def take_back(self, screen):
        """A screen is going to be removed. Its video stops first."""
        if self.follower.player is screen and self.follower.session:
            await screen.halt()
            self.follower.clear()

    async def remove(self, id):
        """Forget this Apple TV, with its pairing key."""
        p = self.player(id)
        if p in self.players:
            await self.take_back(p)
            self.players.remove(p)
            self.watchers.pop(p).cancel()
            p.links.forget()
            if p.vlc.connected:
                await p.vlc.ws.close()
            base.CONFIG["tvs"].remove(p.tv)
            base.save_config()
            if p.remote.atv:
                p.remote.atv.close()
            log(f"{p.name}: removed")

    async def warm_up(self, player):
        """Open VLC on the chosen Apple TV, so that a video starts right away."""
        if player in self.players and player is self.follower.target_player() and player.remote.paired and not player.is_preparing:
            ready = await player.prepare()
            player.log("ready" if ready else "VLC can't be reached yet")

    async def release(self, again=False):
        """The app closes. For an update it opens again, and then our window waits for that."""
        self.closing, self.released = not again, True
        self.console.stop()  # it is this same program, and an installer has to replace that
        await self.follower.release()
        await self.leave_screens()

    async def leave_screens(self):
        """Stop our video and close VLC everywhere, except where someone uses something else."""
        async def leave(player):
            try:
                await asyncio.wait_for(player.leave(), 6)
            except Exception as e:
                player.log("could not leave it:", describe(e))
        await asyncio.gather(*(leave(p) for p in self.screens()))

    async def refresh_addresses(self):
        """Routers sometimes give an Apple TV a new address."""
        if base.CONFIG["tvs"]:
            for device in await pyatv.scan(asyncio.get_running_loop(), identifier={t["identifier"] for t in base.CONFIG["tvs"]}, timeout=4):
                for p in self.players:
                    if p.tv["identifier"] not in device.all_identifiers or p.tv["address"] == str(device.address):
                        continue
                    if not p.remote.paired:
                        p.tv["address"] = str(device.address)
                        base.save_config()
                        continue
                    try:
                        await p.remote.found_at(device)
                    except Exception as e:
                        p.log("found at another address, but it can't be reached there:", describe(e))
