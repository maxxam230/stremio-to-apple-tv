"""Checks pause and play, and who decides: the laptop, a phone, the TV remote or VLC, on the stand-in for VLC."""
from stage import FromStremio, OnStage, until  # first: it locks the network and the settings file
import asyncio
import unittest

import base
import controls
import links


class PauseAndPlay(FromStremio):
    """Paused from everywhere."""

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


if __name__ == "__main__":
    unittest.main()
