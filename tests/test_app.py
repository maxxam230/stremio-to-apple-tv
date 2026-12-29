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
import helper  # noqa: E402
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


if __name__ == "__main__":
    unittest.main()
