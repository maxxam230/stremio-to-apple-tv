"""Checks starting a video, the next one, and a video that can't play, on the stand-in for VLC."""
from stage import SIGNED, SIGNED_TOO, FromStremio, OnStage, until  # first: it locks the network and the settings file
import asyncio
import shutil
import subprocess
import time
import unittest
from pathlib import Path

from aiohttp import web

import base
import dlna
import links
import manager
import player
import media
import stremio


class Starting(FromStremio):
    """A video that Stremio starts."""

    async def test_start_at_a_place(self):
        s = await self.playing(120_000)
        self.assertEqual(len(s.said["tracks"]), 2)
        self.smooth(s)

    async def test_next_episode(self):
        s = await self.playing(60_000)
        await s.stremio("stop", id=s.number)
        s.play_in_stremio("two")
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays(1000)
        self.smooth(s)


class CastMenu(OnStage):
    """Stremio's cast button, the backup."""

    async def act(self, action, **values):
        return await dlna.act(self.stage.manager.controls, self.stage.player, action, values)

    async def state(self):
        return (await self.act("GetTransportInfo"))[0]

    async def test_cast(self):
        s = await self.set()
        self.assertEqual(await self.state(), "NO_MEDIA_PRESENT")
        await self.act("SetAVTransportURI", CurrentURI=s.film(), CurrentURIMetaData="")
        self.assertEqual(await self.state(), "STOPPED")
        await self.act("Play")
        self.assertEqual(await self.state(), "TRANSITIONING")
        await s.plays()
        self.assertEqual(await self.state(), "PLAYING")
        await s.knows_length()
        await self.act("Seek", Target="00:01:40")
        await s.plays(100_000)
        await self.act("Pause")
        self.assertEqual(await self.state(), "PAUSED_PLAYBACK")
        await self.act("Play")
        await s.plays(100_000)
        self.assertEqual(s.vlc.count("open"), 1)
        await self.act("Stop")
        self.assertEqual(await self.state(), "STOPPED")
        await until(lambda: s.vlc.url is None)

    async def test_another_video_after_a_pause(self):
        s = await self.set()
        for film in ("one", "two"):
            await self.act("SetAVTransportURI", CurrentURI=s.film(film), CurrentURIMetaData="")
            await self.act("Play")
            await until(lambda: s.vlc.count("open") == (1 if film == "one" else 2))
            await s.plays()
            await self.act("Pause")
            await until(lambda: not s.vlc.playing)

    async def test_vlc_crashes_on_a_skip(self):
        s = await self.set(crash="seek")
        await self.act("SetAVTransportURI", CurrentURI=s.film(), CurrentURIMetaData="")
        await self.act("Play")
        await s.plays()
        await s.knows_length()
        await self.act("Seek", Target="00:01:40")
        await until(lambda: s.vlc.count("open") == 2 and s.vlc.playing and 99_000 < s.vlc.now() < 105_000, 15)


class Refused(OnStage):
    """A server that doesn't give the video to this PC, or a video that VLC can't play."""

    async def load(self, film, refuses=99):
        s = await self.set()
        s.refuses = refuses
        s.link_stremio()
        s.play_in_stremio(film)
        return s

    async def test_a_refused_video_never_reaches_vlc(self):
        s = await self.load("refused")
        seen = set()
        end = time.monotonic() + 9
        while time.monotonic() < end:
            seen.add(s.message["title"])
            await asyncio.sleep(0.05)
        self.assertEqual(s.message["title"], "This stream doesn’t work")
        self.assertEqual(seen - {"Ready"}, {"Loading on TV", "This stream doesn’t work"})
        self.assertEqual((s.vlc.count("openURL"), len(s.refused)), (0, 3))
        self.assertTrue(s.said["paused"])
        s.refuses = 0
        await s.press(s.message["do"])  # the button really tries again
        await s.plays()

    async def test_the_same_stream_picked_again(self):
        s = await self.load("refused")
        await until(lambda: s.player.trouble == "refused")
        await s.stremio("stop", id=s.number)
        s.refuses = 0
        s.play_in_stremio("refused")
        await s.plays()

    async def test_refused_only_at_first(self):
        s = await self.load("refused", refuses=2)
        await s.plays()
        self.assertEqual(s.vlc.count("openURL"), 1)

    async def test_introduces_itself_as_a_player(self):
        s = await self.load("refused", refuses=0)
        await s.plays()
        self.assertFalse([name for name in s.refused if "Python" in name or not name])

    async def test_a_link_arrives_unchanged(self):
        s = await self.set()
        s.link_stremio()
        s.number += 1
        s.jobs.append(asyncio.create_task(s.stremio("load", id=s.number, url=s.films + SIGNED, start=0)))
        await s.plays()
        self.assertEqual(set(s.asked), {SIGNED, SIGNED_TOO})

    async def test_vlc_can_not_play_it(self):
        s = await self.set()
        s.link_stremio()

        async def broken(_request):
            raise web.HTTPNotFound
        s.patch(media.Source, "send", lambda _self, request: broken(request))  # it goes wrong only when VLC asks
        s.play_in_stremio()
        titles = set()
        end = time.monotonic() + 7
        while time.monotonic() < end:
            titles.add(s.message["title"])
            await asyncio.sleep(0.05)
        self.assertEqual(titles - {"Ready"}, {"Loading on TV", "The video could not play"})


class ThisPc(OnStage):
    """Every start begins on this PC. A TV is only used once someone picks it, and then it stays."""

    async def test_always_starts_on_this_pc(self):
        s = await self.set()
        base.CONFIG["target"] = "tv"  # an older version kept the choice
        fresh = manager.Manager(s.session)
        self.addCleanup(lambda: [job.cancel() for job in fresh.watchers.values()])
        self.assertEqual((fresh.follower.target, fresh.follower.target_player()), ("pc", None))
        for p in fresh.players:
            await fresh.warm_up(p)
        fresh.follower.on = True
        await fresh.follower.hear({"type": "load", "id": 1, "url": s.film(), "start": 0})
        await asyncio.sleep(1.5)
        await fresh.release()
        self.assertEqual(s.vlc.log, [])

    async def test_picking_a_tv_opens_vlc(self):
        s = await self.set()
        s.link_stremio()
        s.vlc.quit()
        s.follower.chosen = "pc"
        await s.follower.choose("tv")
        await until(lambda: s.vlc.open and s.player.vlc.connected)
        self.assertEqual(s.message["title"], "Ready")

    async def test_the_video_on_the_pc_moves_to_the_tv(self):
        s = await self.set()
        s.link_stremio()
        s.follower.chosen = "pc"

        def moves():
            s.play_in_stremio(start=100_000)
            return True
        s.moves = moves
        await s.follower.choose("tv")
        await s.plays(100_000)
        self.assertEqual(s.vlc.count("open"), 1)

    async def test_another_choice_while_the_video_moves(self):
        for then, plays_on in (("pc", []), ("tv", ["tv"]), ("three", ["three"]), (None, ["two"])):
            with self.subTest(then=then):
                s = await self.set()
                s.link_stremio()
                s.play_in_stremio(start=60_000)
                await s.plays(60_000)
                s.manager.players += [player.Player(s.session, {"id": i, "name": i, "identifier": i, "address": "127.0.0.1"}) for i in ("two", "three")]
                shown, halt = [], s.player.halt

                async def slow():
                    await asyncio.sleep(0.3)
                    await halt()
                    await asyncio.sleep(0.6)  # the app looks every half second
                s.patch(s.player, "halt", slow)
                s.patch(s.follower, "show", lambda at: shown.append((s.follower.player.tv["id"], s.follower.moving, s.follower.session.stage)))
                first = asyncio.create_task(s.follower.choose("two"))
                await asyncio.sleep(0.1)
                if then:
                    await s.follower.choose(then)
                await first
                self.assertEqual((shown, s.follower.target), ([(tv, True, "playing") for tv in plays_on], then or "two"))  # it didn't count as stopped

    async def test_picking_this_pc_closes_vlc(self):
        s = await self.set()
        s.link_stremio()
        s.follower.chosen = "pc"
        await s.follower.choose("tv")
        await until(lambda: s.player.opened)
        s.play_in_stremio()
        await s.plays()
        await s.follower.choose("pc")
        self.assertEqual((s.vlc.url, [v for w, v in s.vlc.log if w == "button"]), (None, ["menu", "home"]))
        await s.follower.choose("tv")  # and once more
        s.play_in_stremio("two")
        await s.plays()

    async def test_this_pc_without_a_video_closes_vlc_too(self):
        s = await self.set()
        await s.manager.warm_up(s.player)
        await s.follower.choose("pc")
        self.assertEqual([v for w, v in s.vlc.log if w == "button"], ["home"])
        await s.follower.choose("pc")
        self.assertEqual(s.vlc.count("button"), 1)

    async def test_this_pc_leaves_another_video_alone(self):
        s = await self.set()
        await s.manager.warm_up(s.player)
        s.vlc.url = "other"
        s.vlc.move(True, 0)
        await until(lambda: s.player.vlc.has_video)
        await s.follower.choose("pc")
        self.assertEqual((s.vlc.count("button"), s.vlc.url), (0, "other"))

    async def test_changing_your_mind(self):
        s = await self.set(stop_takes=2)
        s.link_stremio()
        s.play_in_stremio()
        await s.plays()
        away = asyncio.create_task(s.follower.choose("pc"))
        await asyncio.sleep(0.5)
        await s.follower.choose("tv")
        s.play_in_stremio("two", start=60_000)
        await s.plays(60_000)
        await away
        await asyncio.sleep(1)
        self.assertTrue(s.vlc.playing)
        self.assertEqual((s.follower.target, s.vlc.count("no picture"), s.vlc.front), ("tv", 0, True))

    async def test_it_stays_on_the_tv(self):
        s = await self.set(crash="seek")
        s.link_stremio()
        s.play_in_stremio()
        await s.plays()
        await s.knows_length()
        await s.stremio("skip", by=30_000)  # VLC quits
        await until(lambda: s.vlc.count("crash") == 1)
        await s.stremio("stop", id=s.number)
        s.play_in_stremio("missing")  # an error
        await asyncio.sleep(1)
        await s.stremio("stop", id=s.number)
        s.player.remote.reachable = False
        s.follower.on = False
        s.patch(stremio, "running", lambda: [])
        await s.follower.look()
        self.assertEqual(s.follower.target, "tv")

    async def test_a_removed_tv_means_this_pc(self):
        s = await self.set()
        await s.manager.remove("tv")
        self.assertEqual(s.follower.target, "pc")

    async def test_the_next_episode_while_the_link_was_gone(self):
        s = await self.set()
        s.link_stremio()
        s.play_in_stremio()
        await s.plays()
        s.on_page = {"type": "load", "id": 77, "url": s.film("two"), "start": 30_000}
        await s.follower.linked()
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays(30_000)
        self.assertEqual(s.follower.session.id, 77)

    async def test_stremio_goes_on_before_the_tv_has_closed(self):
        s = await self.set(stop_takes=2)
        s.link_stremio()
        s.play_in_stremio()
        await s.plays()
        told, js = [], s.follower.page.js

        async def watch(code, *more, **options):
            if ".state(" in code and "on: false" in code.replace('"', ""):
                told.append((code, s.vlc.url is not None))
            return await js(code, *more, **options)
        s.follower.page.js = watch
        await s.follower.choose("pc")
        self.assertIn("here: true", told[0][0])
        self.assertTrue(told[0][1])  # VLC still had the video
        await until(lambda: s.vlc.url is None)
        await until(lambda: s.message["title"] == "Stremio plays on this PC")

    @unittest.skipUnless(shutil.which("node"), "needs Node to run bridge.js")
    def test_the_page_knows_that_it_plays(self):
        done = subprocess.run(["node", str(Path(__file__).parent / "bridge_test.js")], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class Trouble(OnStage):
    """What goes wrong between two steps."""

    async def playing(self, **vlc):
        s = await self.set(**vlc)
        s.link_stremio()
        s.play_in_stremio()
        await s.plays()
        await s.knows_length()
        return s

    async def without_remote_playback(self):
        s = await self.set()
        s.player.CONNECT = 0.3
        s.patch(type(s.player.vlc), "answers", self.no_answer)
        s.player.open(links.Video(s.film()))
        await until(lambda: s.player.state() == "playing" and s.vlc.playing)
        return s

    async def no_answer(self, *_):
        return False

    async def test_the_next_episode_while_the_last_one_is_closing(self):
        s = await self.playing()
        await s.stremio("stop", id=s.number)
        await until(lambda: s.vlc.count("button"))
        s.play_in_stremio("two")
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays()
        await asyncio.sleep(2)
        self.assertEqual((s.vlc.count("button"), s.vlc.count("left VLC"), s.vlc.count("no picture")), (1, 0, 0))
        self.assertTrue(s.vlc.playing)
        self.assertTrue(s.player.links.source.blocks)

    async def test_following_stremio_survives_an_error(self):
        s = await self.playing()

        async def fails():
            raise ConnectionResetError
        s.player.halt = fails
        s.patch(stremio, "running", lambda: [])
        for job in s.jobs:
            job.cancel()
        job = asyncio.create_task(s.follower.run())
        s.jobs.append(job)
        await asyncio.sleep(3)
        self.assertFalse(job.done())

    async def test_try_again_after_a_cast(self):
        s = await self.set()
        s.player.wanted, s.player.trouble = links.Video(s.film()), "keeps-closing"
        await s.press("play")
        await s.plays()

    async def test_stop_and_leave_without_remote_playback(self):
        s = await self.without_remote_playback()
        await s.manager.release()
        self.assertIn(("button", "stop"), s.vlc.log)

    async def test_remote_playback_is_switched_on_during_a_video(self):
        s = await self.without_remote_playback()
        s.changes.pop().stop()
        await until(lambda: s.player.vlc.connected)
        await asyncio.sleep(1.5)
        self.assertEqual((s.player.state(), s.player.vlc.ours, s.vlc.playing), ("playing", True, True))

    async def test_a_tv_that_is_back_is_left_alone(self):
        s = await self.set()
        s.player.trouble = "unreachable"
        s.player.remote.connect = lambda: asyncio.sleep(0)
        s.patch(manager, "sleep", lambda _seconds: asyncio.sleep(0.1))
        s.jobs.append(asyncio.create_task(s.manager.keep_ready()))
        await until(lambda: not s.player.trouble)
        self.assertEqual(s.vlc.count("launch"), 0)  # someone may be watching something else

    async def test_leaving_vlc_a_while_after_a_command(self):
        s = await self.playing()
        await s.press("pause")
        await asyncio.sleep(6)
        s.vlc.quit()
        await until(lambda: s.player.state() == "stopped", 15)
        await asyncio.sleep(1)
        self.assertFalse(s.vlc.open)


if __name__ == "__main__":
    unittest.main()
