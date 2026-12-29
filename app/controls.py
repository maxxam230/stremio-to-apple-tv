"""The one way to give a command: from the window, a phone, Stremio, the keyboard and Stremio's cast menu."""


class Controls:
    def __init__(self, manager):
        self.manager = manager

    def player(self):
        """The Apple TV that commands are for: the one Stremio plays on, or else one that plays."""
        follower = self.manager.follower
        if follower.session:
            return follower.player
        return max(self.manager.players, key=lambda p: (p.state() != "stopped", p.is_active(), p.started), default=None)

    async def do(self, command, value=None, player=None):
        """Do this on the given Apple TV, or else on the one that plays."""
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
