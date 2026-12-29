"""Measures the player against the stand-in for VLC, never against an Apple TV: python tests/measure.py

The seconds only say something compared with an earlier run: a real Apple TV takes longer to open VLC and to load.
"""
import only_this_pc  # noqa: F401  first: it locks the network and the settings file
import asyncio
import os
import socket
import subprocess
import sys
import time
import warnings
from pathlib import Path
from unittest import mock

import aiohttp
from aiohttp import web

import base
import manager
import player
import server
from test_app import mkv

HERE = "127.0.0.1"


class FakeRemote:
    """Does what the Companion protocol would do, with the stand-in."""
    host, paired, atv = HERE, True, None

    def __init__(self, session, port):
        self.session, self.at = session, f"http://{HERE}:{port}"

    async def open(self, link):
        await (await self.session.get(self.at + "/_launch")).read()
        if link != player.VLC_APP:
            await (await self.session.post(self.at + "/_deeplink", json={"link": link})).read()

    async def press(self, button):
        if button == "menu":
            await (await self.session.get(self.at + "/_menu")).read()


async def until(true, seconds=12):
    end = time.monotonic() + seconds
    while not true():
        if time.monotonic() > end:
            raise TimeoutError
        await asyncio.sleep(0.02)


async def measure(name, tv, films, session):
    lines, vlc = [], tv.vlc

    async def step(what, do, done):
        began = time.monotonic()
        try:
            await do()
            await until(done)
            lines.append(f"  {what:<22}{time.monotonic() - began:5.1f} s")
        except TimeoutError:
            lines.append(f"  {what:<22}FAILED: state {tv.state}, VLC {vlc.status()}")

    async def show(film, audio="", start=0):
        tv.open(film, audio=audio, start=start)

    def plays(film, audio=""):
        return lambda: tv.state == "PLAYING" and tv.showing == (film, "", 0, audio) and vlc.playing

    async def four_skips():
        nonlocal goal
        goal = tv.place() + 120000
        for _ in range(4):
            await tv.skip(30000)
            await asyncio.sleep(0.15)

    goal = 0
    one, two = films
    for film in films:
        tv.tracks[film] = [1, 2]
    await step("first start", lambda: show(one), plays(one))
    await asyncio.sleep(2.5)  # until VLC knows the length
    await step("four quick skips", four_skips, lambda: vlc.connected and vlc.playing and time.monotonic() > vlc.settled and abs(tv.place() - goal) < 8000)
    await step("pause", tv.pause, lambda: vlc.status() == "paused")
    await step("play", tv.resume, lambda: vlc.status() == "playing")
    await step("another audio track", lambda: show(one, "0:2", tv.place()), plays(one, "0:2"))
    await step("next episode", lambda: show(two), plays(two))
    await step("stop", tv.halt, lambda: vlc.status() == "idle")
    seen = (await (await session.get(tv.remote.at + "/_log")).json())["log"]
    count = lambda word: sum(entry[0] == word for entry in seen)
    lines.append(f"  VLC quit: {count('CRASH')}, sound without a picture: {count('NOPICTURE')}, menu presses: {count('MENU')}")
    return "\n".join([name, *lines])


async def main():
    warnings.simplefilter("ignore")
    kinds = {"Normal": {}, "VLC quits on a skip": {"CRASH": "seek"}, "The menu button does nothing, and VLC quits on closing": {"CRASH": "ended", "NOMENU": "1"}}
    ports = []
    for _ in range(len(kinds) + 2):
        with socket.socket() as s:
            s.bind((HERE, 0))
            ports.append(s.getsockname()[1])
    films_port, base.PORT, *vlc_ports = ports
    base.CONFIG["tvs"] = [{"id": str(p), "name": kind, "identifier": str(p), "address": HERE, "port": p} for kind, p in zip(kinds, vlc_ports)]
    vlcs = [subprocess.Popen([sys.executable, str(Path(__file__).with_name("fake_vlc.py")), str(p)], env={**os.environ, **extra}) for p, extra in zip(vlc_ports, kinds.values())]
    try:
        async with aiohttp.ClientSession() as session:
            films = Path(only_this_pc.folder.name) / "films"
            films.mkdir()
            for name in ("one.mkv", "two.mkv"):
                (films / name).write_bytes(mkv(1, 0) + b"\0" * 3_000_000)
            site = web.Application()
            site.router.add_static("/", films)
            everything = manager.Manager(session)
            for app, port in ((site, films_port), (server.make_app(everything), base.PORT)):
                runner = web.AppRunner(app)
                await runner.setup()
                await web.TCPSite(runner, HERE, port).start()
            for tv, port in zip(everything.players, vlc_ports):
                tv.remote = tv.vlc.remote = FakeRemote(session, port)
                while not await tv.vlc.answers(HERE, port):
                    await asyncio.sleep(0.1)
            links = [f"http://{HERE}:{films_port}/{n}.mkv" for n in ("one", "two")]
            with mock.patch.object(player, "address_for", lambda _peer: HERE):
                results = await asyncio.gather(*(measure(kind, tv, links, session) for kind, tv in zip(kinds, everything.players)))
            print("\n" + "\n".join(results))
            for job in everything.watchers.values():
                job.cancel()
    finally:
        for process in vlcs:
            process.kill()


if __name__ == "__main__":
    asyncio.run(main())
