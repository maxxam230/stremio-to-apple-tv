"""The app stays off the home network until someone uses a TV or a phone. Who only watches on this PC never gets asked for it."""
import only_this_pc  # noqa: F401  first: it locks the network and the settings file
import asyncio
import unittest

import manager
from stage import OnStage, until


class HomeNetwork(OnStage):
    async def fresh(self):
        """The app as it just started, with VLC still open on the TV."""
        s = await self.set()
        m = manager.Manager(s.session)
        self.addCleanup(lambda: [job.cancel() for job in m.watchers.values()])
        self.joined, self.fails = [], False

        async def join():
            self.joined.append(len(s.vlc.log))
            if self.fails:
                raise OSError("no network")
        m.join_network = join
        m.follower.on = True

        async def js(_code, **_):
            return False
        m.follower.page.js = js
        return s, m

    async def test_not_for_watching_on_this_pc(self):
        s, m = await self.fresh()
        await m.follower.hear({"type": "load", "id": 1, "url": s.film(), "start": 0})
        await m.follower.choose("pc")
        await asyncio.sleep(2.5)
        self.assertEqual((self.joined, m.players[0].vlc.connected), ([], False))

    async def test_once_a_tv_is_picked(self):
        s, m = await self.fresh()
        before = len(s.vlc.log)
        await m.follower.choose("tv")
        await until(lambda: m.players[0].vlc.connected)
        await m.follower.choose("pc")
        await m.follower.choose("tv")
        self.assertEqual(self.joined, [before])  # once, and before anything went to the TV

    async def test_to_connect_a_phone(self):
        _, m = await self.fresh()
        await m.phones.invite()
        self.assertEqual(len(self.joined), 1)

    async def test_two_at_the_same_time(self):
        _, m = await self.fresh()
        await asyncio.gather(m.use_network(), m.use_network())
        self.assertEqual(len(self.joined), 1)

    async def test_it_can_be_tried_again(self):
        _, m = await self.fresh()
        self.fails = True
        with self.assertRaises(OSError):
            await m.follower.choose("tv")
        self.assertEqual(m.follower.target, "pc")
        self.fails = False
        await m.follower.choose("tv")
        self.assertEqual((len(self.joined), m.follower.target), (2, "tv"))


if __name__ == "__main__":
    unittest.main()
