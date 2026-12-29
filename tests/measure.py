"""Measures playing on the stand-in for VLC, never on an Apple TV: python tests/measure.py

The seconds only say something compared with an earlier run: a real Apple TV takes longer to open VLC and to load.
"""
from stage import Stage, until  # first: it locks the network and the settings file
import asyncio
import subprocess
import sys
import time

KINDS = {
    "normal": {},
    "skip": {"crash": "seek"},
    "close": {"crash": "ended", "menu": False},
}
NAMES = {"normal": "Normal", "skip": "VLC quits on the first skip", "close": "The menu button does nothing, and VLC quits on closing"}


async def measure(kind):
    s = Stage(**KINDS[kind])
    await s.start()
    s.link_stremio()
    print("\n" + NAMES[kind])

    async def step(what, do, done):
        began = time.monotonic()
        try:
            await do()
            await until(done, 15)
            print(f"  {what:<22}{time.monotonic() - began:5.1f} s")
        except AssertionError:
            print(f"  {what:<22}FAILED: the window shows {s.now['state']}, VLC is {'open' if s.vlc.open else 'closed'}")

    async def load(film):
        s.play_in_stremio(film)

    async def next_episode():
        await s.stremio("stop", id=s.number)
        s.play_in_stremio("two")

    async def four_skips():
        for _ in range(4):
            await s.stremio("skip", by=30000)
            await asyncio.sleep(0.15)

    def plays(count, near=0):
        return lambda: s.vlc.playing and s.now["state"] == "playing" and s.vlc.count("open") >= count and abs(s.vlc.now() - near) < 8000

    await step("first start", lambda: load("one"), plays(1))
    await s.knows_length()
    goal = s.vlc.now() + 120_000
    await step("four quick skips", four_skips, plays(1, goal))
    await step("pause", lambda: s.stremio("pause", value=True), lambda: s.vlc.url and not s.vlc.playing and s.now["state"] == "paused")
    await step("play", lambda: s.stremio("pause", value=False), plays(1, goal))
    await step("another audio track", lambda: s.stremio("audio", track=2), plays(s.vlc.count("open") + 1, goal))
    await step("next episode", next_episode, plays(s.vlc.count("open") + 1))
    await step("stop", lambda: s.stremio("stop", id=s.number), lambda: s.vlc.url is None and s.now["state"] == "stopped")
    await asyncio.sleep(3)  # in case VLC has to open again
    print(f"  VLC quit: {s.vlc.count('crash')}, open at the end: {s.vlc.open}, sound without a picture: {s.vlc.count('no picture')}, left with menu: {s.vlc.count('left VLC')}")
    await s.stop()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        asyncio.run(measure(sys.argv[1]))
    else:
        runs = [subprocess.Popen([sys.executable, __file__, kind], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for kind in KINDS]
        for run in runs:
            text = run.communicate()[0]
            print(text[text.rindex("\n\n") + 1:] if "Traceback" in text else "\n".join(line for line in text.splitlines() if line.startswith("  ") or line in NAMES.values()))
