"""Checks what happens after this PC was asleep, on a VLC that keeps its last video."""
from stage import FromStremio, OnStage, until  # first: it locks the network and the settings file
import asyncio
import time
import unittest
from unittest import mock

import desktop
import stremio
from test_switching import KeepsItsLast

PLACE = 60_000


class Asleep(FromStremio):
    async def asleep(self, paused=True, while_asleep=lambda vlc: None, start=PLACE):
        """A video on the TV, and then this PC sleeps for an hour."""
        change = mock.patch("stage.FakeVlc", KeepsItsLast)
        change.start()
        self.addCleanup(change.stop)
        s = await self.playing(start)
        await s.knows_length()
        await s.settled()
        if paused:
            await s.stremio("pause", value=True)
            await asyncio.sleep(0.5)
        s.vlc.log.clear()
        s.vlc.lose()  # so that the page doesn't hear what happens now
        while_asleep(s.vlc)
        s.sleeps()
        return s

    def went_on(self, s, opened=0):
        """It plays with a picture, and nothing was sent into a dead connection."""
        self.assertTrue(s.vlc.front and s.vlc.screen)
        self.assertEqual((s.vlc.count("openURL"), s.ended), (opened, 0))
        self.assertEqual([e for e in s.vlc.log if e[0] in ("into nothing", "no picture", "crash", "left VLC", "sent to the background")], [])

    async def test_paused_and_played_in_stremio(self):
        s = await self.asleep()
        await s.stremio("pause", value=False)  # right away, before anything noticed the sleep
        await s.plays(PLACE)
        self.went_on(s)

    async def test_paused_and_played_on_a_phone(self):
        s = await self.asleep()
        await asyncio.sleep(3)
        self.assertEqual((s.now["state"], s.vlc.count("launch")), ("paused", 0))
        await s.manager.controls.do("play", source="phone")
        await s.plays(PLACE)
        await asyncio.sleep(4)
        await s.plays(PLACE + 4000)
        self.went_on(s)

    async def test_the_tv_played_on(self):
        s = await self.asleep(paused=False)
        await asyncio.sleep(0.6)
        await s.plays(PLACE)
        self.assertEqual(s.vlc.count("launch"), 0)
        self.went_on(s)

    async def test_it_stood_still_while_playing(self):
        s = await self.asleep(paused=False, while_asleep=lambda vlc: vlc.move(False))
        await s.shows("paused")
        self.assertTrue(s.said["paused"])
        await asyncio.sleep(3)
        self.assertEqual((s.vlc.playing, s.vlc.count("launch")), (False, 0))
        await s.stremio("pause", value=False)
        await s.plays(PLACE)
        self.went_on(s)

    async def test_vlc_was_closed(self):
        for early in (True, False):
            with self.subTest(early=early):
                s = await self.asleep(while_asleep=lambda vlc: vlc.quit())
                if not early:
                    await until(lambda: s.message["title"] == "Stopped on the TV", 20)
                    self.assertEqual(s.vlc.count("launch"), 0)
                await s.stremio("pause", value=False)
                await until(lambda: s.vlc.count("openURL") == 1, 25)
                await s.plays(PLACE)
                self.went_on(s, 1)

    async def test_the_video_was_closed_on_the_tv(self):
        def close(vlc):
            vlc.url, vlc.playing = None, False
        s = await self.asleep(while_asleep=close)
        await asyncio.sleep(2)
        await s.stremio("pause", value=False)
        await until(lambda: s.vlc.count("openURL") == 1, 25)  # not that old sound without a picture
        await s.plays(PLACE)
        self.went_on(s, 1)

    async def test_the_network_needs_a_moment(self):
        s = await self.asleep(while_asleep=lambda vlc: setattr(vlc, "away", True))
        await s.stremio("pause", value=False)
        await asyncio.sleep(5)
        self.assertEqual((s.now["state"], s.vlc.playing), ("loading", False))
        s.vlc.away = False
        await s.plays(PLACE)
        self.went_on(s)

    async def test_skip_and_then_play(self):
        s = await self.asleep()
        await s.stremio("seek", to=200_000)
        await asyncio.sleep(2)
        self.assertFalse(s.vlc.playing)
        await s.stremio("pause", value=False)
        await s.plays(200_000)
        self.went_on(s)

    async def test_play_and_then_pause(self):
        s = await self.asleep()
        await s.stremio("pause", value=False)
        await s.stremio("pause", value=True)
        await asyncio.sleep(4)
        self.assertEqual((s.vlc.playing, s.now["state"]), (False, "paused"))

    async def test_pause_while_the_tv_played_on(self):
        s = await self.asleep(paused=False)
        await s.stremio("pause", value=True)
        await asyncio.sleep(4)
        self.assertEqual((s.vlc.playing, s.now["state"]), (False, "paused"))

    async def test_another_audio_track(self):
        s = await self.asleep()
        await s.stremio("audio", track=2)
        await until(lambda: s.vlc.count("openURL") == 1, 20)
        await s.stremio("pause", value=False)
        await s.plays(PLACE)
        self.went_on(s, 1)

    async def test_pause_while_vlc_opens(self):
        s = await self.asleep()
        await asyncio.sleep(2.5)
        slow = s.player.remote.open

        async def open(link):
            await asyncio.sleep(1.5)
            await slow(link)
        s.player.remote.open = open
        await s.stremio("pause", value=False)
        await asyncio.sleep(0.7)
        await s.stremio("pause", value=True)
        await asyncio.sleep(4)
        self.assertEqual((s.vlc.playing, s.now["state"]), (False, "paused"))
        await s.stremio("pause", value=False)
        await s.plays(PLACE)

    async def test_another_episode_when_vlc_was_closed(self):
        def restart(vlc):
            vlc.quit()
            vlc.open = True
        s = await self.asleep(while_asleep=restart)
        await s.stremio("stop", id=s.number)
        s.play_in_stremio("two")
        await until(lambda: s.vlc.count("openURL") == 1, 20)
        await s.plays(0)
        self.went_on(s, 1)

    async def test_leaving_the_player_opens_nothing(self):
        for wait in (0, 13):
            with self.subTest(wait=wait):
                s = await self.asleep(while_asleep=lambda vlc: vlc.quit())
                await asyncio.sleep(wait)
                await s.stremio("stop", id=s.number)
                await asyncio.sleep(14 - wait)
                self.assertEqual((s.vlc.count("launch"), s.vlc.count("button")), (0, 0))

    async def test_skip_while_the_tv_played_on(self):
        s = await self.asleep(paused=False)
        await s.stremio("seek", to=200_000)
        await s.plays(200_000)
        self.went_on(s)

    async def test_closed_on_the_tv_near_the_beginning(self):
        def close(vlc):
            vlc.url, vlc.playing = None, False
        s = await self.asleep(while_asleep=close, start=0)
        await asyncio.sleep(2)
        await s.stremio("pause", value=False)
        await until(lambda: s.vlc.count("openURL") == 1, 25)
        await s.plays()
        self.went_on(s, 1)

    async def test_this_pc_and_back(self):
        s = await self.asleep()
        await s.follower.choose("pc")
        self.assertIsNone(s.vlc.url)
        await s.follower.choose("tv")
        s.play_in_stremio("two")
        await until(lambda: s.vlc.count("openURL") == 1)
        await s.plays(0)
        self.went_on(s, 1)

    async def test_a_sleep_is_no_lost_link(self):
        s = await self.asleep()
        s.patch(stremio, "running", lambda: ["stremio"])
        s.follower.on, s.follower.dropped = False, time.monotonic() - 3600
        s.manager.looked -= 3600
        await s.follower.look()
        self.assertIsNotNone(s.follower.session)


class Forgotten(FromStremio):
    """Stremio's page still has a video, but the app doesn't."""

    async def forgotten(self):
        s = await self.playing(PLACE)
        await s.knows_length()
        await s.settled()
        await s.follower.let_go()
        await until(lambda: s.vlc.url is None)
        s.on_page = {"type": "load", "id": s.number, "url": s.film(), "start": 150_000, "audio": 2}
        s.vlc.log.clear()
        return s

    async def test_linked_again(self):
        s = await self.forgotten()
        await s.follower.linked()
        await until(lambda: s.said["id"] == s.number and s.said["paused"])
        await asyncio.sleep(2)
        self.assertEqual((s.vlc.log, s.said["time"], s.now["time"]), ([], 150_000, 150_000))
        self.assertEqual(s.message["do"], "play")
        await s.press("play")
        await s.plays(150_000)
        self.assertEqual((s.vlc.count("openURL"), s.follower.session.audio), (1, "0:2"))
        self.smooth(s)

    async def test_a_command_without_a_video(self):
        s = await self.forgotten()
        await s.stremio("pause", value=False)
        await s.plays(150_000)
        self.assertEqual(s.vlc.count("openURL"), 1)

    async def test_with_its_subtitles_and_audio_at_once(self):
        s = await self.forgotten()
        s.subs = {"id": "a", "url": f"{s.films}/s.srt", "delay": 0}
        await s.follower.linked()
        await s.press("play")
        await until(lambda: s.vlc.count("subtitles") == 1)
        await s.plays(150_000)
        await asyncio.sleep(3)
        self.assertEqual((s.vlc.count("open"), s.follower.session.audio), (1, "0:2"))

    async def test_nothing_on_the_page(self):
        s = await self.forgotten()
        s.on_page = None
        await s.follower.linked()
        await s.stremio("pause", value=False)
        await asyncio.sleep(1)
        self.assertEqual((s.follower.session, s.vlc.log), (None, []))

    async def test_not_on_this_pc(self):
        s = await self.forgotten()
        s.follower.chosen = "pc"
        await s.follower.linked()
        await asyncio.sleep(0.5)
        self.assertIsNone(s.follower.session)


class Awake(OnStage):
    """Windows doesn't put the PC to sleep while a video plays on a TV."""

    async def test_only_while_it_plays(self):
        s = await self.set()
        asked = []
        s.patch(desktop, "stay_awake", asked.append)
        s.link_stremio()
        await asyncio.sleep(1.2)
        self.assertEqual(asked, [])
        s.play_in_stremio()
        await s.plays()
        await until(lambda: asked == [True])
        await s.settled()
        await s.stremio("pause", value=True)
        await until(lambda: asked == [True, False])
        await s.stremio("pause", value=False)
        await until(lambda: asked == [True, False, True])
        await s.manager.release()
        await until(lambda: asked == [True, False, True, False])


if __name__ == "__main__":
    unittest.main()
