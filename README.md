# Stremio to Apple TV

A small Windows app that plays what you play in Stremio in VLC on your Apple TV. No cast button needed.

- Play, pause, skip and stop from Stremio, from the app or with the Apple TV remote. They follow each other.
- Subtitles from Stremio's add-ons, another audio track, and the next episode.
- Works on your own network. It only runs while its window is open and never starts by itself.

## Install

1. Download `Stremio-to-Apple-TV.zip` from the [latest release](../../releases/latest) and unpack it.
2. Install VLC on the Apple TV and switch on Remote Playback in it.
3. Open the app and follow `README.txt`. Windows may warn, because the app isn't signed: choose **More info**, then **Run anyway**.

You need Windows 10 or 11, Stremio 5, and an Apple TV with VLC.

## Updates and privacy

When it opens, the app asks GitHub for the newest version. If there is one, you choose Yes, No, or Ignore this update. It only accepts a file from this page with the size and SHA-256 that GitHub lists, and it keeps the version before.

The app collects nothing. Your Apple TVs and their pairing keys stay in `%APPDATA%\stremio-appletv.json` on your PC. Don't share that file.

## Build it yourself

On Windows with Python 3.12:

```
python -m pip install --no-deps --only-binary :all: -r requirements.txt
python -m unittest discover tests
python build.py
```

A new version: change `version.py`, describe it in `CHANGELOG.md`, and push a tag such as `v1.0.1`. GitHub builds a draft release, which only goes out once it is published.

Not made by or connected to Stremio, VideoLAN or Apple.
