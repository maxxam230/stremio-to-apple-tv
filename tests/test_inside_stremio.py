"""The controls inside Stremio's page, and closing together with Stremio."""
from stage import FromStremio, OnStage, until  # first: it locks the network and the settings file
import asyncio
import json
import time
import unittest
from unittest import mock

import base
import console
import main
import stremio
import window
from follow import understood


class Panel(FromStremio):
    """What the page gets to see, and what its buttons may do."""

    async def open(self, **vlc):
        s = await self.set(**vlc)
        s.follower.chosen = "pc"
        s.windows = []
        s.manager.open_window = lambda: s.windows.append(1)
        s.link_stremio()
        await until(lambda: s.panel)
        return s

    async def test_what_it_shows(self):
        s = await self.playing()
        await until(lambda: s.panel.get("video") and s.panel["video"]["name"] and s.panel["message"]["title"] == "Playing on TV")
        self.assertEqual((s.panel["target"], s.panel["message"]["title"], s.panel["video"]["name"]), ("tv", "Playing on TV", "A film"))
        self.assertEqual(s.panel["tvs"], [{"id": "tv", "name": "TV", "kind": "tv"}])
        self.assertTrue(s.panel["again"])
        for secret in ("credentials", "log", "address", "identifier", str(s.films)):
            self.assertNotIn(secret, json.dumps(s.panel))

    async def test_no_video_on_this_pc(self):
        s = await self.open()
        self.assertEqual((s.panel["target"], s.panel["video"], s.panel["again"]), ("pc", None, False))

    async def test_picking_a_tv(self):
        s = await self.open()
        await s.stremio("choose", tv="tv")
        await until(lambda: s.vlc.count("launch") and s.panel["target"] == "tv")
        await s.stremio("choose", tv="pc")
        await until(lambda: ("button", "home") in s.vlc.log and s.panel["target"] == "pc")

    async def test_only_a_tv_that_exists(self):
        s = await self.open()
        await s.stremio("choose", tv="another")
        self.assertEqual(s.follower.target, "pc")
        self.assertEqual(s.vlc.count("launch"), 0)

    async def test_picking_the_same_tv_leaves_the_video(self):
        s = await self.playing()
        opened = s.vlc.count("open")
        await s.stremio("choose", tv="tv")
        self.assertTrue(s.vlc.playing)
        self.assertEqual(s.vlc.count("open"), opened)

    async def test_start_again(self):
        s = await self.playing(start=60_000)
        await s.settled()
        opened = s.vlc.count("open")
        await s.stremio("again")
        await until(lambda: s.vlc.count("open") == opened + 1 and s.vlc.playing)

    async def test_start_again_without_a_video(self):
        s = await self.open()
        await s.stremio("again")
        self.assertEqual(s.vlc.count("open"), 0)

    async def test_the_button_of_the_message(self):
        s = await self.playing()
        await s.settled()
        await s.vlc.press("menu")
        await until(lambda: s.message["do"] == "play")
        await s.stremio("fix", do="retry")  # of a message that is gone
        self.assertFalse(s.vlc.playing)
        await s.stremio("fix", do="play")
        await s.plays()

    async def test_the_settings(self):
        s = await self.open()
        await s.stremio("settings")
        self.assertEqual(s.windows, [1])

    async def test_a_button_that_searches_only_opens_the_window(self):
        s = await self.open()
        s.manager.players.clear()
        self.assertEqual(s.message["do"], "scan")
        await s.stremio("fix", do="scan")
        self.assertEqual(s.windows, [1])

    async def test_a_panel_that_fails_leaves_the_video_alone(self):
        s = await self.playing()
        s.placed = RuntimeError("its own fault")
        s.panel = None
        await s.stremio("skip", by=30_000)
        await until(lambda: s.vlc.now() > 29_000 and s.vlc.playing)

    async def test_a_panel_without_a_place(self):
        s = await self.set()
        s.placed = False
        s.link_stremio()
        s.follower.linked_at = time.monotonic() - 60
        await until(lambda: not s.follower.panel)
        self.assertEqual(s.manager.needs_window(), "panel")
        s.placed = True
        await until(lambda: s.follower.panel)

    def test_what_the_page_may_say(self):
        for good in ({"type": "choose", "tv": "x"}, {"type": "again"}, {"type": "fix", "do": "play"}, {"type": "settings"}, {"type": "window", "open": False}):
            self.assertTrue(understood(good), good)
        for bad in ({"type": "choose"}, {"type": "choose", "tv": 1}, {"type": "fix", "do": None}, {"type": "window", "open": "no"}, {"type": "pair"}, {"type": "launch"}, {"type": "log"}):
            self.assertFalse(understood(bad), bad)


class WhoDidIt(FromStremio):
    """When VLC closes, the log has to show what came before."""

    async def test_the_log_says_who_and_what(self):
        s = await self.playing()
        await s.settled()
        base.RECENT.clear()
        await s.manager.controls.do("skip", 30_000, source="phone", who="iPhone 2")
        await until(lambda: s.vlc.count("seekTo"))
        s.vlc.crash("test")
        await until(lambda: any("VLC was closed" in line for line in base.RECENT))
        text = "\n".join(base.RECENT)
        self.assertIn("skip from iPhone 2", text)
        self.assertRegex(text, r"VLC was closed \(\d+\.\ds after seekTo\)")

    async def test_the_log_says_who_picked_a_tv(self):
        s = await self.playing()
        await s.follower.choose("pc", "iPhone")
        self.assertIn("this PC picked on iPhone", "\n".join(base.RECENT))


class Closing(FromStremio):
    """Closing Stremio closes everything. A link that drops, and minimizing, don't."""

    async def linked(self, processes):
        s = await self.playing()
        s.follower.opened = True
        s.patch(stremio, "running", lambda: processes)
        s.patch(stremio, "updating", lambda: self.updating)
        return s

    updating = False

    async def test_stremio_closes(self):
        s = await self.linked([])
        s.follower.on = False
        await s.follower.look()
        await until(lambda: s.vlc.url is None)
        self.assertFalse(s.manager.finished())  # it may be back in a moment
        s.follower.away -= 6
        self.assertTrue(s.manager.finished())

    async def test_stremio_closes_right_after_it_opened(self):
        s = await self.linked([])
        s.follower.on, s.follower.launched = False, time.monotonic()
        await s.follower.look()
        s.follower.away -= 6
        self.assertTrue(s.manager.finished())

    async def test_our_window_closes_while_stremio_is_not_linked(self):
        for state, stops in (("restart", True), ("failed", True), ("on", False), ("unsupported", False)):
            with self.subTest(state=state):
                s = await self.linked(["stremio"])
                s.follower.on, s.follower.state = state == "on", state
                s.manager.windows, s.manager.seen_window = 1, True
                waiting = asyncio.create_task(main.until_closed(s.manager))
                await asyncio.sleep(0.7)
                s.manager.windows = 0
                done, _ = await asyncio.wait({waiting}, timeout=6.5)
                waiting.cancel()
                self.assertEqual(bool(done), stops)

    async def test_our_window_stays_away_while_it_closes(self):
        s = await self.linked([])
        s.follower.on = False
        await s.follower.look()
        for state in ("closed", "restart", "failed"):
            s.follower.state = state
            self.assertEqual(s.manager.needs_window(), "")

    async def test_our_window_waits_after_the_link_is_lost(self):
        s = await self.linked(["stremio"])  # it is closing, but still there for a moment
        s.follower.on, s.follower.state, s.follower.dropped = False, "restart", time.monotonic()
        self.assertEqual(s.manager.needs_window(), "")
        s.follower.dropped -= 7
        self.assertEqual(s.manager.needs_window(), "restart")

    async def test_only_the_link_drops(self):
        s = await self.linked(["stremio"])
        s.follower.on, s.follower.dropped = False, time.monotonic()
        await s.follower.look()
        self.assertFalse(s.follower.away)
        self.assertFalse(s.manager.finished())
        self.assertTrue(s.vlc.playing)

    async def test_stremio_updates_itself(self):
        s = await self.linked([])
        self.updating = True
        await s.stremio("window", open=False)
        s.follower.hidden -= 60
        s.follower.on = False
        for _ in range(3):
            await s.follower.look()
            self.assertFalse(s.manager.finished())
            s.follower.away -= 60
        self.updating = False
        self.assertTrue(s.manager.finished())  # it didn't come back

    async def test_the_window_hides_next_to_the_clock(self):
        s = await self.linked(["stremio"])
        await s.stremio("window", open=False)
        self.assertFalse(s.manager.finished())
        s.follower.hidden -= 3
        self.assertTrue(s.manager.finished())
        await s.stremio("window", open=True)
        self.assertFalse(s.manager.finished())

    async def test_restarting_it_ourselves(self):
        s = await self.linked([])
        s.follower.on = False
        with mock.patch.object(stremio, "installed", lambda: "x"), mock.patch.object(stremio, "restart", lambda exe, port: None):
            await s.follower.launch()
        await s.follower.look()
        self.assertFalse(s.follower.away)
        self.assertFalse(s.manager.finished())

    async def test_not_during_an_update(self):
        s = await self.linked([])
        s.follower.away = time.monotonic() - 60
        s.manager.updates.progress = 0.5
        self.assertFalse(s.manager.finished())


class Starting(OnStage):
    async def test_the_page_is_found_quickly(self):
        for launched, finds, looks in ((True, range(6, 99), range(1, 3)), (False, range(1, 3), range(1, 3))):
            with self.subTest(launched=launched):
                s = await self.set()
                s.follower.launched, done = time.monotonic() if launched else 0.0, []

                async def find(*_, **_more):
                    done.append("find")

                async def look():
                    done.append("look")
                s.patch(s.follower.page, "find", find)
                s.patch(s.follower, "look", look)
                job = asyncio.create_task(s.follower.run())
                await asyncio.sleep(1.3)
                job.cancel()
                self.assertIn(done.count("find"), finds)
                self.assertIn(done.count("look"), looks)


class FirstLook(OnStage):
    async def test_opening_stremio_ends_the_wait(self):
        """The app starts looking a moment before it opens Stremio. That may not cost a second."""
        s = await self.set()
        looks = []
        s.patch(s.follower.page, "find", mock.AsyncMock(side_effect=lambda *_, blank=False: looks.append(blank)))
        s.patch(stremio, "running", lambda: [])
        s.patch(stremio, "installed", lambda: "x")
        s.patch(stremio, "restart", lambda *_: None)
        job = asyncio.create_task(s.follower.run())
        await until(lambda: looks)
        await asyncio.sleep(0.1)
        await s.follower.launch()
        await asyncio.sleep(0.4)
        job.cancel()
        self.assertGreater(sum(map(bool, looks)), 3)


class AfterAnUpdate(OnStage):
    """Then a Stremio that is open closes and opens again. Otherwise it stays."""

    async def begins(self, updated):
        s = await self.set()
        f, self.restarts = s.follower, []
        f.opened, open_now = True, ["stremio"]

        def restart(_exe, port):
            open_now.clear()  # it closes first
            asyncio.run_coroutine_threadsafe(f.look(), loop).result(5)
            self.closed_by_us = not f.away and not s.manager.finished()
            self.restarts.append(port)
            open_now.append("stremio")
        loop = asyncio.get_running_loop()
        s.patch(stremio, "running", lambda: list(open_now))
        s.patch(stremio, "installed", lambda: "x")
        s.patch(stremio, "restart", restart)
        s.patch(stremio, "show", lambda: True)
        s.patch(f.page, "find", mock.AsyncMock(return_value="ws"))
        await f.begin(updated)
        return s

    async def test_it_opens_again(self):
        s = await self.begins(True)
        self.assertEqual(self.restarts, [base.CONFIG["stremio_port"]])
        self.assertTrue(self.closed_by_us)  # nobody closed Stremio, so the app doesn't stop
        await s.follower.look()
        self.assertEqual((s.follower.state, s.manager.finished()), ("starting", False))

    async def test_a_normal_start_leaves_it_open(self):
        await self.begins(False)
        self.assertEqual(self.restarts, [])


class OurWindow(OnStage):
    """When it opens by itself, and what a second start does."""

    async def test_reasons(self):
        s = await self.set()
        f = s.follower
        f.on, f.state = True, "on"
        self.assertEqual(s.manager.needs_window(), "")
        s.manager.updates.newer = {"version": "99.0.0", "notes": ""}
        self.assertEqual(s.manager.needs_window(), "update")
        s.manager.began -= 60  # later, a film may play on the PC
        self.assertEqual(s.manager.needs_window(), "")
        for state in ("restart", "failed", "unsupported", "missing"):
            f.on, f.state = False, state
            self.assertEqual(s.manager.needs_window(), state)
        s.manager.players.clear()
        self.assertEqual(s.manager.needs_window(), "tvs")

    async def test_stremio_is_not_there(self):
        s = await self.set()
        with mock.patch.object(stremio, "installed", lambda: None), mock.patch.object(stremio, "running", lambda: []):
            await s.follower.begin()
            await s.follower.look()
        self.assertEqual((s.follower.state, s.message["do"]), ("missing", "stremio"))

    def test_the_console_is_not_the_window(self):
        def shows(*titles):
            with mock.patch("desktop.bring_to_front", lambda right: any(right(t, 1) for t in titles)):
                return main.show_window()
        self.assertFalse(shows(console.TITLE))
        self.assertTrue(shows(console.TITLE, "Stremio to Apple TV"))

    async def test_opened_twice(self):
        s = await self.set()
        s.patch(s.manager.updates, "look", mock.AsyncMock())
        with mock.patch.object(stremio, "running", lambda: ["stremio"]):
            s.follower.on = True
            self.assertEqual(await s.manage("again"), {"closing": False, "show": "stremio"})
            s.follower.on = False
            self.assertEqual(await s.manage("again"), {"closing": False, "show": "window"})
        s.manager.closing = True
        self.assertEqual(await s.manage("again"), {"closing": True, "show": ""})

    async def test_the_window_shows_no_links(self):
        s = await self.set()
        self.assertNotIn("log", window.for_window(s.manager.status()))


if __name__ == "__main__":
    unittest.main()
