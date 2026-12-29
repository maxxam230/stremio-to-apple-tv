"""Plays what this app sends in the real VLC for Windows, without a window: python tests/real_vlc.py

VLC for Windows can't be controlled like the one on an Apple TV, so this only checks what it receives: that VLC can
read it, hears the chosen audio track, and can start halfway. It needs VLC, and the ffmpeg that comes with Stremio.
"""
from stage import Stage  # first: it locks the network and the settings file
import asyncio
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from aiohttp import web

import media
from fake_vlc import HERE

VLC = Path(os.environ["ProgramFiles"]) / "VideoLAN" / "VLC" / "vlc.exe"
FFMPEG = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Stremio" / "ffmpeg.exe"
SECONDS = 60


def make(film):
    """A film with a high tone in its first audio track and a low one in the second, which the file prefers."""
    tones = [part for hz in (2000, 200) for part in ("-f", "lavfi", "-i", f"sine={hz}:d={SECONDS}")]
    subprocess.run([str(FFMPEG), "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s=320x180:r=25:d={SECONDS}", *tones, "-map", "0", "-map", "1", "-map", "2",
                    "-c:v", "mpeg4", "-g", "25", "-c:a", "aac", "-disposition:a:0", "0", "-disposition:a:1", "default", str(film)], check=True)


def tone(sound):
    """The pitch of a .wav file, from how often it crosses zero."""
    data = sound.read_bytes()
    channels, rate = int.from_bytes(data[22:24], "little"), int.from_bytes(data[24:28], "little")
    body = memoryview(data[data.index(b"data") + 8:][:rate * channels * 2]).cast("h")[::channels]
    return sum((a < 0) != (b < 0) for a, b in zip(body, body[1:])) / 2 / (len(body) / rate) if len(body) > 1000 else 0


async def play(link, sound, at):
    """Two seconds of it in VLC. Returns the pitch that was heard."""
    out = "#transcode{acodec=s16l,channels=1,samplerate=16000}:std{access=file,mux=wav,dst='%s'}" % sound.as_posix()
    run = await asyncio.create_subprocess_exec(str(VLC), "-I", "dummy", "--dummy-quiet", "--no-one-instance", "--no-sout-video", f"--start-time={at}", "--run-time=2", f"--sout={out}", link, "vlc://quit")
    try:
        await asyncio.wait_for(run.wait(), 25)
    except asyncio.TimeoutError:
        run.kill()
        return 0
    return tone(sound) if sound.exists() else 0


async def main():
    s = Stage()
    await s.start()
    good = True
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        folder = Path(folder)

        async def check(kind, track, at):
            film = folder / f"film.{kind}"
            app = web.Application()
            app.router.add_static("/", folder)
            port = await s.serve(app)
            source = media.Source(s.session, f"http://{HERE}:{port}/{film.name}")
            if track:
                assert await source.only_audio(track), "the audio track could not be chosen"
            sent = web.Application()
            sent.router.add_get("/video." + kind, source.send)
            heard = await play(f"http://{HERE}:{await s.serve(sent)}/video.{kind}", folder / f"{kind}{track}{at}.wav", at)
            source.close()
            right = abs(heard - {1: 2000, 2: 200}[track]) < 100
            print(f"  .{kind}, audio track {track}, from {at:>2} s: heard {heard:.0f} Hz, {'right' if right else 'WRONG'}")
            return right
        await asyncio.gather(*(asyncio.to_thread(make, folder / f"film.{kind}") for kind in ("mkv", "mp4")))
        good = all(await asyncio.gather(*(check(kind, track, at) for kind in ("mkv", "mp4") for track in (1, 2) for at in (0, 40))))
    await s.stop()
    return good


if __name__ == "__main__":
    sys.exit(not asyncio.run(main()))
