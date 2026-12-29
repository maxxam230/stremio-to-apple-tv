# Plan for version 1.2.0

> **Finished.** The owner published 1.2.0 on 29 December 2026. What comes next is in [plan-1.3.0.md](plan-1.3.0.md). Keep this file for the facts and rejected ideas at the end.

> **For the agent that picks this up:** read `CLAUDE.md` and `docs/architecture.md` first. The owner has agreed to this plan, so you can build it without asking for a go. Work from top to bottom and tick the boxes. After each task: run the tests and `tests/measure.py`, check the lines under "On the stand-in", commit, push, and tell the owner what changed. Stop for the owner where a task says so.
>
> **Never connect to or test on the owner's real Apple TV** (rule 11 in `CLAUDE.md`). The owner decided this on 29 December 2026. The owner's PC, Stremio and VLC for Windows may be used. Add what the stand-in can't show to "Not checked on a real Apple TV" at the end.

**Goal:** VLC stays open for as long as the app is open, the app always says clearly what is going on, and the laptop is in charge.

**Approach:** first give the playing code one clear state per part instead of many separate flags. Everything after that builds on it.

## Where things stand

Done and on `main`:

- [x] 1.0.0, 1.1.0 and 1.1.1 were published before this.
- [x] `helper.py` (1,800 lines) is split into the parts in `app/`. Behaviour is unchanged. 23 tests pass.
- [x] IntelliJ project with run buttons (`docs/intellij.md`). Made by hand, **not yet opened in a real IntelliJ**.
- [x] `CLAUDE.md`, `docs/architecture.md`, and a stand-in for VLC (`tests/fake_vlc.py`).

What has a tick below is built.

What the owner saw on real hardware:

- 1.0.0: another audio track, the next episode, and one 30-second skip dropped to the Apple TV home screen, and VLC didn't come back. 1.1.0 should fix this. On the stand-in it works (see Task 0). **Not confirmed on a real Apple TV.**
- The app said "paused with the TV remote" when nobody had touched the remote.
- The app was open with Stremio closed, but showed an old video in VLC instead of saying that Stremio wasn't running.
- 1.0.0 didn't offer the update. Causes, found in the code: the pop-up is hidden while VLC has any video, also an old paused one, and the app looks only once, at the start, without trying again.
- After pausing and playing, the sound seems to start later than the picture. Cause unknown. The app sends a single `play`. The stand-in has no sound, so this can't be looked into without a real Apple TV. Leave it.

## Task 0: a baseline on the stand-in

- [x] `tests/only_this_pc.py`: a lock that keeps every test away from the home network and the real settings.
- [x] `tests/measure.py`: first start, four quick skips, pause, play, another audio track, next episode and stop, on three stand-ins at once.
- [x] Note the numbers to beat (version 1.1.1):

| Step | Normal | VLC quits on the first skip | `menu` does nothing, VLC quits on closing |
| --- | --- | --- | --- |
| First start | 1.2 s | 1.2 s | 1.2 s |
| Four quick skips | 0.8 s | 10.1 s (VLC opens again) | 0.8 s |
| Pause, play | at once | at once | at once |
| Another audio track, at the same spot | 4.5 s | 4.5 s | 7.0 s |
| Next episode | 2.2 s | 2.2 s | 4.8 s |
| Stop | 1.5 s | 1.5 s | 3.0 s (VLC stays closed) |

These seconds are only for comparing with a later run. A real Apple TV takes longer to open VLC and to load.

What this showed:

- Normally all is well: VLC never quits, and never gets a video too soon.
- When VLC quits during a skip, the app opens it again, but only after 6 seconds, and about 6 seconds too far: it keeps counting while VLC is gone. With Stremio's cast button (the backup) it isn't opened again at all. Task 2 fixes both.
- When VLC quits on closing, the next video still plays, but slower. After a stop, VLC stays closed.

## Task 1: one state per part

Files: `vlc.py`, `player.py`, `follow.py`, `dlna.py`, new `tests/test_playing.py`.

Today about ten flags are changed in some fifty places (`active`, `playing`, `opening`, `waiting`, `closing`, `lost`, `settled`, `state`, `showing`, `burned`, `halted`, `hold`, `stopping`, `started`, `over`, `paused`, `choosing`). They can contradict each other.

- [x] First write tests for how it behaves now, with `tests/fake_vlc.py` in the same process: start, pause, play, skip, quick skips, another audio track, next episode, stop, VLC crashes on a skip, VLC crashes on closing. Tidy that file up for this (it was a quick script) and give it a faked `Remote` next to it.
- [x] `Vlc.phase`: `idle`, `opening`, `loading`, `playing`, `paused` or `closing`, set in one method that also calls `on_change`. Everything else (`has_video`, `playing`) is derived from it. While `closing`, only "no video any more" counts.
- [x] `Vlc.why`: how the last video ended: `ended`, `tv` (someone stopped it), `quit` (VLC is gone) or `app`.
- [x] `Player.state()`: `loading`, `playing`, `paused` or `stopped`, derived from "is a video being prepared" and `Vlc.phase`. `dlna.py` translates it to the DLNA words. Nobody sets a state by hand.
- [x] `Player.wanted` becomes a small named tuple (video, subs, delay, audio) plus `shown`. The ten copies of `if generation != self.generation: return` become one `self.check(generation)` that raises `Replaced`.
- [x] `Follower`: a small class `Session` for the current video, with one `stage`: `choosing`, `loading`, `playing` or `over`.
- [x] **One way to do each thing.** `Player` and `Follower` get the same method names: `play`, `pause`, `skip`, `go`, `halt`, `reload`. A new `app/controls.py` has `Controls.do(command, value, source)`, which picks the follower when the video comes from Stremio and otherwise the player. The window, phones, Stremio (`Follower.hear`), hotkeys (`keys.py`) and the cast menu all go through it. That removes the double pause and skip code, and fixes a bug: a pause from the window while a video loads is lost now, because it goes past the follower.
- [x] `Remote.press` and `Remote.open` share one helper with a time limit of about 4 seconds, that drops a stale connection and tries once more. **Never** try `menu` a second time by itself: if the first press did arrive, the second one leaves VLC. "Can't connect" becomes its own error class, `Unreachable`.
- [x] Search for leftovers: no flag or method that nothing uses, no two methods that do the same.

*On the stand-in:* every step from Task 0 works the same or better. Done: no step got slower.

Also found and fixed: while a video was loading, Stop in the window didn't stop it, and a skip was lost. `tests/real_stremio.py` checks the bridge in the real Stremio, and `tests/real_vlc.py` lets VLC for Windows play what the app sends.

## Task 2: VLC stays open, and switching is faster

Files: `player.py`, `vlc.py`, `manager.py`, `main.py`, `follow.py`, `bridge.js`.

- [x] When the app opens and a TV is chosen: wake it, open VLC, connect. With "This PC" chosen, leave the TV alone.
- [x] When the app closes: close the video, then press `home`, but only if VLC still answers. Otherwise someone is using another app. Stremio goes back to the laptop, paused. When the app restarts for an update, close the video but leave VLC open.
- [x] If only Stremio closes: close the video, VLC stays open.
- [x] At play: if VLC is connected and answers `GET /`, send the video right away. Ask the TV to open VLC at the same time, for when it is in the background. Wait for that only if VLC doesn't answer or the TV sleeps.
- [x] Closing a video: press `menu`, wait for `ended` or for silence. Still a video after about 1.2 s: press once more. Only then use the websocket's `ended`. **This was a mistake, and 1.2.1 changed it:** the second press left VLC. See [bugs-1.2.0.md](bugs-1.2.0.md).
- [x] Waiting after closing: `Vlc.CLOSING` is a fixed 1.5 s. VLC sends `ended` when its player starts to disappear, so what is left is only the animation. Too short means sound without a picture, and how short is safe can only be found on a real Apple TV. **So keep 1.5 s**, and look for speed elsewhere.
- [x] VLC quits within a few seconds after a command from the app: say "Opening VLC again…" and go on at the same spot. Now it goes on about 6 seconds too far, because `Vlc.position` keeps counting while VLC is gone, and the cast menu doesn't open VLC again at all. The second time within a minute: stop and say "VLC keeps closing".
- [x] A video of this app that is still in VLC from before (after a crash, or when the laptop slept): remember in the settings that a video was sent, and close it at the next start. Never close a video that came from somewhere else.
- [ ] **Left out, because it got complicated:** load the start of the next episode in the last two minutes. `tv.info` can read the link: `player.nextVideo.deepLinks.player` is `stremio:///player/<stream>/...` once Stremio knows the next stream, and `<stream>` is JSON packed with lz-string (`compressToEncodedURIComponent`). Only for plain `http(s)` links. Keep it in a second `Source`, which `load_ahead` takes over when that link is played. If this gets complicated, leave it out.

*On the stand-in, as tests:* switch audio 5 times, play the next episode 3 times and skip 20 times. VLC never quits, `NOPICTURE` never shows up, and a switch is not slower than in Task 0. When VLC quits on a skip, it opens again at the same spot. Closing the app presses `home` once. When VLC doesn't answer, closing the app presses nothing.

Done. After a crash on a skip, VLC is back in 6 seconds instead of 10, and at the right spot. Also found and fixed: when the PC stood still for a second while VLC was closing a video, the app thought that it was closed and sent the next one too soon.

## Task 3: a clear message for every situation

Files: new `app/situation.py`, `follow.py`, `player.py`, `manager.py`, `window.html`, `phone.py`, new `tests/test_situation.py`.

One function decides which message is shown, for the window and for phones: a title, a line of text and at most one main button. No message texts in `window.html` that depend on the state. Test every row. The highest one that applies wins.

| Situation | Message | Button |
| --- | --- | --- |
| No Apple TV yet | Add your Apple TV | Find Apple TVs |
| Stremio is closed | Stremio is not running. Open it? | Open Stremio |
| Stremio was opened before the app | Stremio has to restart once to link | Restart Stremio |
| Stremio is starting | Opening Stremio… | |
| Not linked after 30 seconds | That didn't work | Try again |
| This Stremio can't be linked | Update Stremio, or use its cast button | Try again |
| Stremio was closed during a video | Stremio was closed | Open Stremio |
| The link drops, but Stremio still runs | Reconnecting to Stremio… (the TV plays on; after 10 seconds it counts as closed) | |
| The Apple TV can't be reached | Can't reach the Apple TV | Try again |
| Remote Playback is off | Switch on Remote Playback in VLC | |
| VLC quits after a command | Opening VLC again… | |
| It quits again within a minute | VLC keeps closing | Try again |
| Someone stops or leaves VLC on the TV | Stopped on the TV (VLC isn't opened again by itself) | Continue |
| VLC plays something that isn't ours | VLC is playing something else (leave it alone) | Close it |
| Another TV is chosen during a video | Moving to the other TV… | |
| "This PC" is chosen | Stremio plays on this PC | |
| VLC is closed and nothing plays | Ready (VLC opens again at the next play) | |
| All good | Ready. Play something in Stremio. | |
| Paused, by anyone | Paused on the TV | |

- [x] The app never restarts Stremio by itself.
- [x] "with the TV remote" disappears everywhere: VLC also pauses by itself, so the app can't know who did it.
- [x] `now` in `Manager.status` is only filled for a video of this app. That way an old video never hides a message again.
- [x] While the link to Stremio is gone, the session stays for 10 seconds. After reconnecting, go on if `window.__tv.load.id` is still the same.
- [x] On a phone: "Connecting…" without Wi-Fi, "Open the app on the PC" when the app is closed, "Stremio is not running on the PC". Opening Stremio is only possible on the laptop.
- [x] The app opened twice: the window that is there comes up, and it looks for an update again.

*On the stand-in, as tests:* Stremio closes during a video, VLC is left or stopped with the remote, the connection drops for a moment, VLC plays something else. Each time the message is right and the button works.

## Task 4: the laptop wins

Files: `controls.py`, `vlc.py`, `phone.py`, `window.html`, tests.

The laptop is the app's window, Stremio and the laptop keyboard.

- [x] For 3 seconds after pause, play, skip, seek or stop on the laptop, a phone command that clashes doesn't count. The phone shows "The laptop is in control" and jumps back to what is really happening. After that, the newest command wins. Volume never clashes.
- [x] Not everything from Stremio is a person: it also reports an audio track by itself, for example after a phone picked one. Only count pause, play, seek, skip and stop, and only once the video is past `choosing`.
- [x] The TV remote plays right after a pause on the laptop, or the other way around: send the laptop's command again, at most twice, and only within those 3 seconds.
- [x] VLC's answers can be a moment behind. For 0.7 s after a pause or play, ignore an answer that says the opposite.
- [x] A pause or skip while a video is loading is remembered and done when it plays.
- [x] A phone moves its time bar at once when you skip. If the skip was refused, or didn't happen, correct the bar right away instead of after 5 seconds.

*On the stand-in, as tests:* a command from the laptop and one from a phone at the same time. The laptop wins and the phone gets the hint once.

## Task 5: settings and updates

Files: `window.html`, `update.py`, `manager.py`, tests.

- [x] Four tabs: **Apple TVs**, **Phones**, **Updates** (version, what's new, Check for updates), **Help** (Sound but no picture?, the log, Copy text).
- [x] **Show the owner a picture of the new settings before you build it further.**
- [x] "Check for updates" always answers: "You have the newest version", "Version X is ready", or "Could not reach GitHub" with the reason. It also shows an update that was ignored.
- [x] Look for updates at the start, again after 1, 5 and 15 minutes if that failed, and every hour while the app is open. GitHub allows 60 requests an hour without signing in.
- [x] A dot on the settings button when an update is ready. During a video only the dot; the pop-up comes when the video stops. A video that isn't ours no longer holds the pop-up back.
- [x] Update during a video: the button says "Stop the video and update".
- [x] Put this in one class in `update.py`, so `Manager` doesn't keep its own copy of the state.

*As tests:* a stand-in for GitHub offers a newer version, nothing newer, a wrong file, and no answer at all. Don't start the .exe on the owner's PC: it searches the home network, and it has no lock. GitHub starts it in the build.

## Task 6: finish and release

- [x] Look for duplicate and unused code once more.
- [x] Update `docs/architecture.md`, `CLAUDE.md`, `README.md` and `README.txt` so they describe the code as it is. Tick this plan.
- [x] Look through the changes since 1.1.1 for personal information, secrets and links.
- [x] Run `tests/real_stremio.py` once more on the finished code.
- [x] Add 1.2.0 to `CHANGELOG.md`, in words for users. Set `VERSION` to 1.2.0 in the last commit and push.
- [x] Check that the build succeeded and made a draft with the .exe and the zip.
- [x] **Stop. Tell the owner that the draft is ready.** They publish it: Releases, the pencil, Publish release. Then they update their installed app through its own pop-up, which is the real test of updating.

## Later, not in 1.2.0

- A digital signature, so that Windows stops warning.
- A sturdier way to read the chosen subtitles from Stremio than through React's internal state.
- An add-on that opens the app from within Stremio.

## Tried or looked into, and rejected

| Idea | Why not |
| --- | --- |
| AirPlay from Windows | Fails on current tvOS (pyatv issue 2906). The owner chose to stay with VLC. |
| Another player on the TV, such as Infuse | Can't be followed: no position, pause or seek from outside. |
| Players with add-ons on the TV itself | The owner wants to use Stremio on the laptop. |
| Sending the next video while the old one still plays (`pause` + `openURL`) | VLC 3.7.4 can close the new player's view: sound without a picture. |
| Closing a video with the websocket's `ended` | Runs off the main thread in VLC 3.7.4, and VLC crashes to the home screen. Only a last resort. |
| A playlist that names the subtitle file | VLC reads that as a local path, and refuses it as unsafe otherwise. |
| Opening VLC with a link when there are no subtitles | tvOS asks "Open in VLC?" each time. Opening it by its app id doesn't. |
| Reading Stremio's cast messages only | Stremio's cast menu sends no pause, position or audio track, and doesn't save progress. That is why the app follows its page. |
| Killing VLC from the app | Not possible over Companion. `home` is the closest: tvOS then puts VLC to sleep. |

## Facts that are easy to lose

- VLC's Remote Playback only listens while VLC is open and in front. Its port can differ per TV; Bonjour (`_http._tcp`) gives the right one.
- VLC answers `{}` for as long as it is open once it has had a video, also in its own menu. It says `play` before it knows whether a link works.
- VLC reports no volume, and no choice of subtitles or audio made with the remote.
- VLC pauses by itself when tvOS shows a question, when the home screen appears, and when something interrupts the sound.
- The length of a video arrives a moment after it starts.
- Stremio chooses subtitles only after it hears that the video is ready, and the audio track a moment after it hears which tracks there are.
- The bridge gives the video back to the PC when it hears nothing from the app for 8 seconds.
- Pairing over Companion fails for some people on tvOS 26 (pyatv issue 2837). The way around it: open VLC by hand.

## Not checked on a real Apple TV

Only tested with stand-ins. Mention this list to the owner before the release, and add to it.

- The new time limit of 4 seconds for a command to the Apple TV, also when it has to wake up first.
- Closing a video with `menu`, and whether 1.5 s after it is always enough.
- Whether VLC stays open when skipping, switching the audio track and playing the next episode.
- The late sound after pausing and playing.
- The new icon after an update, the update pop-up on real Windows, and the phone remote.
