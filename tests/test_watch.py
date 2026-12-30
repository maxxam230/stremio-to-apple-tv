"""Runs the page of a phone in a hidden Edge, with a film element that only pretends. Without Edge these are skipped."""
from stage import OnStage, until  # first: it locks the network and the settings file
import asyncio
import os
import unittest

import base
from edge import EDGE, open_edge
from page import Page

# An element that does what a phone's does: it knows its length a moment after it got a film, and can want a tap first
PRETEND = """
window.did = []; window.wantsTap = false;
const V = HTMLVideoElement.prototype, say = (v, kind) => setTimeout(() => v.dispatchEvent(new Event(kind)));
const own = (name, get, set) => Object.defineProperty(V, name, { configurable: true, get, set });
own('src', function () { return this._src || ''; }, function (x) { this._src = x; did.push('src ' + x.split('/')[1]);
  this._at = 0; this._ready = 0; this._paused = true; setTimeout(() => { this._ready = 4; say(this, 'loadedmetadata'); }, 100); });
own('currentTime', function () { return this._at || 0; }, function (x) { this._at = x; did.push('to ' + x); say(this, 'seeked'); });
own('paused', function () { return this._paused !== false; });
own('readyState', function () { return this._ready || 0; });
own('videoWidth', function () { return window.dark ? 0 : 1920; });
own('ended', function () { return !!this._ended; });
own('seeking', () => false);
V.load = function () {};
V.canPlayType = type => /avc1|mp4a|hvc1/.test(type) ? 'probably' : '';
V.play = function () { did.push('play'); if (window.wantsTap) return Promise.reject(new DOMException('no', 'NotAllowedError'));
  if (this.paused) { this._paused = false; say(this, 'play'); say(this, 'playing'); } return Promise.resolve(); };
V.pause = function () { if (!this.paused) { this._paused = true; did.push('pause'); say(this, 'pause'); } };
"""


@unittest.skipUnless(EDGE, "needs Edge")
class Watch(OnStage):
    async def open(self):
        self.s = s = await self.set()
        s.follower.chosen = "pc"
        s.link_stremio()
        code = (await s.manager.phones.invite())["link"].rsplit("/", 1)[1]
        home = f"http://127.0.0.1:{base.PORT}/phone/"
        async with s.session.post(f"{home}pair/{code}", headers={"User-Agent": "iPhone"}) as r:
            key = (await r.json())["key"]
        os.environ["STREMIO_PAGE"] = "about:blank"
        self.addCleanup(os.environ.pop, "STREMIO_PAGE")
        port = await open_edge(self, "about:blank")
        self.page = Page(s.session)
        found = None
        while not found:
            await asyncio.sleep(0.1)
            found = await self.page.find(port)
        ready = asyncio.Event()

        async def begin():
            ready.set()

        async def hear(_):
            pass
        job = asyncio.create_task(self.page.follow(found, begin, hear))
        self.addCleanup(job.cancel)
        await ready.wait()
        await self.page.ask("Page.enable")
        await self.page.ask("Page.addScriptToEvaluateOnNewDocument", source=PRETEND)
        await self.page.ask("Page.navigate", 60, url=f"{home}{key}/")  # the first Edge on a slow PC takes its time
        self.phone = s.manager.phones.screens[0]
        await until(lambda: self.phone.here, 60)
        await self.sees("s.message")
        return s

    async def js(self, code):
        return await self.page.js(code, wait=True)

    async def sees(self, what):
        for _ in range(100):
            try:
                if await self.js("typeof watch !== 'undefined' && !!document.getElementById('big').textContent && document.getElementById('big').textContent !== 'Starting…'" if what == "s.message" else what):
                    return
            except RuntimeError:
                pass
            await asyncio.sleep(0.05)
        raise AssertionError(f"not seen: {what}, but {await self.js('did')}")

    async def plays(self, start=60_000):
        s = await self.open()
        await s.follower.choose(self.phone.id)
        s.play_in_stremio(start=start)
        await until(lambda: self.phone.state() == "playing")
        return s

    async def test_a_film_begins_at_its_place(self):
        await self.plays()
        did = await self.js("did")
        self.assertEqual([len([d for d in did if d.startswith("src")]), "to 60" in did, "play" in did], [1, True, True])
        self.assertAlmostEqual(self.phone.place(), 60_000, delta=3000)
        self.assertEqual(self.phone.can, {"hevc"})

    async def test_the_same_element_for_the_next_episode(self):
        s = await self.plays()
        await self.js("window.first = document.querySelector('video'); 1")
        s.play_in_stremio("two")
        await self.sees("did.filter(d => d.startsWith('src')).length === 2 && !document.querySelector('video').paused")
        self.assertTrue(await self.js("window.first === document.querySelector('video') && document.querySelectorAll('video').length === 1"))

    async def test_a_tap(self):
        s = await self.open()
        await self.js("window.wantsTap = true")
        await s.follower.choose(self.phone.id)
        s.play_in_stremio()
        await until(lambda: self.phone.trouble == "tap")
        await self.sees("!document.getElementById('tap').hidden")
        await self.js("window.wantsTap = false; document.getElementById('tap').click(); 1")
        await until(lambda: self.phone.state() == "playing" and not self.phone.trouble)
        await self.sees("document.getElementById('tap').hidden")

    async def test_paused_in_the_phones_own_player(self):
        s = await self.plays()
        await self.js("document.querySelector('video').pause(); 1")
        await until(lambda: self.phone.paused and s.said.get("paused"))
        await self.js("document.querySelector('video').play(); 1")
        await until(lambda: not self.phone.paused and self.phone.state() == "playing")

    async def test_the_laptop_goes_first(self):
        s = await self.plays()
        await s.press("play")
        await self.js("document.querySelector('video').pause(); 1")
        await asyncio.sleep(1)
        self.assertFalse(self.phone.paused)
        await until(lambda: self.phone.state() == "playing")  # it goes on by itself

    async def test_pause_and_skip_from_stremio(self):
        s = await self.plays()
        await s.stremio("seek", to=300_000)
        await self.sees("did.includes('to 300')")
        await s.stremio("pause", value=True)
        await self.sees("document.querySelector('video').paused")
        await asyncio.sleep(1)
        self.assertTrue(self.phone.paused)
        self.assertEqual((await self.js("did")).count("pause"), 1)

    async def test_two_taps_skip_ten_seconds(self):
        await self.plays()
        await self.js("""(() => { const f = document.getElementById('film'), r = f.getBoundingClientRect();
          for (let n = 0; n < 2; n++) f.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: r.right - 20, clientY: r.top + 50 })); })(); 1""")
        await self.sees("did.some(d => /^to 7\\d/.test(d))")

    async def test_sound_without_a_picture(self):
        s = await self.open()
        await self.js("window.dark = true")
        await s.follower.choose(self.phone.id)
        s.play_in_stremio()
        await until(lambda: self.phone.simple, 15)  # it gets another kind
        await self.js("window.dark = false")
        await until(lambda: self.phone.state() == "playing")

    async def an_iphone(self, refuses="false"):
        """Only the film can go full screen there, and the phone may refuse that."""
        await self.js("""(() => { const v = document.querySelector('video'); window.asked = 0; window.mode = 'inline';
          window.refuses = """ + refuses + """;
          Object.defineProperty(document, 'fullscreenEnabled', { value: false });
          Object.defineProperty(v, 'webkitPresentationMode', { get: () => mode });
          v.webkitSetPresentationMode = m => { mode = m; v.dispatchEvent(new Event('webkitbeginfullscreen')); };
          v.webkitEnterFullscreen = () => { asked++; if (refuses || v.readyState === 0) throw new DOMException('no', 'InvalidStateError');
            v.webkitSetPresentationMode('fullscreen'); };
          v.webkitExitFullscreen = () => { mode = 'inline'; }; })(); 1""")

    FULL = "document.querySelector('.app').classList.contains('full')"
    PRESS = "document.getElementById('full').click(); 1"

    async def test_full_screen_on_an_iphone(self):
        s = await self.plays()
        await self.an_iphone()
        await self.js(self.PRESS)
        self.assertEqual(await self.js(f"[mode, {self.FULL}]"), ["fullscreen", False])
        await self.js("mode = 'inline'; 1")  # someone closed it with Apple's own button
        s.play_in_stremio("two")
        await self.sees("did.filter(d => d.startsWith('src')).length === 2 && !document.querySelector('video').paused")
        await self.js(self.PRESS)
        await self.sees("mode === 'fullscreen'")  # at once, or when the film is there
        await self.js("mode = 'picture-in-picture'; 1")  # that is no full screen
        await self.js(self.PRESS)
        self.assertEqual(await self.js("mode"), "fullscreen")

    async def test_an_iphone_that_refuses_full_screen(self):
        await self.plays()
        await self.an_iphone("true")
        await self.js(self.PRESS)
        self.assertEqual(await self.js(f"[asked, {self.FULL}]"), [1, True])
        self.assertEqual(await self.js("(r => [r.top, r.height === innerHeight])(document.getElementById('film').getBoundingClientRect())"), [0, True])
        await self.js(self.PRESS)
        self.assertFalse(await self.js(self.FULL))

    async def test_full_screen_before_the_film_is_there(self):
        s = await self.open()
        await self.an_iphone()
        await s.follower.choose(self.phone.id)
        await self.js(self.PRESS)
        self.assertEqual(await self.js(f"[asked, {self.FULL}]"), [0, True])
        s.play_in_stremio()
        await self.sees("mode === 'fullscreen'")
        self.assertFalse(await self.js(self.FULL))

    async def test_moving_to_the_pc_keeps_the_page(self):
        """The film leaves the phone. Its title and buttons stay on the page, and slide to their new place."""
        s = await self.plays()
        # A PC can have its animations switched off, as GitHub's has, and then nothing slides
        await self.page.ask("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "no-preference"}])
        await self.sees("document.getElementById('title').textContent === 'A film'")
        await self.js("""window.empty = 0; window.slid = 0; setInterval(() => { if (document.getElementById('playing').hidden) empty++; }, 5);
          const animate = Element.prototype.animate; Element.prototype.animate = function (...a) { slid++; return animate.apply(this, a); }; 1""")
        await self.js("[...document.querySelectorAll('#tvs button')].at(-1).click(); 1")
        self.assertEqual(await self.js("[...document.querySelectorAll('#tvs button')].map(b => b.getAttribute('aria-pressed'))"), ["false", "false", "true"])
        s.on_pc = {"time": 61_000, "duration": 600_000, "paused": False, "loading": False, "touched": 0, "track": 1, "tracks": []}
        await self.sees("document.getElementById('live').textContent === 'Playing on the PC'")
        self.assertEqual(await self.js("[empty, slid > 3, document.getElementById('stop').disabled]"), [0, True, True])
        s.on_pc = None  # and when it ends there, the page doesn't hold on to it
        await self.sees("document.getElementById('playing').hidden")

    async def test_no_airplay_button(self):
        await self.open()
        self.assertEqual(await self.js("(v => [v.getAttribute('x-webkit-airplay'), v.disableRemotePlayback])(document.querySelector('video'))"), ["deny", True])

    async def test_titles_are_text(self):
        s = await self.plays()
        s.follower.info = {"name": "<img src=x onerror=did.push('hacked')>"}
        await self.sees("!!document.getElementById('title').textContent")
        self.assertNotIn("hacked", await self.js("did"))

    async def test_this_pc(self):
        s = await self.plays()
        await s.follower.choose("pc")
        await self.sees("document.querySelector('video').paused && !document.querySelector('.app').classList.contains('watching')")


if __name__ == "__main__":
    unittest.main()
