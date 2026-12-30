"""The app's own window: its page, what it shows, and its buttons. The page of the phones uses the same parts."""
import asyncio
import json
import time

from aiohttp import web

from base import describe, log, resource
from controls import BadValue, LaptopWins

HEADERS = {"Referrer-Policy": "no-referrer", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY"}


# The page loads the other files by their name alone. So a phone gets them at its own address, which only it knows.
KINDS = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}


def send(name):
    """Gives a file of the page. Its type is written out, because Windows can have another one in its registry."""
    async def answer(_request):
        return web.FileResponse(resource(name), headers={**HEADERS, "Content-Type": KINDS[resource(name).suffix] + "; charset=utf-8"})
    return answer


def pages(at, page, *more):
    """The routes of a page itself, below the given address. The window and the phone each have their own, and share the rest."""
    return [web.get(at, send(page + ".html")), *(web.get(at + name, send(name)) for name in ("shared.css", page + ".css", "icons.js", "shared.js", *more, page + ".js"))]


async def begin(request):
    """The answer to a page that wants to hear what goes on. It stays open for as long as the page exists."""
    response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"})
    await response.prepare(request)
    return response


async def keep_telling(response, look, pause):
    """Send the status whenever it changes. Look gives it, or None when this page may not see it any more."""
    try:
        shown, at, sent = None, 0, 0.0
        while True:
            status = look()
            if status is None:
                return response
            # The page counts the seconds itself, so the time alone is only sent when it isn't where the page thinks.
            now, clock_time = status["now"], time.monotonic()
            place = now.pop("time") if now else 0
            text = json.dumps(status)
            expected = at + (clock_time - sent) * 1000 * bool(now and now["state"] == "playing")
            if text != shown or abs(place - expected) > 400 or clock_time - sent > 5:
                shown, at, sent = text, place, clock_time
                if now:
                    now["time"] = place
                await response.write(b"data: " + json.dumps(status).encode() + b"\n\n")
            await asyncio.sleep(pause)
    except (ConnectionError, asyncio.CancelledError):
        return response


async def asked(request):
    """What a page sent. Anything else than a few named things is refused."""
    try:
        body = await request.json()
    except ValueError:
        raise web.HTTPBadRequest()
    if not isinstance(body, dict) or not all(isinstance(body.get(k, ""), str) for k in ("do", "id", "name")) or not isinstance(body.get("tv"), str | None):
        raise web.HTTPBadRequest()
    return body


def value_of(body):
    return next((body[k] for k in ("by", "to", "value") if k in body), None)


async def command(manager, body, source, who=""):
    """Do what a button on the page asks for. The answer says where the video really is, so that the bar is right."""
    player = manager.player(body["tv"]) if body.get("tv") else manager.controls.player()
    if player is None:
        raise web.HTTPConflict()
    try:
        await manager.controls.do(body.get("do"), value_of(body), player, source=source, who=who)
    except LaptopWins as e:
        return web.json_response({"error": str(e), "time": int(player.place())}, status=409)
    except BadValue:
        raise web.HTTPBadRequest()
    except Exception as e:
        log("Controls:", describe(e))
        return web.json_response({"error": describe(e), "time": int(player.place())}, status=502)
    return web.json_response({"time": int(player.place())})


def for_window(status):
    """Without the log. It is long, so the window asks for it when someone wants to see it."""
    return {k: v for k, v in status.items() if k not in ("log", "logged")}


def routes(manager):
    """What only the window on this PC may ask."""
    def look():
        return for_window(manager.status())

    async def tell(request):
        """The app also uses this connection to see that its window is open."""
        response = await begin(request)
        manager.windows += 1
        manager.seen_window = True
        try:
            return await keep_telling(response, look, 0.1)
        finally:
            manager.windows -= 1

    async def do(request):
        return await command(manager, await asked(request), "laptop")

    async def status(_request):
        return web.json_response(manager.status(), headers={"Cache-Control": "no-store"})

    async def manage(request):
        """Everything that isn't a command for the video: the Apple TVs, phones, updates and Stremio."""
        body = await asked(request)
        do = {"scan": manager.scan, "pair": manager.pair, "code": manager.code, "cancel": manager.cancel, "remove": manager.remove,
              "fix": manager.fix, "again": manager.again, "quit": manager.quit, "icon": manager.show_icon, "no_setup": manager.updates.no_setup, "console": manager.show_console, "target": manager.follower.choose,
              "update": manager.updates.install, "ignore_update": manager.updates.ignore, "look": manager.updates.look, "resize": manager.resize,
              "invite": manager.phones.invite, "cancel_invite": manager.phones.cancel_invite, "remove_phone": manager.phones.remove, "name_phone": manager.phones.rename}.get(body.pop("do", None))
        if do is None:
            raise web.HTTPNotFound()
        try:
            return web.json_response(await do(**body) or {})
        except Exception as e:
            return web.json_response({"error": describe(e)}, status=502)

    return [*pages("/", "window"), web.get("/window", tell), web.get("/status", status), web.post("/controls/do", do), web.post("/manage", manage)]
