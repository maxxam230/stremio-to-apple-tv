# Plan for version 2.1.0: a Status tab, and watching on a phone

> **For the agent that builds this.** Start here. The owner asked for this plan on 30 December 2026. It replaces the line "Watching on the iPhone: the owner wants to wait with it" in `plan-one-program.md`.
>
> **Status: nothing is built.** It was made by reading the code at commit `bb5202a` (2.0.1) and the source of Stremio's own web player. Nothing was run. What is marked **[check]** is an assumption: step 1 finds out.

## Start here

1. **Is 2.0.2 finished?** The owner tested 2.0.1 and five fixes go into 2.0.2 first (`docs/bugs-2.0.1.md`). Don't start before the owner has published that, or says to go on. Never mix those fixes into this branch.
2. Read `CLAUDE.md`, `docs/architecture.md`, `docs/where-to-change.md`, and this file to the end.
3. `git switch main && git pull && git switch -c phone-screen`.
4. Run `tests\run.py` and `tests\measure.py` once, and write the results under "Numbers" below.
5. Work through the steps from top to bottom. Each step ends with its tests passing, the docs updated, its boxes ticked here, and a commit.
6. **Stop and ask the owner** where it says STOP or **Ask**, and when something in the code contradicts this plan.

While working, run only the tests that a change touches. Run the whole suite at the end of steps 2, 4 and 7.

## What the owner gets

- A **Status** tab in the settings that shows how every connection is doing.

- The menu at the top right of Stremio also lists a paired phone, for as long as its page is open: "This PC", the Apple TVs, "iPhone".
- On the phone itself, that choice is called "This phone".
- Pick it, and Stremio's video plays on the phone, in the page that it already has. Nothing to install, on iPhone and Android.
- The PC stays the host: it gets the video, converts what the phone can't play, and sends it over the home network.
- Everything else works as with a TV: pause, skip, subtitles, audio, the next episode, and moving a playing video between PC, TV and phone at the same spot.

**Not in this version:** a real app, watching away from home, downloading, two screens at once, volume from the PC (an iPhone doesn't allow it), and playing on with the phone locked.

## Choices already made

| Choice | Why |
| --- | --- |
| Play in the phone's own `<video>`, on the existing phone page | One page for iPhone and Android. An iPhone app needs a Mac and a yearly fee. |
| Always HLS from Stremio's own server (`/hlsv2/…/master.m3u8`) | It is what Stremio's own web player uses when a browser can't play a file. One way for every file. Unlike `/casting/transcode.mp4`, it should allow skipping **[check]**. |
| No hls.js, no new package | Safari and Chrome on Android are expected to play HLS themselves **[check]**. |
| Stremio's server reads the video through our own `/share` link, not the add-on's link | See "The one trick" below. |
| The PC says what *should* play, and the phone makes that true | A phone drops its connection all the time. When it is back, it reads the same order again, and nothing is lost. |
| A tap on the phone goes through `Controls.do`, as it does now | "The laptop wins" and the log keep working, without a second way to pause. |

### The one trick

`Links.link` already gives a link on this PC, behind which `media.Source` loads ahead and hides the other audio tracks. Give **that** link to Stremio's converter as `mediaURL`. Then, without new code:

- another audio track works through `Links.pick_track`,
- a debrid or add-on link never appears in a playlist that the phone reads,
- a refused link gives the same clear message, through `Links.ask`,
- `media.fetch` keeps strict servers happy.

`server.guard` already lets this PC's own addresses use `/share/`, so nothing has to be opened up for it.

## How it fits together

```
Stremio page -- bridge.js (unchanged) -- Follower -- Controls
                                            |
                          Screen (new: what every screen shares)
                            |                          |
                 Player (Apple TV, VLC)      PhonePlayer (new)
                                                       |
     phone page  <-- status with "order" (SSE) --------+
     phone page  --> POST playing: what <video> does --+
     phone page  <-- /phone/<key>/video/<token>/… <-- Stremio's server <-- /share/<token> <-- media.Source
```

### `Screen`, the shared base class

`Follower`, `Controls`, `Manager` and `window.command` call these on a player, so both kinds need them:

`id`, `name`, `kind`, `links`, `lengths`, `wanted`, `shown`, `started`, `paused`, `stopping`, `state()`, `place()`, `length()`, `is_active()`, `is_preparing`, `settling()`, `open()`, `make_ready()`, `play()`, `pause()`, `go()`, `skip()`, `stop()`, `halt()`, `reload()`, `distrust()`, `wish()`, `insist()`, `volume()`, `leave()`

Move to `Screen` what is the same for both: `log`, `say`, `begin`, `check`, `attempt` (with the table of troubles as a class attribute), `wish`, `skip`, `length`, `is_preparing`, `is_active`, `stop` and `_stop`. **Move, don't copy.** What is about VLC or the remote stays in `Player`.

### Places that look inside an Apple TV

These read `.vlc`, `.remote` or `.tv` from outside `player.py`. Give `Screen` a method for each, so that nobody outside has to ask what kind it is:

| Where | Reads | Becomes |
| --- | --- | --- |
| `Follower.tell` | `p.vlc.lost`, `p.vlc.why` | `p.lost`, `p.why` |
| `Manager.message` | `vlc.*`, `remote.paired` | `p.tell_facts(facts)` |
| `Manager.panel`, `status` | `p.tv["id"]`, `vlc.status()`, `vlc.title` | `p.row()` and `p.title` |
| `Manager.player` | `p.tv["id"]` | `p.id` |

`Manager.players` stays the list of **Apple TVs only**. These depend on that, and must never see a phone: `server.guard` for `/share/`, `dlna.py`, `keys.py`, `keep_ready`, `warm_up`, `close_other`, `refresh_addresses`, `add`, `scan`.

New: `Manager.screens()`, the Apple TVs and the phones. For: `player(id)`, `is_playing`, `status`, `message`, `leave_tvs`, `Controls.player`, `share.py`.

### `PhonePlayer`, in a new file `phone_player.py`

One for each paired phone, made at the start and when a phone is paired, removed in `Phones.remove`.

- **`order`**: what the phone should do. Only the PC changes it.
  `{number, video, subs, at, paused, jump: {number, to}}`, or `None` for nothing.
  `number` is the generation. `video` and `subs` are addresses below `/phone/<key>/`, never a link from outside.
- **`said`**: the last thing the phone told, and when.
  `{number, state, time, duration, ended, error}`. Something about another `number` is thrown away.
- **`state()`** is worked out from those two and never set, like in `Player`:
  no order: `stopped`. Not heard for this number yet: `loading`. Otherwise what the phone said.
- **`place()`** counts on from the last time that was heard, while it plays.
- **`open(video, start)`**: the same link and audio, but other subtitles or timing: only change `order.subs`, and the film goes on. Anything else is a new number.
- **`pause`, `play`, `go`** only change `order`. They never wait for the phone.
- **`lost`**: the page is gone during a video. The video counts as **paused** where it was. The phone stays chosen, because only a person changes that (rule 3).

`Follower.target` falls back to "pc" when `Manager.player` doesn't know the id. So `Manager.player` has to find a chosen phone **also when it isn't connected**. Only the lists hide it.

### New routes, all in `phone.py`

They all sit below `/phone/{key}/`, so `Phones.may_enter` guards them already.

| Route | What |
| --- | --- |
| `POST /phone/{key}/playing` | What the `<video>` does. At each change, and once a second while it plays. |
| `GET /phone/{key}/video/{token}/{path}` | The playlist and its pieces, passed on from Stremio's server with `media.relay`. |
| `GET /phone/{key}/subs/{token}` | The subtitles as WebVTT. |

The order goes along in the status that the phone already hears (`Phones.status`), and only to the phone that it is for.

## Safety rules for this part

- [ ] **The phone never decides what Stremio's server is asked.** The PC keeps the whole address and its query with the token, and ignores every query that the phone sends. Otherwise a phone could let the PC open any address. Test: `?mediaURL=http://…` from the phone changes nothing.
- [ ] `path` only matches the shapes that step 1 finds, with a strict pattern. No `..`, no `%2e`, no second host.
- [ ] A token only works for the phone that it was made for, and only until the next video (`links.shared`).
- [ ] `/share/` stays closed for phones. Stremio's port 11470 is never opened to the network.
- [ ] What the phone says gets checked like what Stremio's page says. Let `follow.understood` take the table as an argument, and use it for both.
- [ ] What the phone can play (`can`) is a list of words from a fixed set, because it ends up in an address.
- [ ] A phone that is removed gets no more pieces, also halfway through a film.
- [ ] No titles, links or tokens in the log.

## The steps

### Step 0: the Status tab

The owner asked for this apart from the phone, so it comes first and also works without it. A fifth tab in our window, `window.html` and `window.js`. One row for each connection, with a coloured dot, a name and one short line:

| Row | Good | Not good |
| --- | --- | --- |
| Stremio | Connected | Not linked, or closed |
| Each Apple TV | Connected, VLC is open | Can't be reached, not paired, or Remote Playback is off |
| Each phone | Connected now | Not connected, and when it last was |
| Home network | On, and Wi-Fi or cable | Off until you pick a TV or connect a phone (that is normal, so grey) |
| Internet | GitHub answered at (time) | No answer |
| The video, only while one plays | Loaded far enough ahead | The stream is slow |

- [ ] Most facts are there already: `Follower.state` and `on`, `remote.paired` and `remote.atv`, `Vlc.status`, `Player.trouble`, `Manager.on_network`, `base.networks`, `Updates.look`, `Source.loaded`. Only which phones are connected is new: count open pages in `Phones.tell`. Step 3 uses the same count, so make it once.
- [ ] One method that makes the rows, next to `Manager.status`, with the words in `situation.py`. The page only draws them.
- [ ] It only shows what is known. It never opens VLC, wakes a TV or goes on the network by itself.
- [ ] A colour is never the only sign: the words say it too.
- [ ] Only in the window on this PC. A phone and Stremio's page don't get it.
- [ ] Five tabs have to fit in the narrowest window (420 wide).
- [ ] The dot on the switch in Stremio stays as it is: only for a real problem.
- [ ] Tests, docs, and a picture for the owner. The owner may want this out on its own as 2.1.0. Then watching on a phone becomes 2.2.0. **Ask.**

### Step 1: find out if it works, before building

Make a small script in `tests/` that is run by hand (`real_phone_video.py`), with Stremio open on the PC and a made-up film. No changes in `app/`. Use the lock of `tests/only_this_pc.py`.

Stremio's own web player asks for:
`/hlsv2/<random id>/master.m3u8?mediaURL=…&videoCodecs=h264&audioCodecs=aac&maxAudioChannels=2`, with `videoCodecs` and `audioCodecs` once for each thing that can be played.

Find out, and write the answers in the table:

| Question | Answer |
| --- | --- |
| Does it accept a `mediaURL` on `127.0.0.1` with our `/share` token? | |
| Which addresses are in the playlists? Relative? With a query? | |
| Does the playlist cover the whole film at once, so that skipping works? How long does a skip to 1:00:00 take? | |
| Is the picture copied when the phone can play it, and only converted otherwise? | |
| With a track hidden by `Source.only_audio`, does it leave that track out? | |
| How does a conversion stop when nobody watches? Is there an address for that? | |
| Does `/subtitles.vtt?from=<our link>` turn `.srt` and `.ass` into WebVTT? | |
| Processor use for 1080p H.264, 1080p HEVC and 4K HEVC | |
| Seconds until the first piece | |

- [ ] Table filled in.
- [ ] A test page for the owner's phone, on the home network, with only this made-up film: does it start, skip, show subtitles, and go full screen? On an iPhone, and on Android if there is one. **The owner tries it, not you.**

**STOP.** Show the owner the results in a few plain sentences. If skipping doesn't work, or an iPhone won't play it, don't build around it: say so and discuss it.

### Step 2: clean up first

Small, without anything that the owner notices. Behaviour stays the same, so the existing tests keep passing. Change a test only when a name moved.

- [ ] `Screen` made, and `Player` built on it.
- [ ] The places in the table above no longer look inside an Apple TV.
- [ ] `Manager.screens()`.
- [ ] **One place that says which screen is meant.** Now there are three that each work it out in their own way: `Controls.player`, `Manager.message` (`cast`) and `Manager.status` (`busy`).
- [ ] **One place for "Stremio is still starting".** `launched < 30` is in both `Follower.run` and `Follower.look`.
- [ ] "Season 1, episode 2" is made in both `panel.js` and `phone.js`. Make it once, for example in `icons.js`, which both load, and give that file a fitting name if it is no longer only about icons. Mind `build.py`, `page.py` and `window.pages`.
- [ ] `docs/architecture.md` names methods that are gone: `Player.ask` and `Player.subtitles` are now in `Links`, and `Player.casting` is `links.from_cast`.
- [ ] `tests\measure.py`: not slower than before.

Found more? Write it under "Audit" below. Fix it here only when this feature touches it.

### Step 3: the PC's side

Write the failing tests first, with a stand-in for the phone (`tests/fake_phone.py`: listens to the status, does what the order says, and posts what it does) and for Stremio's converter in `stage.py`.

- [ ] `PhonePlayer`, and the three routes.
- [ ] `Links.playlist(video, can)` next to `Links.link`. `Links` only uses `remote` for its `host`: give it something with a `host`, instead of a second class.
- [ ] Subtitles as WebVTT, after `Links.subtitles` has fetched them and moved their times.
- [ ] `Phones.tell` counts which pages are open. A phone is in the lists while its page is open, and for 10 seconds after that. The chosen phone always stays in the lists.
- [ ] Two pages of the same phone: the newest one plays, the other one stops.
- [ ] `Phones.status` needs to know which phone asks: the order is only for that one, and its own name becomes "This phone". A phone doesn't see other phones.
- [ ] The conversion stops when the video stops, the phone is removed, or the app closes.
- [ ] `choose` for a phone: moving to and from it at the same spot, with the methods that are there.
- [ ] `Follower.load`, `tell`, `info_loop` and `bridge.js` need no special case for phones. If one seems needed, `Screen` lacks a method.

### Step 4: the messages

All in `situation.message`. New facts: `kind` (tv or phone), and these troubles:

| Situation | Title | Text |
| --- | --- | --- |
| The browser wants a tap first | Tap Play on the iPhone | The phone only starts after a tap. |
| The page is gone | The iPhone isn't connected | Open its page again. The video waits. |
| The phone can't play it | The iPhone can't play this video | Pick another stream in Stremio. |
| The PC can't keep up | This video is heavy for the PC | Pick a 1080p stream in Stremio. |

- [ ] "Paused on the TV" and "Stopped on the TV" are wrong for a phone. Use the name.
- [ ] "Add your Apple TV" no longer comes first for someone who only has a phone. Look at `Facts.tvs` and `Manager.needs_window`.
- [ ] A test for each row in `test_situation.py`.
- [ ] The whole suite.

### Step 5: the page of the phone

Files: `phone.html`, `phone.css`, `phone.js`, `shared.js` (`drawTvs`), `panel.js`, `window.js`.

- [ ] One `<video playsinline>` that is made once and **never replaced**. A phone allows playing without a tap only on an element that was tapped before, so the next episode depends on it.
- [ ] "This phone" is picked with a tap: use that same tap to unlock the element.
- [ ] When `play()` is refused because there was no tap: a big Play button, and tell the PC.
- [ ] One method that compares the order with the element, and does what differs: another video, a jump, pause or play, subtitles.
- [ ] Pause, play and skip in the phone's **own** full-screen player come back as events. When our order didn't cause them, send the usual `control()`. On "The laptop is in control", go back to the order.
- [ ] After `visibilitychange`: connect again, and follow the order.
- [ ] The picture of the film makes room for the video. The bar, subtitles, audio and next episode stay as they are. A button for full screen, only while this phone plays.
- [ ] Subtitles as a `<track>`, readable, also in an iPhone's full screen.
- [ ] When the app closes or the phone is removed: the video stops, and the page says why.
- [ ] Phones in the switch inside Stremio get a small phone icon. Names are text, never HTML.
- [ ] Tests in a hidden browser, in the way of `test_panel.py`.

Show the owner pictures of the phone page, upright and on its side, and of the menu in Stremio. **STOP** and wait for a yes on how it looks.

### Step 6: the docs

Rule 13: not finished before this is done.

- [ ] `docs/architecture.md`: the picture at the top, the table of files, "One state per part", and under "Features, and where they are" a new **Watching on a phone**. Also "Several Apple TVs" and "Phone remote", which change.
- [ ] `docs/where-to-change.md`: rows for what a phone plays, what it may ask, and what it shows. Check the rows for every method that moved in step 2.
- [ ] `CLAUDE.md`: "Current work", "The code in short", rule 3 (picking a phone doesn't start or close VLC, except for a video that moves), rule 4, rule 6, and the traps that step 1 and 5 found. In rule 11: the owner's phone counts too, only the owner tests on it.
- [ ] `README.md`: the list at the top, what you need, and the part about privacy. `README.txt`: how to do it, and "If it doesn't work".
- [ ] `docs/plan-one-program.md`: its line about watching on the iPhone points here.
- [ ] `CHANGELOG.md`: 2.1.0, what a user notices, without code words.
- [ ] No names, video titles or addresses. This repository is public.

### Step 7: check and finish

- [ ] **Duplicates:** search for every new method if something does the same already. Look at `phone_player.py` next to `player.py`, and `phone.js` next to `panel.js`, `shared.js` and `window.js`.
- [ ] **Dead code:** nothing left that nobody calls.
- [ ] **Safety:** go through "Safety rules for this part" again, with a test for each one.
- [ ] `build.py`: new files under `DATA`. The built .exe starts.
- [ ] The whole suite, `tests\measure.py` next to the numbers from the start, and `tests\real_stremio.py`.
- [ ] `VERSION` 2.1.0 in the last commit. A push to `main` makes a draft. **Stop there: the owner publishes.**

## Tests that must exist

| Test | Proves |
| --- | --- |
| Play on the phone, pause, skip, next episode | The normal way works |
| PC to phone, phone to TV, phone to PC | Same spot, and the last screen stops |
| Another audio track, other subtitles, other timing | Subtitles don't open the film again |
| The page goes away for 30 seconds and comes back | Same spot, still chosen, still paused |
| The page goes away and never comes back | The phone stays chosen, nothing hangs |
| The PC and the phone press at the same time | The laptop wins |
| A late message about the last video | Is thrown away, and the length stays right |
| The phone says "ended" | Stremio goes to the next episode |
| The phone is removed while it plays | Everything stops |
| Someone only uses Apple TVs | Nothing is different, and it isn't slower |
| Every rule under "Safety rules for this part" | |

## Watch out

- An iPhone's volume can't be set from a page, so `volume()` does nothing on a phone.
- A phone in standby stops the page. That is no person who pressed stop.
- Stremio gets **one** length for each video. Take the one from `probe`, not from the phone, which can differ a little.
- Stremio says `pause: false` right after every load. `Follower.play` handles that already, so don't do it again.
- The page is `http`, not `https`. Some browser features don't work there. Look that up before using one.
- `window.keep_telling` sends every 0.2 seconds at most. So a pause from the PC takes about that long.

## The owner's test

1. Open the phone page. The phone appears in Stremio's menu. Close the page, and it goes away.
2. Pick the phone in Stremio and play a film. If the phone asks for a tap, tap once.
3. Pause and skip on the PC, on the phone, and in the phone's full screen.
4. Other subtitles, another language.
5. Let the next episode start.
6. Lock the phone for a minute, and unlock it. The film waits at the same spot.
7. Move the film: PC, phone, Apple TV, phone, PC.
8. Close Stremio. The phone stops.
9. Play on the Apple TV like before. Nothing is different.

## Small choices, already filled in

The owner can change these. Until then, build it like this:

| Question | For now |
| --- | --- |
| Does a phone see other phones in its list? | No, only itself and the TVs |
| What happens when the phone locks? | The film pauses |
| Is the phone chosen again at the next start? | No, every start begins on "This PC" |

## Numbers

| | Before | After |
| --- | --- | --- |
| Tests, and how long they take | | |
| `measure.py`: start, switch, skip | | |
| Phone: from picking to playing | not possible | |
| Phone: a skip | not possible | |

## Audit

What was found on the way and isn't part of this plan:

-

## Not checked on a real phone or Apple TV

Everything, until the owner's test.
