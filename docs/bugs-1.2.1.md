# What went wrong in version 1.2.1, and what to change

> **Bugs 1 to 4 and the volume are done in 1.2.2, on the stand-in.** Not yet confirmed on a real Apple TV. The sound on the PC is not built.

> **For the agent that makes the next version.** The owner tried 1.2.1 on the real Apple TV on 29 December 2026. The tasks are in [plan-1.2.2.md](plan-1.2.2.md). Read `CLAUDE.md` first. Write a failing test before each fix. Never use the real Apple TV (rule 11), and never publish (rule 10). Bugs 1 to 4 and the volume are wanted. The sound on the PC is only a trial at first.

What worked: updating from 1.2.0, starting, pausing from Stremio, the next episode, This PC and back, and VLC staying open after another language.

How sure each cause is: **tried** means repeated here on the stand-in or in Stremio's own code. **Read** means found in the source of VLC 3.7.4 for tvOS, and not seen happening.

## Bug 1: the bar in the app's window can't be dragged

**Cause (tried in Chromium).** The visible line and its knob (`.track`) lie on top of the invisible slider (`#bar`) and catch the mouse. Pressing the line or the knob does nothing. Pressing 5 to 10 pixels above or below it does work, dragging too. Live updates don't move the bar back: `dragging` stops them.

**Fix.** `.track{pointer-events:none}` in `window.html`. With only this, dragging from the middle of the line worked: the bar and the time followed the mouse, and the TV got one jump, on release.

**Test.** Drag from the middle of the line and from the knob: the time follows, and VLC gets exactly one `seekTo`.

## Bug 2: the bar in Stremio can't be moved

**Cause (tried with Stremio's own `ShellVideo.js`).** Stremio treats a video whose length changes as live television, and then switches its bar off. It compares whole seconds:

| The app reports | Stremio's length |
|---|---|
| 7200.4 and then 7200.9 | 7200.9 |
| 7200.4 and then 7201.1 | none, and the bar is off |
| 7199.98 and then 7200.02 | none, and the bar is off |

Reporting the new length again doesn't bring it back. The app first reports the length from Stremio's server (`Follower.probe`) and later the one from VLC (`Player._show` puts it in `lengths`). These often differ a little. It also shows as `--:--:--` in place of the total time.

**Fix.** Report one length per loaded video. In `bridge.js`, remember on `tv.load` that the length was sent, and don't send another one until the next `begin`. The app itself can keep using the better length.

**Test.** In `tests/bridge_test.js`: state with 7200400 and then 7201100 gives one `duration` message. A new `loadfile` gives a new one.

## Bug 3: paused after another language

**Cause of the pause staying (tried).** When VLC pauses just after the app jumps back to the old spot, the app believes that a person did it:

1. `Vlc.receive` turns to `paused`, and `Follower.tell` sets `session.paused`.
2. The next language switch copies that into `player.hold`, so the app **pauses the new video on purpose**.

On the stand-in, one such pause gave "Paused on the TV", and the switch after it was paused by the app itself. A pause message alone, while VLC played on, repaired itself.

**What makes VLC pause the first time is not known.** Candidates, all read:

- With subtitles from an add-on, the video goes through a link, and `Player.confirm` presses **select** to answer "Open in VLC?". In VLC's player select means **play/pause**. A press that arrives after the video started pauses it. The log then says "confirmed the question on the Apple TV".
- VLC pauses when it loses the front, which such a question can cause.

**Fix.**

- `hold` may only come from a pause that someone asked for: in the app, on the phone, in Stremio, or with the TV remote while the video was playing normally. Keep that wish apart from what VLC reports.
- From opening until 5 seconds after `preparing` ends, an unasked pause counts as loading. Send `play` again, at most twice. A pause someone asks for in that time always wins.
- Don't tell Stremio "paused" meanwhile.
- In `confirm`: ask VLC again right before the press. After a press, a pause within 3 seconds is the app's own.
- Say "Switching language…" while the audio changes, in `situation.py`. "Paused" only when someone paused.
- Log each pause with what caused it: asked in the app, asked in Stremio, or came from the TV.

**Tests.** A real pause during loading, one after the jump, two switches in a row, and select arriving after the start: all end up playing. Paused by the owner before the switch: stays paused.

## Bug 4: sound, but the TV shows VLC's menu

The owner heard the video and saw VLC's main menu. Pause and play worked. The log looked normal: "sent the video", "playing after 7.9s".

**Cause (read, and repeated on the stand-in; not proven for this case).** VLC opens its player screen at one moment only: when a video starts opening. If the previous screen is still closing then, VLC skips it (`_presentFullscreenPlaybackViewIfNeeded`) and never tries again. The sound goes on without a screen.

1.2.1 waits at most 4 seconds for the old video to close, then 1.5 seconds, and then sends the new one anyway:

| Closing the old video takes | Result on the stand-in |
|---|---|
| 0, 2 or 3.5 s | good |
| 4.5 or 5 s | **sound without a picture, and the app says "Playing"** |
| 6 s | "The video could not play" |

4 + 1.5 seconds and a normal start come close to the 7.9 seconds in the log, but that is no proof.

**"Start again" makes it worse (read).** It presses menu. Without a player screen, menu leaves VLC, and the app has to open it again. That fits what the owner saw: VLC closed and opened.

**Can the app notice it?** No. VLC's messages are the same with and without its screen. So prevent it, and make the button repair it.

**Fix.**

- Send the next video only after VLC has said `ended`, plus the pause of now. Wait up to 12 seconds for it, and show "Closing the last video…".
- If `ended` doesn't come: don't send blindly. Bring the TV to its home screen, open VLC again, and then send.
- "Sound but no picture? Start again": never press menu. Close with `ended` over the connection. If VLC quits because of that, open it again. Then wait as above and go on at the same spot, playing.
- Log how long closing took, and whether `ended` came. That proves or rejects this cause next time.

**Tests.** `FakeVlc(stop_takes=...)` with 0, 2, 3.5, 4.5, 5, 6 and 11: "no picture" stays 0, and the video plays. Add a stand-in state "plays without its screen", in which menu leaves VLC, and test the button.

After "Start again" the picture did come back.

## Not to fix here: the sound comes back a little later after play

The owner sees this sometimes after a pause. The sound is in step once it is there. It also happens when pausing and playing with the TV's own remote, so this app's `play` command isn't the cause. VLC, or the way the speakers wake up, is more likely (a guess). Don't change code for it.

## Volume out of the window

Remove the − and + from `window.html`, its up and down keys, and the volume in the help texts. The phone uses the same page, so there too. Remove `volume` from `manager.py`'s status and the phone's allowed commands if nothing else uses them.

Keep what happens in Stremio: its slider, and the up and down keys while Stremio is in front (`follow.py`, `keys.py`, `Player.volume`). Drop the volume line from `plan-1.3.0.md`.

## Sound on the PC: a trial first

The wish: a setting "Sound comes from: TV / This PC", with TV as the default, for wired headphones in the PC. **Exact lip sync can't be promised.** Nothing below is built or tried.

**Silence on the TV.** Leave the sound out of the video that is sent. `Source.only_audio` already hides all audio tracks but one in .mkv and .mp4, so hiding all of them is a small step. For other files the TV has to be muted by hand. Changing the setting opens the video again.

**Sound on the PC.** Stremio's own player (mpv) can do it: play the same video, without its picture (`vid`), at the same place. It knows every sound format, and the shell allows `aid`, `speed`, `volume`, `mute` and `audio-delay`. Let it read from this app and not from the internet, so that the cache is shared. Stremio's volume slider then really works. A browser window can't play several of the usual formats.

**How exact it can be:**

- VLC reports its place about 4 times per second, and the network adds a varying delay. An average over some seconds helps. The real error has to be measured.
- The TV shows the picture later than VLC sends it. That differs per TV, stays the same, and no program can measure it.
- After a pause or a skip, VLC needs a moment, and the PC doesn't know exactly when the picture moves again. Expect the sound to be off for a second or so.

**So:** a slider "Sound earlier / later" in steps of 50 ms, remembered per Apple TV. Correct small differences by playing 1 or 2 percent faster or slower, and jump only above about 0.3 seconds. Keep the PC silent while VLC loads, and start it when VLC's time moves.

**Trial:** first only the clock. Compare VLC's place with the PC's for 10 minutes, with 5 pauses and 5 skips, and log the difference. Go on only if it stays within about 0.1 seconds between them. Then the owner listens. If it isn't good enough, don't ship the setting.

Wireless headphones connected to the Apple TV itself need none of this, and stay in step.

## Order

Bug 1 and 2 (small), bug 4, bug 3, the volume, and then a new version. The trial comes after that, on its own.
