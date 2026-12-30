"""Stremio's own server makes a film ready for a phone. This file asks it for one film, and passes the pieces on.

A phone's browser can't play most files. Stremio's server cuts a film into small pieces that it can play (HLS), and only
converts the picture or the sound when that phone can't play them. It listens on this PC only, so a phone never talks to it:
the phone asks this app for a piece, and this app decides what the server gets to hear.
"""
import asyncio
import re
import secrets
from urllib.parse import urlencode

import aiohttp
from aiohttp import web

import base
import media
import stremio

# The only addresses that a phone can ask for
PLAYLIST = re.compile(r"(?:master|video0|audio\d{1,2})\.m3u8")
PIECE = re.compile(r"(?:video0|audio\d{1,2})/(?:init\.mp4|segment\d{1,6}\.m4s)")
VIDEO, SOUND = ("h264", "hevc", "vp9"), ("aac", "ac3", "eac3")  # what a phone may say that it can play
AGAIN = 0.2, 0.5, 1, 2  # seconds before asking again. After a skip the server gives up a piece that is on its way.
SMOOTH, BEST = 1920, 3840  # how wide the picture may be when it has to be converted


class Converter:
    """One film for one phone, for as long as it plays."""

    def __init__(self, session, link, can, best=False, track=0):
        self.session, self.track = session, track  # which audio track: 0 is the first
        self.stopped = False
        self.token = secrets.token_hex(12)  # for the addresses of the phone
        self.at = f"{stremio.SERVER}/hlsv2/{secrets.token_hex(8)}"
        # The server forgets a film after two minutes without a question. So it gets all of this every time.
        can = {"h264", "aac", *can}  # every phone can play these two
        names = [name for codec in VIDEO if codec in can for name in ((codec, "h265") if codec == "hevc" else (codec,))]
        self.query = urlencode([("mediaURL", link), *(("videoCodecs", name) for name in names), *(("audioCodecs", c) for c in SOUND if c in can),
                                ("maxAudioChannels", 2), ("maxWidth", BEST if best else SMOOTH)])

    def ask(self, path):
        return media.fetch(self.session, f"{self.at}/{path}?{self.query}", aiohttp.ClientTimeout(total=60))

    async def answer(self, request, path):
        """Give the phone this piece."""
        if PLAYLIST.fullmatch(path):
            return await self.playlist(path)
        if not PIECE.fullmatch(path):
            raise web.HTTPNotFound()
        data = await self.read(path)
        if path == "video0/init.mp4":
            # Apple only plays HEVC that is called hvc1, and the server writes hev1. The difference is where some settings
            # are, and in files from the internet these are in the place for hvc1 too.
            data = data.replace(b"hev1", b"hvc1", 1)
        return web.Response(body=data, content_type="video/mp4", headers={"Cache-Control": "no-store"})

    async def read(self, path):
        """A piece from the server. One error would end the film on the phone, so ask again a few times."""
        for wait in (*AGAIN, None):
            try:
                async with self.ask(path) as r:
                    if r.status == 200:
                        return await r.read()
            except (aiohttp.ClientError, TimeoutError, OSError) as e:
                if wait is None:
                    base.log("Phones: the converter doesn't answer:", base.describe(e))
            if self.stopped or wait is None:
                raise web.HTTPNotFound()
            await asyncio.sleep(wait)

    async def playlist(self, path):
        """A list of pieces. The server writes its whole question behind each address, and a phone doesn't need that."""
        text = re.sub(r'\?[^"\n]*', "", (await self.read(path)).decode())
        return web.Response(text=self.only_this_track(text) if path == "master.m3u8" else text, content_type="application/vnd.apple.mpegurl", headers={"Cache-Control": "no-store"})

    def only_this_track(self, text):
        """The phone would pick a language and subtitles itself. These come from Stremio, so it sees one audio track."""
        tracks = re.findall(r'TYPE=AUDIO.*?URI="(audio\d{1,2}\.m3u8)"', text)
        lines = ["#EXTM3U", "#EXT-X-VERSION:7"]
        if tracks:
            track = tracks[self.track] if self.track < len(tracks) else tracks[0]
            lines.append(f'#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",NAME="Audio",AUTOSELECT=YES,DEFAULT=YES,URI="{track}"')
        lines.append("#EXT-X-STREAM-INF:BANDWIDTH=8000000" + (',AUDIO="audio"' if tracks else ""))
        return "\n".join([*lines, "video0.m3u8", ""])

    async def stop(self):
        """Let the server stop converting. It would go on for two minutes otherwise."""
        self.stopped = True
        try:
            async with self.ask("destroy"):
                pass
        except (aiohttp.ClientError, TimeoutError, OSError) as e:
            base.log("Phones: could not stop the converter:", base.describe(e))
