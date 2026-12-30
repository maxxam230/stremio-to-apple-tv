"""The one way to give a command: from the window, a phone, Stremio, the keyboard and Stremio's cast menu."""
import time

from base import is_number, log

CLASHES = {"pause", "play", "toggle", "skip", "seek", "stop", "reload", "next"}
IN_CONTROL = 3  # seconds after a command on the laptop
WHO = {"laptop": "the window", "phone": "a phone", "stremio": "Stremio"}


class LaptopWins(Exception):
    """A phone asked for the opposite of what was just done on the laptop."""

    def __init__(self):
        super().__init__("The laptop is in control")


class BadValue(ValueError):
    """The value of a command can't be right."""


def check(command, value):
    """Every value comes from outside: a page, a phone or Stremio. A wrong one would stay in the state of the player."""
    right = {"skip": is_number, "seek": is_number, "delay": is_number, "audio": is_number, "subs": lambda v: v is None or isinstance(v, str)}.get(command)
    if right and not right(value):
        raise BadValue(f"Not a value for {command}")


class Controls:
    """The laptop wins: its window, Stremio and its keyboard go before a phone and the TV remote."""

    def __init__(self, manager):
        self.manager = manager
        self.laptop = -99.0  # when the laptop last did something that can clash

    def player(self, id=None):
        """The screen that commands are for: the one with this id, the one Stremio plays on, or else one that plays, or the last
        one that did."""
        follower = self.manager.follower
        here = follower.this_pc if follower.this_pc.video and not follower.session else None
        if id:
            return here if id == "pc" else self.manager.player(id)
        if follower.session:
            return follower.player
        return self.manager.playing() or here or max(self.manager.screens(), key=lambda p: p.started, default=None)

    def took_over(self):
        """Someone did something on the laptop."""
        self.laptop = time.monotonic()

    async def do(self, command, value=None, player=None, source="laptop", who=""):
        """Do this on the given screen, or else on the one that plays. The source is laptop, phone or stremio (by itself).
        Who is only for the log."""
        check(command, value)
        self.manager.notice_sleep()  # before anything goes into a connection that is dead
        if command in CLASHES:
            if source == "laptop":
                self.took_over()
            elif source == "phone" and time.monotonic() - self.laptop < IN_CONTROL:
                raise LaptopWins
        follower = self.manager.follower
        player = player or self.player()
        if player is None:
            raise LookupError("There is no Apple TV or phone")
        # With a video from Stremio, the follower has to know about it, because it tells Stremio.
        target = follower if follower.session and follower.player is player else player
        if command == "toggle":
            command = "pause" if player.state() == "playing" else "play"
        if command in CLASHES:  # when VLC closes, this shows what came before
            log(f"{player.name}: {command} from {who or WHO[source]}")
        if command in ("play", "pause", "reload"):
            await getattr(target, command)()
            if source == "laptop" and command != "reload":  # the TV remote can't undo it right away
                player.insist(command, lambda: time.monotonic() - self.laptop < IN_CONTROL or command == "play" and player.settling())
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
