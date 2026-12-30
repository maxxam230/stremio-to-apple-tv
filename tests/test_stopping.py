"""Checks stopping, the end, and VLC that stays open or closes, on the stand-in for VLC."""
from stage import FromStremio, OnStage, until  # first: it locks the network and the settings file
import asyncio
import time
import unittest
from unittest import mock

import base
import links


class Stopping(FromStremio):
    """A video from Stremio that ends."""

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

    async def test_vlc_crashes_on_closing(self):
        s = await self.playing(60_000, crash="ended", menu=False)
        await s.stremio("audio", track=2)
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays(62_000)
        self.assertEqual(s.vlc.count("crash"), 1)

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


class TheEnd(FromStremio):
    """A video closes just before it runs out, because VLC has no picture after one that did."""

    async def next_one(self, s):
        """Stremio heard that it ended, and starts the next episode by itself."""
        await until(lambda: s.ended == 1, 20)
        await s.stremio("stop", id=s.number)
        s.play_in_stremio("two")
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays(1000)
        self.assertEqual((s.ended, s.vlc.count("ran out"), s.vlc.count("button")), (1, 0, 1))
        self.smooth(s)

    async def test_the_next_episode_by_itself(self):
        await self.next_one(await self.playing(592_000))

    async def test_a_slow_end(self):
        await self.next_one(await self.playing(592_000, stop_takes=3))

    async def test_skipping_to_the_very_end(self):
        s = await self.playing(60_000)
        await s.knows_length()
        await s.stremio("seek", to=600_000)
        await self.next_one(s)

    async def test_ended_only_once(self):
        s = await self.playing(592_000)
        await until(lambda: s.ended == 1, 20)
        await asyncio.sleep(3)  # VLC says it too, a moment later
        self.assertEqual((s.ended, s.vlc.count("closed"), s.message["title"]), (1, 1, "The video ended"))

    async def test_connects_with_the_tv_in_time(self):
        s = await self.playing(590_000)
        s.player.remote.drop()
        s.player.remote.slow = 2.5
        await self.next_one(s)

    async def test_the_button_comes_too_late(self):
        """It ran out after all. Then menu would leave VLC, and only the home screen takes its old screen away."""
        s = await self.playing(596_000)
        s.player.remote.drop()
        s.player.remote.slow = 3
        await until(lambda: s.ended == 1, 20)
        await s.stremio("stop", id=s.number)
        s.play_in_stremio("two")
        await until(lambda: s.vlc.count("open") == 2, 20)
        await s.plays(1000)
        self.assertEqual([v for w, v in s.vlc.log if w == "button"], ["home"])
        self.smooth(s)

    async def test_it_ran_out_while_nobody_looked(self):
        s = await self.playing(594_000)
        s.player.is_almost_over = lambda: False
        await until(lambda: s.ended == 1, 20)
        await s.stremio("stop", id=s.number)
        s.play_in_stremio("two")
        await until(lambda: s.vlc.count("open") == 2, 20)
        await s.plays(1000)
        self.smooth(s)

    async def test_pause_near_the_end(self):
        s = await self.playing(592_000)
        await s.settled()
        await s.stremio("pause", value=True)
        await asyncio.sleep(9)
        self.assertEqual((s.ended, s.vlc.count("button")), (0, 0))
        await s.stremio("pause", value=False)
        await until(lambda: s.ended == 1 and s.vlc.count("button") == 1, 20)
        self.assertEqual(s.vlc.count("ran out"), 0)

    async def test_not_paired_plays_to_the_end(self):
        s = await self.playing(594_000)
        s.player.remote.paired = False
        await until(lambda: s.ended == 1, 20)
        self.assertEqual(s.vlc.count("button"), 0)

    async def test_converted_plays_to_the_end(self):
        s = await self.playing(594_000)
        s.player.burned = True
        await until(lambda: s.vlc.count("ran out") == 1, 20)
        self.assertEqual(s.vlc.count("button"), 0)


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
        s.follower.chosen = "pc"
        await s.manager.warm_up(s.player)
        await s.manager.release()
        self.assertEqual(s.vlc.log, [])

    async def test_closes_with_the_app(self):
        s = await self.playing()
        await s.manager.release()
        self.assertIsNone(s.vlc.url)
        self.assertEqual([v for w, v in s.vlc.log if w == "button"], ["menu", "home"])
        self.assertFalse(s.said["on"])

    async def test_an_update_closes_vlc_too(self):
        s = await self.playing()  # because the new version starts on this PC again
        with mock.patch("update.restart"), mock.patch("os._exit"):
            await s.manager.restart("x.exe")
            await asyncio.sleep(0.6)
        self.assertIsNone(s.vlc.url)
        self.assertEqual([v for w, v in s.vlc.log if w == "button"], ["menu", "home"])
        self.assertFalse(s.manager.closing)  # our window waits for the new version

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

    async def test_waits_until_vlc_is_in_front(self):
        s = await self.set()
        await s.player.vlc.connect()
        slow = s.player.remote.open

        async def open(link):
            await asyncio.sleep(1)
            await slow(link)
        s.player.remote.open = open
        s.player.open(links.Video(s.film()))
        await s.plays()
        words = [w for w, _ in s.vlc.log]
        self.assertLess(words.index("launch"), words.index("openURL"))  # it answers in the background too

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


if __name__ == "__main__":
    unittest.main()
