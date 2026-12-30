"""How every connection is doing, for the Status tab of our window. It only says what is known already: it never opens VLC,
wakes a TV or goes on the network to find out."""
import time

import base

GOOD, BUSY, BAD, OFF = "good", "busy", "bad", "off"  # the colour of the dot. The words always say it too.

STREMIO = {"on": (GOOD, "Connected"), "starting": (BUSY, "Opening…"), "reconnecting": (BUSY, "Reconnecting…"), "closed": (OFF, "Not open"),
           "restart": (BAD, "Not linked. It has to restart once"), "missing": (BAD, "Not found on this PC"), "failed": (BAD, "Not linked"),
           "unsupported": (BAD, "This version can’t be linked"), "cut": (BAD, "It was closed during a video")}
VLC = {"idle": "VLC is open", "loading": "loading a video", "playing": "playing", "paused": "paused"}
ENOUGH = 20  # seconds of the video that this PC should have ahead


def row(name, state, text):
    return {"name": name, "state": state, "text": text}


def of_stremio(follower):
    state, text = STREMIO.get(follower.state, (BAD, "Not linked"))
    if state == GOOD and not follower.panel:
        return row("Stremio", BAD, "Connected, but the TV button has no place in it")
    return row("Stremio", state, text)


def of_tv(player, on_network):
    """One Apple TV."""
    if not on_network:
        return row(player.name, OFF, "Not looked at yet. That starts when you pick a TV or connect a phone")
    if player.trouble == "unreachable":
        return row(player.name, BAD, "Can’t be reached. Is it on, and on this network?")
    if player.trouble == "remote-off":
        return row(player.name, BAD, "Remote Playback is off in VLC")
    if player.lost:
        return row(player.name, BUSY, "Lost the connection, trying again")
    paired = "" if player.remote.paired else ". Not paired"
    if player.vlc.connected:
        return row(player.name, GOOD, f"Connected, {VLC.get(player.vlc.status(), 'VLC is open')}{paired}")
    if player.remote.atv:
        return row(player.name, GOOD, "Connected, VLC is closed")
    return row(player.name, OFF, f"Not used now{paired}")


def ago(seconds):
    if seconds < 90:
        return "a minute ago"
    return f"{seconds / 60:.0f} minutes ago" if seconds < 5400 else f"{seconds / 3600:.0f} hours ago"


def of_phone(player):
    """One paired phone. It is connected while its page is open."""
    if player.here and not player.lost:
        return row(player.name, GOOD, "Connected" + (", plays the video" if player.state() == "playing" else ""))
    if player.task:
        return row(player.name, BAD, "Gone during the video. Open its page again")
    seen = time.monotonic() - player.heard
    return row(player.name, OFF, "Its page is closed" + (f", last seen {ago(seen)}" if player.heard > 0 else ""))


def of_network(on_network, kind):
    if not kind:
        return row("Home network", BAD, "This PC is not on a network")
    how = "over Wi-Fi" if kind == "Wi-Fi" else "with a cable"
    if not on_network:
        return row("Home network", OFF, f"Not used yet, this PC is on it {how}")
    return row("Home network", GOOD, f"Connected {how}")


def of_internet(updates):
    if updates.reached is None:
        return row("Internet", OFF, "Not checked yet")
    if updates.reached:
        return row("Internet", GOOD, f"GitHub answered at {updates.reached_at}")
    return row("Internet", BAD, f"GitHub didn’t answer at {updates.reached_at}")


def of_video(player):
    """The video that goes through this PC now: how fast, and how much is loaded ahead."""
    source, length = player.links.source, player.length()
    if not source or not source.size:
        return row("The video", BUSY, "Asking for it…") if player.state() == "loading" else None
    speed = f"{source.rate() * 8 / 1e6:.0f} Mbit/s to {player.name}"
    if not length or player.burned:
        return row("The video", GOOD, speed)
    ahead = (source.loaded() - source.at / source.size) * length / 1000
    left = (1 - source.at / source.size) * length / 1000
    if ahead >= min(ENOUGH, left - 1):
        return row("The video", GOOD, f"{speed}, loaded far enough ahead")
    return row("The video", BUSY, f"{speed}, only {max(0, ahead):.0f} seconds loaded ahead")


def rows(manager):
    """Everything in the order in which the video goes, with this PC first."""
    on, plays = manager.on_network.is_set(), manager.playing()
    video = of_video(plays) if plays else None
    return [of_stremio(manager.follower), of_network(on, manager.network_kind()), of_internet(manager.updates), *(of_tv(p, on) for p in manager.players),
            *(of_phone(p) for p in manager.phones.screens), *([video] if video else [])]
