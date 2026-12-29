"""The one way to give a command: from the window, a phone, Stremio, the keyboard and Stremio's cast menu."""
import asyncio
import time

CLASHES = {"pause", "play", "toggle", "skip", "seek", "stop", "reload", "next"}
IN_CONTROL = 3  # seconds after a command on the laptop


class LaptopWins(Exception):
    def __init__(self):
        super().__init__("The laptop is in control")


class Controls:
    """The laptop wins: its window, Stremio and its keyboard go before a phone and the TV remote."""

    def __init__(self, manager):
        self.manager = manager
        self.laptop = -99.0  # when the laptop last did something that can clash
        self.insisting = None

    def player(self):
        """The Apple TV that commands are for: the one Stremio plays on, or else one that plays."""
        follower = self.manager.follower
        if follower.session:
            return follower.player
        return max(self.manager.players, key=lambda p: (p.state() != "stopped", p.is_active(), p.started), default=None)

    def took_over(self):
        """Someone did something on the laptop."""
        self.laptop = time.monotonic()
        if self.insisting:
            self.insisting.cancel()
            self.insisting = None

    async def insist(self, player, command):
        """The TV remote did the opposite right after the laptop: give the command again, at most twice."""
        times, sent = 0, time.monotonic()
        while times < 2 and time.monotonic() - self.laptop < IN_CONTROL:
            await asyncio.sleep(0.1)
            if time.monotonic() - sent > player.vlc.LATE and player.state() == ("playing" if command == "pause" else "paused"):
                times, sent = times + 1, time.monotonic()
                await getattr(player, command)()

    async def do(self, command, value=None, player=None, source="laptop"):
        """Do this on the given Apple TV, or else on the one that plays. The source is laptop, phone or stremio (by itself)."""
        if command in CLASHES:
            if source == "laptop":
                self.took_over()
            elif source == "phone" and time.monotonic() - self.laptop < IN_CONTROL:
                raise LaptopWins
        follower = self.manager.follower
        player = player or self.player()
        if player is None:
            raise LookupError("There is no Apple TV")
        # With a video from Stremio, the follower has to know about it, because it tells Stremio.
        target = follower if follower.session and follower.player is player else player
        if command == "toggle":
            command = "pause" if player.state() == "playing" else "play"
        if command in ("play", "pause", "reload"):
            await getattr(target, command)()
            if source == "laptop" and command != "reload":
                self.insisting = asyncio.create_task(self.insist(player, command))
        elif command == "stop":
            await target.halt()
        elif command == "skip":
            await target.skip(float(value))
        elif command == "seek":
            await target.go(float(value))
        elif command in ("volume_up", "volume_down"):
            await player.volume(command)
        elif command == "next":
            await follower.next()
        elif command in ("subs", "delay", "audio"):
            await follower.pick(command, value)
