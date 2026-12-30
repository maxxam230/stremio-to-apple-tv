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


def is_stremio(url):
    """Whether this is a page of Stremio itself."""
    test = os.environ.get("STREMIO_PAGE")
    if test:
        return bool(re.match(test, url or ""))
    try:
        parts = urlsplit(url or "")
        return parts.scheme == "https" and parts.port in (None, 443) and re.fullmatch(r"(?:[\w-]+\.)*(?:stremio\.com|strem\.io)", parts.hostname or "") is not None
    except ValueError:
        return False


class Page:
    """Stremio's page, through the debugging port."""

    def __init__(self, session):
        self.session = session
        self.ws = None
        self.answers, self.count = {}, 0  # number of a command -> its answer

    async def find(self, port, patience=2):
        """The address of Stremio's page behind this debugging port, or None. Windows takes 2 seconds to say that nothing
        listens there, so whoever is in a hurry gives it less patience and asks again."""
        if not port:
            return None
        try:
            async with self.session.get(f"http://127.0.0.1:{port}/json/list", timeout=aiohttp.ClientTimeout(total=patience)) as r:
                pages = await r.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
            return None
        return next((p["webSocketDebuggerUrl"] for p in pages if p.get("type") == "page" and is_stremio(p.get("url")) and (p.get("webSocketDebuggerUrl") or "").startswith(f"ws://127.0.0.1:{port}/")), None)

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
            self.ws = ws
            jobs = [asyncio.create_task(begin())]
            try:
                async for msg in ws:
                    m = json.loads(msg.data)
                    if m.get("id") in self.answers and not self.answers[m["id"]].done():
                        if "error" in m:
                            self.answers[m["id"]].set_exception(RuntimeError(m["error"].get("message")))
                        else:
                            self.answers[m["id"]].set_result(m.get("result") or {})
                    elif m.get("method") == "Runtime.bindingCalled" and m["params"].get("name") == "tvSend":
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
        await self.ask("Runtime.enable")
        await self.ask("Page.enable")
        await self.ask("Runtime.addBinding", name="tvSend")
        for script in scripts:
            await self.ask("Page.addScriptToEvaluateOnNewDocument", source=script)
        if await self.js("window.__tv ? window.__tv.version : null") != mark:  # or those of another version of this app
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

    async def close(self):
        if self.ws:
            await self.ws.close()
