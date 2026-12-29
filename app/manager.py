"""Everything the app has: the Apple TVs, the phones, Stremio and updates."""
import asyncio
import os
import time
import uuid

import aiohttp
import pyatv
from pyatv.const import Protocol
from zeroconf import ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf

import base
import phone
import update
from base import RECENT, log
from controls import Controls
from follow import Follower
from player import Player
from version import VERSION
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

    def __init__(self, session):
        self.session = session
        self.players = [Player(session, tv) for tv in base.CONFIG["tvs"]]
        self.stremio = "off"
        self.windows, self.seen_window = 0, False
        self.found = {}  # identifier -> device, from the last search
        self.pairing = None  # (device, handler, session) while waiting for the code
        self.follower = Follower(self)
        self.controls = Controls(self)
        self.phones = phone.Phones(self)
        self.watchers = {}
        self.newer, self.updating = None, None  # a newer version, and how much of it is downloaded (0 to 1)
        for p in self.players:
            self.watch(p)

    def watch(self, player):
        player.vlc.on_change = self.follower.poke.set
        self.watchers[player] = asyncio.create_task(player.vlc.watch())

    def is_playing(self):
        return self.follower.session is not None or any(p.state() != "stopped" for p in self.players)

    async def look_for_update(self):
        try:
            self.newer = await update.check(self.session)
            log(f"version {VERSION},", f"{self.newer['version']} is ready to download" if self.newer else "the newest one")
        except Exception as e:
            log(f"version {VERSION}, could not look for a newer one:", e or type(e).__name__)

    async def resize(self, width, height, big):
        """Remember the size of the window."""
        base.CONFIG["window"] = {**base.CONFIG.get("window", {}), "big": bool(big), **({} if big else {"width": max(420, min(int(width), 8000)), "height": max(560, min(int(height), 8000))})}
        base.save_config()

    async def ignore_update(self):
        if self.newer:
            base.CONFIG["ignored_update"] = self.newer["version"]
            base.save_config()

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
        await self.release(home=False)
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
        busy = [p for p in self.players if p.state() != "stopped"]
        if playing is None or (playing not in busy and busy):
            playing = max(busy, key=lambda p: p.started, default=playing)
        now = None
        if playing:
            ours = follower.session is not None and follower.player is playing
            now = {"tv": playing.tv["id"], "name": playing.name, "state": playing.state(), "time": int(playing.place()), "duration": int(playing.length()),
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
            "update": self.newer and {"version": self.newer["version"], "notes": self.newer["notes"], "ignored": base.CONFIG.get("ignored_update") == self.newer["version"]},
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
            base.save_config()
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
                base.CONFIG["tvs"].remove(p.tv)
                base.save_config()
                if p.remote.atv:
                    p.remote.atv.close()
                log(f"{p.name}: removed")

    async def warm_up(self, player):
        """Open VLC on the chosen Apple TV, so that a video starts right away."""
        if player is self.follower.target_player() and player.remote.paired and not player.is_preparing:
            ready = await player.prepare()
            if not player.is_preparing and not player.note[1]:
                player.say("")
            player.log("ready" if ready else "VLC can't be reached yet")

    async def release(self, home=True):
        """The app closes, or restarts for an update. Then VLC stays open."""
        async def leave(player):
            try:
                await asyncio.wait_for(player.leave(home), 6)
            except Exception as e:
                player.log("could not close VLC:", e or type(e).__name__)
        await self.follower.release()
        await asyncio.gather(*(leave(p) for p in self.players))

    async def refresh_addresses(self):
        """Routers sometimes give an Apple TV a new address."""
        if base.CONFIG["tvs"]:
            for device in await pyatv.scan(asyncio.get_running_loop(), identifier={t["identifier"] for t in base.CONFIG["tvs"]}, timeout=4):
                for tv in base.CONFIG["tvs"]:
                    if tv["identifier"] in device.all_identifiers:
                        tv["address"] = str(device.address)
            base.save_config()
