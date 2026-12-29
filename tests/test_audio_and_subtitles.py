"""Checks another audio track and other subtitles, on the stand-in for VLC."""
from stage import FromStremio, OnStage, until  # first: it locks the network and the settings file
import time
import unittest


class Languages(FromStremio):
    """Choices during a video from Stremio."""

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
        if takes != 2:  # the message comes after exactly 2 seconds, so then both are right
            self.assertEqual("Closing the last video…" in titles, takes > 2)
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


def another_language(takes):
    async def test(self):
        await self.switch(takes)
    return test


for seconds in (0, 2, 3.5, 4.5, 5, 6, 11):  # each its own test, so that they can run at the same time
    setattr(SlowToClose, f"test_another_language_{seconds}".replace(".", "_"), another_language(seconds))


if __name__ == "__main__":
    unittest.main()
