# Plan for version 1.3.0

> **This is a proposal. The owner has not agreed to it yet, so don't build it.** After a yes: read `CLAUDE.md` and `docs/architecture.md`, work from top to bottom and tick the boxes. Write a failing test first. After each task: run `tests/run.py` and `tests/measure.py`, update the docs, commit and push. Never use the real Apple TV (rule 11), and never publish (rule 10).

**Goal:** less waiting, and a window that shows what you are waiting for.

**How the numbers were found:** on 29 December 2026, with version 1.2.0 on the stand-in for VLC. "Read" means that it comes from reading the code and wasn't measured. A real Apple TV is slower.

## Task 0: what the owner saw in 1.2.0

The owner tries 1.2.0 on their own Apple TV. What goes wrong there comes before everything below.

- [ ] Write it down here, without names or titles. Fix that first, as 1.2.1 if it can't wait.

## Task 1: a video that can't play says so right away

Files: `media.py`, `player.py`, `situation.py`, `tests/fake_vlc.py`, tests.

Now: when the link of an add-on is dead, the window says "Loading" for **46 seconds**, and then "VLC did not start the video". The PC knows it within a second: `Source.open` gets the error, but `Follower.warm` only logs it, and `Player._show` keeps waiting for VLC.

- [ ] Let the stand-in refuse a link that answers with an error. Now it plays anyway, so no test can see this.
- [ ] Remember in `Source` why a link failed. `Player._show` stops as soon as it is certain: 401, 403, 404 and 410. Try once more after a time-out or a 5xx, because those can pass.
- [ ] Message: "This stream doesn't work. Pick another one in Stremio." Button: Try again. Also for a server that stops halfway.
- [ ] Replace other technical texts that can reach the window with plain ones. The log keeps the details.

*Done when:* a dead link gives the message within 3 seconds, and a slow but working link still plays.

## Task 2: changing the subtitle timing opens the video once

Files: `follow.py`, `window.html`, tests.

Now: every change of the timing opens the video again. Four clicks, 1.5 s apart, opened it **2 times**, about 3 seconds each.

- [ ] In `Follower.info_loop`: when only the delay changed, wait until it has been the same for 2 seconds. Other subtitles or none still go at once.
- [ ] The panel shows "The video opens again when you're done".

*Done when:* the same four clicks open the video once.

## Task 3: quick again after the PC slept

Files: `manager.py`, `appletv.py`, tests.

Now (read): after sleep, the connection to the Apple TV can be dead while the app still thinks it works. The first command then waits up to 4 seconds before it connects again.

- [ ] `Manager.keep_ready` notices that the PC slept, because far more time passed than it waited for. Then it drops the old connection and makes a new one.
- [ ] Never open VLC by itself here: someone may be watching something else.

## Task 4: the window shows what happens

Files: `situation.py`, `player.py`, `window.html`, tests. Keep it calm: no extra buttons on the main screen.

- [ ] **Steps while loading**: "Opening VLC…", "Closing the last video…", "Loading the video…" instead of only "Loading on …". `situation.message` decides, as always.
- [ ] **Play and pause react at once**, like the time bar does now. The answer corrects it. Mostly noticeable on a phone, which hears news only every 0.2 seconds.
- [ ] **"Ends at 22:41"** next to the time that is left.
- [ ] **The time under the mouse** on the time bar. Now it only shows while dragging.
- [ ] **Volume**: a short "Volume up" or "Volume down", because the app can't know the real volume.
- [ ] **Help tab**: the keys that work (space, arrows, F).
- [ ] Show the owner pictures of the window and the phone page before going on.

## Task 5: sleep timer

Files: `controls.py`, `manager.py`, `window.html`, tests.

- [ ] Off, 30 minutes, 60 minutes, or after this episode. On the laptop and on phones, behind one small button.
- [ ] It stops the video the usual way (`Controls.do("stop")`), so Stremio remembers the place. VLC stays open.
- [ ] "After this episode" also has to keep Stremio from starting the next one. Find out in the real Stremio if that can be done safely. If not, leave that choice out.

## Task 6: the next episode starts sooner

Files: `bridge.js`, `follow.py`, `media.py`, tests. The biggest gain, and the least certain. It was left out of 1.2.0 because it got complicated.

- [ ] First only look, with `tests/real_stremio.py`: does Stremio's page already have the link of the next episode unpacked? Then no decoder is needed.
- [ ] If so: in the last two minutes, find out where that link leads and load its first 1 MB. Not more, so that it never slows down the video that plays.
- [ ] If not: stop here and tell the owner. Don't build the decoder without a new yes.

VLC's own 1.5 seconds between two videos stay. So this helps with slow add-ons, not with VLC.

## Task 7: smaller things for whoever builds it

- [ ] Get the branch `faster-build` to `main`: GitHub then runs the tests side by side. The build of 1.2.0 took almost 8 minutes, mostly tests.
- [ ] Let the IntelliJ button **All tests** use `tests/run.py` too.
- [ ] Log what a video waited for at the start (audio tracks, subtitles or VLC). `Follower.load` waits 3.2 s at most, and without this it is a guess what can be shorter.

## Task 8: finish

The same steps as Task 6 in [plan-1.2.0.md](plan-1.2.0.md): duplicates, docs, personal information, `tests/real_stremio.py`, changelog, version, draft. Only the owner publishes.

## Looked at, and not proposed

| Idea | Why not |
| --- | --- |
| A shorter pause between two videos (now 1.5 s) | Too short gives sound without a picture. How short is safe only shows on a real Apple TV. |
| Not showing the beginning of the film after switching audio | VLC crashes when it skips before it knows the length. On the stand-in that is about 2 seconds, but that number is made up. |
| Other subtitles or audio without opening the video again | VLC's connection has no command for it. |
| A real volume bar | VLC and the Apple TV don't tell this app how loud it is. |
| A list of what was watched | Stremio has it already, and it is private. |

The older list of rejected ideas is at the end of [plan-1.2.0.md](plan-1.2.0.md), and still counts.
