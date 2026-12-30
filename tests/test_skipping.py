"""Checks skipping, dragging the bar and jumping, on the stand-in for VLC."""
from stage import FromStremio, until  # first: it locks the network and the settings file
import asyncio
import unittest


class Skipping(FromStremio):
    """Skips during a video from Stremio."""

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

    async def test_vlc_crashes_on_a_skip(self):
        s = await self.set(crash="seek")
        s.link_stremio()
        s.play_in_stremio(start=60_000)
        await until(lambda: s.vlc.count("crash") == 1)
        await until(lambda: s.vlc.count("open") == 2 and s.vlc.playing and s.vlc.now() > 59_000, 11)
        self.assertLess(s.vlc.now(), 63_000)
        self.assertEqual(s.vlc.count("crash"), 1)

    async def test_skip_from_the_window_while_loading(self):
        s = await self.set()
        s.link_stremio()
        s.play_in_stremio(start=60_000)
        await asyncio.sleep(0.3)
        await s.press("skip", by=30_000)
        await s.plays(90_000)


if __name__ == "__main__":
    unittest.main()
