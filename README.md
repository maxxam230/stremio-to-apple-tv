# Stremio to Apple TV

A small Windows app that plays what you play in Stremio in VLC on your Apple TV. No cast button needed.

- Pick the TV at the top right of Stremio. Play, pause, skip and stop in Stremio itself, on your phone or with the Apple TV remote. They follow each other.
- VLC stays open between videos, and Stremio's player always says what is going on.
- Subtitles from Stremio's add-ons, another audio track, and the next episode.
- Your phone as the remote, or as the screen: iPhone, iPad or Android. Scan a QR code, nothing to install.
- A Status tab that shows how every connection is doing.
- Works on your own network, and stays off it until you pick a TV or connect a phone. It closes together with Stremio and never starts by itself.

## Install

1. Download `Stremio-to-Apple-TV-Setup.exe` from the [latest release](../../releases/latest) and open it. It needs no administrator rights. Rather not install anything? Take the `.zip`.
2. Install VLC on the Apple TV and switch on Remote Playback in it.
3. Open Stremio, and pick the TV at the top right. [README.txt](README.txt) says more. Windows may warn, because the app isn't signed: choose **More info**, then **Run anyway**.

You need Windows 10 or 11, Stremio 5, and an Apple TV with VLC or a phone.

## Updates and privacy

When it opens, and every hour after that, the app asks GitHub for the newest version. If there is one, you choose Yes, No, or Ignore this update. It only accepts a file from this page with the size and SHA-256 that GitHub lists.

A phone only gets in with its own key, which it gets by scanning the QR code, and only from your own network. The connection between the phone and the PC isn't encrypted, so only use it on a network you trust.

The app collects nothing. Your Apple TVs and their pairing keys stay in `%APPDATA%\stremio-appletv.json` on your PC. Don't share that file.

## The code

The repository opens as an IntelliJ IDEA project: see [docs/intellij.md](docs/intellij.md).

## Build it yourself

On Windows with Python 3.12:

```
python -m pip install --require-hashes --no-deps --only-binary :all: -r requirements.txt
python tests/run.py
python build.py
```

`build.py` needs [Inno Setup 6](https://jrsoftware.org/isdl.php) for the installer.

A new version: change `app/version.py` and describe it in `CHANGELOG.md`. GitHub then builds a draft release, which only goes out once it is published.

Not made by or connected to Stremio, VideoLAN or Apple.
