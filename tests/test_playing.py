"""Checks playing from start to end, on the stand-in for VLC."""
from stage import SIGNED, SIGNED_TOO, Stage, until  # first: it locks the network and the settings file
import asyncio
import shutil
import subprocess
import time
import unittest
from pathlib import Path

from aiohttp import web

import appletv
import base
import controls
import dlna
import links
import manager
import media
import stremio
from pyatv.const import PowerState


class OnStage(unittest.IsolatedAsyncioTestCase):
    async def set(self, **vlc):
        self.stage = s = Stage(**vlc)
        await s.start()
        self.addAsyncCleanup(s.stop)
        return s


class FromStremio(OnStage):
    async def playing(self, start=0, **vlc):
        s = await self.set(**vlc)
        s.link_stremio()
        s.play_in_stremio(start=start)
        await s.plays(start)
        await until(lambda: s.said.get("paused") is False and not s.said["loading"])
        return s

    def smooth(self, s):
        self.assertEqual([entry for entry in s.vlc.log if entry[0] in ("crash", "no picture", "left VLC")], [])

    async def test_start_at_a_place(self):
        s = await self.playing(120_000)
        self.assertEqual(len(s.said["tracks"]), 2)
        self.smooth(s)

    async def test_pause_and_play(self):
        s = await self.playing()
        await s.stremio("pause", value=True)
        await s.shows("paused")
        await until(lambda: not s.vlc.playing)
        await s.stremio("pause", value=False)
        await s.plays()

    async def test_pause_with_the_tv_remote(self):
        s = await self.playing()
        await s.settled()
        await s.vlc.press("pause")
        await until(lambda: s.said["paused"])
        await s.vlc.press("play")
        await until(lambda: not s.said["paused"])

    async def test_pause_while_loading(self):
        s = await self.set()
        s.link_stremio()
        s.play_in_stremio()
        await asyncio.sleep(0.3)
        await s.stremio("pause", value=True)
        await until(lambda: s.vlc.count("pause") == 1)
        await s.shows("paused")

    async def test_quick_skips_become_few(self):
        s = await self.playing()
        await s.knows_length()
        at = s.vlc.now()
        for _ in range(4):
            await s.stremio("skip", by=30000)
            await asyncio.sleep(0.1)
        await s.plays(at + 120_000)
        self.assertLessEqual(s.vlc.count("seekTo"), 2)
        self.smooth(s)

    async def test_skip_before_the_length_is_known(self):
        s = await self.playing()
        await s.stremio("skip", by=30000)
        await s.plays(32_000)
        self.smooth(s)

    async def test_other_audio_track(self):
        s = await self.playing(60_000)
        await s.stremio("audio", track=2)
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays(62_000)
        self.smooth(s)

    async def test_subtitles_from_an_add_on(self):
        s = await self.playing(60_000)
        s.subs = {"id": "a", "url": s.films + "/s.srt", "delay": 0}
        await until(lambda: s.vlc.count("subtitles"))
        self.assertIn("Hello", next(value for word, value in s.vlc.log if word == "subtitles"))
        await s.plays(62_000)
        self.smooth(s)

    async def test_next_episode(self):
        s = await self.playing(60_000)
        await s.stremio("stop", id=s.number)
        s.play_in_stremio("two")
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays(1000)
        self.smooth(s)

    async def test_stop(self):
        s = await self.playing()
        await s.stremio("stop", id=s.number)
        await until(lambda: s.vlc.url is None)
        await s.shows("stopped")
        self.assertTrue(s.vlc.open)
        self.smooth(s)

    async def test_the_end(self):
        s = await self.playing(595_000)
        await s.vlc.close()
        await until(lambda: s.ended == 1)
        await asyncio.sleep(1.2)
        self.assertEqual(s.ended, 1)

    async def test_stopped_on_the_tv_and_played_again(self):
        s = await self.playing(60_000)
        await s.knows_length()
        await s.vlc.press("menu")
        await until(lambda: s.said["paused"])
        self.assertEqual(s.ended, 0)
        await s.stremio("pause", value=False)
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays(62_000)
        self.smooth(s)

    async def test_vlc_crashes_on_a_skip(self):
        s = await self.set(crash="seek")
        s.link_stremio()
        s.play_in_stremio(start=60_000)
        await until(lambda: s.vlc.count("crash") == 1)
        await until(lambda: s.vlc.count("open") == 2 and s.vlc.playing and s.vlc.now() > 59_000, 11)
        self.assertLess(s.vlc.now(), 63_000)
        self.assertEqual(s.vlc.count("crash"), 1)

    async def test_vlc_crashes_on_closing(self):
        s = await self.playing(60_000, crash="ended", menu=False)
        await s.stremio("audio", track=2)
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays(62_000)
        self.assertEqual(s.vlc.count("crash"), 1)


    async def test_pause_from_the_window_while_loading(self):
        s = await self.set()
        s.link_stremio()
        s.play_in_stremio()
        await asyncio.sleep(0.3)
        await s.press("pause")
        await until(lambda: s.vlc.count("open"))
        await s.shows("paused")
        await until(lambda: s.vlc.url and not s.vlc.playing)
        self.assertTrue(s.said["paused"])

    async def test_stop_from_the_window_while_loading(self):
        s = await self.set()
        s.link_stremio()
        s.play_in_stremio()
        await asyncio.sleep(0.3)
        await s.press("stop")
        await asyncio.sleep(3)
        self.assertEqual(s.vlc.count("open"), 0)
        self.assertEqual(s.now["state"], "stopped")
        self.assertTrue(s.said["paused"])

    async def test_skip_from_the_window_while_loading(self):
        s = await self.set()
        s.link_stremio()
        s.play_in_stremio(start=60_000)
        await asyncio.sleep(0.3)
        await s.press("skip", by=30_000)
        await s.plays(90_000)


class FromTheWindow(OnStage):
    async def playing(self, start=0):
        s = await self.set()
        s.player.open(links.Video(s.film()), start)
        await s.plays(start)
        return s

    async def test_the_buttons(self):
        s = await self.playing()
        await s.knows_length()
        await s.press("pause")
        await s.shows("paused")
        await s.press("play")
        await s.plays()
        await s.press("seek", to=100_000)
        await s.plays(100_000)
        await s.press("skip", by=-30_000)
        await s.plays(70_000)
        await s.press("stop")
        await s.shows("stopped")
        self.assertIsNone(s.vlc.url)

    async def test_reload(self):
        s = await self.playing(60_000)
        await s.press("reload")
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays(62_000)


class TheLaptopWins(OnStage):
    async def playing(self):
        s = await self.set()
        s.link_stremio()
        s.play_in_stremio()
        await s.plays()
        await s.knows_length()
        self.do = s.manager.controls.do
        return s

    async def test_a_phone_can_not_undo_it(self):
        s = await self.playing()
        await s.press("pause")
        for command, value in (("play", None), ("skip", 30_000), ("seek", 5), ("stop", None), ("next", None)):
            with self.assertRaises(controls.LaptopWins):
                await self.do(command, value, source="phone")
        await asyncio.sleep(0.3)
        self.assertFalse(s.vlc.playing)

    async def test_stremio_counts_as_the_laptop(self):
        s = await self.playing()
        await s.stremio("pause", value=True)
        with self.assertRaises(controls.LaptopWins):
            await self.do("play", source="phone")

    async def test_the_volume_slider_in_stremio(self):
        s = await self.playing()
        for up, button in ((True, "volume_up"), (False, "volume_down")):
            await s.stremio("volume", up=up)
            self.assertEqual(s.vlc.log[-1], ("button", button))
        self.assertNotIn("volume", s.now)

    async def test_a_track_that_stremio_picks_does_not_count(self):
        s = await self.playing()
        await s.stremio("audio", track=1)
        await self.do("pause", source="phone")
        await until(lambda: not s.vlc.playing)

    async def test_what_stremio_does_while_choosing_does_not_count(self):
        s = await self.set()
        s.link_stremio()
        s.play_in_stremio()
        await until(lambda: s.follower.session)
        await s.stremio("pause", value=False)
        await s.manager.controls.do("pause", source="phone")

    async def test_after_that_the_newest_command_wins(self):
        s = await self.playing()
        await s.press("pause")
        s.manager.controls.laptop -= 3
        await self.do("play", source="phone")
        await until(lambda: s.vlc.playing)

    async def test_the_tv_remote_right_after_a_pause(self):
        s = await self.playing()
        await s.press("pause")
        await until(lambda: not s.vlc.playing)
        for _ in range(3):  # a third time, the remote wins
            await asyncio.sleep(0.3)
            await s.vlc.press("play")
            await until(lambda: s.vlc.playing)
            if _ < 2:
                await until(lambda: not s.vlc.playing, 2)
        await asyncio.sleep(1.5)
        self.assertTrue(s.vlc.playing)
        await s.shows("playing")

    async def test_the_tv_remote_right_after_play(self):
        s = await self.playing()
        await s.press("pause")
        await until(lambda: not s.vlc.playing)
        await s.press("play")
        await until(lambda: s.vlc.playing)
        await s.vlc.press("pause")
        await until(lambda: s.vlc.playing, 3)

    async def test_the_tv_remote_later_on(self):
        s = await self.playing()
        await s.press("play")
        s.manager.controls.laptop -= 3
        await s.settled()
        await s.vlc.press("pause")
        await s.shows("paused")
        await asyncio.sleep(1)
        self.assertFalse(s.vlc.playing)

    async def test_a_late_answer(self):
        s = await self.playing()
        seen = []
        await s.press("pause")
        s.player.vlc.on_change = lambda: seen.append(s.player.vlc.phase)
        s.player.vlc.receive({"type": "playing", "currentTime": s.vlc.now()})  # from just before
        await asyncio.sleep(1.2)
        self.assertEqual((seen, s.player.vlc.phase), ([], "paused"))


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


class StaysOpen(OnStage):
    """VLC opens with the app, closes with the app, and never in between."""

    async def playing(self, start=0, **vlc):
        s = await self.set(**vlc)
        s.link_stremio()
        s.play_in_stremio(start=start)
        await s.plays(start)
        return s

    async def test_opens_with_the_app(self):
        s = await self.set()
        s.vlc.quit()
        await s.manager.warm_up(s.player)
        self.assertTrue(s.vlc.open and s.player.vlc.connected)

    async def test_this_pc_leaves_the_tv_alone(self):
        s = await self.set()
        base.CONFIG["target"] = "pc"
        await s.manager.warm_up(s.player)
        await s.manager.release()
        self.assertEqual(s.vlc.log, [])

    async def test_closes_with_the_app(self):
        s = await self.playing()
        await s.manager.release()
        self.assertIsNone(s.vlc.url)
        self.assertEqual([v for w, v in s.vlc.log if w == "button"], ["menu", "home"])
        self.assertFalse(s.said["on"])

    async def test_an_update_leaves_vlc_open(self):
        s = await self.playing()
        await s.manager.release(home=False)
        self.assertIsNone(s.vlc.url)
        self.assertEqual([v for w, v in s.vlc.log if w == "button"], ["menu"])

    async def test_leaves_another_app_alone(self):
        s = await self.set()
        await s.manager.warm_up(s.player)
        s.vlc.quit()
        await s.manager.release()
        self.assertEqual(s.vlc.count("button"), 0)

    async def test_leaves_a_video_from_somewhere_else_alone(self):
        s = await self.set()
        await s.manager.warm_up(s.player)
        s.vlc.url = "other"
        s.vlc.move(True, 0)
        await until(lambda: s.player.vlc.has_video)
        await s.manager.release()
        self.assertEqual((s.vlc.count("button"), s.vlc.url), (0, "other"))

    async def test_menu_is_pressed_once_even_if_it_does_nothing(self):
        s = await self.playing(60_000, ignores=1)
        await s.stremio("audio", track=2)
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays(62_000)
        self.assertEqual((s.vlc.count("button"), s.vlc.count("ended"), s.vlc.count("no picture")), (1, 1, 0))

    async def test_a_vlc_that_closes_slowly(self):
        s = await self.playing(60_000, stop_takes=2)
        await s.stremio("audio", track=2)
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays(62_000)
        await s.press("stop")
        await until(lambda: s.vlc.url is None and s.now["state"] == "stopped")
        self.assertEqual((s.vlc.count("button"), s.vlc.count("ended"), s.vlc.count("no picture")), (2, 0, 0))

    async def test_a_stop_lasts(self):
        s = await self.playing()
        await s.press("stop")
        await until(lambda: s.vlc.url is None)
        for _ in range(50):
            await asyncio.sleep(0.1)
            self.assertEqual((s.message["title"], s.player.vlc.status()), ("Stopped", "idle"))

    async def test_no_video_after_stopping_on_the_tv(self):
        s = await self.playing()
        await s.knows_length()
        await s.vlc.press("menu")
        await until(lambda: s.message["title"] == "Stopped on the TV")
        await asyncio.sleep(3)
        self.assertEqual((s.message["title"], s.player.vlc.status()), ("Stopped on the TV", "idle"))
        await s.stremio("stop", id=s.number)
        await s.manager.release()
        self.assertEqual([v for w, v in s.vlc.log if w == "button"], ["menu", "home"])

    async def test_stopped_before_vlc_reacts(self):
        s = await self.set()
        s.link_stremio()
        s.play_in_stremio()
        await until(lambda: s.vlc.count("openURL"))
        await s.press("stop")
        await asyncio.sleep(4)
        self.assertEqual((s.vlc.url, s.now["state"]), (None, "stopped"))

    async def test_a_busy_pc_does_not_think_that_vlc_is_closed(self):
        for ignores in (0, 1):
            with self.subTest(ignores=ignores):
                s = await self.playing(60_000, ignores=ignores)
                asyncio.get_running_loop().call_later(0.3, time.sleep, 1.5)  # everything stands still for a moment
                await s.stremio("audio", track=2)
                await until(lambda: s.vlc.count("open") == 2)
                await s.plays(62_000)
                self.assertEqual((s.vlc.count("button"), s.vlc.count("no picture")), (1, 0))

    async def test_opens_again_after_quitting_on_closing(self):
        s = await self.playing(crash="ended", menu=False)
        await s.stremio("stop", id=s.number)
        await until(lambda: s.vlc.count("crash") == 1)
        await until(lambda: s.vlc.open and s.player.vlc.connected)

    async def test_gives_up_when_vlc_keeps_closing(self):
        s = await self.set(crash="seek", crashes=9)
        s.link_stremio()
        s.play_in_stremio(start=60_000)
        await until(lambda: s.vlc.count("crash") == 2, 20)
        await until(lambda: s.said["paused"], 10)
        self.assertEqual(s.message["title"], "VLC keeps closing")
        await asyncio.sleep(3)
        self.assertEqual(s.vlc.count("open"), 2)

    async def test_sends_the_video_without_waiting_for_the_tv(self):
        s = await self.set()
        await s.player.vlc.connect()
        slow = s.player.remote.open

        async def open(link):
            await asyncio.sleep(3)
            await slow(link)
        s.player.remote.open = open
        s.player.open(links.Video(s.film()))
        await s.plays(seconds=2)

    def smooth(self, s):
        self.assertEqual([e for e in s.vlc.log if e[0] in ("crash", "no picture", "left VLC") or e[1] == "home"], [])

    async def test_a_lot_of_skips(self):
        s = await self.playing()
        await s.knows_length()
        for n in range(20):
            await s.stremio("skip", by=30_000 if n % 2 else -30_000)
            await asyncio.sleep(0.1)
        await s.plays()
        self.smooth(s)

    async def test_another_audio_track_five_times(self):
        s = await self.playing()
        for n in range(5):
            opened = s.vlc.count("open")
            await s.stremio("audio", track=2 - n % 2)
            await until(lambda: s.vlc.count("open") == opened + 1)
            await s.plays()
        self.smooth(s)

    async def test_three_episodes(self):
        s = await self.playing()
        for n in range(3):
            opened = s.vlc.count("open")
            await s.stremio("stop", id=s.number)
            s.play_in_stremio(f"film{n}")
            await until(lambda: s.vlc.count("open") == opened + 1)
            await s.plays()
        self.smooth(s)

    async def test_closes_its_own_video_from_before(self):
        s = await self.set()
        base.CONFIG["tvs"][0]["sent"] = s.vlc.LENGTH
        s.vlc.url = "from before"
        s.vlc.move(True, 5000)
        await until(lambda: s.vlc.url is None)
        self.assertEqual(s.vlc.count("left VLC"), 0)

    async def test_remembers_that_it_sent_a_video(self):
        s = await self.playing()
        await s.knows_length()
        await until(lambda: base.CONFIG["tvs"][0].get("sent") == s.vlc.LENGTH)
        await s.stremio("stop", id=s.number)
        await until(lambda: s.vlc.url is None)
        await until(lambda: "sent" not in base.CONFIG["tvs"][0])


class SlowToClose(OnStage):
    """VLC only opens its screen for a new video when the last one is really gone. Otherwise there is sound without a picture."""

    async def switch(self, takes, next_episode=False):
        s = await self.set(stop_takes=takes)
        s.link_stremio()
        s.play_in_stremio(start=60_000)
        await s.plays(60_000)
        titles = set()
        if next_episode:
            await s.stremio("stop", id=s.number)
            s.play_in_stremio("two", start=60_000)
        else:
            await s.stremio("audio", track=2)

        def opened():
            titles.add(s.message["title"])
            return s.vlc.count("open") == 2
        await until(opened, 22)
        await s.plays(62_000)
        self.assertEqual((s.vlc.count("button"), s.vlc.screen), (1, True))
        self.assertEqual("Closing the last video…" in titles, takes > 2.5)
        return s

    async def test_the_next_episode(self):
        await self.switch(5, next_episode=True)

    async def test_it_never_says_that_it_closed(self):
        s = await self.set(stop_takes=99)
        s.link_stremio()
        s.play_in_stremio(start=60_000)
        await s.plays(60_000)
        s.vlc.log.clear()
        await s.stremio("audio", track=2)
        await until(lambda: s.vlc.count("open"), 22)
        self.assertEqual([v or w for w, v in s.vlc.log if w in ("button", "launch")], ["menu", "home", "launch"])
        await s.plays(62_000)

    async def test_the_app_closes_in_the_meantime(self):
        s = await self.set(stop_takes=99)
        s.link_stremio()
        s.play_in_stremio()
        await s.plays()
        began = time.monotonic()
        await s.manager.release()
        self.assertLess(time.monotonic() - began, 6)
        self.assertEqual([v for w, v in s.vlc.log if w == "button"], ["menu", "home"])

    async def test_start_again_without_a_screen(self):
        for crash in ("", "ended"):  # closing it over the connection can make VLC quit
            with self.subTest(crash=crash):
                s = await self.set(crash=crash)
                s.link_stremio()
                s.play_in_stremio(start=60_000)
                await s.plays(60_000)
                await s.stremio("pause", value=True)
                s.vlc.screen = False
                await s.press("reload")
                await until(lambda: s.vlc.count("open") == 2, 15)
                await s.plays(61_000)
                self.assertTrue(s.vlc.screen)
                self.assertEqual(s.vlc.count("button"), 0)


class Paused(OnStage):
    """The app only says "Paused" when someone paused."""

    async def playing(self, asks=0):
        """With a number of seconds, the video has subtitles, and the TV asks that long whether it may open VLC."""
        s = await self.set()
        s.link_stremio()
        s.vlc.asks = asks
        s.subs = {"id": "a", "url": s.films + "/s.srt", "delay": 0} if asks else None
        s.play_in_stremio(start=60_000)
        self.said = set()
        s.jobs.append(asyncio.create_task(self.watch(s)))
        return s

    async def watch(self, s):
        while True:
            self.said |= {s.message["title"], "Stremio: paused" if s.said.get("paused") else "", "window: paused" if s.now["state"] == "paused" else ""}
            await asyncio.sleep(0.02)

    async def goes_on(self, s, near=60_000):
        """It plays, keeps playing, and nobody heard that it was paused."""
        await s.plays(near + 2000)
        await asyncio.sleep(2)
        self.assertTrue(s.vlc.playing)
        self.assertEqual({t for t in self.said if "paused" in t.lower()}, set())
        self.assertEqual(s.vlc.count("pause"), 0)

    async def switch(self, s, track):
        """Another language, and VLC pauses right after the jump to the old spot."""
        skips, at = s.vlc.count("seekTo"), s.vlc.now()
        await s.stremio("audio", track=track)
        await until(lambda: s.vlc.count("seekTo") > skips)
        await s.vlc.pause()
        return at

    async def test_vlc_pauses_while_it_loads(self):
        s = await self.playing()
        await until(lambda: s.vlc.playing)
        await s.vlc.pause()
        await self.goes_on(s)

    async def test_vlc_pauses_after_another_language_twice(self):
        s = await self.playing()
        await s.plays(60_000)
        await self.goes_on(s, await self.switch(s, 2))
        self.assertIn("Switching language…", self.said)
        await self.goes_on(s, await self.switch(s, 1))

    async def test_select_comes_too_late(self):
        s = await self.playing(asks=1.6)
        press = s.player.remote.press

        async def slow(button):
            await asyncio.sleep(1 if button == "select" else 0)
            await press(button)
        s.player.remote.press = slow
        await until(lambda: s.vlc.count("button"))
        self.assertEqual([v for w, v in s.vlc.log if w == "button"], ["select", "pause"])  # it paused the video
        await self.goes_on(s)

    async def test_no_select_when_vlc_has_the_video(self):
        s = await self.playing(asks=1.2)
        await self.goes_on(s)
        self.assertEqual(s.vlc.count("button"), 0)

    async def test_after_two_times_vlc_wins(self):
        s = await self.playing()
        await s.plays(60_000)
        for _ in range(3):
            await until(lambda: s.vlc.playing)
            await s.vlc.pause()
            await asyncio.sleep(1)
        await s.shows("paused")
        self.assertEqual((s.vlc.count("play"), s.message["title"]), (2, "Paused on the TV"))

    async def test_paused_and_then_another_language(self):
        s = await self.playing()
        await s.plays(60_000)
        await s.stremio("pause", value=True)
        await until(lambda: not s.vlc.playing)
        await s.stremio("audio", track=2)
        await until(lambda: s.vlc.count("open") == 2)
        await s.shows("paused")
        await until(lambda: s.vlc.count("pause") == 2 and not s.vlc.playing)
        await asyncio.sleep(2)
        self.assertFalse(s.vlc.playing)

    async def test_paused_by_anyone_while_it_loads(self):
        for who in ("window", "stremio", "phone"):
            with self.subTest(who=who):
                s = await self.playing()
                await asyncio.sleep(0.3)
                await (s.press("pause") if who == "window" else s.stremio("pause", value=True) if who == "stremio" else s.manager.controls.do("pause", source="phone"))
                await until(lambda: s.vlc.count("pause") == 1)
                await asyncio.sleep(2)
                self.assertFalse(s.vlc.playing)
                self.assertEqual(s.now["state"], "paused")

    async def test_paused_while_it_loads_slowly(self):
        for commands in (["pause"], ["pause", "play"]):
            with self.subTest(commands=commands):
                s = await self.playing()
                await s.plays(60_000)
                s.vlc.stop_takes = 3.5
                await s.press("pause")
                await s.stremio("audio", track=2)
                await asyncio.sleep(0.1)
                played = s.vlc.count("play")
                for command in commands:
                    await s.press(command)
                await until(lambda: s.vlc.count("closed"), 8)
                self.assertEqual(s.vlc.count("play"), played)  # the last video hears nothing any more
                await until(lambda: s.vlc.count("open") == 2 and not s.player.is_preparing)
                await asyncio.sleep(1)
                self.assertEqual((s.vlc.playing, s.now["state"]), (False, "paused") if len(commands) == 1 else (True, "playing"))

    async def test_paused_right_after_the_jump(self):
        s = await self.playing()
        await until(lambda: s.vlc.count("seekTo"))
        await s.manager.controls.do("pause", source="phone")
        await asyncio.sleep(2)
        self.assertEqual((s.vlc.playing, s.now["state"], s.vlc.count("play")), (False, "paused", 0))

    async def test_the_last_press_wins(self):
        for wait in (0.3, 4):  # while it loads, and while it plays
            with self.subTest(wait=wait):
                s = await self.playing()
                await asyncio.sleep(wait)
                for command in ("pause", "play", "pause", "play"):
                    await s.press(command)
                await s.plays()
                await s.press("play")
                await s.press("pause")
                await asyncio.sleep(1.5)
                self.assertEqual((s.vlc.playing, s.now["state"]), (False, "paused"))

    async def test_the_log_says_who(self):
        s = await self.playing()
        await s.plays(60_000)
        base.RECENT.clear()
        await until(lambda: s.vlc.count("seekTo"))
        await s.vlc.pause()
        await until(lambda: s.vlc.playing)
        await s.press("pause")
        await s.press("play")
        await s.stremio("pause", value=True)
        await s.stremio("pause", value=False)
        s.manager.controls.laptop -= 3
        await s.manager.controls.do("pause", source="phone")
        await s.manager.controls.do("play", source="phone")
        await s.settled()
        await s.vlc.press("pause")
        await s.shows("paused")
        text = "\n".join(base.RECENT)
        for who in ("VLC paused by itself", "paused from the window", "paused from Stremio", "paused from a phone", "paused on the TV"):
            self.assertIn(who, text)


def another_language(takes):
    async def test(self):
        await self.switch(takes)
    return test


for seconds in (0, 2, 3.5, 4.5, 5, 6, 11):  # each its own test, so that they can run at the same time
    setattr(SlowToClose, f"test_another_language_{seconds}".replace(".", "_"), another_language(seconds))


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


class Phase(OnStage):
    async def asyncSetUp(self):
        self.vlc = (await self.set()).player.vlc
        self.seen = []
        self.vlc.on_change = lambda: self.seen.append(self.vlc.phase)

    def hear(self, *messages):
        for m in messages:
            self.vlc.receive(m)

    async def test_the_usual_way(self):
        self.vlc.turn("opening")
        self.hear({}, {"type": "play", "currentTime": 0}, {}, {"type": "playing", "currentTime": 0}, {"type": "playing", "currentTime": 5}, {},
                  {"type": "playing", "currentTime": 7}, {"type": "playing", "currentTime": 9}, {"type": "pause", "currentTime": 9}, {}, {"type": "ended"})
        self.assertEqual(self.seen, ["opening", "loading", "playing", "loading", "playing", "paused", "idle"])

    async def test_an_answer_without_a_video(self):
        self.hear({}, {"type": "pause", "currentTime": 5}, {"type": "seekTo", "currentTime": 5})
        self.assertEqual((self.seen, self.vlc.phase), ([], "idle"))
        self.hear({"type": "playing", "currentTime": 5}, {"type": "playing", "currentTime": 9}, {"type": "ended"}, {"type": "pause"}, {})
        self.assertEqual(self.seen, ["loading", "playing", "idle"])

    async def test_play_alone_is_not_playing(self):
        self.vlc.turn("opening")
        self.hear({"type": "play", "currentTime": 0}, {"type": "playing", "currentTime": 0}, {"type": "playing", "currentTime": 0})
        self.assertFalse(self.vlc.started.is_set())
        self.hear({"type": "ended"})
        self.assertEqual((self.vlc.phase, self.vlc.why), ("idle", "failed"))

    async def test_a_late_end_of_the_last_video(self):
        self.vlc.turn("opening")
        self.hear({"type": "ended"})
        self.assertEqual(self.vlc.phase, "opening")

    async def test_only_the_end_counts_while_closing(self):
        self.hear({"type": "play", "currentTime": 0})
        self.vlc.turn("closing")
        self.hear({"type": "playing", "currentTime": 5}, {"type": "pause", "currentTime": 5}, {})
        self.assertEqual(self.vlc.phase, "closing")
        self.assertFalse(self.vlc.has_video)
        self.hear({"type": "ended"})
        self.assertEqual((self.vlc.phase, self.vlc.why), ("idle", "app"))

    async def test_why_it_ended(self):
        media = {"duration": 100_000}
        self.hear({"type": "playing", "currentTime": 39_000}, {"type": "playing", "currentTime": 40_000, "media": media}, {"type": "ended"})
        self.assertEqual(self.vlc.why, "tv")
        self.hear({"type": "playing", "currentTime": 95_000, "media": media}, {"type": "ended"})
        self.assertEqual(self.vlc.why, "ended")
        self.hear({"type": "playing", "currentTime": 95_000, "media": media})
        self.vlc.closed()
        self.assertEqual(self.vlc.why, "quit")


class Buttons(unittest.IsolatedAsyncioTestCase):
    """The connection with the Apple TV, with a stand-in for pyatv."""

    def remote(self, *results, power=PowerState.On):
        remote, self.pressed, self.connects = appletv.Remote({"name": "TV", "credentials": "x"}), [], 0
        results = list(results)

        class Atv:
            async def button(self, name):
                case.pressed.append(name)
                result = results.pop(0) if results else None
                if result == "hangs":
                    await asyncio.sleep(60)
                if result:
                    raise result

            def close(self):
                pass

            def __getattr__(self, name):
                if name in ("remote_control", "apps", "power"):
                    return self
                if name == "power_state":
                    return power
                return lambda *_: self.button(name)
        case = self

        async def connect():
            self.connects += 1
            remote.atv = remote.atv or Atv()
            return remote.atv
        remote.connect = connect
        return remote

    async def test_once_more_after_a_stale_connection(self):
        await self.remote(ConnectionError()).press("play")
        self.assertEqual(self.pressed, ["play", "play"])

    async def test_menu_only_once(self):
        with self.assertRaises(appletv.Unreachable):
            await self.remote(ConnectionError()).press("menu")
        self.assertEqual(self.pressed, ["menu"])

    async def test_no_answer(self):
        remote = self.remote("hangs", "hangs")
        remote.PATIENCE = 0.1
        with self.assertRaises(appletv.Unreachable):
            await remote.press("home")
        self.assertEqual(self.pressed, ["home", "home"])
        self.assertIsNone(remote.atv)

    async def test_wakes_it_before_opening_vlc(self):
        await self.remote(power=PowerState.Off).open("vlc")
        self.assertEqual(self.pressed, ["turn_on", "launch_app"])


if __name__ == "__main__":
    unittest.main()
