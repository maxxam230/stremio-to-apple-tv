"""The remote on a phone: the app's own page, for phones on the home network that were paired with a QR code.

The QR code holds a code that works once, for ten minutes. The phone trades it for its own key, which stays in the
address of its page, so that a shortcut on the home screen keeps working. This PC only stores a fingerprint of the key.
A phone can control the video and pick the TV. It can't add TVs, change settings or see links.
"""
import hashlib
import io
import ipaddress
import re
import secrets
import socket
import sys
import time

import aiohttp
import segno
from aiohttp import web
from zeroconf.asyncio import AsyncServiceInfo

CODE_LIFE = 600
MAX_PICTURE = 8 * 1024 * 1024
KINDS = (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone"))
CONTROLS = {"pause", "play", "skip", "volume_up", "volume_down", "seek", "stop", "reload", "next", "subs", "delay", "audio"}
HEADERS = {"Referrer-Policy": "no-referrer", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY"}

PAIR_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Stremio remote</title>
<style>:root{color-scheme:dark}body{margin:0;min-height:100vh;display:grid;place-content:center;text-align:center;padding:24px;background:#110d1b;color:#f6f2fb;font:18px/1.4 system-ui,sans-serif}</style></head>
<body><h1 id="t">Connecting…</h1><p id="m"></p><script>
fetch(location.pathname, { method: 'POST' }).then(r => r.ok ? r.json() : Promise.reject()).then(async d => {
  // The PC's name keeps working when its address changes, but not every phone can find it.
  let at = '';
  if (d.name) try { const c = new AbortController(); setTimeout(() => c.abort(), 2500); if ((await fetch(d.name + '/phone/ping', { signal: c.signal })).ok) at = d.name; } catch { /* use the address */ }
  location.replace(at + '/phone/' + d.key + '/');
}).catch(() => { document.getElementById('t').textContent = 'That code no longer works'; document.getElementById('m').textContent = 'Press Connect a phone in the app on the PC, and scan the new code.'; });
</script></body></html>"""


def helper():
    return sys.modules.get("helper") or sys.modules["__main__"]


def fingerprint(key):
    return hashlib.sha256(key.encode()).hexdigest()


def short(text):
    return fingerprint(str(text))[:16]


class Phones:
    def __init__(self, manager):
        self.manager = manager
        self.codes = {}  # code -> until when it works
        self.pictures = {}  # short name -> link
        self.service = None

    @property
    def paired(self):
        return helper().CONFIG.setdefault("phones", [])  # each: id, name, key (its fingerprint)

    # -- who may come in ---------------------------------------------------------
    def at_home(self, address):
        """Only devices on this PC's own networks."""
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            return False
        return ip.is_loopback or (ip.is_private and any(ip in net.network for net in helper().networks()))

    def host_is_right(self, host):
        """Stops other websites from reaching this through a name of their own."""
        name, _, port = host.rpartition(":")
        return port == str(helper().PORT) and (name in helper().own_addresses() or name.lower() == self.name)

    def phone_of(self, key):
        mark = fingerprint(key)
        return next((p for p in self.paired if secrets.compare_digest(p["key"], mark)), None)

    # -- the PC's own name on the network ----------------------------------------
    @property
    def name(self):
        config = helper().CONFIG
        if not config.get("pc"):
            config["pc"] = secrets.token_hex(3)
            helper().save_config()
        return f"stremio-{config['pc']}.local"

    async def announce(self, zc):
        try:
            addresses = [str(n.ip) for n in helper().networks()]
            self.service = AsyncServiceInfo("_stremio-remote._tcp.local.", f"{self.name[:-6]}._stremio-remote._tcp.local.", port=helper().PORT,
                                            addresses=[socket.inet_aton(a) for a in addresses], server=self.name + ".")
            await zc.async_register_service(self.service)
        except Exception as e:  # then phones use the address
            helper().log("Phones: could not announce this PC's name:", e or type(e).__name__)

    # -- pairing -------------------------------------------------------------------
    async def invite(self):
        """A QR code for the app's window."""
        now, code = time.monotonic(), secrets.token_urlsafe(16)
        self.codes = {code: now + CODE_LIFE}  # a new code replaces the one before
        player = self.manager.follower.target_player()
        link = f"http://{helper().address_for(player.remote.host if player else '')}:{helper().PORT}/phone/pair/{code}"
        out = io.BytesIO()
        segno.make(link, error="m", micro=False).save(out, kind="svg", xmldecl=False, svgns=True, scale=1, border=4, omitsize=True, dark="#110d1b", light="#fff")
        return {"svg": out.getvalue().decode(), "link": link}

    async def cancel_invite(self):
        self.codes = {}

    async def remove(self, id):
        helper().CONFIG["phones"] = [p for p in self.paired if p["id"] != id]
        helper().save_config()

    # -- pages -----------------------------------------------------------------------
    async def ping(self, _request):
        return web.Response(text="ok", headers={"Access-Control-Allow-Origin": "*"})

    async def icon(self, _request):
        return web.FileResponse(helper().resource("icon.png"))

    async def pair_page(self, _request):
        return web.Response(text=PAIR_PAGE, content_type="text/html", headers=HEADERS)

    async def pair(self, request):
        if time.monotonic() > self.codes.pop(request.match_info["code"], 0):
            raise web.HTTPForbidden()
        agent = request.headers.get("User-Agent", "")
        kind = next((name for word, name in KINDS if word in agent), "Phone")
        numbers = [int(m[1] or 1) for p in self.paired if (m := re.fullmatch(re.escape(kind) + r"(?: (\d+))?", p["name"]))]
        key = secrets.token_urlsafe(24)
        phone = {"id": secrets.token_hex(6), "name": f"{kind} {max(numbers) + 1}" if numbers else kind, "key": fingerprint(key)}
        self.paired.append(phone)
        helper().save_config()
        helper().log("Phones:", phone["name"], "connected")
        return web.json_response({"key": key, "name": f"http://{self.name}:{helper().PORT}"}, headers=HEADERS)

    def picture(self, link):
        if not re.match(r"https?://", link or "", re.I):
            return None
        name = short(link)
        self.pictures[name] = link
        while len(self.pictures) > 30:
            self.pictures.pop(next(iter(self.pictures)))
        return "picture/" + name

    async def show_picture(self, request):
        """Pictures come through this PC, because their links can hold a key too."""
        link = self.pictures.get(request.match_info["name"])
        if not link:
            raise web.HTTPNotFound()
        try:
            async with self.manager.session.get(link, timeout=aiohttp.ClientTimeout(total=20)) as r:
                kind, data = r.headers.get("Content-Type", "").split(";")[0].lower(), b""
                if r.status != 200 or kind not in ("image/jpeg", "image/png", "image/webp", "image/avif", "image/gif"):
                    raise web.HTTPNotFound()
                async for part in r.content.iter_chunked(65536):
                    data += part
                    if len(data) > MAX_PICTURE:
                        raise web.HTTPNotFound()
        except (aiohttp.ClientError, TimeoutError, OSError):
            raise web.HTTPNotFound()
        return web.Response(body=data, content_type=kind, headers={**HEADERS, "Cache-Control": "private, max-age=86400"})

    # -- what a phone sees and does ----------------------------------------------------
    def status(self, full):
        """The same as the app's window, without links, the log, and what only the PC can change."""
        now = full["now"] and dict(full["now"])
        if now:
            info = now["info"] = dict(now["info"])
            for kind in ("poster", "background"):
                info[kind] = self.picture(info.get(kind))
            if info.get("next"):
                info["next"] = {**info["next"], "thumbnail": self.picture(info["next"].get("thumbnail"))}
            if now["choices"]:
                c = now["choices"]
                now["choices"] = {**c, "sub": c["sub"] and short(c["sub"]),
                                  "subs": [{"id": short(t["id"]), "lang": t["lang"], "label": helper().without_links(t["label"]), "origin": helper().without_links(t["origin"])} for t in c["subs"]]}
        return {"phone": True, "stremio": full["stremio"], "target": full["target"], "now": now, "note": full["note"], "version": full["version"], "updating": None, "update": None,
                "found": [], "phones": [], "tvs": full["tvs"]}

    def command(self, body):
        """What the phone asks for, checked and in the app's own words."""
        if body.get("do") not in CONTROLS:
            raise web.HTTPForbidden()
        if body["do"] == "subs" and body.get("value"):
            subs = self.manager.follower.choices()["subs"]
            body["value"] = next((t["id"] for t in subs if short(t["id"]) == body["value"]), None)
            if body["value"] is None:
                raise web.HTTPConflict()
        return body
