"""Apple's Companion protocol: wakes the Apple TV, opens VLC and presses buttons on it."""
import asyncio

import pyatv
from pyatv.const import PowerState, Protocol

import base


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
                base.save_config()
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
