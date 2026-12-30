"""The connection to Stremio's page.

Stremio for Windows is a web page in a window (WebView2). Started with a debugging port that only this
PC can reach, the page can be given bridge.js, which takes the place of the PC's own video player.
"""
import asyncio
import hashlib
import json
import os
import re
from urllib.parse import urlsplit

import aiohttp

import base

HOST = r"(?:[\w-]+\.)*(?:stremio\.com|strem\.io)"


def is_stremio(url):
    """Whether this is a page of Stremio itself."""
    test = os.environ.get("STREMIO_PAGE")
    if test:
        return bool(re.match(test, url or ""))
    try:
        parts = urlsplit(url or "")
        return parts.scheme == "https" and parts.port in (None, 443) and re.fullmatch(HOST, parts.hostname or "") is not None
    except ValueError:
        return False


def is_here():
    """The same as is_stremio, as JavaScript that asks it about the page that it runs in."""
    test = os.environ.get("STREMIO_PAGE")
    where, rule = ("href", f"^(?:{test})") if test else ("origin", f"^https://{HOST}$")
    return f"new RegExp({json.dumps(rule)}).test(location.{where})"


class Page:
    """Stremio's page, through the debugging port."""

    BLANK = 5  # seconds that a blank page gets to become Stremio's

    def __init__(self, session):
        self.session = session
        self.ws = None
        self.answers, self.count = {}, 0  # number of a command -> its answer
        self.known = False  # whether it is Stremio's page. Until then nothing that it says counts.
        self.again = False  # whether it had to load again, because our scripts came too late

    async def find(self, port, patience=2, blank=False):
        """The address of Stremio's page behind this debugging port, or None. Windows takes 2 seconds to say that nothing
        listens there, so whoever is in a hurry gives it less patience and asks again. A Stremio that just
        opened has a blank page for a moment. That one counts too when blank is given."""
        if not port:
            return None
        try:
            async with self.session.get(f"http://127.0.0.1:{port}/json/list", timeout=aiohttp.ClientTimeout(total=patience)) as r:
                pages = await r.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            return None
        ours = {p.get("url"): p["webSocketDebuggerUrl"] for p in pages if p.get("type") == "page" and (p.get("webSocketDebuggerUrl") or "").startswith(f"ws://127.0.0.1:{port}/")}
        return next((ws for url, ws in ours.items() if is_stremio(url)), ours.get("about:blank") if blank else None)

    async def ask(self, method, timeout=10, **params):
        """Give the browser inside Stremio a command, and wait for its answer."""
        self.count += 1
        number = self.count
        self.answers[number] = answer = asyncio.get_running_loop().create_future()
        try:
            await self.ws.send_str(json.dumps({"id": number, "method": method, "params": params}))
            return await asyncio.wait_for(answer, timeout)
        finally:
            self.answers.pop(number, None)

    async def js(self, code, wait=False, timeout=10):
        """Run this in Stremio's page. Returns what it gives back."""
        result = await self.ask("Runtime.evaluate", timeout, expression=code, returnByValue=True, awaitPromise=wait)
        return (result.get("result") or {}).get("value")

    async def follow(self, url, begin, hear):
        """Stay connected to the page, and return when the connection is gone. Begin runs once, and hear gets everything
        that bridge.js says."""
        async with self.session.ws_connect(url, max_msg_size=0) as ws:
            self.ws, self.known = ws, False
            jobs = [asyncio.create_task(begin())]
            try:
                async for msg in ws:
                    m = json.loads(msg.data)
                    if m.get("id") in self.answers and not self.answers[m["id"]].done():
                        if "error" in m:
                            self.answers[m["id"]].set_exception(RuntimeError(m["error"].get("message")))
                        else:
                            self.answers[m["id"]].set_result(m.get("result") or {})
                    elif m.get("method") == "Runtime.bindingCalled" and m["params"].get("name") == "tvSend" and self.known:
                        jobs.append(asyncio.create_task(hear(json.loads(m["params"]["payload"]))))
                        jobs = [j for j in jobs if not j.done()]
            finally:
                for job in jobs:
                    job.cancel()
                self.ws = None

    async def inject(self):
        """Put bridge.js and our controls in the page. Returns whether that works with this version of Stremio."""
        bridge, icons, panel = (base.resource(name).read_text("utf-8") for name in ("bridge.js", "icons.js", "panel.js"))
        mark = hashlib.sha256((bridge + icons + panel).encode()).hexdigest()[:12]
        # Each on its own, so that an error in our controls can't stop the video
        scripts = [bridge, f"(() => {{ {icons}\n{panel} }})()", f"if (window.__tv) window.__tv.version = '{mark}'"]
        # All at once, because a blank page becomes Stremio's within a tenth of a second
        await asyncio.gather(self.ask("Runtime.enable"), self.ask("Page.enable"), self.ask("Runtime.addBinding", name="tvSend"),
                             *(self.ask("Page.addScriptToEvaluateOnNewDocument", source=f"if ({is_here()}) {{ {script}\n}}") for script in scripts))
        await self.until_known()
        self.again = await self.js("window.__tv ? window.__tv.version : null") != mark  # or those of another version of this app
        if self.again:
            await self.ask("Page.reload")  # so that the bridge is there before Stremio looks for its player
        works = False
        for _ in range(200):
            await asyncio.sleep(0.1)
            try:
                works = await self.js(f"window.__tv && window.__tv.version === '{mark}' && document.readyState !== 'loading' ? !!window.__tv.works : null")
            except (RuntimeError, asyncio.TimeoutError):
                continue
            if works is not None:
                break
        return works

    async def until_known(self):
        """Wait until this is Stremio's page. It can still be blank."""
        for _ in range(round(self.BLANK / 0.02)):
            try:
                if await self.js(is_here(), timeout=1):
                    self.known = True
                    return
            except (RuntimeError, asyncio.TimeoutError):
                pass  # it is just going there
            await asyncio.sleep(0.02)
        raise RuntimeError("the page did not become Stremio's")

    async def close(self):
        if self.ws:
            await self.ws.close()
