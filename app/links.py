"""What VLC gets from this PC: links to the video and its subtitles, with the right audio track."""
import asyncio
import re
import secrets
from collections import namedtuple
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import aiohttp

import base
import media
import stremio
from base import address_for, describe

VIDEO_EXT = re.compile(r"\.(mkv|mp4|avi|webm|mov|ts|m4v)$", re.I)

Video = namedtuple("Video", "link subs delay audio", defaults=("", 0, ""))  # what to play, and how


class Links:
    """The links that one Apple TV may open on this PC. They only work until the next video."""

    def __init__(self, session, remote, log):
        self.session, self.remote, self.log = session, remote, log
        self.source = None  # the video that this PC loads in advance
        self.tracks = {}  # video -> numbers of its audio tracks in the file
        self.shared = {}  # token -> link that only works on this PC, or prepared subtitles
        self.fetched = False  # whether the Apple TV has asked this PC for something from the last link

    def load_ahead(self, video):
        """Start loading this video on the PC."""
        if self.source is None or self.source.link != video:
            if self.source:
                self.source.close()
            self.source = media.Source(self.session, video, self.log)
        return self.source

    async def pick_track(self, video):
        """Let VLC play the audio track of this Video. Returns False if Stremio has to convert it for that."""
        if video.audio:
            return await self.one_track(video.link, video.audio)
        await self.usual_track(video.link)
        return True

    async def one_track(self, video, audio):
        """Let VLC see only the chosen audio track. Returns False if that takes a conversion."""
        source = self.load_ahead(video)
        source.patches = {}
        number = int(audio.split(":")[1])
        try:
            if number in self.tracks.get(video, []):
                return await asyncio.wait_for(source.only_audio(self.tracks[video].index(number) + 1), 12)
        except Exception as e:
            self.log("could not pick the audio track in the file:", describe(e))
        return False

    async def usual_track(self, video):
        """Stremio starts with the first audio track, but VLC with the one that the file prefers. Make them agree."""
        source = self.load_ahead(video)
        source.patches = {}
        try:
            if len(self.tracks.get(video, [])) > 1 and await asyncio.wait_for(source.prefers_other_audio(), 2):
                await asyncio.wait_for(source.only_audio(1), 2)
        except Exception:
            source.patches = {}  # then VLC chooses

    async def ask(self, video):
        """A video that the server refuses must not go to VLC, which would close it again without saying why."""
        try:
            await asyncio.wait_for(self.load_ahead(video).open(), 12)
        except media.Refused:
            raise
        except Exception as e:  # a slow server may still answer when VLC asks
            self.log("the video can't be loaded yet:", describe(e))

    def forget(self):
        """Give the memory with the loaded part back."""
        if self.source:
            self.source.close()

    def address(self):
        return f"http://{address_for(self.remote.host)}:{base.PORT}/share"

    def link(self, url, converted=False):
        """A link to this PC, which passes the video on. Without the Apple TV asking for it, nothing is loaded."""
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            raise RuntimeError("Unsupported link")
        token = secrets.token_hex(12)
        self.shared[token] = url if converted else self.load_ahead(url)
        ext = VIDEO_EXT.search(parts.path)
        return f"{self.address()}/{token}/video{ext.group(0).lower() if ext else '.mkv'}"

    async def subtitles_for(self, video):
        """The link to the subtitles of this Video, or empty. Without them it still plays."""
        if not video.subs:
            return ""
        try:
            return await self.subtitles(video.subs, video.delay)
        except Exception as e:
            self.log("could not load the subtitles:", describe(e))
            return ""

    async def subtitles(self, url, delay_ms):
        """Serve subtitles from here, with Stremio's delay in them."""
        text = await self.read_subtitles(url)
        if delay_ms and "-->" in text:
            text = shift_subtitles(text, delay_ms)
        ext = "vtt" if text.lstrip().startswith("WEBVTT") else "ass" if "[Script Info]" in text else "srt"
        token = secrets.token_hex(12)
        self.shared[token] = text.encode("utf-8")
        return f"{self.address()}/{token}/subtitles.{ext}"

    async def webvtt_for(self, video):
        """The subtitles of this Video as text for a browser, or empty. Without them it still plays."""
        if not video.subs:
            return ""
        try:
            text = webvtt(await self.read_subtitles(video.subs))
            return shift_subtitles(text, video.delay) if video.delay else text
        except Exception as e:
            self.log("could not load the subtitles:", describe(e))
            return ""

    async def read_subtitles(self, url):
        """Fetch subtitles, and turn them into text, whatever they were written in."""
        async with media.fetch(self.session, url, timeout=aiohttp.ClientTimeout(total=8)) as r:
            r.raise_for_status()
            raw = await media.read_all(r, 5_000_000)
        if raw is None:
            raise RuntimeError("Subtitle file is too big")
        for encoding in ("utf-8-sig", "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "cp1252", "latin-1"):
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if "-->" not in text and "[Script Info]" not in text:
            raise RuntimeError("Unknown subtitle format")
        return text


def app_link(video, subs):
    """A link that opens VLC with this video. Only this kind can carry subtitles."""
    link = f"vlc-x-callback://x-callback-url/stream?url={quote(video, safe='')}"
    return link + (f"&sub={quote(subs, safe='')}" if subs else "")


def original(link):
    """Stremio hands its player a converted playlist for some videos. VLC can play the original."""
    parts = urlsplit(link)
    return parse_qs(parts.query).get("mediaURL", [link])[0] if parts.path.startswith("/hlsv2/") else link


def from_cast(uri):
    """The Video that Stremio's cast button asks for, and where it starts."""
    # Stremio casts a converted version of the video. Its link names the original, which VLC plays better.
    query = parse_qs(urlsplit(uri).query) if "/transcode" in urlsplit(uri).path else {}
    first = lambda key: (query.get(key) or [""])[0]
    number = lambda key: float(first(key)) if re.fullmatch(r"-?\d+(\.\d+)?", first(key)) else 0.0
    return Video(first("video") or uri, first("subtitles"), number("subtitlesDelay") * 1000), number("time") * 1000


def converted_link(video, subs, delay, audio, start):
    """Stremio's own converter, which can draw subtitles into the picture and pick an audio track."""
    query = {"video": video, "time": round(start / 1000)}
    if subs:
        query.update(subtitles=subs, subtitlesDelay=delay / 1000)
    if audio:
        query["audioTrack"] = audio
    return f"{stremio.SERVER}/casting/transcode.mp4?" + urlencode(query)


def webvtt(text):
    """Subtitles in the only kind that a browser reads."""
    if text.lstrip().startswith("WEBVTT"):
        return text
    if "[Script Info]" in text:
        lines = []
        for m in re.finditer(r"^Dialogue:[^,]*,\s*(\d+):(\d\d):(\d\d)\.(\d\d),\s*(\d+):(\d\d):(\d\d)\.(\d\d),(?:[^,]*,){6}(.*)$", text, re.M):
            words = re.sub(r"\{[^}]*\}", "", m[9]).replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ").strip()
            if words:
                lines.append(f"{int(m[1]):02}:{m[2]}:{m[3]}.{m[4]}0 --> {int(m[5]):02}:{m[6]}:{m[7]}.{m[8]}0\n{words}\n")
        return "WEBVTT\n\n" + "\n".join(lines)
    # Two different programs write a comma or a point, and some leave out the hours
    timing = re.compile(r"(\d+:\d\d:\d\d|\d\d:\d\d)[,.](\d{3})")
    return "WEBVTT\n\n" + "\n".join(timing.sub(r"\1.\2", line) if "-->" in line else line for line in text.splitlines())


def shift_subtitles(text, ms):
    """Move every time in a subtitle file."""
    def move(m):
        h, mi, s, sep, f = int(m[1] or 0), int(m[2]), int(m[3]), m[4], int(m[5])
        t = max(0, ((h * 60 + mi) * 60 + s) * 1000 + f + int(ms))
        return f"{t // 3600000:02}:{t // 60000 % 60:02}:{t // 1000 % 60:02}{sep}{t % 1000:03}"
    return "\n".join(re.sub(r"(?:(\d+):)?(\d\d):(\d\d)([.,])(\d{3})", move, line) if "-->" in line else line for line in text.splitlines())
