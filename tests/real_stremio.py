"""Checks bridge.js in the real Stremio, with the stand-in for VLC as its TV: python tests/real_stremio.py

Opens Stremio and closes it again. It plays a made-up film straight through Stremio's connection with its PC player, and
then a silent one in Stremio's own player, as a link without a title. So nothing is added to anyone's library or history.
The network lock only holds this script, not Stremio itself.
"""
from stage import Stage, until  # first: it locks the network and the settings file
import asyncio
import base64
import json
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from urllib.parse import quote

import psutil
from aiohttp import web

import stremio
from fake_phone import FakePhone
from fake_vlc import HERE

LISTEN = """window.__heard = {}; window.chrome.webview.addEventListener('message', e => {
  const args = JSON.parse(e.data).args; if (args && args[0] === 'mpv-prop-change') window.__heard[args[1].name] = args[1].data; }); true"""

def make_film(folder):
    """A silent film of 10 minutes that the PC player can really play, with two audio tracks. Stremio brings ffmpeg."""
    film = Path(folder) / "silent.mkv"
    silence = ("-f", "lavfi", "-i", "anullsrc=r=8000:cl=mono")
    subprocess.run([str(stremio.installed().parent / "ffmpeg.exe"), "-v", "error", "-f", "lavfi", "-i", "color=c=navy:s=320x180:r=5", *silence, *silence, "-map", "0", "-map", "1", "-map", "2",
                    "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=fra", "-disposition:a:0", "default", "-disposition:a:1", "0", "-g", "10", "-t", "600", str(film)],
                   check=True, stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    return film


async def main():
    if stremio.running():
        print("Close Stremio first.")
        return False
    s = Stage()
    await s.start()
    f = s.follower
    good = True

    async def send(method, *params):
        await f.page.js(f"window.chrome.webview.postMessage(JSON.stringify({{id: 0, type: 6, args: {json.dumps([method, list(params)])}}}))")

    async def step(what, true, seconds=12):
        nonlocal good
        try:
            await until(true, seconds)
            print(f"  ok      {what}")
        except AssertionError:
            good = False
            print(f"  FAILED  {what}: follower {f.state}, window {s.now}, last {s.vlc.log[-3:]}")

    async def hears(what, name, right):
        nonlocal good
        for _ in range(40):
            value = await f.page.js(f"window.__heard[{json.dumps(name)}]")
            if value is not None and right(value):
                return print(f"  ok      {what}")
            await asyncio.sleep(0.1)
        good = False
        print(f"  FAILED  {what}: Stremio heard {value}")

    async def on_this_pc(folder):
        """Stremio's own player plays on the PC. A phone is the remote for that, and the audio track goes along."""
        app = web.Application()
        film = await asyncio.to_thread(make_film, folder)
        app.router.add_get("/silent.mkv", lambda _request: web.FileResponse(film))
        stream = json.dumps({"url": f"http://{HERE}:{await s.serve(app)}/silent.mkv"}).encode()
        await f.choose("pc")
        phone = await FakePhone(s).open()

        def now():
            return phone.status.get("now") or {"tv": "", "state": "", "time": -1, "choices": {"track": None, "audio": []}}

        def on_pc(state, near=None):
            n = now()
            return n["tv"] == "pc" and n["state"] == state and (near is None or abs(n["time"] - near) < 8000)

        async def presses(what, command, true, **more):
            nonlocal good
            answer = await phone.do(command, tv="pc", **more)
            if answer != 200:
                good = False
                print(f"  FAILED  {what}: the phone was refused with {answer}")
            await step(what, true)

        await f.page.js("location.hash = " + json.dumps("#/player/" + quote(base64.b64encode(zlib.compress(stream)).decode(), safe="")))
        await step("a phone sees the film on this PC", lambda: on_pc("playing") and len(now()["choices"]["audio"]) == 2, 25)
        await asyncio.sleep(3.5)  # what Stremio does by itself at the start is no person
        await presses("the phone pauses it", "pause", lambda: on_pc("paused"))
        await hears("and Stremio hears that", "pause", lambda paused: paused is True)
        await presses("the phone plays it", "play", lambda: on_pc("playing"))
        await presses("the phone goes to 5:00", "seek", lambda: on_pc("playing", 300_000), to=300_000)
        await presses("the phone skips 30 seconds", "skip", lambda: on_pc("playing", 332_000), by=30_000)
        await hears("and the PC player is there", "time-pos", lambda t: 325 < t < 345)
        await presses("the phone picks the second audio track", "audio", lambda: now()["choices"]["track"] == 2, value=2)
        await hears("and the PC player has it", "aid", lambda track: str(track) == "2")
        s.vlc.log.clear()
        await f.choose("tv")
        await step("the track goes along to the TV", lambda: f.session and f.session.audio == "0:2" and s.vlc.playing and s.vlc.now() > 325_000)
        await s.settled()
        await f.page.js("window.__heard = {}")
        await phone.pick("pc")
        await step("and back to this PC", lambda: on_pc("playing") and now()["time"] > 325_000, 20)
        await hears("where the film really goes on", "time-pos", lambda t: t and t > 325)
        await hears("with the same track", "track-list", lambda tracks: [t["id"] for t in tracks if t["type"] == "audio" and t.get("selected")] == [2])
        await presses("the phone still controls it right after that", "pause", lambda: on_pc("paused"))
        await f.page.js("location.hash = '#/'")
        await step("the phone sees that it ended", lambda: not phone.status["now"])

    s.jobs.append(asyncio.create_task(f.run()))
    try:
        await f.launch()
        await step("Stremio opens and is linked", lambda: f.on, 40)
        if not f.on:
            return False
        await f.page.js(LISTEN)
        await send("mpv-command", "loadfile", s.film(), "replace", "-1", "start=+60")
        await step("a film goes to VLC, at its place", lambda: s.vlc.playing and 59_000 < s.vlc.now() < 75_000)
        await hears("Stremio hears where it is", "time-pos", lambda t: 59 < t < 80)
        await hears("Stremio hears the audio tracks", "track-list", lambda t: len(t) == 2)
        await send("mpv-set-prop", "pause", True)
        await step("pause", lambda: s.vlc.url and not s.vlc.playing)
        await send("mpv-set-prop", "pause", False)
        await step("play", lambda: s.vlc.playing)
        await send("mpv-set-prop", "time-pos", 200)
        await step("seek", lambda: 199_000 < s.vlc.now() < 215_000)
        await send("mpv-set-prop", "aid", 2)
        await step("another audio track, at the same spot", lambda: s.vlc.count("open") == 2 and s.vlc.playing and 199_000 < s.vlc.now() < 225_000)
        await s.settled()
        await s.vlc.press("pause")
        await hears("Stremio hears a pause on the TV", "pause", lambda paused: paused)
        await s.vlc.press("menu")
        await step("stopped on the TV", lambda: s.message["title"] == "Stopped on the TV")
        await f.choose("pc")
        await hears("Stremio knows that it plays on this PC", "pause", lambda paused: paused is False)
        await hears("and that it isn't loading", "paused-for-cache", lambda loading: loading is False)
        opened = s.vlc.count("open")
        await f.choose("tv")
        await step("picking the TV during a video", lambda: s.vlc.count("open") == opened + 1 and s.vlc.playing)
        switch, screen = "document.getElementById('appletv-switch')", "document.getElementById('appletv-screen')"
        good = await f.page.js(f"{switch}.shadowRoot.querySelector('.switch').textContent") == s.player.name and good
        print("  ok      the switch says which TV" if good else "  FAILED  the switch")
        for page in ("/discover", "/library", "/addons", "/settings", "/"):
            await f.page.js(f"location.hash = '#{page}'")
            await asyncio.sleep(0.7)
            seen = await f.page.js(f"{switch}.shadowRoot.querySelector('.switch').getBoundingClientRect().width > 30 && !{screen}")
            good = good and bool(seen)
            print(f"  {'ok    ' if seen else 'FAILED'}  the switch on {page}")
        await send("mpv-command", "stop")
        await step("stop, and VLC stays open", lambda: s.vlc.url is None and s.vlc.open and s.now["state"] == "stopped")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:  # Stremio may still hold the film
            await on_this_pc(folder)
        print(f"  VLC quit: {s.vlc.count('crash')}, sound without a picture: {s.vlc.count('no picture')}")
    finally:
        await s.stop()
        ours = stremio.running()  # it was closed when this began
        for process in ours:
            process.terminate()
        psutil.wait_procs(ours, timeout=5)
    return good


if __name__ == "__main__":
    sys.exit(not asyncio.run(main()))
