"""Checks going from one video on the TV to another, on a VLC that keeps its last video, as the real one does."""
from stage import FromStremio, until  # first: it locks the network and the settings file
import asyncio
import unittest
from unittest import mock

import base
from fake_vlc import FakeVlc


class KeepsItsLast(FakeVlc):
    """After closing a video, "play" starts it again without a screen. And menu without a screen only puts VLC in the
    background: its sound and its connection go on."""
    last = None

    async def show(self, url):
        if not self.front:
            self.log.append(("sent to the background", None))
        self.last = url
        await super().show(url)

    async def press(self, button):
        if button == "menu" and self.open and not (self.url and self.screen):
            self.log += [("button", "menu"), ("left VLC", None)]
            self.front = False
        else:
            await super().press(button)

    async def hear(self, m):
        if m["type"] == "play" and not self.url and self.last:
            self.log.append(("old video again", None))
            self.url, self.screen = self.last, False
            self.move(True, 0)
            await self.push(type="play", currentTime=0)
        else:
            await super().hear(m)


class Switching(FromStremio):
    BAD = ("crash", "no picture", "old video again", "sent to the background", "left VLC")

    async def first(self, **vlc):
        change = mock.patch("stage.FakeVlc", KeepsItsLast)
        change.start()
        self.addCleanup(change.stop)
        s = await self.playing(60_000, **vlc)
        await s.knows_length()
        await s.settled()
        s.vlc.log.clear()
        return s

    def next(self, s):
        """Stremio says both in one breath: it always sends pause=false right after a new video."""
        s.number += 1
        s.jobs += [asyncio.create_task(s.stremio("load", id=s.number, url=s.film("two"), start=0)), asyncio.create_task(s.stremio("pause", value=False))]

    async def test_another_video_after_going_back(self):
        for wait in (0, 2, 5):
            with self.subTest(wait=wait):
                s = await self.first()
                await s.stremio("stop", id=s.number)
                await asyncio.sleep(wait)
                self.next(s)
                await until(lambda: s.vlc.count("openURL") == 1)
                await s.plays(0)
                self.assertTrue(s.vlc.front and s.vlc.screen)
                self.assertEqual([w for w, _ in s.vlc.log if w in self.BAD], [])
                self.assertEqual(s.vlc.count("button"), 1)

    async def test_back_on_the_remote_too(self):
        for takes, at in ((0, 1.6), (1, 1), (3, 0), (3, 1.6)):
            with self.subTest(takes=takes, at=at):
                s = await self.first(stop_takes=takes)
                await s.stremio("stop", id=s.number)
                await asyncio.sleep(at)
                await s.vlc.press("menu")
                await asyncio.sleep(6 - at)
                self.next(s)
                await until(lambda: s.vlc.count("openURL") == 1)
                await s.plays(0)
                self.assertTrue(s.vlc.front and s.vlc.screen)
                s.vlc.log.clear()  # here, two presses do leave VLC

    async def test_after_a_video_without_a_picture(self):
        s = await self.first()
        s.vlc.screen = False
        await s.stremio("stop", id=s.number)
        self.next(s)
        await until(lambda: s.vlc.count("openURL") == 1, 20)
        await s.plays(0)
        self.assertTrue(s.vlc.front and s.vlc.screen)
        s.vlc.log.clear()

    async def test_stop_and_start_again_without_a_picture(self):
        for button in ("stop", "reload"):
            with self.subTest(button=button):
                s = await self.first()
                s.vlc.screen = False
                await s.press(button)
                if button == "stop":
                    await until(lambda: s.vlc.url is None)
                    await asyncio.sleep(1)
                    self.assertEqual((s.vlc.url, s.vlc.playing), (None, False))
                else:
                    await until(lambda: s.vlc.count("openURL") == 1, 20)
                    await s.plays(60_000)
                    self.assertTrue(s.vlc.front and s.vlc.screen)
                s.vlc.log.clear()

    async def test_the_log_says_how_it_closed(self):
        for screen, says in ((True, "VLC closed the last video ("), (False, "only after it was told to end")):
            with self.subTest(screen=screen):
                s = await self.first()
                s.vlc.screen = screen
                base.RECENT.clear()
                await s.press("stop")
                await until(lambda: any("closed the last video" in line for line in base.RECENT))
                line = next(line for line in base.RECENT if "closed the last video" in line)
                self.assertIn(says, line)
                self.assertEqual("only after" in line, not screen)
                s.vlc.log.clear()

    async def test_the_log_says_whether_it_is_the_same_vlc(self):
        for quits, says in ((False, "it is the same VLC as before"), (True, "VLC was closed or crashed in between")):
            with self.subTest(quits=quits):
                s = await self.first()
                await s.press("pause")
                base.RECENT.clear()
                if quits:
                    s.vlc.quit()
                    s.vlc.open = True
                else:
                    await s.player.vlc.ws.close()
                await until(lambda: any(says in line for line in base.RECENT))
                self.assertEqual(sum("in between" in line or "the same VLC" in line for line in base.RECENT), 1)

    async def test_this_pc_and_back(self):
        s = await self.first()
        slow = s.player.remote.open

        async def open(link):
            await asyncio.sleep(1.5)
            await slow(link)
        s.player.remote.open = open
        await s.follower.choose("pc")
        await s.follower.choose("tv")
        self.next(s)
        await until(lambda: s.vlc.count("openURL") == 1)
        await s.plays(0)
        self.assertTrue(s.vlc.front)
        self.assertEqual([w for w, _ in s.vlc.log if w in self.BAD], [])

    async def test_the_length_is_never_that_of_the_last_video(self):
        s = await self.first()
        s.player.lengths[s.film()] = 8_700_000
        heard, js = set(), s.follower.page.js

        async def listen(code, *more, **how):
            answer = await js(code, *more, **how)
            if s.follower.session and s.follower.session.id == s.number and s.now:
                heard.add(s.now["duration"])  # the window and the phones too
            if ".state(" in code and s.said.get("id") == s.number:
                heard.add(s.said["duration"])
            return answer
        await s.stremio("stop", id=s.number)
        self.next(s)
        s.follower.page.js = listen
        await until(lambda: s.vlc.count("openURL") == 1)
        await s.plays(0)
        self.assertLessEqual(heard, {0, s.vlc.LENGTH})


if __name__ == "__main__":
    unittest.main()
