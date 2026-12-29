"""Puts the pages and links of the app together, and decides who may use them."""
from aiohttp import web

import base
import dlna
import share
import window
from base import own_addresses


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
            allowed = request.remote in own_addresses() | {p.remote.host for p in manager.players}
        elif request.path.startswith("/phone/"):
            allowed = manager.phones.may_enter(request)
        else:
            allowed = from_this_pc(request)
        if not allowed:
            raise web.HTTPForbidden()
        return await handler(request)
    return check


def from_this_pc(request):
    origin = request.headers.get("Origin")
    local = request.host in (f"127.0.0.1:{base.PORT}", f"localhost:{base.PORT}")  # stops other websites from reaching the controls
    return request.remote in own_addresses() and (not origin or origin == f"http://{request.host}") and (request.path.startswith("/dlna/") or local)
