"""The one place that decides which message the window and the phones show."""
from dataclasses import dataclass


@dataclass
class Facts:
    """Everything that a message can depend on."""

    tvs: bool = False  # whether there is an Apple TV
    name: str = ""  # the Apple TV that is used, or empty when Stremio plays on this PC
    paired: bool = True
    vlc_open: bool = False
    stremio: str = "closed"  # Follower.state
    cast: bool = False  # the video comes from Stremio's cast button, which works without the link
    trouble: str = ""  # Player.trouble
    detail: str = ""
    state: str = "stopped"  # Player.state()
    why: str = ""  # why the video of Stremio's player stopped: ended, tv, app
    other: bool = False  # VLC has a video that didn't come from here
    closing: bool = False  # VLC takes long to close the last video
    changing: str = ""  # the video opens again for other audio or subtitles
    moving: bool = False  # another Apple TV was chosen during a video


# what Stremio does -> title, text, button, what the button does, and the title on a phone
STREMIO = {
    "closed": ("Stremio is not running", "Open it, play something, and pick your TV.", "Open Stremio", "stremio", "Stremio is not running on the PC"),
    "restart": ("Stremio has to restart once", "It was opened before this app. After that, you can pick your TV.", "Restart Stremio", "stremio", "Stremio has to restart on the PC"),
    "missing": ("Stremio isn’t on this PC", "Install it from stremio.com, and try again.", "Try again", "stremio", "Stremio isn’t on the PC"),
    "starting": ("Opening Stremio…", "This can take a few seconds.", "", "", "Opening Stremio…"),
    "failed": ("That didn’t work", "Stremio opened, but the app can’t find its page.", "Try again", "stremio", "Stremio is not linked on the PC"),
    "unsupported": ("This Stremio can’t be linked", "Update Stremio, or use its cast button.", "Try again", "stremio", "Stremio is not linked on the PC"),
    "cut": ("Stremio was closed", "That is why the video stopped.", "Open Stremio", "stremio", "Stremio was closed on the PC"),
    "reconnecting": ("Reconnecting to Stremio…", "The video goes on in the meantime.", "", "", "Reconnecting to Stremio…"),
}


def message(f, phone=False):
    """A title, a line of text and at most one button. The first situation that applies wins."""
    def show(title, text="", button="", do="", problem=False):
        if phone and do != "play":  # the rest is only possible on the PC
            button = do = ""
        return {"title": title, "text": text, "button": button, "do": do, "problem": problem}

    if not f.tvs:
        if phone:
            return show("No Apple TV yet", "Add it in the app on the PC.")
        return show("Add your Apple TV", "On the Apple TV, install VLC and switch on Remote Playback in VLC. You only do this once.", "Find Apple TVs", "scan")
    if f.stremio in STREMIO and not f.cast:
        title, text, button, do, on_phone = STREMIO[f.stremio]
        return show(on_phone, "" if button else text) if phone else show(title, text, button, do, problem=True)
    if f.trouble == "unreachable":
        return show(f"Can’t reach {f.name}", "Is it switched on, and on the same network as this PC?", "Try again", "retry", True)
    if f.trouble == "remote-off":
        return show("Switch on Remote Playback in VLC", f"Open VLC on {f.name}. You find it in VLC’s settings.", problem=True)
    if f.trouble == "reopening":
        return show("Opening VLC again…", "It goes on at the same spot.")
    if f.trouble == "keeps-closing":
        return show("VLC keeps closing", "Try again, or play something else.", "Try again", "play", True)
    if f.trouble == "refused":
        return show("This stream doesn’t work", "Pick another one in Stremio.", "Try again", "play", True)
    if f.trouble == "failed":
        return show("The video could not play", f.detail, "Try again", "play", True)
    if f.trouble == "confirm":
        return show(f"Does {f.name} ask to open VLC?", "Then choose Open with the remote.", problem=True)
    if f.why == "tv" and f.state == "stopped":
        return show("Stopped on the TV", "", "Continue", "play")
    if f.other and f.state == "stopped":
        return show("VLC is playing something else", "It didn’t come from this app.", "Close it", "close_other")
    if f.closing and f.state == "loading":
        return show("Closing the last video…")
    if f.changing and f.state == "loading":
        return show("Switching language…" if f.changing == "audio" else "Changing subtitles…")
    if f.moving:
        return show(f"Moving to {f.name}…")
    if f.state in ("loading", "playing"):
        return show(f"{f.state.capitalize()} on {f.name}")
    if f.state == "paused":
        return show("Paused on the TV")
    if f.why:
        return show("The video ended" if f.why == "ended" else "Stopped")
    if not f.name:
        return show("Stremio plays on this PC", "Pick a TV at the top of Stremio to change that.")
    if not f.vlc_open:
        return show("Ready", "Play something in Stremio. " + ("VLC opens again by itself." if f.paired else f"Open VLC on {f.name} yourself first."))
    return show("Ready", "Play something in Stremio.")
