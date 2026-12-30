"""Runs panel.js in a hidden Edge, in a page that is built like Stremio's. Without Edge these are skipped."""
from edge import EDGE, open_edge  # first: it locks the network and the settings file
import asyncio
import json
import os
import unittest
from pathlib import Path

import aiohttp
from aiohttp import web

from page import Page

# As in Stremio: a rule for every div, a bar with buttons at the end, and layers in the player
PAGE = """<!DOCTYPE html><style>* { margin: 0 } div { overflow: hidden; position: relative } nav { height: 88px } .nav-bar-layer-x { position: absolute; inset: 0 0 auto }
.player-container-x { height: 100vh } .video-layer-x { position: absolute; inset: 0 } .overlayHidden-x .nav-bar-layer-x { opacity: 0 } .button-container-x { position: absolute; right: 100px; top: 16px; width: 56px; height: 56px }</style>
<div id="app"></div><script>
window.said = []; window.tvSend = text => said.push(JSON.parse(text)); window.__tv = { beat: Date.now(), on: true }; setInterval(() => { if (!window.silent) __tv.beat = Date.now(); }, 100);
const go = () => { app.innerHTML = location.hash.startsWith('#/player')
  ? '<div class="player-container-x"><div class="layer-x video-layer-x"></div><nav class="nav-bar-layer-x"><div class="button-container-x"></div></nav></div>' : '<nav><div class="button-container-x"></div></nav>'; };
addEventListener('hashchange', go); go();
// The mouse, as in Stremio: moving in the player shows its bars for 3 seconds, and leaving it hides them at once
let timer; const bars = away => document.querySelector('.player-container-x')?.classList.toggle('overlayHidden-x', away);
const inside = e => e && e.closest && e.closest('.player-container-x');
document.addEventListener('mouseover', e => { if (inside(e.target)) { bars(false); clearTimeout(timer); timer = setTimeout(bars, 3000, true); } });
document.addEventListener('mousemove', e => { if (inside(e.target)) { bars(false); clearTimeout(timer); timer = setTimeout(bars, 3000, true); } });
document.addEventListener('mouseout', e => { if (inside(e.target) && !inside(e.relatedTarget)) { clearTimeout(timer); bars(true); } });</script>"""
MESSAGE = {"title": "Playing on TV", "text": "", "button": "", "do": "", "problem": False}
DATA = {"tvs": [{"id": "tv", "name": "TV"}], "target": "tv", "message": MESSAGE, "video": None, "again": False, "update": False}
VIDEO = {"name": "<img src=x onerror=said.push('hacked')>", "season": 1, "episode": 2, "episodeTitle": "<b>Two</b>", "background": "javascript:said.push('hacked')"}


@unittest.skipUnless(EDGE, "needs Edge")
class Panel(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = web.Application()
        app.router.add_get("/", self.page_text)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        at = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/"
        port = await open_edge(self, at)
        self.session = aiohttp.ClientSession()
        self.addAsyncCleanup(self.session.close)
        os.environ["STREMIO_PAGE"] = at
        self.addCleanup(os.environ.pop, "STREMIO_PAGE")
        self.page = Page(self.session)
        for _ in range(100):
            found = await self.page.find(port)
            if found:
                break
            await asyncio.sleep(0.1)
        ready = asyncio.Event()

        async def begin():
            ready.set()

        async def hear(_):
            pass
        job = asyncio.create_task(self.page.follow(found, begin, hear))
        self.addCleanup(job.cancel)
        await ready.wait()
        app_folder = Path(__file__).parent.parent / "app"
        async with asyncio.timeout(60):  # Edge on a slow PC takes its time, and our controls need the whole page
            while True:
                try:
                    if await self.js("!!window.__tv && document.readyState === 'complete'"):
                        break
                except RuntimeError:
                    pass  # it is just going to the page
                await asyncio.sleep(0.05)
        icons, panel = ((app_folder / name).read_text("utf-8") for name in ("icons.js", "panel.js"))
        await self.js(f"(() => {{ {icons}\n{panel} }})()")

    async def page_text(self, _request):
        return web.Response(text=PAGE, content_type="text/html")

    async def js(self, code):
        return await self.page.js(code, wait=True)

    async def show(self, **more):
        return await self.js(f"window.__panel.show({json.dumps({**DATA, **more})})")

    async def go(self, where):
        await self.js(f"location.hash = '#/{where}'")
        await asyncio.sleep(0.4)

    SWITCH = "document.getElementById('appletv-switch').shadowRoot"
    SCREEN = "document.getElementById('appletv-screen')"

    async def test_the_switch_is_on_every_page(self):
        self.assertTrue(await self.show())
        for where in ("", "detail/x", "player/x", "settings", ""):
            await self.go(where)
            place = await self.js(f"(() => {{ const r = {self.SWITCH}.querySelector('.switch').getBoundingClientRect(); return [r.right, r.top + r.height / 2, r.width > 40]; }})()")
            self.assertEqual(place, [await self.js("document.querySelector('.button-container-x').getBoundingClientRect().left") - 8, 44, True], where)

    async def test_the_menu_is_really_visible(self):
        await self.show()
        await self.js(f"{self.SWITCH}.querySelector('.switch').click()")
        self.assertTrue(await self.js(f"(() => {{ const root = {self.SWITCH}, r = root.querySelector('.menu').getBoundingClientRect(); return root.querySelector('.menu').contains(root.elementFromPoint(r.x + 40, r.bottom - 20)); }})()"))
        await self.js(f"[...{self.SWITCH}.querySelectorAll('.menu button')].find(b => b.textContent === 'This PC').click()")
        self.assertEqual(await self.js("said"), [{"type": "choose", "tv": "pc"}])

    async def test_the_screen_only_with_a_video_on_a_tv(self):
        await self.show()
        await self.go("player/x")
        self.assertFalse(await self.js(f"!!{self.SCREEN}"))
        await self.show(video=VIDEO)
        # Between the video and the bars of Stremio
        self.assertEqual(await self.js("[...document.querySelector('.player-container-x').children].map(e => e.id || e.className)"), ["layer-x video-layer-x", "appletv-screen", "nav-bar-layer-x", "appletv-switch"])
        await self.show()
        self.assertFalse(await self.js(f"!!{self.SCREEN}"))

    async def test_titles_are_text(self):
        await self.go("player/x")
        await self.show(video=VIDEO, tvs=[{"id": "tv", "name": VIDEO["name"]}], message={**MESSAGE, "title": VIDEO["name"]})
        await asyncio.sleep(0.3)
        self.assertEqual(await self.js(f"{self.SCREEN}.shadowRoot.querySelector('h1').textContent"), VIDEO["name"])
        self.assertEqual(await self.js(f"{self.SCREEN}.shadowRoot.querySelector('.episode').textContent"), "Season 1, episode 2: <b>Two</b>")
        self.assertEqual(await self.js(f"{self.SCREEN}.shadowRoot.querySelectorAll('h1 *, .live *, .episode *').length + {self.SWITCH}.querySelectorAll('b *').length"), 0)
        self.assertEqual(await self.js("said"), [])

    async def test_it_hides_with_the_bars_and_when_the_app_is_gone(self):
        await self.go("player/x")
        await self.show(video=VIDEO)
        await self.js("document.querySelector('.player-container-x').classList.add('overlayHidden-x')")
        await asyncio.sleep(0.3)
        self.assertEqual(await self.js("document.getElementById('appletv-switch').style.opacity"), "0")
        await self.js("window.silent = true; __tv.beat = Date.now() - 9000")
        await asyncio.sleep(0.3)
        self.assertEqual(await self.js(f"[document.getElementById('appletv-switch').style.display, !!{self.SCREEN}]"), ["none", False])

    async def mouse(self, x, y, kind="mouseMoved"):
        more = {} if kind == "mouseMoved" else {"button": "left", "clickCount": 1}
        await self.page.ask("Input.dispatchMouseEvent", type=kind, x=x, y=y, **more)

    async def test_it_stays_under_the_mouse(self):
        await self.go("player/x")
        await self.show(target="pc")
        x, y = await self.js(f"(() => {{ const r = {self.SWITCH}.querySelector('.switch').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
        await self.mouse(300, 400)
        await asyncio.sleep(0.4)
        shown = set()
        for n in range(20):
            await self.mouse(x + n % 4, y)
            await asyncio.sleep(0.05)
            shown.add(await self.js("document.getElementById('appletv-switch').style.opacity"))
        self.assertEqual(shown, {"1"})
        await self.mouse(x, y, "mousePressed")
        await self.mouse(x, y, "mouseReleased")
        self.assertFalse(await self.js(f"{self.SWITCH}.querySelector('.menu').hidden"))
        await self.go("")
        self.assertTrue(await self.js("document.getElementById('appletv-switch').parentNode === document.body"))

    async def test_a_phone_in_the_menu(self):
        await self.show(tvs=[{"id": "tv", "name": "TV", "kind": "tv"}, {"id": "p", "name": "iPhone", "kind": "phone"}], target="p")
        self.assertEqual(await self.js(f"{self.SWITCH}.querySelector('.switch b').textContent"), "iPhone")
        self.assertEqual(await self.js(f"[...{self.SWITCH}.querySelectorAll('[role=menuitemradio]')].map(b => b.querySelectorAll('svg').length)"), [0, 0, 1])
        await self.show(phones="ask")
        await self.js(f"{self.SWITCH}.querySelector('.switch').click(); [...{self.SWITCH}.querySelectorAll('.menu button')].find(b => b.textContent === 'Watch on a phone').click(); 1")
        self.assertEqual(await self.js("said.at(-1)"), {"type": "phones"})
        await self.show(phones="wait")
        self.assertIn("Open the page on your phone", await self.js(f"{self.SWITCH}.querySelector('.menu').textContent"))
        self.assertFalse(await self.js(f"{self.SWITCH}.querySelector('.menu').hidden"))

    async def test_a_problem(self):
        problem = {"title": "Can’t reach TV", "text": "Is it on?", "button": "Try again", "do": "retry", "problem": True}
        await self.show(message=problem)
        self.assertFalse(await self.js(f"{self.SWITCH}.querySelector('.dot').hidden"))
        await self.go("player/x")
        await self.show(message=problem, video=VIDEO)
        await self.js(f"{self.SCREEN}.shadowRoot.querySelector('.keys button').click()")
        self.assertEqual(await self.js("said"), [{"type": "fix", "do": "retry"}])

    async def test_something_wrong_never_throws(self):
        self.assertFalse(await self.js("window.__panel.show({tvs: null})"))
        self.assertTrue(await self.show())


if __name__ == "__main__":
    unittest.main()
