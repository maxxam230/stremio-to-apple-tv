"""Checks getting into Stremio's page while it is still blank, in a hidden Edge. Without Edge these are skipped."""
from edge import EDGE, open_edge  # first: it locks the network and the settings file
import asyncio
import os
import re
import unittest

import aiohttp
from aiohttp import web

import page
from page import Page

# What Stremio's window gives its page, and whether something of ours was there before the page itself
PAGE = "<!DOCTYPE html><script>window.early = !!window.__tv; window.loads = (Number(sessionStorage.loads) || 0) + 1; sessionStorage.loads = loads;</script><p>Hello</p>"
SHELL = "window.chrome = window.chrome || {}; Object.defineProperty(window.chrome, 'webview', { configurable: true, value: { postMessage() {}, addEventListener() {}, removeEventListener() {} } });"


@unittest.skipUnless(EDGE, "needs Edge")
class Blank(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        async def text(_request):
            return web.Response(text=PAGE, content_type="text/html")
        app = web.Application()
        app.router.add_get("/{name}", text)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        self.at = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/"
        os.environ["STREMIO_PAGE"] = re.escape(self.at + "stremio")
        self.addCleanup(os.environ.pop, "STREMIO_PAGE")
        self.session = aiohttp.ClientSession()
        self.addAsyncCleanup(self.session.close)
        self.port = await open_edge(self, "about:blank")
        self.page, self.heard = Page(self.session), []

    async def follow(self, begin):
        """Connect to the blank page, and do this."""
        self.assertIsNone(await self.page.find(self.port))
        async with asyncio.timeout(60):  # Edge on a slow PC can take longer than the 2 seconds that find gives it
            while not (found := await self.page.find(self.port, blank=True)):
                await asyncio.sleep(0.1)
        done = asyncio.get_running_loop().create_future()

        async def run():
            try:
                await self.page.ask("Page.enable")
                await self.page.ask("Page.addScriptToEvaluateOnNewDocument", source=SHELL)
                done.set_result(await begin())
            except Exception as e:
                done.set_exception(e)

        async def hear(m):
            self.heard.append(m)
        job = asyncio.create_task(self.page.follow(found, run, hear))
        self.addCleanup(job.cancel)
        return await asyncio.wait_for(done, 20)

    async def go(self, name):
        await asyncio.sleep(0.3)
        await self.page.ask("Page.navigate", url=self.at + name)

    async def test_in_time(self):
        async def begin():
            going = asyncio.create_task(self.go("stremio"))
            works = await self.page.inject()
            await going
            return works, await self.page.js("[early, loads]"), self.page.again
        self.assertEqual(await self.follow(begin), (True, [True, 1], False))

    async def test_too_late(self):
        async def begin():
            await self.go("stremio")
            await asyncio.sleep(0.5)
            return await self.page.inject(), await self.page.js("[early, loads]"), self.page.again
        self.assertEqual(await self.follow(begin), (True, [True, 2], True))

    async def test_nothing_on_another_page(self):
        self.page.BLANK = 1.5

        async def begin():
            going = asyncio.create_task(self.go("other"))
            with self.assertRaises(RuntimeError):
                await self.page.inject()
            await going
            await self.page.js("window.tvSend('{\"type\": \"settings\"}')")
            return await self.page.js("[loads, typeof window.__tv, typeof window.__panel]")
        self.assertEqual(await self.follow(begin), [1, "undefined", "undefined"])
        self.assertEqual(self.heard, [])

    async def test_the_page_and_python_agree(self):
        """The scripts look at the address themselves, with the same rule as is_stremio."""
        os.environ.pop("STREMIO_PAGE")
        self.addCleanup(os.environ.__setitem__, "STREMIO_PAGE", "x")

        async def begin():
            for url in ("https://web.stremio.com/#/?a=b", "https://app.strem.io/x", "https://stremio.com:443/", "https://stremio.com.evil.example/", "https://evilstremio.com/",
                        "http://web.stremio.com/", "https://web.stremio.com:8443/", "https://evil.example/https://web.stremio.com/", "https://web.stremio.com@evil.example/", "about:blank"):
                here = await self.page.js(f"(location => {page.is_here()})(new URL({url!r}))")
                self.assertEqual(here, page.is_stremio(url), url)
            return True
        self.assertTrue(await self.follow(begin))


if __name__ == "__main__":
    unittest.main()
