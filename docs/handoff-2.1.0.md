# Handoff: where 2.1.0 is, and how to go on

> **For the agent that goes on with 2.1.0.** Read `CLAUDE.md`, then this file, then `docs/plan-2.1.0.md`. Where they differ, this file wins: it is newer.

## Start here

1. Work on the branch `version-2.1.0`. It was made from 2.0.1 (`bb5202a`). Draft pull request 2 belongs to it: GitHub tests each push there on Windows.
2. **2.0.2 comes first.** Once it is on `main` (or on the branch `version-2.0.2`), merge it into this branch before you write anything new. See "Merging 2.0.2" below.
3. Then do "What is left" from top to bottom. Commit and push after each part.
4. Nothing goes to `main`, and nothing is published, before the owner has tested it and says yes.

## Logbook

Keep this up to date after each part: when, what was done, and what was decided.

| When | What |
|---|---|
| 30 December 2026, 03:45 | Paused at the owner's request, so that 2.0.2 can be finished first. The owner asked that the work goes on by itself at 05:20. |
| 30 December 2026, 03:50 | The phone page can play the film: `app/watch.js`, with `phone.js`, `phone.html` and `phone.css`. The phone icon in Stremio's menu (`panel.js`), and one `numberOf` for "Season 1, episode 2" (`icons.js`). **Written, not tried yet.** First thing to do: play a film in a real browser. Chromium from Playwright plays H.264, AAC and HLS, and `server.js` from `Stremio/stremio-shell-ng` runs with Node and ffmpeg (`APP_PATH`, `FFMPEG_BIN`, `FFPROBE_BIN`, `NO_HTTPS_SERVER=1`, `CASTING_DISABLED=1`). Then the owner asked to wait for 2.0.2. |

## What is done

| Part | Where |
|---|---|
| One class for every screen that can play | `app/screen.py`: `Screen`. `Player` (Apple TV) builds on it. Moved, not copied. |
| Nobody outside looks inside an Apple TV any more | `Manager.screens`, `listed`, `player`, `playing`, `take_back`, `leave_screens`; `Player.lost`, `why`, `title`, `row`, `tell` |
| One place that says which screen plays | `Manager.playing`. There were three. |
| One place for "Stremio is still starting" | `Follower.is_starting` |
| A phone as a screen | `app/phone_player.py`: `PhonePlayer` |
| Stremio's converter for a phone | `app/converter.py`: `Converter` |
| Subtitles for a browser | `Links.webvtt_for`, `webvtt` |
| The addresses for a phone | `app/phone.py`: `playing`, `video`, `subtitles`, and `rename` for a phone's name |
| The messages for a phone | `app/situation.py`: `gone`, `tap`, `cannot`, `slow` |

All 246 existing tests passed with this, except one in `test_app.Phone` that expected an error when there is no TV. A phone counts as a screen now, so that test was changed, and **not run again yet**. The phone's side has **no tests of its own yet**, and nothing of it has played a film yet.

## How the phone works

The PC writes down what should play: `PhonePlayer.task`. The phone reads it in its status, and makes it true:

`task`: `{number, video, subs, at, jump: {number, to}, paused, page}`, or nothing. `video` and `subs` are addresses below the phone's own page.

The phone posts to `playing`: `{page, number, state, time, jump, best, can}`, checked with `phone_player.SAYS`. At each change, every second while it plays, and every 4 seconds otherwise, because that is how the PC knows that the page is open. `{…, bye: true}` when the page closes. `page` is a random word for each open page, and also goes in the address of the status (`window?page=…`). A page only obeys a task with its own `page`.

## What the real converter does

Tried with Stremio's own server 4.25.2, from its public repository `Stremio/stremio-shell-ng` (`server.js`, runs with Node and ffmpeg), and made-up films:

- The playlist covers the whole film at once, so skipping works.
- H.264 is only copied, a piece takes 0.1 s. 4K HEVC to 1080p took about 1.8 s for 6 seconds of film on 2 cores.
- `maxWidth` sets the widest picture when it converts. Standard: 1920.
- `/hlsv2/<id>/destroy` stops it. By itself it stops after 2 minutes without a question.
- Only one film at a time (`transcodeConcurrency` 1).
- Every address in a playlist carries the whole question, with the link to the film. `Converter.playlist` takes that out.
- HEVC gets the name `hev1`. Apple only plays `hvc1`, so `Converter.beginning` changes it. **Not checked on an iPhone.** If the phone can't play it, `PhonePlayer.failed` asks for H.264.

## What the owner decided

- iPhone and iPad first, Android too.
- Films are still chosen in Stremio on the laptop. The phone doesn't browse.
- Any connected phone may take the film over. A phone sees itself and the TVs, not other phones. Stremio on the laptop shows every connected phone. A phone is only in the list while its page is open.
- Smooth is the standard: 1080p when it has to be converted. "Best picture" is a choice on the phone.
- When the phone locks, its page closes or a screen drops out: pause and keep the spot. It goes on wherever someone picks. Never go to the PC by itself.
- Tap Play: full screen right away.
- A button for a small floating window (picture in picture). Then the film goes on when you leave the page.
- Double tap left or right: 10 seconds.
- Subtitle size: small, normal, large.
- The next episode starts by itself.
- A phone can get a name of its own, in the settings on the laptop.
- The Status tab and watching on a phone come out together as 2.1.0.
- The owner tests afterwards, so don't stop halfway to ask about looks. The two STOPs in the plan are gone.

## What is left

- [ ] **The phone page** (step 5 of the plan), written but not tried: one `<video>` that is never replaced, one method that compares the task with it, and the choices above. An iPhone has no full screen for a page, only for the video itself (`webkitEnterFullscreen`), so there the double tap and the subtitle size are Apple's own.
- [ ] Written, not tried: the phone in the menu inside Stremio (`panel.js`), with a phone icon. `Manager.panel` sends its `kind` already.
- [ ] The name of a phone in the window: `manage` has `name_phone` already.
- [ ] **The Status tab** (step 0 of the plan), with how much goes over the network. `base.network_kind` says Wi-Fi or cable already.
- [x] "Season 1, episode 2" is made once, in `icons.js`.
- [ ] Tests: everything under "Tests that must exist" in the plan. Start with a stand-in for a phone and for the converter in `tests/stage.py`.
- [ ] A test in a real browser that a film plays, skips and changes its subtitles.
- [ ] The docs and the list of features (step 6), with the three old names in `architecture.md` if 2.0.2 didn't fix those. This file goes away then, and what stays true goes into the plan.
- [ ] Step 7: duplicates, safety, `build.py` (no new data files so far), `VERSION`, and the short test for the owner.

## Merging 2.0.2

Both change the same methods. Watch for:

- `Player._stop`, `halt` and `state` are in `Screen` now, or changed. What 2.0.2 does at the end of a video (`finish`, `_close`, `is_almost_over`) is about VLC, so it stays in `Player`. `PhonePlayer.finish` has the same name and a similar job: make it one.
- `Follower.tell`, `linked`, `look` and `hear`: the way back after a sleep has to work for a phone too.
- Keeping Windows awake has to count for every screen that plays, so with `Manager.playing`.
- `docs/plan-2.1.0.md` can come from both sides.
