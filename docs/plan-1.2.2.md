# Plan for version 1.2.2

> **For the agent that picks this up:** the owner has agreed to this plan (29 December 2026), so you can build it without asking for a go. Read `CLAUDE.md`, `docs/architecture.md` and [bugs-1.2.1.md](bugs-1.2.1.md) first: the bug report has the measurements and says how sure each cause is. Work from top to bottom and tick the boxes. In each task: write the failing test, see it fail, fix it, run `tests/run.py`, update the docs, commit and push.
>
> - **No duplicate methods** (rule 2). Search first. Every task says where the behaviour already lives.
> - **Never use the real Apple TV** (rule 11). The parts called "The owner checks" are for the owner, after installing 1.2.2.
> - **No personal information** in code, docs, tests or commits.
> - **Make a draft release, and don't publish it** (rule 10).

**Goal:** the app only says "Paused" when someone paused, both bars can be dragged, there is always a picture with the sound, and the window has no volume control.

## Task 0: check every cause first

Don't fix anything yet. The causes were found from outside, in version 1.2.1 (`61e9da8`) and the source of VLC 3.7.4. Check each one against the code as it is now.

- [x] `tests/run.py` passes before you change anything.
- [x] **Bar in the window:** `.track` comes after `#bar` in `window.html`, lies on top of it, and has no `pointer-events: none`.
- [x] **Bar in Stremio:** `Follower.tell` can report two lengths for one video. First the one from `Follower.probe`, later the one that `Player._show` puts in `lengths`. `tv.state` in `bridge.js` passes both on.
- [x] **No picture:** `Vlc._clear` goes on after `until_closed(4)` and `CLOSING`, also when VLC never said `ended`. Try it with `Stage(stop_takes=5)`, a film, and `stremio("audio", track=2)`: `s.vlc.count("no picture")` is 1.
- [x] **Paused:** play a film, switch the audio, and let the stand-in pause right after the `seekTo` (`s.vlc.move(False)`, then push `pause`). The app stays on "Paused on the TV". Switch again: now the app itself sends `pause`, because `Follower.show` copies `session.paused` into `player.hold`.
- [x] **Volume:** list every place that uses it, and check it against Task 5.
- [x] Write the result under "What Task 0 found" at the end, one line per cause. **If a cause doesn't hold, tell the owner before you fix that bug.** Go on with the others.

## Task 1: drag the bar in the app's window

**Cause.** The visible line and its knob cover the invisible slider and catch the mouse. Only the space just above and below the line works.

**Files.** `app/window.html`, `tests/test_app.py`.

- [x] **Failing test.** Check in `window.html` that `.track` lets the mouse through. Also try it once for real: open the page of a `Stage` in Edge, press in the middle of the line, drag, wait a second, and let go. Before the fix nothing moves.
- [x] **Fix.** Add `pointer-events:none` to `.track`. Don't write your own dragging: `#bar` already does it, and `dragging` already stops live updates from moving the bar back.
- [x] Try the same from the knob, during live updates, in the wide layout and in the narrow one.

*Done when:* the bar and the time follow the mouse, and VLC gets exactly one `seekTo`, on release.

**The owner checks:** grab the knob, drag it slowly, and let go. The time moves along, and the TV jumps once.

## Task 2: drag the bar in Stremio

**Cause.** Stremio takes a video whose length changes for live television and switches its bar off. It compares whole seconds, so 7200.4 and then 7201.1 is enough, and sending the length again doesn't repair it.

**Files.** `app/bridge.js` (`tv.state`), `tests/bridge_test.js`.

- [x] **Failing test.** After one `loadfile`: a state with `duration: 7200400`, then one with `7201100`. Stremio must hear one length, 7200.4. After a new `loadfile` it hears the new length.
- [x] **Fix.** Remember on `tv.load` that a length was sent, and don't send another one for that video. `begin` makes a new `tv.load`, so that resets it by itself. Leave the length in Python as it is: the app's own bar and the end of a video use the best one.
- [x] Check `here()` and picking the TV again during a video: the length has to arrive again after a new `begin`.

*Done when:* both tests pass, and `tests/real_stremio.py` still does, if Stremio may be opened on this PC.

**The owner checks:** play a film and wait 20 seconds. Stremio shows the total time and not `--:--:--`. Drag its bar: the TV follows. Do it again after another language.

## Task 3: always a picture with the sound

**Cause (likely, not proven on the real TV).** VLC opens its player screen only at the moment that a video starts opening. If the last screen is still closing then, it skips it and never tries again. The app waits 4 seconds for `ended`, then 1.5 more, and sends the video anyway. The app can't notice the missing picture, because VLC's messages are the same.

**Files.** `app/vlc.py` (`_clear`, `until_closed`), `app/player.py` (`make_room`, `close_video`, `reload`, `prepare`), `app/follow.py` (`reload`), `app/situation.py`, `tests/fake_vlc.py`, `tests/test_playing.py`.

- [x] **Stand-in.** Add "plays without its screen": when a video comes too soon, it plays, and `menu` then leaves VLC, because there is no player to close. Today the stand-in only writes "no picture" down.
- [x] **Failing tests.** `stop_takes` of 0, 2, 3.5, 4.5, 5, 6 and 11 with another audio track, and one with the next episode: "no picture" stays 0, the video plays, and `menu` is pressed once. Then "Start again" on a video without its screen: it ends with a picture, at the same spot, playing.
- [x] **Fix, waiting.** `ended` is the only proof that VLC closed the video. Wait for it for up to 12 seconds, and keep `CLOSING` after it. Don't make the normal case slower: `measure.py` shows the same times as before.
- [x] **Fix, when `ended` doesn't come.** Don't send blindly. Go to the home screen of the TV, open VLC again through `prepare(True)`, and then send. This is the one exception to rule 3, because VLC hangs then. Write it in `CLAUDE.md`.
- [x] **Fix, "Start again".** Don't press `menu`: without a player screen that leaves VLC. Close with `ended` over the connection. That can make VLC quit, and `prepare` then opens it again. Give the existing way to close a video this choice, and don't write a second one.
- [x] **Message.** While it waits longer than 2 seconds: "Closing the last video…", in `situation.py`.
- [x] **Log.** "VLC closed the last video (1.3s)", or "VLC did not say that it closed the last video (12s)". This shows later whether the cause was right.

*Done when:* all these tests pass, and no test in the suite counts a "no picture".

**The owner checks:** switch between three films quickly, then switch the language twice. There is always a picture. If there isn't: press "Sound but no picture? Start again", and send the log.

## Task 4: "Paused" only when someone paused

**Cause.** After another language the video opens again and jumps to the old spot. VLC can pause just then. The app takes that for a person, stays on "Paused", and pauses the next video on purpose. What makes VLC pause is not known. One candidate: the press on **select** that answers "Open in VLC?" (`Player.confirm`, only with subtitles from an add-on) is also VLC's play/pause button.

**Files.** `app/follow.py` (`show`, `tell`, `pause`, `play`), `app/player.py` (`_show`, `hold`, `confirm`, `recover`), `app/vlc.py` (`receive`), `app/controls.py`, `app/situation.py`, `tests/test_playing.py`, `tests/test_situation.py`.

- [x] **Failing tests.** In each of these the video ends up playing, and the window never says "Paused":
  - VLC pauses while it loads.
  - VLC pauses right after the jump to the old spot.
  - The same, and then a second language.
  - `select` arrives when the video already plays.
- [x] **Tests that must keep passing or are new.** Paused by the owner, then another language: it stays paused. Paused in the window, in Stremio or on the phone while it loads: it stays paused. Paused with the TV remote during normal play: "Paused on the TV". Pressing pause twice quickly: the last one wins.
- [x] **Fix, what someone wants.** Keep one value for "should it play or be paused", next to what VLC says. Only a person changes it: the window, the phone, Stremio, or the TV remote during normal play. `hold` comes from that value. Look at `session.paused`, `player.hold` and `vlc.was` first, and let this value **replace** what they do together. Don't add a fourth.
- [x] **Fix, a pause that nobody asked for.** From opening until 5 seconds after the jump, it counts as loading. Send `play` again, at most twice. `Controls.insist` already repeats a command: use or extend that. A person who pauses in those seconds always wins.
- [x] **Fix, select.** In `confirm`, ask VLC once more right before the press, and don't press when it has the video. A pause within 3 seconds after the press is the app's own.
- [x] **Stremio** hears "loading" in the meantime, and not "paused".
- [x] **Message.** "Switching language…" while the audio changes, and "Changing subtitles…" for subtitles. One place: `situation.py`.
- [x] **Log.** For every pause who asked: the window, the phone, Stremio, the TV, or nobody. With "nobody", add how long after opening it came.

*Done when:* all of the above pass, and the tests about who is in charge (the laptop wins) are unchanged.

**The owner checks:** switch the language twice during a film. It says "Switching language…" and plays on by itself both times. Then pause, and switch: it stays paused.

## Task 5: no volume control in the window

The owner wants to change the volume in Stremio only.

**Files.** `app/window.html`, `app/manager.py`, `app/phone.py`, `README.txt`, `docs/architecture.md`, `docs/plan-1.3.0.md`, tests.

- [x] **Failing tests.** The window has no `up` and `down` button. A phone that sends `volume_up` is refused. Stremio's own volume slider still reaches the remote.
- [x] **Remove** the buttons, `up` and `down` in `act` and `KEYS`, their styles, `volume` in the status of `manager.py`, and both commands in `phone.py`'s `CONTROLS`. The phone shows the same page, so it goes there too.
- [x] **Keep** the slider in Stremio (`follow.py`), the up and down keys while Stremio is in front (`keys.py`), and `Player.volume`.
- [x] Check that subtitles and audio still look right in that row, in the narrow and the wide window.
- [x] Update `README.txt`, and remove the volume line from `docs/plan-1.3.0.md`.

**The owner checks:** the − and + are gone on the PC and the phone. The volume slider in Stremio still works.

## Task 6: finish

- [x] `tests/run.py`, `node tests/bridge_test.js` and `tests/measure.py`. Compare the times with 1.2.1.
- [x] Read the whole change once more: duplicate methods, flags that nothing uses any more, personal information.
- [x] Update `docs/architecture.md`, and the traps in `CLAUDE.md`: a length may be sent to Stremio once, `select` is also play/pause, and `ended` is the only proof that VLC closed a video.
- [x] `CHANGELOG.md` in words for users. `VERSION` to 1.2.2 in the last commit, and push to `main`. The build makes the draft.
- [x] **Stop here.** Tell the owner that the draft is ready, and give them the checks from tasks 1 to 5 as one short list.

## Not in this version

- **Sound on the PC, for wired headphones.** Needs a trial first. See [bugs-1.2.1.md](bugs-1.2.1.md).
- **Playing on the phone itself.** Gets its own plan later.
- **The sound that comes back late after play.** It also happens with the TV's own remote, so this app doesn't cause it. The speakers are the main suspect.

## Not checked on a real Apple TV

- Why VLC pauses after another language, and whether closing slowly is what hid the picture. The new log lines should tell.
- How long VLC takes to close a video on the real TV, and whether 12 seconds is enough.
- Whether `ended` makes VLC quit when it plays without its screen.

## What Task 0 found

Checked on 29 December 2026 in `61e9da8`, on the stand-in. All 124 tests passed before. **Every cause holds.**

- **Bar in the window:** holds. With a real mouse in Edge, dragging the line and the knob did nothing, and VLC got no `seekTo`.
- **Bar in Stremio:** holds. With a VLC that knows the length right away, Stremio was told 600000 and then 601700. In Stremio's `ShellVideo.js` this counts as live television. More than the report says: Stremio goes on comparing after "This PC" and back, and a length that is empty for a moment also switches the bar off. So the length has to stay the same there too.
- **No picture:** holds. With `stop_takes=5`: 1 time "no picture", and the window says "Playing on TV".
- **Paused:** holds. One pause that nobody asked for stayed on "Paused on the TV", Stremio heard "paused", and the next switch was paused by the app itself.
- **Volume:** Task 5 has every place, except the keys in `README.txt`, a test that sends `volume_up` from a phone, and the rejected idea in `plan-1.3.0.md`, which can stay.
