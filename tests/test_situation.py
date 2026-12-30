"""Checks which message the window and the phones show, for every situation."""
from stage import Stage, until  # first: it locks the network and the settings file
import asyncio
import unittest

import base
import stremio
from situation import Facts, message

READY = dict(screens=True, name="TV", stremio="on", vlc_open=True)


class Messages(unittest.TestCase):
    def test_every_row(self):
        for facts, title, button in (
            (dict(screens=False, stremio="closed"), "Add your Apple TV", "Find Apple TVs"),
            (dict(stremio="closed"), "Stremio is not running", "Open Stremio"),
            (dict(stremio="restart"), "Stremio has to restart once", "Restart Stremio"),
            (dict(stremio="starting"), "Opening Stremio…", ""),
            (dict(stremio="failed"), "That didn’t work", "Try again"),
            (dict(stremio="unsupported"), "This Stremio can’t be linked", "Try again"),
            (dict(stremio="cut"), "Stremio was closed", "Open Stremio"),
            (dict(stremio="reconnecting", state="playing"), "Reconnecting to Stremio…", ""),
            (dict(trouble="unreachable"), "Can’t reach TV", "Try again"),
            (dict(trouble="remote-off"), "Switch on Remote Playback in VLC", ""),
            (dict(trouble="reopening", state="loading"), "Opening VLC again…", ""),
            (dict(trouble="keeps-closing"), "VLC keeps closing", "Try again"),
            (dict(trouble="refused"), "This stream doesn’t work", "Try again"),
            (dict(trouble="failed", detail="too big"), "The video could not play", "Try again"),
            (dict(trouble="confirm", state="loading"), "Does TV ask to open VLC?", ""),
            (dict(why="tv"), "Stopped on the TV", "Continue"),
            (dict(other=True), "VLC is playing something else", "Close it"),
            (dict(closing=True, moving=True, state="loading"), "Closing the last video…", ""),
            (dict(changing="audio", state="loading"), "Switching language…", ""),
            (dict(changing="subtitles", state="loading"), "Changing subtitles…", ""),
            (dict(changing="audio", state="playing"), "Playing on TV", ""),
            (dict(moving=True, state="loading"), "Moving to TV…", ""),
            (dict(state="loading"), "Loading on TV", ""),
            (dict(state="playing"), "Playing on TV", ""),
            (dict(state="paused"), "Paused on the TV", ""),
            (dict(why="ended"), "The video ended", ""),
            (dict(why="app"), "Stopped", ""),
            (dict(name="", vlc_open=False), "Stremio plays on this PC", ""),
            (dict(vlc_open=False), "Ready", ""),
            (dict(), "Ready", ""),
        ):
            with self.subTest(title=title):
                m = message(Facts(**{**READY, **facts}))
                self.assertEqual((m["title"], m["button"]), (title, button))
                self.assertEqual(bool(m["button"]), bool(m["do"]))

    def test_the_highest_row_wins(self):
        self.assertEqual(message(Facts(**{**READY, "stremio": "closed", "trouble": "unreachable"}))["title"], "Stremio is not running")
        self.assertEqual(message(Facts(**{**READY, "why": "tv", "trouble": "keeps-closing"}))["title"], "VLC keeps closing")

    def test_a_cast_does_not_need_the_link(self):
        self.assertEqual(message(Facts(**{**READY, "stremio": "restart", "cast": True, "state": "playing"}))["title"], "Playing on TV")

    def test_a_phone_can_not_open_things_on_the_pc(self):
        for facts in (dict(screens=False), dict(stremio="closed"), dict(stremio="restart"), dict(trouble="unreachable"), dict(other=True)):
            m = message(Facts(**{**READY, **facts}), phone=True)
            self.assertEqual((m["button"], m["do"]), ("", ""))
        self.assertEqual(message(Facts(**{**READY, "stremio": "closed"}), phone=True)["title"], "Stremio is not running on the PC")
        self.assertEqual(message(Facts(**{**READY, "why": "tv"}), phone=True)["do"], "play")


class Real(unittest.IsolatedAsyncioTestCase):
    """The same messages, but made by what really happens."""

    async def playing(self):
        self.s = s = Stage()
        await s.start()
        self.addAsyncCleanup(s.stop)
        s.link_stremio()
        s.play_in_stremio(start=60_000)
        await s.plays(60_000)
        await s.knows_length()
        return s

    async def shows(self, title, seconds=12):
        await until(lambda: self.s.message["title"] == title, seconds, lambda: f"it should say {title!r}, but says {self.s.message}")

    def stremio_is(self, open):
        self.s.patch(stremio, "running", lambda: ["it"] if open else [])

    async def lose_stremio(self):
        """The connection to Stremio's page is gone."""
        s = self.s
        for job in s.jobs:
            job.cancel()
        s.jobs.append(asyncio.create_task(s.follower.run()))

    async def test_stopped_with_the_remote_and_continued(self):
        s = await self.playing()
        await s.vlc.press("menu")
        await self.shows("Stopped on the TV")
        self.assertNotIn("error", await s.press(s.message["do"]))
        await s.plays(64_000)
        await self.shows("Playing on TV")

    async def test_vlc_left_with_the_remote(self):
        s = await self.playing()
        await asyncio.sleep(1)
        s.player.vlc.sent.clear()  # long after the last command
        s.vlc.quit()
        await self.shows("Stopped on the TV", 15)
        self.assertFalse(s.vlc.open)  # it doesn't open again by itself

    async def test_paused_by_anyone(self):
        s = await self.playing()
        await s.settled()
        await s.vlc.press("pause")
        await self.shows("Paused on the TV")

    async def test_something_else_in_vlc(self):
        s = await self.playing()
        await s.stremio("stop", id=s.number)
        await until(lambda: s.vlc.url is None)
        s.vlc.LENGTH, s.vlc.url = 123_000, "other"
        s.vlc.move(True, 0)
        await self.shows("VLC is playing something else")
        self.assertIsNone(s.manager.status()["now"])
        await s.manage("fix", what=s.message["do"])
        await until(lambda: s.vlc.url is None)
        await self.shows("Ready")

    async def test_stremio_closed_during_a_video(self):
        s = await self.playing()
        self.stremio_is(open=False)
        await self.lose_stremio()
        await self.shows("Stremio was closed")
        await until(lambda: s.vlc.url is None)
        self.assertTrue(s.vlc.open)
        self.assertIsNone(s.manager.status()["now"])

    async def test_the_link_drops_and_never_comes_back(self):
        s = await self.playing()
        self.stremio_is(open=True)
        await self.lose_stremio()
        await self.shows("Reconnecting to Stremio…")
        await asyncio.sleep(5)
        self.assertTrue(s.vlc.playing)
        await self.shows("Stremio has to restart once", 10)
        await until(lambda: s.vlc.url is None)

    async def test_the_link_drops_and_comes_back(self):
        s = await self.playing()
        self.stremio_is(open=True)
        await self.lose_stremio()
        await self.shows("Reconnecting to Stremio…")
        s.jobs.pop().cancel()
        s.on_page = {"type": "load", "id": s.number, "url": s.film(), "start": 0}
        await s.follower.linked()
        self.assertTrue(s.follower.session)
        await self.shows("Playing on TV")
        s.on_page = None  # the page was loaded again
        await s.follower.linked()
        self.assertIsNone(s.follower.session)
        await until(lambda: s.vlc.url is None)

    async def test_the_tv_can_not_be_reached(self):
        self.s = s = Stage()
        await s.start()
        self.addAsyncCleanup(s.stop)
        s.link_stremio()
        s.vlc.quit()
        s.player.remote.reachable = False
        s.player.CONNECT = 0.5
        await s.manager.warm_up(s.player)
        await self.shows("Can’t reach TV")
        s.player.remote.reachable = True
        await s.manage("fix", what=s.message["do"])
        await self.shows("Ready")

    async def test_this_pc(self):
        s = await self.playing()
        await s.follower.choose("pc")
        await self.shows("Stremio plays on this PC")
        self.assertEqual(s.follower.target, "pc")


if __name__ == "__main__":
    unittest.main()
