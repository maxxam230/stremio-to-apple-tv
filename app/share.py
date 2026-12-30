"""Sends the Apple TV what it asks for: the video and its subtitles, by links that only it may open. Stremio's own server
gets the video here too, when it converts one for a phone."""
from aiohttp import web

import media


def routes(manager):
    async def share(request):
        token = request.match_info["token"]
        player = next((p for p in manager.screens() if token in p.links.shared), None)
        if player is None:
            raise web.HTTPNotFound()
        player.links.fetched, item = True, player.links.shared[token]
        if isinstance(item, bytes):
            return web.Response(body=item, headers={"Content-Type": "text/plain; charset=utf-8"})
        if isinstance(item, media.Source):
            return await item.send(request)
        return await media.relay(manager.session, item, request)

    return [web.get("/share/{token}/{file}", share)]  # also answers HEAD
