# Stremio to Apple TV

A small Windows app that plays what you play in Stremio in VLC on your Apple TV. No cast button needed.

- Play, pause, skip and stop from Stremio, from the app or with the Apple TV remote. They follow each other.
- VLC stays open for as long as the app is open, and the app always says what is going on.
- Subtitles from Stremio's add-ons, another audio track, and the next episode.
- Your phone as the remote, iPhone or Android: scan a QR code in the app, nothing to install.
- Works on your own network. It only runs while its window is open and never starts by itself.

## Install

1. Download `Stremio-to-Apple-TV.zip` from the [latest release](../../releases/latest) and unpack it.
2. Install VLC on the Apple TV and switch on Remote Playback in it.
3. Open the app and follow `README.txt`. Windows may warn, because the app isn't signed: choose **More info**, then **Run anyway**.

You need Windows 10 or 11, Stremio 5, and an Apple TV with VLC.

## Updates and privacy

When it opens, and every hour after that, the app asks GitHub for the newest version. If there is one, you choose Yes, No, or Ignore this update. It only accepts a file from this page with the size and SHA-256 that GitHub lists, and it keeps the version before.

A phone only gets in with its own key, which it gets by scanning the QR code, and only from your own network. The connection between the phone and the PC isn't encrypted, so only use it on a network you trust.

The app collects nothing. Your Apple TVs and their pairing keys stay in `%APPDATA%\stremio-appletv.json` on your PC. Don't share that file.

## The code

The repository opens as an IntelliJ IDEA project: see [docs/intellij.md](docs/intellij.md).

## Build it yourself

On Windows with Python 3.12:

```
python -m pip install --no-deps --only-binary :all: -r requirements.txt
python tests/run.py
python build.py
```

A new version: change `app/version.py` and describe it in `CHANGELOG.md`. GitHub then builds a draft release, which only goes out once it is published.

## How long does a phone stay connected?

Until you remove it. There is no time limit. Only the QR code itself expires: it works once, for 10 minutes.

| What happens | Does the phone still work? |
| --- | --- |
| You close the app or restart the PC | Yes, as soon as the app is open again |
| The app updates | Yes |
| The phone locks or leaves the Wi-Fi | Yes, it connects again by itself when it is back |
| The PC gets another address, for example after the router restarts | Usually. Close the app and open it again. If the phone still can't find the PC, scan a new code |
| You clear Safari or Chrome | Yes, if you still have the page, a bookmark or the icon on the home screen. The key is in the page's address |
| You lose that page and have no icon | No, scan a new code |
| You press Remove next to the phone in the settings | No, it stops right away |
| You delete `%APPDATA%\stremio-appletv.json` | No, scan a new code. The Apple TVs have to be added again too |

Tip: add the page to the phone's home screen, so you can't lose it. Don't share its address: whoever has it can control your video while on your network.

Not made by or connected to Stremio, VideoLAN or Apple.
