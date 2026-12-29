"""Checks what comes in: addresses, who asks, values and texts."""
import only_this_pc  # noqa: F401  first: it locks the network and the settings file
import asyncio
import json
import re
import unittest
from types import SimpleNamespace
from unittest import mock

import aiohttp

import appletv
import base
import controls
import manager
import page
from stage import OnStage
from test_app import AtHome


class WhoAsks(AtHome):
    """Every address of the app, asked with other headers."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.manager.players.append(manager.Player(self.session, {"id": "x", "name": "TV", "identifier": "i", "address": "192.0.2.7"}))

    async def test_the_cast_menu_only_by_an_address_of_this_pc(self):
        there = "/dlna/x/device.xml"
        self.assertEqual((await self.ask(there))[0], 200)
        with mock.patch.object(base, "own_addresses", lambda: {"127.0.0.1", "192.0.2.1"}):
            self.assertEqual((await self.ask(there, Host=f"192.0.2.1:{base.PORT}"))[0], 200)  # as in the SSDP answer
            for host in ("evil.example", f"evil.example:{base.PORT}", "192.0.2.1:1", "192.0.2.1", f"192.0.2.9:{base.PORT}"):
                self.assertEqual((await self.ask(there, Host=host))[0], 403, host)

    async def test_only_pages_of_the_app_itself(self):
        for path in ("/", "/status", "/window.js", "/shared.js", "/icon.png", "/dlna/x/device.xml"):
            for kind, status in (("same-origin", 200), ("none", 200), ("cross-site", 403), ("same-site", 403), ("else", 403)):
                async with self.session.get(self.home + path, headers={"Sec-Fetch-Site": kind}) as r:
                    self.assertEqual(r.status, status, (path, kind))
            async with self.session.get(self.home + path) as r:  # other programs don't say where they come from
                self.assertEqual(r.status, 200, path)
        async with self.session.get(self.home + "/window", headers={"Sec-Fetch-Site": "cross-site"}) as r:
            self.assertEqual((r.status, self.manager.seen_window), (403, False))
        self.assertEqual((await self.ask("/phone/ping", **{"Sec-Fetch-Site": "cross-site"}))[0], 200)
        self.assertEqual((await self.ask("/share/unknown/video.mkv", **{"Sec-Fetch-Site": "cross-site"}))[0], 404)

    async def test_wrong_values_from_a_phone(self):
        _, key = await self.pair()

        async def send(text):
            async with self.session.post(f"{self.home}/phone/{key}/controls/do", data=text, headers={"Content-Type": "application/json"}) as r:
                return r.status
        for body in ('{"do":"seek","to":NaN}', '{"do":"seek","to":Infinity}', '{"do":"seek","to":1e999}', '{"do":"skip","by":"x"}', '{"do":"skip"}', '{"do":"skip","by":true}',
                     '{"do":"seek","to":' + "9" * 400 + "}", '{"do":"delay","value":[]}', '{"do":"delay","value":-Infinity}', '{"do":"audio","value":{}}', '{"do":"audio","value":"x"}', '{"do":"subs","value":{}}',
                     '{"do":"subs","value":7}', '{"do":[]}', "[]", "3", "null", "{", '{"do":"pause","tv":[]}'):
            self.assertEqual(await send(body), 400, body)
        self.assertEqual(await send('{"do":"subs","value":"unknown"}'), 409)
        for body in ("[]", "{", '{"id":[]}'):
            async with self.session.post(f"{self.home}/phone/{key}/target", data=body) as r:
                self.assertEqual(r.status, 400, body)
        json.dumps(self.manager.status(), allow_nan=False)


class Values(OnStage):
    """Wrong values during a video. The window has to go on."""

    async def test_the_status_always_works(self):
        s = await self.set()
        s.link_stremio()
        s.play_in_stremio()
        await s.plays()
        nan, inf = float("nan"), float("inf")
        for command, value in (("seek", nan), ("skip", inf), ("skip", "x"), ("seek", None), ("delay", inf), ("subs", [])):
            with self.assertRaises(controls.BadValue):
                await s.manager.controls.do(command, value)
        for message in ({"type": "seek", "to": nan}, {"type": "skip", "by": inf}, {"type": "seek"}, {"type": "pause"}, {"type": "audio"}, {"type": "stop"}, {}, {"type": 3}, [], None,
                        {"type": "load", "id": 9, "url": 3, "start": 0}, {"type": "load", "id": 9, "url": s.film(), "start": nan}, {"type": "load", "id": [], "url": s.film(), "start": 0}):
            await s.follower.hear(message)
        for message in ({"type": "playing", "currentTime": nan, "media": {"duration": inf}}, {"type": "playing", "currentTime": inf, "media": {"duration": "long"}}, {"type": "playing", "media": 3}):
            s.player.vlc.receive(message)
        json.dumps(s.manager.status(), allow_nan=False)
        self.assertEqual(s.follower.session.id, s.number)
        self.assertTrue(s.vlc.playing)


class Addresses(unittest.IsolatedAsyncioTestCase):
    """A TV that is found at another address."""

    async def asyncSetUp(self):
        self.tv = {"id": "x", "name": "TV", "identifier": "i", "address": "192.0.2.7", "credentials": "secret"}
        self.saved = 0

        def save():
            self.saved += 1
        for change in (mock.patch.object(base, "CONFIG", {"tvs": [self.tv]}), mock.patch.object(base, "save_config", save)):
            change.start()
            self.addCleanup(change.stop)
        self.session = aiohttp.ClientSession()
        self.addAsyncCleanup(self.session.close)
        self.manager = manager.Manager(self.session)
        self.addCleanup(lambda: [job.cancel() for job in self.manager.watchers.values()])
        self.device = lambda address: SimpleNamespace(address=address, name="TV", identifier="i", all_identifiers=["i"], set_credentials=lambda *_: None)
        self.found, self.genuine, self.tried = [self.device("192.0.2.8")], False, []

        async def scan(_loop, hosts=None, **_more):
            return [d for d in self.found if not hosts or d.address in hosts]

        async def connect(device, *_args, **_more):
            self.tried.append(device.address)
            if not self.genuine or device.address == "192.0.2.66":
                raise RuntimeError("not the same TV")
            return SimpleNamespace(close=lambda: None, listener=None)
        for name, new in (("scan", scan), ("connect", connect)):
            change = mock.patch.object(appletv.pyatv, name, new)
            change.start()
            self.addCleanup(change.stop)

    async def test_only_after_the_connection_worked(self):
        await self.manager.refresh_addresses()
        self.assertEqual((self.tv["address"], self.tried), ("192.0.2.7", ["192.0.2.8"]))
        self.assertEqual(self.manager.players[0].remote.host, "192.0.2.7")
        self.genuine = True
        await self.manager.refresh_addresses()
        self.assertEqual((self.tv["address"], self.saved), ("192.0.2.8", 1))

    async def test_the_right_one_of_two(self):
        self.genuine = True
        self.found.insert(0, self.device("192.0.2.66"))
        await self.manager.players[0].remote.connect()
        self.assertEqual(self.tv["address"], "192.0.2.8")

    async def test_the_known_address_needs_nothing(self):
        self.found = [self.device("192.0.2.7")]
        await self.manager.refresh_addresses()
        self.assertEqual(self.tried, [])

    async def test_without_pairing(self):
        del self.tv["credentials"]
        await self.manager.refresh_addresses()
        self.assertEqual((self.tv["address"], self.tried), ("192.0.2.8", []))

    async def test_adding_a_paired_tv_again(self):
        self.manager.add(self.found[0])
        self.assertEqual(self.tv["address"], "192.0.2.7")
        self.manager.add(self.found[0], proven=True)
        self.assertEqual(self.tv["address"], "192.0.2.8")


class Texts(unittest.TestCase):
    """What may stay in the log."""

    def test_nothing_of_a_link_stays(self):
        for link in ("https://a.example/SECRET/it's SECRET/x", "https://a.example/one two SECRET", "https://a.example/<SECRET>/SECRET", 'https://a.example/"SECRET"/SECRET', "http://u:SECRET@a.example",
                     "a.example/SECRET", "a.example:8080/SECRET", "192.0.2.5:80/SECRET", "a.example?x=SECRET", "https%3A%2F%2Fa.example%2FSECRET", "magnet:?xt=SECRET", "stremio://a.example/SECRET",
                     "token=SECRET", "apikey=SECRET", "api_key=SECRET", "&key=SECRET&x=1", "Token = SECRET", '"token": "SECRET SECRET"', "access_token=SECRET", "password='SECRET SECRET'", "sig%3DSECRET",
                     "auth=SECRET", "Authorization: Bearer SECRET", "{'key': 'SECRET'}", "/path?token=SECRET", "RD-KEY=SECRET"):
            for text in (link, f"could not load {link}", f"could not load '{link}'", f"could not load ({link}) now"):
                self.assertNotIn("SECRET", base.without_links(text), text)

    def test_normal_lines_stay(self):
        for line in ("12:00:00 TV: opened VLC (0.4s)", "Keys: There is no Apple TV", "TV: sent the video to VLC", "version 1.2.2. You have the newest version", "TV: skipped to 00:01:30",
                     "TV: paired (tvOS 18.2)", "TV: added", "403 and/or 404", "Phones: iPhone connected", "monkey = banana", "Could not reach GitHub: is there internet?", "Living/dining room: ready",
                     "Stremio: other audio track: eng", "playing on TV (192.0.2.7)", "The key of the TV is wrong"):
            self.assertEqual(base.without_links(line), line)

    def test_errors_are_a_kind_and_a_host(self):
        info = SimpleNamespace(real_url=aiohttp.client.URL("https://a.example/SECRET"))
        refused = aiohttp.ClientResponseError(info, (), status=403, message="No")
        self.assertEqual(base.describe(refused), "ClientResponseError 403 from a.example")
        self.assertEqual(base.describe(aiohttp.InvalidURL("https://a.example/SECRET")), "InvalidURL")
        self.assertEqual(base.describe(RuntimeError("Nothing to play")), "Nothing to play")
        self.assertEqual(base.describe(asyncio.TimeoutError()), "TimeoutError")
        self.assertNotIn("SECRET", base.describe(PermissionError(13, "Permission denied", r"C:\SECRET\x")))


class StremiosPage(unittest.IsolatedAsyncioTestCase):
    """Which page behind the debugging port is Stremio's."""

    async def find(self, url, socket="ws://127.0.0.1:5000/devtools/page/1"):
        class Answer:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                pass

            async def json(self, **_):
                return [{"type": "page", "url": url, "webSocketDebuggerUrl": socket}]
        return await page.Page(SimpleNamespace(get=lambda *_a, **_k: Answer())).find(5000)

    async def test_hosts(self):
        for url in ("https://web.stremio.com/#/", "https://app.strem.io/shell-v4.4/", "https://stremio.com/", "https://strem.io/x"):
            self.assertIsNotNone(await self.find(url), url)
        for url in ("http://web.stremio.com/", "https://evilstremio.com/", "https://stremio.com.evil.example/", "https://evil.example/https://stremio.com/", "https://stremio.com@evil.example/",
                    "https://xstrem.io/", "", None, "https://[bad", "https://web.stremio.com:444/"):
            self.assertIsNone(await self.find(url), url)

    async def test_only_this_pc_and_our_port(self):
        for socket in ("ws://evil.example:5000/x", "ws://127.0.0.1:5001/x", "wss://127.0.0.1:5000/x", "ws://localhost:5000/x", None):
            self.assertIsNone(await self.find("https://web.stremio.com/", socket), socket)


if __name__ == "__main__":
    unittest.main()
