"""The pages and links of the app: its window, the phone remote, and the video for the Apple TV."""
import asyncio
import json
import re
import time
import uuid
from html import escape, unescape

from aiohttp import web

import base
import media
import phone
from base import log, own_addresses, resource, without_links
from dlna import ACTIONS, SERVICE, XML, act, device_xml, scpd_xml


def make_app(manager):
    players = manager.players

    def xml(text, status=200):
        return web.Response(body=text.encode("utf-8"), status=status, headers={"Content-Type": 'text/xml; charset="utf-8"', "Ext": ""})

    @web.middleware
    async def guard(request, handler):
        # This PC and the paired phones may give commands, and only the Apple TVs that were added may fetch the shared links.
        if request.path.startswith("/share/"):
            if request.remote not in own_addresses() | {p.remote.host for p in players}:
                raise web.HTTPForbidden()
        elif request.path.startswith("/phone/"):
            phones = manager.phones
            if not phones.at_home(request.remote) or not phones.host_is_right(request.host):
                raise web.HTTPForbidden()
            if "key" in request.match_info and phones.phone_of(request.match_info["key"]) is None:
                raise web.HTTPForbidden()
        else:
            origin = request.headers.get("Origin")
            local = request.host in (f"127.0.0.1:{base.PORT}", f"localhost:{base.PORT}")  # stops other websites from reaching the controls
            if request.remote not in own_addresses() or (origin and origin != f"http://{request.host}") or (not request.path.startswith("/dlna/") and not local):
                raise web.HTTPForbidden()
        return await handler(request)

    def player_of(request):
        for p in players:
            if p.tv["id"] == request.match_info["tv"]:
                return p
        raise web.HTTPNotFound()

    def active():
        """The Apple TV that the controls work on: the one Stremio plays on, or else one that plays."""
        follower = manager.follower
        if follower.session and follower.player:
            return follower.player
        return max(players, key=lambda p: (p.vlc.status() not in ("off", "idle"), p.is_active(), p.started), default=None)

    async def describe(request):
        player, name = player_of(request), request.match_info["name"]
        if name == "device":
            return xml(device_xml(player))
        if name not in ACTIONS:
            raise web.HTTPNotFound()
        return xml(scpd_xml(name))

    async def control(request):
        player = player_of(request)
        service = request.match_info["name"]
        action = re.search(r'#(\w+)"?\s*$', request.headers.get("SOAPAction", ""))
        spec = action and ACTIONS.get(service, {}).get(action[1])
        envelope = lambda inner: (f'{XML}<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
                                  f"<s:Body>{inner}</s:Body></s:Envelope>")
        fault = lambda code, text: xml(envelope(
            f'<s:Fault><faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring><detail><UPnPError xmlns="urn:schemas-upnp-org:control-1-0">'
            f"<errorCode>{code}</errorCode><errorDescription>{escape(text)}</errorDescription></UPnPError></detail></s:Fault>"), 500)
        if not spec:
            return fault(401, "Invalid Action")
        text, args = await request.text(), {}
        for n in spec[0].split():
            m = re.search(rf"<{n}(?:\s[^>]*)?>(.*?)</{n}>", text, re.S)
            args[n] = unescape(m[1]) if m else ""
        try:
            values = await act(player, action[1], args)
        except Exception as e:
            log(f"{action[1]}:", e or type(e).__name__)
            return fault(501, str(e))
        out = "".join(f"<{n}>{escape(str(v))}</{n}>" for n, v in zip(spec[1].split(), values))
        return xml(envelope(f'<u:{action[1]}Response xmlns:u="{SERVICE}{service}:1">{out}</u:{action[1]}Response>'))

    async def event(request):
        # Events are optional: Stremio also asks for the state itself.
        return web.Response(headers={"SID": request.headers.get("SID") or f"uuid:{uuid.uuid4()}", "TIMEOUT": "Second-1800"})

    async def share(request):
        token = request.match_info["token"]
        player = next((p for p in players if token in p.shared), None)
        if player is None:
            raise web.HTTPNotFound()
        player.fetched, item = True, player.shared[token]
        if isinstance(item, bytes):
            return web.Response(body=item, headers={"Content-Type": "text/plain; charset=utf-8"})
        if isinstance(item, media.Source):
            return await item.send(request)
        return await media.relay(app["manager"].session, item, request)

    async def controls(_request):
        return web.FileResponse(resource("window.html"), headers=phone.HEADERS)

    async def controls_do(request):
        body, player = await request.json(), active()
        if "key" in request.match_info:
            body = manager.phones.command(body)
        if body.get("tv"):
            player = next((p for p in players if p.tv["id"] == body["tv"]), None)
        if player is None:
            raise web.HTTPConflict()
        follower, do = manager.follower, body.get("do")
        try:
            if do == "pause":
                await player.pause()
            elif do == "play":
                await (follower.play() if follower.session and follower.player is player else player.resume())
            elif do == "skip":
                await player.skip(float(body["by"]))
            elif do in ("volume_up", "volume_down"):
                await player.volume(do)
            elif do == "seek":
                await player.go(float(body["to"]))
            elif do == "stop":
                await player.halt()
            elif do == "reload":
                await player.reload()
            elif do == "next":
                await follower.next()
            elif do in ("subs", "delay", "audio"):
                await follower.pick(do, body.get("value"))
        except Exception as e:
            log("Controls:", e or type(e).__name__)
            return web.json_response({"error": without_links(e)}, status=502)
        return web.json_response({})

    async def window_open(request):
        """The window keeps this request open for as long as it exists."""
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"})
        await response.prepare(request)
        key = request.match_info.get("key")
        if key is None:
            manager.windows += 1
            manager.seen_window = True
        try:
            shown, at, sent = None, 0, 0.0
            while True:
                status = manager.status()
                status.pop("log")
                if key is not None:
                    if manager.phones.phone_of(key) is None:
                        return response  # it was removed
                    status = manager.phones.status(status)
                now, clock_time = status["now"], time.monotonic()
                place = now.pop("time") if now else 0
                text = json.dumps(status)
                expected = at + (clock_time - sent) * 1000 * bool(now and now["state"] == "playing")
                if text != shown or abs(place - expected) > 400 or clock_time - sent > 5:
                    shown, at, sent = text, place, clock_time
                    if now:
                        now["time"] = place
                    await response.write(b"data: " + json.dumps(status).encode() + b"\n\n")
                await asyncio.sleep(0.1 if key is None else 0.2)
        except (ConnectionError, asyncio.CancelledError):
            return response
        finally:
            if key is None:
                manager.windows -= 1

    async def phone_target(request):
        id = (await request.json()).get("id")
        if id != "pc" and id not in [p.tv["id"] for p in players]:
            raise web.HTTPForbidden()
        await manager.follower.choose(id)
        return web.json_response({})

    async def status(_request):
        return web.json_response(manager.status(), headers={"Cache-Control": "no-store"})

    async def manage(request):
        body = await request.json()
        do = {"scan": manager.scan, "pair": manager.pair, "code": manager.code, "cancel": manager.cancel, "remove": manager.remove,
              "stremio": manager.follower.launch, "target": manager.follower.choose,
              "update": manager.update, "ignore_update": manager.ignore_update, "resize": manager.resize,
              "invite": manager.phones.invite, "cancel_invite": manager.phones.cancel_invite, "remove_phone": manager.phones.remove}.get(body.pop("do", None))
        if do is None:
            raise web.HTTPNotFound()
        try:
            return web.json_response(await do(**body) or {})
        except Exception as e:
            return web.json_response({"error": without_links(e) or type(e).__name__}, status=502)

    app = web.Application(middlewares=[guard])
    app["manager"] = manager
    app.router.add_get("/window", window_open)
    app.router.add_get("/status", status)
    app.router.add_post("/manage", manage)
    app.router.add_get("/", controls)
    app.router.add_post("/controls/do", controls_do)
    app.router.add_get("/phone/ping", manager.phones.ping)
    app.router.add_get("/phone/icon.png", manager.phones.icon)
    app.router.add_get("/icon.png", manager.phones.icon)
    app.router.add_get("/phone/pair/{code}", manager.phones.pair_page)
    app.router.add_post("/phone/pair/{code}", manager.phones.pair)
    app.router.add_get("/phone/{key}/", controls)
    app.router.add_get("/phone/{key}/window", window_open)
    app.router.add_post("/phone/{key}/controls/do", controls_do)
    app.router.add_post("/phone/{key}/target", phone_target)
    app.router.add_get("/phone/{key}/picture/{name}", manager.phones.show_picture)
    app.router.add_get("/dlna/{tv}/{name}.xml", describe)
    app.router.add_post("/dlna/{tv}/{name}/control", control)
    app.router.add_route("*", "/dlna/{tv}/{name}/event", event)
    app.router.add_get("/share/{token}/{file}", share)  # also answers HEAD
    return app
