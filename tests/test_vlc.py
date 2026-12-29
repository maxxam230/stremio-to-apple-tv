"""Checks what VLC says, and the buttons of the Apple TV's remote, on the stand-in for VLC."""
from stage import OnStage  # first: it locks the network and the settings file
import asyncio
import unittest

import appletv
from pyatv.const import PowerState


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
