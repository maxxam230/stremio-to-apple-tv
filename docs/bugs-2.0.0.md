# What went wrong in version 2.0.0, and the plan for 2.0.1

> **2.0.1 was tried on the real Apple TV on 30 December 2026.** What that showed is in [bugs-2.0.1.md](bugs-2.0.1.md).

> **For the agent that makes 2.0.1.** The owner tried 2.0.0 on the real Apple TV on 30 December 2026 and said yes to a plan for these fixes. The causes are found, and most fixes with their tests were ready in a patch, which is in the code now. **So don't research or redesign: apply, read, check, finish.** Never use the real Apple TV (rule 11), and never publish (rule 10).

**What worked on the real Apple TV:** the installer, the first video, picking a TV, dragging the bar, another language, "This PC" and back, and closing Stremio.

| | What the owner saw | Cause | In the patch |
|---|---|---|---|
| 1 | Another video: VLC closes, the old sound plays, sometimes sound without a picture | The app sends `play` too early, and VLC starts its last video again | yes |
| 2 | An episode of 25 minutes shows 2:25:00, and a skip ends it | Stremio hears the length of the last video | yes |
| 3 | The TV button in the player flickers while a film plays on the PC | It hangs outside Stremio's player | yes |
| 4 | Stremio loads twice at the start, and the button comes late | The app finds the page late | no, built after it |
| 5 | The log doesn't show what happened | It misses a few facts | no, built after it |

How sure: 1, 2 and 3 were repeated on stand-ins, and the fixes work there. Nothing was tried on a real Apple TV or in the real Stremio.

## The order of work

Meant to be much shorter than 2.0. While working, run only the tests that a change touches. Run the whole suite once, at the end.

- [x] `git switch main && git pull`, make a branch, and `git apply docs/fixes/2.0.1.patch`. It was made on `v2.0.0`. This plan and the patch come along with `git checkout origin/claude/project-thread-bne78i -- docs/bugs-2.0.0.md docs/fixes`.
- [x] Read the patch once against the causes below. Improve what isn't right, but keep it small.
- [x] `tests\run.py test_switching`, then `test_panel` (needs Edge), then `test_stopping`.
- [x] Bug 4 and bug 5.
- [x] Bug 3 in the real Stremio on the PC, see there.
- [x] The docs and the list of features, see "Docs".
- [x] The whole suite once, and `tests\measure.py`. Compare with 2.0.0: starting, switching and skipping may not get slower.
- [x] Remove `docs/fixes`, because the code has it now. `VERSION` 2.0.1 in the last commit. A push to `main` makes a draft release. **Stop there: the owner publishes.**

## Bug 1: the old sound, and VLC that closes

**The owner's steps, every time the same.** Play a video on the TV. Go back to Stremio's main menu; VLC shows its own menu. Pick another video. The app says "Closing the last video…", the TV goes to its home screen, and the sound of the **old** video starts. Then the app says "Playing", without VLC on the screen.

**The log, read aloud.** After going back: "VLC closed the last video (0.1s)", "opened VLC (0.0s)". After picking another one, once: "VLC did not say that it closed the last video", "closing VLC, and opening it again", "opened VLC (1.3s)", "sent the video to VLC". Another time: "playing after 7.7s" with nothing on the screen, and after a pause "lost the connection" and "VLC was closed (21.7s after pause)".

**Why, step by step:**

1. Right after every `loadfile`, Stremio also sends `mpv-set-prop pause false`. `bridge.js` passes on both, so `Follower.hear` gets `load` and `pause: false` in one breath.
2. `Follower.load` starts `make_ready` as a task. The `pause: false` runs **before** that task, so `Player.is_preparing` is still false, and `Player.play` really sends `play` to VLC.
3. VLC 3.7.4 keeps its last media after closing it (see `docs/bugs-1.2.0.md`, bug 1). So `play` starts the **old** video again: sound, without a player screen.
4. The app hears that something plays, and closes it with `menu`. Without a player screen, `menu` leaves VLC. tvOS lets the sound go on.
5. VLC still answers from the background. So the app sends the new video there, and says "Playing". Or no `ended` comes within 12 seconds, and then the app itself goes to the home screen and opens VLC again.

The first video goes well because VLC has no last media yet. Another language goes well because `Player.open` is preparing at once. "This PC" and back helps because it opens VLC again.

**It isn't a crash**, as far as the log shows. tvOS that puts a paused VLC in the background to sleep explains the lost connection too.

**The owner's idea: is "opened VLC" after closing the trigger?** Probably not. The old sound only starts when the next video is picked, and on the stand-in it goes wrong without that opening too. But it isn't needed after VLC closed a video properly, so the patch leaves it out there.

**The fix in the patch:**

- `Follower.play` and `Follower.pause`: while Stremio still chooses, only remember the wish. This takes away the cause.
- `Player.order`: never send `play` or `pause` to a VLC without a video. The safety net, for every other way to get there.
- `Player.prepare`: wait until the TV confirms that it opened VLC, also when VLC already answers. An answer doesn't mean that it is on the screen. On the owner's TV this took 0.0 s with VLC open.
- `Player.close_video`: when VLC closed properly, nothing is opened. When it only closed after `ended` (`Vlc.forced`), `menu` may have left VLC, so it is opened again. The next video always looks again, because someone may press Back on the remote too.

**Tests:** `tests/test_switching.py`, with a stand-in that keeps its last video and goes on in the background. All five fail on 2.0.0 and pass with the patch. `test_sends_the_video_without_waiting_for_the_tv` wanted the opposite of the new rule and is now `test_waits_until_vlc_is_in_front`.

- [x] Check that Stop in the app, and "No picture? Start again", also end a video that plays without a screen. They do. Stop takes about 4 seconds then, because it tries the remote first. Test: `test_stop_and_start_again_without_a_picture`.

## Bug 2: the length of the last video

While Stremio chooses, `Session.id` is already new, but `Player.wanted` is still the last video. `Follower.tell` sends `p.length()` every half second, so the length of the last one. `tv.state` in `bridge.js` keeps the first length that it hears, on purpose. So it goes wrong at every switch between two videos on the TV.

"The video ended" after a skip follows from it: a quarter of 2:25:00 is after the end of the episode, `Player.go` limits it to 2 seconds before the end, and the episode ends.

**The fix in the patch:** `Follower.tell` only takes the length when it belongs to this session's video. Test: `test_the_length_is_never_that_of_the_last_video`.

- [x] `Manager.status` shows `playing.length()` in the window and on the phone. Use the same check there, in one method: `Follower.length`.

## Bug 3: the button in the player flickers

The button hangs in `document.body`. In Stremio's code, `onMouseLeave` of the player hides its bars at once. So: the mouse moves onto the button, Stremio thinks that it left the player and hides the bars, `place()` in `panel.js` hides the button with them, the mouse is on the player again, everything comes back, and so on.

**The fix in the patch:** in the player, the button hangs inside the player.

On a page with React and the same handlers as Stremio, moving over the button for 3 seconds:

| | 2.0.0 | with the fix |
|---|---|---|
| Changes between shown and hidden | 22 | 0 |
| Clicks that open the menu | 0 of 10 | 10 of 10 |
| Clicks that reach the film | 0 | 0 |

Test: `test_it_stays_under_the_mouse`, with real mouse moves.

- [x] **In the real Stremio on the PC**, with the lock of `tests/only_this_pc.py` and a film on the PC: rest on the button, click it, pick from its menu, click next to the menu, full screen, the space bar, and Stremio's own subtitles menu.

Done in Stremio 5.0.31, 3 seconds of moving over the button and 6 seconds of rest: in 2.0.0 it changed 23 times and then stayed away, now it never does. 10 of 10 clicks open the menu. A click on the button or next to its menu doesn't pause the film. Full screen, the space bar, Stremio's subtitles menu, and picking the TV from the menu work.

## Bug 4: Stremio loads twice

`bridge.js` has to be there before Stremio looks for its player, so `Page.inject` loads the page again. `Follower.run` only looks for the page once a second, so by then Stremio is already visible.

- [x] In the first 30 seconds after `launch()`, look for the page every 0.1 s, without `look()` each time. Keep the second load, because without it the bridge can be missing.
- [x] Look in the real Stremio whether the second load is less visible and the button comes sooner. If not, take it out again and say so. Don't spend long on this one.

It helps. Twelve starts each on the laptop: 2.0.0 found the page between 0.8 and 1.7 seconds, and six times everything was on the screen already before it loaded again. Now it is found between 0.7 and 1.1 seconds, and that never happened. The button is there after 1.2 to 1.4 seconds, and that was up to 2.1. One start of an earlier round took 3.2 seconds, and that didn't come back.

## Bug 5: what the log has to say next time

- [x] In the line about closing a video: whether `ended` had to be sent, and whether VLC quit.
- [x] When the connection comes back, whether it is the same VLC. One that had a video answers `playing` with `{}`. A new one stays silent, so then VLC was closed or crashed.
- [x] No titles and no links.

## Docs

The owner wants the list of features and the docs to be up to date after **every** change, not only this one.

- [x] `CLAUDE.md`, under "Rules from the owner", a new rule: *"Every change also updates the list of features ("Features, and where they are" in `docs/architecture.md`, and the list at the top of `README.md` when a user notices it), `docs/where-to-change.md` when something moved, `README.txt` and `CHANGELOG.md`. A change isn't finished before that."* The line about this under "Style" can then go, so it is said once.
- [x] `CLAUDE.md`, under "Traps": VLC keeps its last video, so `play` without a video starts the old one without a picture. A VLC that answers can be in the background. Stremio says `pause: false` right after every load. A layer outside Stremio's player makes it hide its bars.
- [x] `docs/architecture.md`: opening and closing VLC, whose length Stremio hears, and where the button hangs.
- [x] The list of files at the top of `CLAUDE.md` names this plan.
- [x] `CHANGELOG.md`: what users notice, in plain words.
- [x] Tick the boxes here.

## The owner's test

1. A film on the PC: rest the mouse on the button. It stays, and one click opens the menu.
2. Pick the TV and play a film. Go back to Stremio's main menu, and pick an episode. It has a picture, no old sound, and the right length.
3. The same, with Back on the TV remote too, and once very quickly.
4. Skip ahead in the episode. It goes on there.
5. If something is wrong: "Copy text" in the settings, before closing VLC.

## Not checked on a real Apple TV

- That `play` is what starts the old video. It fits everything the owner saw and VLC's source, but nobody saw the message itself.
- That opening a VLC that is already in front changes nothing.
- That a video sent right after VLC came to the front always has a picture.
