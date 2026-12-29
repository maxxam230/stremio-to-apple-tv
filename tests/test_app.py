"""Checks the parts that must never go wrong: updates and keeping private links out of the log."""
import only_this_pc  # noqa: F401  first: it locks the network and the settings file
import asyncio
import hashlib
import ipaddress
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import aiohttp
from aiohttp import web

import logging
logging.disable(logging.CRITICAL)
import base  # noqa: E402
import controls  # noqa: E402
import main  # noqa: E402
import manager  # noqa: E402
import media  # noqa: E402
import player  # noqa: E402
import server  # noqa: E402
import update  # noqa: E402


def release(tag="v99.0.0", data=b"MZ new", **asset):
    return {"tag_name": tag, "body": "New things", "assets": [{
        "name": update.FILE, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
        "browser_download_url": f"{update.DOWNLOADS}{tag}/{update.FILE}", **asset}]}


class Release(unittest.TestCase):
    def test_newer(self):
        self.assertEqual(update.read_release(release())["version"], "99.0.0")

    def test_not_newer(self):
        for tag in (update.VERSION, "0.9.9", "nightly", "", "99.0", "99.0.0-beta"):
            self.assertIsNone(update.read_release(release("v" + tag)))
        self.assertGreater(update.number("1.10.0"), update.number("1.9.0"))

    def test_refused(self):
        for wrong in ({"digest": None}, {"digest": "md5:1"}, {"name": "other.exe"}, {"size": 0}, {"size": update.MAX_SIZE + 1},
                      {"browser_download_url": "https://github.com/someone/else/releases/download/v99.0.0/" + update.FILE}):
            self.assertIsNone(update.read_release(release(**wrong)), wrong)
        self.assertIsNone(update.read_release({**release(), "draft": True}))


class Files(unittest.IsolatedAsyncioTestCase):
    async def get(self, data, listed, trusted=True):
        async def send(_):
            return web.Response(body=data)
        app = web.Application()
        app.router.add_get("/f", send)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        found = {"link": f"http://127.0.0.1:{port}/f", "size": len(listed), "sha256": hashlib.sha256(listed).hexdigest()}
        try:
            async with aiohttp.ClientSession() as session:
                with mock.patch.object(update, "genuine_host", lambda url: trusted):
                    await update.download(session, found, self.new)
        finally:
            await runner.cleanup()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.main = Path(folder.name) / "Stremio to Apple TV.exe"
        self.main.write_bytes(b"old")
        _, self.previous, self.new = update.places(self.main)

    async def test_good_file(self):
        await self.get(b"MZ new" * 99999, b"MZ new" * 99999)
        self.assertEqual(update.swap(self.main), self.main)
        self.assertTrue(self.main.read_bytes().startswith(b"MZ new"))
        self.assertEqual(self.previous.read_bytes(), b"old")
        self.assertFalse(self.new.exists())

    async def test_bad_files(self):
        for data, trusted in ((b"MZ bad", True), (b"MZ", True), (b"MZ new and more", True), (b"MZ new", False)):
            with self.assertRaises(RuntimeError):
                await self.get(data, b"MZ new", trusted)
            self.assertFalse(self.new.exists())
            self.assertEqual(self.main.read_bytes(), b"old")

    def test_from_previous(self):
        self.previous.write_bytes(b"older")
        self.new.write_bytes(b"new")
        self.assertEqual(update.swap(self.previous), self.main)
        self.assertEqual((self.main.read_bytes(), self.previous.read_bytes()), (b"new", b"older"))

    def test_failed_swap_keeps_the_program(self):
        with self.assertRaises(OSError):
            update.swap(self.main)  # nothing was downloaded
        self.assertEqual(self.main.read_bytes(), b"old")


class LookForUpdates(unittest.IsolatedAsyncioTestCase):
    """With a stand-in for GitHub."""

    async def asyncSetUp(self):
        self.answer, self.asked = release(), 0

        async def latest(_request):
            self.asked += 1
            if isinstance(self.answer, int):
                return web.Response(status=self.answer)
            return web.json_response(self.answer)
        app = web.Application()
        app.router.add_get("/latest", latest)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        self.session = aiohttp.ClientSession()
        self.addAsyncCleanup(self.session.close)
        for change in (mock.patch.object(update, "LATEST", f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/latest"), mock.patch.object(update, "tls", lambda: False),
                       mock.patch.object(base, "CONFIG", {"tvs": []}), mock.patch.object(base, "save_config", lambda: None)):
            change.start()
            self.addCleanup(change.stop)
        self.playing, self.done = False, []
        self.updates = update.Updates(self.session, lambda: self.playing, self.stop_video, self.restart)

    async def stop_video(self):
        self.done.append("stop")
        self.playing = False

    async def restart(self, _program):
        self.done.append("restart")

    async def test_every_answer(self):
        for answer, text in ((release(), "Version 99.0.0 is ready"), (release("v0.0.1"), "You have the newest version"), (release(size=1, digest=""), "You have the newest version"),
                             (404, "You have the newest version"), (403, "Could not reach GitHub: it gets too many questions now, try again in an hour"), (500, "Could not reach GitHub: it has a problem")):
            self.answer = answer
            self.assertEqual(await self.updates.look(), {"text": text})

    async def test_no_answer(self):
        with mock.patch.object(update, "LATEST", "http://127.0.0.1:1/latest"):
            self.assertEqual(await self.updates.look(), {"text": "Could not reach GitHub: is there internet?"})

    async def test_a_failed_look_keeps_what_was_found(self):
        await self.updates.look()
        self.answer = 500
        await self.updates.look()
        self.assertEqual(self.updates.status()["update"]["version"], "99.0.0")

    async def test_when_it_looks_again(self):
        waits = []

        async def sleep(seconds):
            waits.append(seconds)
            if len(waits) == 5:
                self.answer = release()
            if len(waits) == 6:
                raise asyncio.CancelledError
        self.answer = 500
        with mock.patch.object(update, "sleep", sleep), self.assertRaises(asyncio.CancelledError):
            await self.updates.watch()
        self.assertEqual(waits, [60, 300, 900, 3600, 3600, 3600])

    async def test_an_ignored_one_is_still_found(self):
        await self.updates.look()
        await self.updates.ignore()
        self.assertTrue(self.updates.status()["update"]["ignored"])
        self.assertEqual(await self.updates.look(), {"text": "Version 99.0.0 is ready"})

    async def test_during_a_video(self):
        await self.updates.look()
        self.playing = True

        async def download(*_args):
            self.done.append("download")
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / update.FILE
            with mock.patch.object(update, "program", lambda: program), mock.patch.object(update, "download", download), mock.patch.object(update, "swap", lambda p: p):
                with self.assertRaisesRegex(RuntimeError, "Stop the video first"):
                    await self.updates.install()
                self.assertEqual(self.done, [])
                await self.updates.install(stop=True)
        self.assertEqual(self.done, ["stop", "download", "restart"])

    async def test_only_the_exe_can_update(self):
        await self.updates.look()
        with self.assertRaisesRegex(RuntimeError, "only the .exe"):
            await self.updates.install()
        self.assertIsNone(self.updates.status()["updating"])


class Hosts(unittest.TestCase):
    def test_hosts(self):
        from yarl import URL
        for link, good in (("https://github.com/a", True), ("https://release-assets.githubusercontent.com/a", True), ("http://github.com/a", False),
                           ("https://github.com.evil.example/a", False), ("https://evilgithubusercontent.com/a", False)):
            self.assertEqual(update.genuine_host(URL(link)), good, link)


class Log(unittest.TestCase):
    def test_links_stay_out(self):
        for text in ("404, message='Not Found', url='https://addon.example/realdebrid=SECRETKEY/x.mkv'", "http://127.0.0.1:11470/hlsv2/a?mediaURL=https%3A%2F%2Fa%2FSECRETKEY",
                     "cannot open /realdebrid=SECRETKEY/video/file.mkv", "magnet:?xt=urn:btih:SECRETKEY", "a.example/resolve/realdebrid/SECRETKEY/1"):
            base.log("test:", text)
            self.assertNotIn("SECRETKEY", base.RECENT[-1])
            self.assertIn("(link)", base.RECENT[-1])

    def test_other_text_stays(self):
        text = "TV: playing after 1.2s (converted by Stremio), 24/7 and/or 50%"
        self.assertEqual(base.without_links(text), text)


def mkv(*defaults):
    """The beginning of a video file with an audio track for each of these default flags."""
    def part(kind, data):
        return bytes.fromhex(kind) + (0x4000 | len(data)).to_bytes(2, "big") + data
    tracks = part("ae", part("83", b"\x01"))  # the picture
    for flag in defaults:
        tracks += part("ae", part("83", b"\x02") + (b"" if flag is None else part("88", bytes([flag]))))
    return part("1a45dfa3", b"\0" * 8) + part("18538067", part("1654ae6b", tracks) + part("1f43b675", b"\0" * 5000))


def mp4(tracks=2, front=True):
    """An .mp4 with a picture and some audio tracks, and its index at the front or at the end."""
    box = lambda kind, data: (8 + len(data)).to_bytes(4, "big") + kind + data
    trak = lambda kind: box(b"trak", box(b"tkhd", b"\0\0\0\1" + b"\0" * 80) + box(b"mdia", box(b"mdhd", b"\0" * 24) + box(b"hdlr", b"\0" * 8 + kind + b"\0" * 12)))
    parts = [box(b"moov", box(b"mvhd", b"\0" * 100) + trak(b"vide") + trak(b"soun") * tracks), box(b"mdat", b"\5" * 9000)]
    return box(b"ftyp", b"isom" * 4) + b"".join(parts if front else parts[::-1])


class Media(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.files, self.asked = {}, 0

        async def send(request):
            self.asked += 1
            data = self.files[request.path]
            out = web.StreamResponse(status=206 if "Range" in request.headers else 200)
            start, end = 0, len(data) - 1
            if out.status == 206:
                a, b = request.headers["Range"][6:].split("-")
                start, end = int(a), min(end, int(b or end))
                out.headers["Content-Range"] = f"bytes {start}-{end}/{len(data)}"
            out.headers["Content-Length"] = str(end - start + 1)
            await out.prepare(request)
            for i in range(start, end + 1, 20000):  # in pieces, like the internet
                await out.write(data[i:min(i + 20000, end + 1)])
                await asyncio.sleep(0)
            return out
        app = web.Application()
        app.router.add_get("/{file}", send)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.address = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
        self.session = aiohttp.ClientSession()

    async def asyncTearDown(self):
        await self.session.close()
        await self.runner.cleanup()

    async def test_subtitles_are_complete(self):
        text = "\n".join(f"{i}\n00:{i // 60:02}:{i % 60:02},000 --> 00:{i // 60:02}:{i % 60:02},900\nLine {i}\n" for i in range(1, 3000))
        self.files["/s.srt"] = text.encode()
        tv = player.Player(self.session, {"id": "x", "name": "TV", "identifier": "i", "address": "127.0.0.1"})
        await tv.links.subtitles(self.address + "/s.srt", 0)
        self.assertEqual(list(tv.links.shared.values())[-1], text.encode())

    async def test_audio_tracks(self):
        for defaults, other in (((None, None), False), ((0, 1), True), ((1, 0), False), ((0, 0), False), ((0, None), True), ((1,), False)):
            self.files["/v.mkv"] = data = mkv(*defaults)
            source = media.Source(self.session, self.address + "/v.mkv")
            self.assertEqual(await source.prefers_other_audio(), other, defaults)
            self.assertTrue(await source.only_audio(1))
            self.assertEqual(len(source.patches), len(defaults) - 1)
            self.assertTrue(all(data[p] == 2 for p in source.patches))
            self.assertFalse(await source.only_audio(9))
            source.close()

    async def test_audio_tracks_in_mp4(self):
        for front in (True, False):
            self.files["/v.mp4"] = data = mp4(3, front)
            source = media.Source(self.session, self.address + "/v.mp4")
            self.assertTrue(await source.only_audio(2))
            seen = bytearray(data)
            for place, value in source.patches.items():
                seen[place] = value
            self.assertEqual((seen.count(b"trak"), seen.count(b"free"), len(seen)), (2, 2, len(data)))
            self.assertFalse(await source.only_audio(4))
            source.close()

    async def test_works_again_after_forgetting(self):
        self.files["/v.mkv"] = data = mkv(1) + bytes(range(256)) * 9000
        source = media.Source(self.session, self.address + "/v.mkv")
        await source.open()
        self.assertEqual(await source.bytes(0, len(data)), data)
        source.close()
        self.assertLessEqual(len(source.blocks), media.START)  # only the beginning
        self.assertEqual(await source.bytes(1000, 700000), data[1000:701000])
        source.close()


class AtHome(unittest.IsolatedAsyncioTestCase):
    """The app's own pages, with an empty settings file."""

    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for change in (mock.patch.object(base, "CONFIG_FILE", Path(folder.name) / "c.json"), mock.patch.object(base, "CONFIG", {"tvs": []})):
            change.start()
            self.addCleanup(change.stop)
        self.session = aiohttp.ClientSession()
        self.manager = manager.Manager(self.session)
        self.runner = web.AppRunner(server.make_app(self.manager))
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        change = mock.patch.object(base, "PORT", port)
        change.start()
        self.addCleanup(change.stop)
        self.home = f"http://127.0.0.1:{port}"

    async def asyncTearDown(self):
        await self.session.close()
        await self.runner.cleanup()

    async def ask(self, path, body=None, **headers):
        async with self.session.request("GET" if body is None else "POST", self.home + path, json=body, headers=headers) as r:
            return r.status, await r.text()

    async def pair(self, agent="iPhone"):
        code = (await self.manager.phones.invite())["link"].rsplit("/", 1)[1]
        status, text = await self.ask(f"/phone/pair/{code}", {}, **{"User-Agent": agent})
        self.assertEqual(status, 200)
        return code, json.loads(text)["key"]


class Phone(AtHome):
    async def test_pairing(self):
        code, key = await self.pair()
        self.assertEqual((await self.ask(f"/phone/{key}/"))[0], 200)
        self.assertEqual((await self.ask(f"/phone/pair/{code}", {}))[0], 403)  # works once
        self.assertEqual((await self.ask("/phone/wrong/"))[0], 403)
        self.assertEqual((await self.ask("/phone/pair/wrong", {}))[0], 403)
        self.assertNotIn(key, base.CONFIG_FILE.read_text())
        _, second = await self.pair("Android")
        self.assertEqual([p["name"] for p in base.CONFIG["phones"]], ["iPhone", "Android phone"])
        await self.manager.phones.remove(base.CONFIG["phones"][0]["id"])
        self.assertEqual([(await self.ask(f"/phone/{k}/"))[0] for k in (key, second)], [403, 200])

    async def test_window_size(self):
        await self.manager.resize(1400, 90, False)
        await self.manager.resize(1920, 1040, True)
        self.assertEqual(base.CONFIG["window"], {"big": True, "width": 1400, "height": 560})

    async def test_code_expires(self):
        code = (await self.manager.phones.invite())["link"].rsplit("/", 1)[1]
        self.manager.phones.codes[code] = 0
        self.assertEqual((await self.ask(f"/phone/pair/{code}", {}))[0], 403)

    async def test_the_files_of_the_page(self):
        _, key = await self.pair()
        for at, page in (("/", "window"), (f"/phone/{key}/", "phone")):
            for name, kind in (("shared.css", "text/css"), (page + ".css", "text/css"), ("shared.js", "text/javascript"), (page + ".js", "text/javascript"), ("icons.js", "text/javascript")):
                async with self.session.get(self.home + at + name) as r:
                    self.assertEqual((r.status, r.content_type, r.headers["Cache-Control"]), (200, kind, "no-store"))
        self.assertEqual((await self.ask("/phone/unknown/phone.js"))[0], 403)

    async def test_only_what_a_phone_may_do(self):
        _, key = await self.pair()
        self.assertEqual((await self.ask(f"/phone/{key}/controls/do", {"do": "pause"}))[0], 409)  # allowed, but there is no TV
        for refused in ("update", "volume_up", "volume_down"):
            self.assertEqual((await self.ask(f"/phone/{key}/controls/do", {"do": refused}))[0], 403)
        self.assertEqual((await self.ask(f"/phone/{key}/target", {"id": "unknown"}))[0], 403)
        for path in ("manage", "status"):
            self.assertEqual((await self.ask(f"/phone/{key}/{path}", {}))[0], 404)

    async def test_only_from_home(self):
        _, key = await self.pair()
        self.assertEqual((await self.ask(f"/phone/{key}/", Host="evil.example"))[0], 403)
        network = ipaddress.ip_interface("192.0.2.1/24")
        inside = ipaddress.ip_interface("10.1.2.3/24")
        with mock.patch.object(base, "networks", lambda: [network, inside]):
            for address, good in (("10.1.2.9", True), ("10.1.3.9", False), ("8.8.8.8", False), ("192.168.1.2", False), ("x", False)):
                self.assertEqual(self.manager.phones.at_home(address), good, address)
        with mock.patch.object(self.manager.phones, "at_home", lambda address: False):
            self.assertEqual((await self.ask(f"/phone/{key}/"))[0], 403)
            self.assertEqual((await self.ask("/phone/ping"))[0], 403)

    async def test_no_links_on_the_phone(self):
        secret = "https://addon.example/SECRETKEY/manifest.json"
        full = self.manager.status()
        full["now"] = {"info": {"name": "Film", "poster": secret, "background": None, "next": {"thumbnail": secret}},
                       "choices": {"sub": secret, "delay": 0, "audio": [], "track": 1, "subs": [{"id": secret, "lang": "eng", "label": secret, "origin": secret}]}}
        seen = self.manager.phones.status(full)
        self.assertNotIn("SECRETKEY", json.dumps(seen))
        self.assertEqual(seen["now"]["choices"]["sub"], seen["now"]["choices"]["subs"][0]["id"])
        self.assertNotIn("log", seen)
        with mock.patch.object(self.manager.follower, "choices", lambda: full["now"]["choices"]):
            self.assertEqual(self.manager.phones.command({"do": "subs", "value": seen["now"]["choices"]["sub"]})["value"], secret)

    async def test_the_laptop_wins(self):
        _, key = await self.pair()

        async def no(*_args, **more):
            self.assertEqual(more["source"], "phone")
            raise controls.LaptopWins
        tv = player.Player(self.session, {"id": "x", "name": "TV", "identifier": "i", "address": "127.0.0.1"})
        self.manager.players.append(tv)
        with mock.patch.object(self.manager.controls, "do", no):
            async with self.session.post(f"{self.home}/phone/{key}/controls/do", json={"do": "pause"}) as r:
                said = await r.json()
        self.assertEqual((r.status, said["error"], said["time"]), (409, "The laptop is in control", 0))

    async def test_a_phone_does_not_keep_the_app_open(self):
        _, key = await self.pair()
        async with self.session.get(f"{self.home}/phone/{key}/window") as r:
            self.assertTrue((await r.content.readline()).startswith(b"data:"))
            self.assertEqual((self.manager.windows, self.manager.seen_window), (0, False))


class Config(unittest.TestCase):
    def test_save_and_damaged_file(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(base, "CONFIG_FILE", Path(folder) / "c.json"), mock.patch.object(base, "CONFIG", {"tvs": [1]}):
            base.save_config()
            self.assertEqual(base.load_config(), {"tvs": [1]})
            base.CONFIG_FILE.write_text('{"tvs": [')
            self.assertEqual(base.load_config(), {"tvs": []})
            self.assertEqual((Path(folder) / "c.damaged").read_text(), '{"tvs": [')


class Window(unittest.TestCase):
    page = "".join((Path(__file__).parent.parent / "app" / name).read_text("utf-8") for name in ("phone.html", "phone.css", "phone.js", "shared.css", "shared.js"))

    def test_the_line_lets_the_mouse_through_to_the_slider(self):
        self.assertRegex(self.page, r"\.track \{[^}]*pointer-events: none")

    def test_no_volume(self):
        self.assertNotRegex(self.page, r"(?i)volume|id=\"(up|down)\"|\.vol\b|ArrowUp")


class Port(unittest.TestCase):
    def test_other_program_on_the_port(self):
        import socket
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            other.settimeout(0.1)
            with mock.patch.object(base, "PORT", other.getsockname()[1]), mock.patch.object(main, "is_this_app", lambda port: False):
                port, says = main.choose_port()
                self.assertNotEqual(port, base.PORT)
                self.assertIsNone(says)
            with mock.patch.object(base, "PORT", other.getsockname()[1]), mock.patch.object(main, "is_this_app", lambda port: port == base.PORT):
                with mock.patch.object(main, "open_again", lambda port: {"show": "stremio"}):
                    self.assertEqual(main.choose_port(), (base.PORT, {"show": "stremio"}))
                with mock.patch.object(main, "open_again", lambda port: {}):  # an older version
                    self.assertEqual(main.choose_port(), (base.PORT, {}))


if __name__ == "__main__":
    unittest.main()
