"""Checks playing from start to end, on the stand-in for VLC."""
from stage import Stage, until  # first: it locks the network and the settings file
import asyncio
import unittest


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
        await until(lambda: s.vlc.count("open") == 2 and s.vlc.playing and s.vlc.now() > 55_000, 25)
        self.assertLess(s.vlc.now(), 72_000)
        self.assertEqual(s.vlc.count("crash"), 1)

    async def test_vlc_crashes_on_closing(self):
        s = await self.playing(60_000, crash="ended", menu=False)
        await s.stremio("audio", track=2)
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays(62_000)
        self.assertEqual(s.vlc.count("crash"), 1)


class FromTheWindow(OnStage):
    async def playing(self, start=0):
        s = await self.set()
        s.player.open(s.film(), start=start)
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


if __name__ == "__main__":
    unittest.main()
