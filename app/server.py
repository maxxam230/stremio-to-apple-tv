"""Puts the pages and links of the app together, and decides who may use them."""
from aiohttp import web

import base
import dlna
import share
import window


def make_app(manager):
    """Every address that the app answers to."""
    app = web.Application(middlewares=[guard(manager)])
    app.add_routes([*window.routes(manager), *manager.phones.routes(), *dlna.routes(manager), *share.routes(manager)])
    return app


def guard(manager):
    """This PC and the paired phones may give commands, and only the Apple TVs that were added may fetch the shared links."""
    @web.middleware
    async def check(request, handler):
        if request.path.startswith("/share/"):
            allowed = request.remote in base.own_addresses() | {p.remote.host for p in manager.players}
        elif request.path.startswith("/phone/"):
            allowed = manager.phones.may_enter(request)
        else:
            allowed = from_this_pc(request)
        if not allowed:
            raise web.HTTPForbidden()
        return await handler(request)
    return check


def from_this_pc(request):
    """Whether a program on this PC asks, and not another website in its browser."""
    names = base.own_addresses() if request.path.startswith("/dlna/") else {"127.0.0.1", "localhost"}
    origin = request.headers.get("Origin")
    return (request.remote in base.own_addresses() and request.host in {f"{name}:{base.PORT}" for name in names}
            and origin in (None, f"http://{request.host}") and request.headers.get("Sec-Fetch-Site", "none") in ("same-origin", "none"))
