"""Checks the Status tab: what it says about each connection."""
from stage import OnStage, until  # first: it locks the network and the settings file
import asyncio
import time
import unittest
from types import SimpleNamespace as Some
from unittest import mock

import base
import connections
import media
from connections import BAD, BUSY, GOOD, OFF
from fake_phone import FakePhone


def said(row):
    return row["state"], row["text"]


class Words(unittest.TestCase):
    def tv(self, on=True, **more):
        vlc = Some(connected=more.pop("open", False), status=lambda: more.get("does", "idle"))
        remote = Some(paired=more.pop("paired", True), atv=more.pop("atv", None))
        return said(connections.of_tv(Some(**{"name": "TV", "trouble": "", "lost": 0, "vlc": vlc, "remote": remote, **more}), on))

    def test_a_tv(self):
        self.assertEqual(self.tv(on=False)[0], OFF)
        self.assertEqual(self.tv(trouble="unreachable")[0], BAD)
        self.assertEqual(self.tv(trouble="remote-off"), (BAD, "Remote Playback is off in VLC"))
        self.assertEqual(self.tv(lost=5)[0], BUSY)
        self.assertEqual(self.tv(open=True), (GOOD, "Connected, VLC is open"))
        self.assertEqual(self.tv(open=True, does="playing", paired=False), (GOOD, "Connected, playing. Not paired"))
        self.assertEqual(self.tv(atv=object()), (GOOD, "Connected, VLC is closed"))
        self.assertEqual(self.tv(), (OFF, "Not used now"))

    def test_stremio(self):
        for state, light in (("on", GOOD), ("starting", BUSY), ("closed", OFF), ("restart", BAD), ("something new", BAD)):
            self.assertEqual(connections.of_stremio(Some(state=state, panel=True))["state"], light)
        self.assertEqual(connections.of_stremio(Some(state="on", panel=False))["state"], BAD)

    def test_the_network(self):
        self.assertEqual(said(connections.of_network(True, "Wi-Fi")), (GOOD, "Connected over Wi-Fi"))
        self.assertEqual(connections.of_network(False, "cable")["state"], OFF)  # that is how it should be
        self.assertEqual(connections.of_network(True, "")["state"], BAD)

    def test_the_kind_of_network(self):
        for name, kind in (("Intel(R) Wi-Fi 6 AX201 160MHz", "Wi-Fi"), ("Realtek PCIe GbE Family Controller", "cable"), ("802.11ac Wireless LAN Card", "Wi-Fi")):
            with mock.patch.object(base, "adapters", lambda: [(name, None)]):
                self.assertEqual(base.network_kind(), kind)
        with mock.patch.object(base, "adapters", lambda: []):
            self.assertEqual(base.network_kind(), "")

    def test_the_internet(self):
        self.assertEqual(connections.of_internet(Some(reached=None, reached_at=""))["state"], OFF)
        self.assertEqual(said(connections.of_internet(Some(reached=True, reached_at="12:00"))), (GOOD, "GitHub answered at 12:00"))
        self.assertEqual(connections.of_internet(Some(reached=False, reached_at="12:00"))["state"], BAD)

    def video(self, at, loaded, **more):
        source = Some(size=1000, at=at * 1000, loaded=lambda: loaded, rate=lambda: 1_250_000)
        return connections.of_video(Some(**{"links": Some(source=source), "length": lambda: 1_000_000, "burned": False, "name": "TV", "state": lambda: "playing", **more}))

    def test_the_video(self):
        self.assertEqual(said(self.video(0.1, 0.2)), (GOOD, "10 Mbit/s to TV, loaded far enough ahead"))
        self.assertEqual(said(self.video(0.1, 0.105)), (BUSY, "10 Mbit/s to TV, only 5 seconds loaded ahead"))
        self.assertEqual(self.video(0.99, 1)["state"], GOOD)  # there is no more
        self.assertIsNone(self.video(0, 0, links=Some(source=None)))

    def test_ago(self):
        self.assertEqual([connections.ago(s) for s in (5, 600, 7200)], ["a minute ago", "10 minutes ago", "2 hours ago"])

    def test_the_speed(self):
        source = media.Source(None, "http://127.0.0.1/x")
        source.count(5_000_000)
        source.count(5_000_000)
        self.assertEqual(source.rate(), 1_000_000)
        with mock.patch.object(time, "monotonic", lambda now=time.monotonic(): now + 60):
            self.assertEqual(source.rate(), 0)


class Real(OnStage):
    def rows(self):
        return {r["name"]: r["state"] for r in self.s.manager.status()["connections"]}

    async def test_what_the_window_gets(self):
        self.s = s = await self.set()
        s.link_stremio()
        phone = await FakePhone(s).open()
        await asyncio.sleep(0.3)
        rows = self.rows()
        self.assertEqual(list(rows)[:3], ["Stremio", "Home network", "Internet"])
        self.assertEqual((rows["Stremio"], rows["iPhone"]), (GOOD, GOOD))
        s.play_in_stremio(start=60_000)
        await s.plays(60_000)
        await until(lambda: self.rows()["TV"] == GOOD and "The video" in self.rows())
        self.assertEqual(s.vlc.count("launch"), 1)  # looking opens nothing
        await phone.say(bye=True)
        for job in phone.jobs:
            job.cancel()
        self.assertEqual(self.rows()["iPhone"], OFF)

    async def test_only_for_the_window(self):
        self.s = s = await self.set()
        s.link_stremio()
        phone = await FakePhone(s).open()
        await until(lambda: phone.status and s.panel)
        self.assertNotIn("connections", phone.status)
        self.assertNotIn("connections", s.panel)


if __name__ == "__main__":
    unittest.main()
