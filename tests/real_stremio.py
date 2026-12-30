"""Checks bridge.js in the real Stremio, with the stand-in for VLC as its TV: python tests/real_stremio.py

Opens Stremio and closes it again. It plays a made-up film straight through Stremio's connection with its PC player, so
nothing is added to anyone's library or history. The network lock only holds this script, not Stremio itself.
"""
from stage import Stage, until  # first: it locks the network and the settings file
import asyncio
import json
import sys

import psutil

import stremio

LISTEN = """window.__heard = {}; window.chrome.webview.addEventListener('message', e => {
  const args = JSON.parse(e.data).args; if (args && args[0] === 'mpv-prop-change') window.__heard[args[1].name] = args[1].data; }); true"""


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
