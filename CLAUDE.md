# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Stremio to Apple TV

A Windows app (Python 3.12, an installer or one .exe) that plays whatever is played in Stremio on the PC in VLC on an Apple TV, or on a phone. The owner uses it with real hardware and is not a programmer.

**Current work: [docs/bugs-2.1.0.md](docs/bugs-2.1.0.md).** What the owner found in 2.1.0, and how 2.1.1 fixes it. It is released, and tested by the owner. **What the owner finds goes in the table there, with where it stands: keep that up to date with every change.** [docs/plan-2.1.0.md](docs/plan-2.1.0.md) is the plan behind 2.1.0, a Status tab and watching on a phone: built and published. [docs/bugs-2.0.1.md](docs/bugs-2.0.1.md) is what went wrong with 2.0.1 on the real Apple TV, and how 2.0.2 fixes it: built, tested by the owner and published. [docs/bugs-2.0.0.md](docs/bugs-2.0.0.md) is the round before. [docs/plan-one-program.md](docs/plan-one-program.md) is the plan behind 2.0.0, and is built too.

[docs/plan-codecs.md](docs/plan-codecs.md) is a plan for the kinds of picture and sound on a phone. It waits for the owner's yes: **don't build it yet.**

[docs/plan-1.3.0.md](docs/plan-1.3.0.md) is an older proposal without a yes: **don't build it.**

**How the code works:** [docs/architecture.md](docs/architecture.md). **Where to change what:** [docs/where-to-change.md](docs/where-to-change.md).

**Older documents:** [docs/plan-1.2.0.md](docs/plan-1.2.0.md) is finished, but keeps what was tried and rejected. [docs/bugs-1.2.0.md](docs/bugs-1.2.0.md) and [docs/bugs-1.2.1.md](docs/bugs-1.2.1.md) say what went wrong on a real Apple TV. [docs/plan-1.2.2.md](docs/plan-1.2.2.md) is built, and lists what still has to be seen on a real one.

## The code in short

One asyncio loop, started by `main.serve`. `bridge.js` runs inside Stremio's page and stands in for its PC player. `panel.js` runs there too, and draws the TV switch and the screen in the player. `Follower` (`follow.py`) turns what Stremio wants into calls on a `Screen` (`screen.py`): a `Player` (`player.py`, one per Apple TV) or a `PhonePlayer` (`phone_player.py`, one per phone). A `Player` opens VLC and presses buttons through `appletv.py`, and talks to VLC's websocket through `vlc.py`. VLC then fetches the video from this PC (`share.py`, `media.py`). A `PhonePlayer` writes down what the phone's page (`watch.js`) should play, and `converter.py` gets the film from Stremio's own server in pieces that a phone can play. `Manager` owns all of these and builds the status that the window and phones draw.

- Every command, wherever it comes from, goes through `Controls.do`. Every message comes from `situation.message`.
- `state()` of a screen is worked out, never set. Only `Vlc.turn` changes `Vlc.phase`.
- Each new video or stop gets a new `Player.generation`, and work for an older one ends by itself.

## Rules from the owner

1. **Plan first** before a big change. When something is unclear, ask.
2. **No duplicate methods.** Before writing one, search for one that does it. Shared behaviour lives in one place: one way to pause, one to skip, one to close a video, one place that decides which message is shown. If two methods look alike, merge them in the same change.
3. **VLC opens when someone picks a TV. It closes when the app closes, or when someone picks "This PC" again. In between it never closes.** Every start of the app begins on "This PC", and nothing on a TV is touched before someone picks it. Only a person changes which TV is picked. Skipping, another audio track, other subtitles, the next episode: never leave VLC. If VLC crashes, open it again at the same spot. One exception: when VLC doesn't say within 12 seconds that it closed a video, it hangs. Then the app goes to the home screen and opens it again.
   Picking a phone never opens VLC. A phone that locks, or whose page closes, pauses the film and keeps its spot. It stays picked.
4. **The laptop wins.** What is done on the laptop overrides the phone and the TV remote.
5. The app never starts by itself, also not with Windows, and never runs in the background. It opens Stremio. Stremio's own shortcuts open it too, if the owner chose that. Closing Stremio closes everything: the video, VLC and the app. Minimizing, a dropped link and an update of Stremio don't.
6. Safe, and only on the home network, and only once someone picks a TV, looks for one or connects a phone (`Manager.use_network`). Never make anything reachable from outside, and never open the controls to a device that isn't paired.
7. Speed matters: starting, switching and 30-second skips.
8. Audio and subtitles from add-ons must keep working. No "skip intro" button.
9. The window looks modern and calm. Every message is short and plain, with at most one main button.
10. **A release goes out only after the owner's yes.** Also when you could press Publish yourself.
11. **Never connect to or test on the owner's real Apple TV**, and don't ask the owner to test on it for you. Use the automatic tests and the stand-in for VLC. The owner's PC, Stremio and VLC for Windows may be used. But never start `app\main.py` or the .exe there without the lock of `tests/only_this_pc.py`: even with an empty settings file, the app searches the home network for VLC. What only a real Apple TV can show goes in the plan under "Not checked on a real Apple TV"; never call it confirmed.
12. Keep replies to the owner short and in plain words: what works now, and what they should do.
13. Every change also updates the list of features ("Features, and where they are" in `docs/architecture.md`, and the list at the top of `README.md` when a user notices it), `docs/where-to-change.md` when something moved, `README.txt` and `CHANGELOG.md`. A change isn't finished before that.

## Rules for safety

- Every page checks who asks (address, Host, Origin), and only a paired phone comes in from the network. This is in `server.guard`.
- Stremio's page may only ask for a fixed list of commands with checked values (`SAYS` in `follow.py`). It never gets keys, the log, a pairing code or the address of our window, and never talks to our http server.
- Titles, names and everything from add-ons are text, never HTML or code: `textContent` in a page, `json.dumps` for what goes into one.
- The debugging port is random, on this PC only, never switched on for good, and never opened to websites.
- Installer and updates: only from our own GitHub release, checked, after a yes, without administrator rights. Shortcuts: only Stremio's own, for this user, and always put back.
- Checks happen when linking, pairing and updating, not on each skip or piece of video.
- Log errors with `base.describe`, not their whole text.

## This repository is public

- **No personal information**, in code, docs, commits, issues or test data: no names, email addresses, names of TVs, rooms or networks, home addresses, video titles that someone watched, or links to private sessions. Only the GitHub name `maxxam230` may show.
- Commit with the no-reply address. Check before the first commit:
  ```
  git config user.name maxxam230
  git config user.email 26502843+maxxam230@users.noreply.github.com
  ```
- Links to videos and add-ons can hold a private key. Log only through `base.log`, which leaves links out, and send errors to the window through `without_links`.
- Never commit `stremio-appletv.json`: it holds the pairing keys.

## Commands (Windows)

```
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install --require-hashes --no-deps --only-binary :all: -r requirements.txt
.venv\Scripts\python tests\run.py
.venv\Scripts\python tests\measure.py
.venv\Scripts\python build.py                  # needs Inno Setup 6 (ISCC on the path, or its place in the variable ISCC)
```

`tests/run.py` runs all tests side by side, in about a minute. While working, give it a part of a name: `tests\run.py test_situation`, or `tests\run.py FromStremio.test_next_episode`. There is no linter.

The automatic tests only try `page.py` in Edge, and `bridge.js` and `panel.js` outside Stremio. After a change in one of them, also run `tests\real_stremio.py`. It opens the real Stremio on this PC and closes it again, so Stremio has to be closed first.

`tests/measure.py` plays, skips and switches on `tests/fake_vlc.py`, the stand-in for VLC, and shows how long each step takes. The owner starts the app with `app\main.py`; an agent does not (rule 11).

Every test file imports `only_this_pc` first. It refuses every connection that leaves this PC and every search for Apple TVs, and uses an empty settings file. Never work around it.

## Releases

`app/version.py` holds the version. A push to `main` runs the tests, builds the .exe and starts it. If that version has no release yet, it makes a **draft** with the text from `CHANGELOG.md`. The owner publishes it on the Releases page. A pull request is tested and built too, but makes no release. A push to another branch builds nothing, and neither does a change in only `docs/`, `.idea/`, `CLAUDE.md`, `README.md` or `.gitignore` (`paths-ignore` in `build.yml`).

- Change `VERSION` only when everything is finished, in the last commit.
- A published version can't be changed any more (immutable releases). A fix needs a new number.
- The names `Stremio-to-Apple-TV.exe`, `Stremio-to-Apple-TV.zip` and `Stremio-to-Apple-TV-Setup.exe` must stay: older versions look for them. Never give the installer the name of the .exe. The `AppId` in `installer.iss` must stay too.
- Don't upload builds as Actions artifacts, the storage quota is full. The files go to the job that makes the draft through the cache, with their SHA-256.
- A new version of a package needs its new checksum in `requirements.txt`. Build steps are fixed to a full commit.

## Style

- Plain Python, asyncio, no new packages without a good reason: each one ends up in the .exe. The window is plain HTML, CSS and JavaScript, without a framework.
- Short methods, plain English names, comments that say why. Times are in milliseconds unless the name says otherwise.
- Write `base.PORT` and `base.CONFIG`, never import those two by name: they change while running.
- New behaviour comes with a test in `tests/`. Tests must not need a network, an Apple TV or Stremio.
- The changelog is for users: what they notice, no code words.

## Traps that cost time before

- VLC 3.7.4 **crashes** when its websocket gets `ended` during a video. Close a video with the remote's `menu` button and use `ended` only as a last resort.
- Sending `seekTo` before VLC knows the length ends the video or crashes VLC.
- Sending `openURL` while VLC is still closing its player gives sound without a picture.
- VLC answers `playing` with nothing at all until its first video. After that it answers `{}` for as long as it is open: paused, loading, and also **without a video, in its own menu**. So `{}` never means that there is a video.
- VLC says `play` when it starts to open a link, also when the link doesn't work. Only a time that moves means that there is a picture.
- A video that ran out leaves VLC without a picture for the next one: sound, but a black screen. So close it just before its end (`Player.finish`).
- After this PC slept, every clock jumped ahead and connections that look fine are dead. Call `Manager.notice_sleep` before concluding anything from how long something took.
- Pressing `menu` once too often leaves VLC. Press it once, only for a video that was seen, and wait for `ended`.
- `ended` is the only proof that VLC closed a video. A video that is sent sooner plays without its screen: sound, but no picture. VLC's messages are the same then, so the app can't notice it.
- In VLC's player, `select` is play and pause. Never press it once VLC has the video.
- VLC keeps its last video after closing it. `play` without a video starts that one again: old sound, no picture. So never send `play` or `pause` to a VLC without a video.
- A VLC that answers can be in the background, and a video that is sent there has no picture. Only the TV's own answer to opening VLC says that it is in front.
- Stremio says `pause: false` right after every `loadfile`, in the same breath. That is no person.
- A layer of ours outside Stremio's player makes Stremio think that the mouse left. Then it hides its bars at once. So in the player, everything of ours hangs inside it.
- VLC can pause by itself while a video opens. Never take a pause for someone's wish without `Player.heard`.
- Send Stremio one length per video. When it changes by a second, or is empty for a moment, Stremio takes it for live television and switches its bar off.
- aiohttp rewrites links (`%28` becomes `(`) and calls itself Python. Servers can refuse that with a 403. Ask for the links of add-ons with `media.fetch`, and make sessions with `media.new_session`.
- Stremio's page has several fibers and state shapes; `videoState` in `bridge.js` searches for them. A change there can only be checked in the real Stremio, so keep those small and tell the owner that it is unchecked.
- Stremio has rules for every `div`, such as `overflow: hidden`. They also hold for the outer element of our layers and win from `:host`, so its place is written in `style` (`layer` in `panel.js`).
- A phone only lets a film play by itself in an element that someone tapped before. Never replace the film element in `phone.html`, also not for the next episode.
- A film element also pauses by itself: for another film, a skip, the end, and when the phone locks. Look a moment later whether it was a person (`watch.js`).
- Stremio only keeps an audio track that came through the function of its own menu. Any other one it changes back for each new list of tracks. So `tv.pick` calls that function (`tv.audio` in `bridge.js`).
- Stremio's PC player takes one option with `loadfile`. With `start=+90,aid=2` it plays nothing at all, and says nothing about it. So the audio track goes there once it has its tracks (`tv.wants`).
- Stremio's PC player only says what changes. A next film with the same audio track or pause gives no message about those.
- An iPhone refuses `webkitEnterFullscreen` while a film loads, too long after a tap, and while it is busy with the last time. It also says `webkitDisplayingFullscreen` for the small window. So ask for `webkitPresentationMode`, and always have the film over the whole page as the other way (`enter` in `watch.js`).
- Stremio's converter answers with an error for a piece that it gives up after a skip. One error ends the film on a phone, so `Converter.read` asks again.
- Apple plays no HEVC that is called `hev1`, only `hvc1`. An iPad says that it is a Mac.
- PyInstaller: a new data file has to be added to `build.py`, and is found with `base.resource`.

More of these, with what was tried and rejected, are at the end of [docs/plan-1.2.0.md](docs/plan-1.2.0.md).
