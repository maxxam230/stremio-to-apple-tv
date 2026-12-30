"""The remote on a phone: a page for phones on the home network that were paired with a QR code.

The QR code holds a code that works once, for ten minutes. The phone trades it for its own key, which stays in the
address of its page, so that a shortcut on the home screen keeps working. This PC only stores a fingerprint of the key.
A phone can control the video, pick the TV, and play the video itself (phone_player.py). It can't add TVs, change settings
or see links.
"""
import hashlib
import io
import ipaddress
import re
import secrets
import socket
import time

import aiohttp
import segno
from aiohttp import web
from zeroconf.asyncio import AsyncServiceInfo

import base
import controls
import media
import phone_player
import window
from window import HEADERS

CODE_LIFE = 600
MAX_PICTURE = 8 * 1024 * 1024
KINDS = (("iPhone", "iPhone"), ("iPad", "iPad"), ("Macintosh", "iPad"), ("Android", "Android phone"))  # an iPad says that it is a Mac
CONTROLS = {"pause", "play", "skip", "seek", "stop", "reload", "next", "subs", "delay", "audio"}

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


def fingerprint(key):
    """What is stored of a key, so that the settings file can't open anything."""
    return hashlib.sha256(key.encode()).hexdigest()


def short(text):
    """A name that says nothing about the link behind it."""
    return fingerprint(str(text))[:16]


class Phones:
    """The phones that were paired: letting them in, what they see and what they may do."""

    def __init__(self, manager):
        self.manager = manager
        self.codes = {}  # code -> until when it works
        self.pictures = {}  # short name -> link
        self.service = None
        self.expected = -999.0  # when someone last said on the PC that a phone is coming
        self.screens = [self.screen(p) for p in self.paired]  # every paired phone can play the video too

    def screen(self, phone):
        player = phone_player.PhonePlayer(self.manager.session, phone)
        player.on_change = self.manager.follower.poke.set
        return player

    async def expect(self):
        """Someone wants to watch on a phone. After a start the app isn't on the network, so until now no phone could connect."""
        self.expected = time.monotonic()
        await self.manager.use_network()

    def offer(self):
        """What the menu in Stremio says about phones when none of them can be picked: nothing, that they can come (ask), or
        that it waits for one (wait)."""
        if not self.screens or any(s.here for s in self.screens):
            return ""
        return "wait" if self.manager.on_network.is_set() and time.monotonic() - self.expected < CODE_LIFE else "ask"

    def screen_of(self, request):
        """The player of the phone that asks this."""
        return self.manager.player(self.phone_of(request.match_info["key"])["id"])

    @property
    def paired(self):
        return base.CONFIG.setdefault("phones", [])  # each: id, name, key (its fingerprint)

    # -- who may come in ---------------------------------------------------------
    def at_home(self, address):
        """Only devices on this PC's own networks."""
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            return False
        return ip.is_loopback or (ip.is_private and any(ip in net.network for net in base.networks()))

    def host_is_right(self, host):
        """Stops other websites from reaching this through a name of their own."""
        name, _, port = host.rpartition(":")
        return port == str(base.PORT) and (name in base.own_addresses() or name.lower() == self.name)

    def phone_of(self, key):
        """The phone that has this key, or None."""
        mark = fingerprint(key)
        return next((p for p in self.paired if secrets.compare_digest(p["key"], mark)), None)

    def may_enter(self, request):
        """Whether this may come from a phone. With a key in the address, the phone has to be paired."""
        key = request.match_info.get("key")
        return self.at_home(request.remote) and self.host_is_right(request.host) and (key is None or self.phone_of(key) is not None)

    # -- the PC's own name on the network ----------------------------------------
    @property
    def name(self):
        """The PC's own name on the network. It is random, so that it says nothing about the PC."""
        config = base.CONFIG
        if not config.get("pc"):
            config["pc"] = secrets.token_hex(3)
            base.save_config()
        return f"stremio-{config['pc']}.local"

    async def announce(self, zc):
        """Make that name known on the network."""
        try:
            addresses = [str(n.ip) for n in base.networks()]
            self.service = AsyncServiceInfo("_stremio-remote._tcp.local.", f"{self.name[:-6]}._stremio-remote._tcp.local.", port=base.PORT,
                                            addresses=[socket.inet_aton(a) for a in addresses], server=self.name + ".")
            await zc.async_register_service(self.service)
        except Exception as e:  # then phones use the address
            base.log("Phones: could not announce this PC's name:", base.describe(e))

    # -- pairing -------------------------------------------------------------------
    async def invite(self):
        """A QR code for the app's window."""
        await self.manager.use_network()
        now, code = time.monotonic(), secrets.token_urlsafe(16)
        self.codes = {code: now + CODE_LIFE}  # a new code replaces the one before
        target = self.manager.follower.target_player()
        player = target if target in self.manager.players else next(iter(self.manager.players), None)  # the network where the TV is
        link = f"http://{base.address_for(player.remote.host if player else '')}:{base.PORT}/phone/pair/{code}"
        out = io.BytesIO()
        segno.make(link, error="m", micro=False).save(out, kind="svg", xmldecl=False, svgns=True, scale=1, border=4, omitsize=True, dark="#110d1b", light="#fff")
        return {"svg": out.getvalue().decode(), "link": link}

    async def cancel_invite(self):
        self.codes = {}

    async def remove(self, id):
        """Forget this phone. What it plays stops."""
        for screen in [s for s in self.screens if s.id == id]:
            await self.manager.take_back(screen)
            await screen.leave()
            self.screens.remove(screen)
        base.CONFIG["phones"] = [p for p in self.paired if p["id"] != id]
        base.save_config()

    async def rename(self, id, name):
        """Give a phone a name of its own, for when two people have the same kind."""
        name = " ".join(name.split())[:30]
        phone = next((p for p in self.paired if p["id"] == id), None)
        if phone and name:
            phone["name"] = self.manager.player(id).name = name
            base.save_config()

    # -- pages -----------------------------------------------------------------------
    def routes(self):
        return [web.get("/phone/ping", self.ping), web.get("/phone/icon.png", self.icon), web.get("/icon.png", self.icon),
                web.get("/phone/pair/{code}", self.pair_page), web.post("/phone/pair/{code}", self.pair),
                *window.pages("/phone/{key}/", "phone", "watch.js"), web.get("/phone/{key}/window", self.tell), web.post("/phone/{key}/controls/do", self.do),
                web.post("/phone/{key}/target", self.target), web.get("/phone/{key}/picture/{name}", self.show_picture),
                web.post("/phone/{key}/playing", self.playing), web.get("/phone/{key}/video/{token}/{path:.+}", self.video), web.get("/phone/{key}/subs/{token}", self.subtitles)]

    async def ping(self, _request):
        return web.Response(text="ok", headers={"Access-Control-Allow-Origin": "*"})

    async def icon(self, _request):
        return web.FileResponse(base.resource("icon.png"))

    async def pair_page(self, _request):
        return web.Response(text=PAIR_PAGE, content_type="text/html", headers=HEADERS)

    async def pair(self, request):
        """A phone trades the code of the QR code for its own key."""
        if time.monotonic() > self.codes.pop(request.match_info["code"], 0):
            raise web.HTTPForbidden()
        agent = request.headers.get("User-Agent", "")
        kind = next((name for word, name in KINDS if word in agent), "Phone")
        numbers = [int(m[1] or 1) for p in self.paired if (m := re.fullmatch(re.escape(kind) + r"(?: (\d+))?", p["name"]))]
        key = secrets.token_urlsafe(24)
        phone = {"id": secrets.token_hex(6), "name": f"{kind} {max(numbers) + 1}" if numbers else kind, "key": fingerprint(key)}
        self.paired.append(phone)
        self.screens.append(self.screen(phone))
        base.save_config()
        base.log("Phones:", phone["name"], "connected")
        return web.json_response({"key": key, "name": f"http://{self.name}:{base.PORT}"}, headers=HEADERS)

    def picture(self, link):
        """The address on this PC for a picture of an add-on."""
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
                kind = r.headers.get("Content-Type", "").split(";")[0].lower()
                if r.status != 200 or kind not in ("image/jpeg", "image/png", "image/webp", "image/avif", "image/gif"):
                    raise web.HTTPNotFound()
                data = await media.read_all(r, MAX_PICTURE)
                if data is None:
                    raise web.HTTPNotFound()
        except (aiohttp.ClientError, TimeoutError, OSError):
            raise web.HTTPNotFound()
        return web.Response(body=data, content_type=kind, headers={**HEADERS, "Cache-Control": "private, max-age=86400"})

    # -- what a phone sees and does ----------------------------------------------------
    async def tell(self, request):
        """Let the phone's page hear what goes on, until the phone is removed."""
        key, page = request.match_info["key"], request.query.get("page", "")[:40]

        def look():
            phone = self.phone_of(key)
            return self.status(self.manager.status(), phone["id"], page) if phone else None
        return await window.keep_telling(await window.begin(request), look, 0.2)

    async def do(self, request):
        return await window.command(self.manager, self.command(await window.asked(request)), "phone", self.phone_of(request.match_info["key"])["name"])

    async def target(self, request):
        """A phone picks another TV, the PC or itself. Never another phone."""
        id, own = (await window.asked(request)).get("id"), self.phone_of(request.match_info["key"])
        if id not in ("pc", own["id"], *(p.id for p in self.manager.players)):
            raise web.HTTPForbidden()
        await self.manager.follower.choose(id, own["name"])
        return web.json_response({})

    # -- what a phone plays itself -----------------------------------------------------
    async def playing(self, request):
        """The phone says what its film does. This is also how the PC knows that its page is open."""
        try:
            m = await request.json()
        except ValueError:
            raise web.HTTPBadRequest()
        if not base.fits(m, phone_player.SAYS):
            raise web.HTTPBadRequest()
        screen = self.screen_of(request)
        screen.bye(m["page"]) if m.get("bye") is True else screen.hear(m)
        return web.json_response({})

    async def video(self, request):
        """A piece of the film that this phone plays. The address only works for this phone, until its next film."""
        converter = self.screen_of(request).converter
        if converter is None or not secrets.compare_digest(converter.token, request.match_info["token"]):
            raise web.HTTPNotFound()
        return await converter.answer(request, request.match_info["path"])

    async def subtitles(self, request):
        text = self.screen_of(request).subtitles.get(request.match_info["token"])
        if text is None:
            raise web.HTTPNotFound()
        return web.Response(text=text, content_type="text/vtt", headers=HEADERS)

    def status(self, full, id="", page=""):
        """The same as the app's window, without links, the log, and what only the PC can change. Each phone also gets what it
        should play itself."""
        own = self.manager.player(id)
        tvs = [{**p.row(), **({"name": "This phone"} if p is own else {})} for p in self.manager.listed(id)]
        now = full["now"] or self.manager.follower.this_pc.now()  # a film on this PC is only news for a phone
        now = now and dict(now)
        if now:
            info = now["info"] = dict(now["info"])
            for kind in ("poster", "background"):
                info[kind] = self.picture(info.get(kind))
            if info.get("next"):
                info["next"] = {**info["next"], "thumbnail": self.picture(info["next"].get("thumbnail"))}
            if now["choices"]:
                c = now["choices"]
                now["choices"] = {**c, "sub": c["sub"] and short(c["sub"]),
                                  "subs": [{"id": short(t["id"]), "lang": t["lang"], "label": base.without_links(t["label"]), "origin": base.without_links(t["origin"])} for t in c["subs"]]}
        return {"phone": True, "message": self.manager.message(phone=id or "a phone"), "own": id, "task": own.order_for(page) if own else None, "target": full["target"], "now": now, "version": full["version"], "updating": None, "update": None,
                "found": [], "phones": [], "tvs": tvs}

    def command(self, body):
        """What the phone asks for, checked and in the app's own words."""
        if body.get("do") not in CONTROLS:
            raise web.HTTPForbidden()
        try:
            controls.check(body["do"], window.value_of(body))
        except controls.BadValue:
            raise web.HTTPBadRequest()
        if body["do"] == "subs" and body.get("value"):
            subs = self.manager.follower.choices()["subs"]
            body["value"] = next((t["id"] for t in subs if short(t["id"]) == body["value"]), None)
            if body["value"] is None:
                raise web.HTTPConflict()
        return body
