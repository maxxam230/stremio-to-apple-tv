"""Apple's Companion protocol: wakes the Apple TV, opens VLC and presses buttons on it."""
import asyncio

import pyatv
from pyatv.const import PowerState, Protocol

import base


VLC_APP = "org.videolan.vlc-ios"


class Unreachable(Exception):
    """The Apple TV can't be found, or doesn't answer."""


class Remote:
    """Apple's Companion protocol: wakes the Apple TV and opens VLC."""

    PATIENCE = 4  # seconds for one command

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
        """The connection with the Apple TV. Looks at the known address first, and then on the whole network."""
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
                raise Unreachable("Apple TV not found on this network")
            for device in found[:-1]:
                try:
                    return await self.attach(device)
                except Exception:
                    pass  # perhaps the next one is it
            return await self.attach(found[-1])

    async def attach(self, device):
        """Connect with the stored keys. That only works with the TV that was paired, so then its address is right."""
        device.set_credentials(Protocol.Companion, self.tv["credentials"])
        atv = await pyatv.connect(device, asyncio.get_running_loop(), protocol=Protocol.Companion)
        atv.listener = self
        self.atv = atv
        if str(device.address) != self.host:
            self.tv["address"] = str(device.address)
            base.save_config()
        return atv

    async def found_at(self, device):
        """A search found this TV. Its address only counts once a connection there worked."""
        async with self.lock:
            if not self.atv and str(device.address) != self.host:
                await self.attach(device)

    def connection_lost(self, _exc):
        self.atv = None

    def connection_closed(self):
        self.atv = None

    def drop(self):
        """This connection is no good any more. The next command makes a new one."""
        atv, self.atv = self.atv, None
        if atv:
            atv.close()

    async def use(self, command, again=True):
        """Do this with the connection. It may have gone stale, so by default try once more with a new one."""
        for last in (False, True) if again else (True,):
            atv = await self.connect()
            try:
                return await asyncio.wait_for(command(atv), self.PATIENCE)
            except Exception as e:
                self.drop()
                if last:
                    raise Unreachable(f"{self.tv['name']} does not answer") from e

    async def wake(self, atv):
        """Switch the TV on when it sleeps."""
        if atv.power.power_state == PowerState.Off:
            await atv.power.turn_on()

    async def open(self, link):
        """Open an app by its name, or whatever a link belongs to."""
        await self.use(self.wake)
        await self.use(lambda atv: atv.apps.launch_app(link))

    async def press(self, button):
        # If the first menu press did arrive after all, a second one would leave VLC.
        await self.use(lambda atv: getattr(atv.remote_control, button)(), again=button != "menu")
