"""Checks the parts that must never go wrong: updates and keeping private links out of the log."""
import asyncio
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import aiohttp
from aiohttp import web

sys.path.insert(0, str(Path(__file__).parent.parent))
import logging
logging.disable(logging.CRITICAL)
import helper  # noqa: E402
import media  # noqa: E402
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
            helper.log("test:", text)
            self.assertNotIn("SECRETKEY", helper.RECENT[-1])
            self.assertIn("(link)", helper.RECENT[-1])

    def test_other_text_stays(self):
        text = "TV: playing after 1.2s (converted by Stremio), 24/7 and/or 50%"
        self.assertEqual(helper.without_links(text), text)


def mkv(*defaults):
    """The beginning of a video file with an audio track for each of these default flags."""
    def part(kind, data):
        return bytes.fromhex(kind) + (0x4000 | len(data)).to_bytes(2, "big") + data
    tracks = part("ae", part("83", b"\x01"))  # the picture
    for flag in defaults:
        tracks += part("ae", part("83", b"\x02") + (b"" if flag is None else part("88", bytes([flag]))))
    return part("1a45dfa3", b"\0" * 8) + part("18538067", part("1654ae6b", tracks) + part("1f43b675", b"\0" * 5000))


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
        player = helper.Player(self.session, {"id": "x", "name": "TV", "identifier": "i", "address": "127.0.0.1"})
        await player.subtitles(self.address + "/s.srt", 0)
        self.assertEqual(list(player.shared.values())[-1], text.encode())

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

    async def test_works_again_after_forgetting(self):
        self.files["/v.mkv"] = data = mkv(1) + bytes(range(256)) * 9000
        source = media.Source(self.session, self.address + "/v.mkv")
        await source.open()
        self.assertEqual(await source.bytes(0, len(data)), data)
        source.close()
        self.assertFalse(source.blocks)
        self.assertEqual(await source.bytes(1000, 700000), data[1000:701000])
        source.close()


class Config(unittest.TestCase):
    def test_save_and_damaged_file(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(helper, "CONFIG_FILE", Path(folder) / "c.json"), mock.patch.object(helper, "CONFIG", {"tvs": [1]}):
            helper.save_config()
            self.assertEqual(helper.load_config(), {"tvs": [1]})
            helper.CONFIG_FILE.write_text('{"tvs": [')
            self.assertEqual(helper.load_config(), {"tvs": []})
            self.assertEqual((Path(folder) / "c.damaged").read_text(), '{"tvs": [')


class Port(unittest.TestCase):
    def test_other_program_on_the_port(self):
        import socket
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            other.settimeout(0.1)
            with mock.patch.object(helper, "PORT", other.getsockname()[1]), mock.patch.object(helper, "is_this_app", lambda port: False):
                port, already_open = helper.choose_port()
                self.assertNotEqual(port, helper.PORT)
                self.assertFalse(already_open)
            with mock.patch.object(helper, "PORT", other.getsockname()[1]), mock.patch.object(helper, "is_this_app", lambda port: port == helper.PORT):
                self.assertEqual(helper.choose_port(), (helper.PORT, True))


if __name__ == "__main__":
    unittest.main()
