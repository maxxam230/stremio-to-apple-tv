# What the test of 2.0.1 showed, and the plan for 2.0.2

> **Finished.** The owner did the test at the end of this file with 2.0.2 on the real Apple TV on 30 December 2026: everything works. It is published.

> **For the agent that makes 2.0.2.** Start here. The owner tried 2.0.1 on the real Apple TV on 30 December 2026. Everything that you need is in this file. **Don't research or redesign: apply, check, finish.** Never use the real Apple TV (rule 11).

## Start here

1. Read `CLAUDE.md`, then this file, then `docs/architecture.md`.
2. Put this file in the repo as `docs/bugs-2.0.1.md`, if it isn't there yet.
3. `git switch main && git pull && git switch -c version-2.0.2`. `main` should be at `v2.0.1` (`bb5202a`). If it isn't, look at what changed first.
4. Run `tests\run.py` and `tests\measure.py` once, and write the numbers at the bottom.
5. Do the five fixes in this order, each with its test, and commit after each one.

## What the owner saw

| | Result |
|---|---|
| Another video, also quickly, and after Back on the TV remote | works: picture, no old sound, VLC stays open |
| The length, the TV button in the player, the log | works |
| Another audio track, skipping back | works |
| "Watch now" at the end of an episode | works |
| **An episode that ends by itself, and the next one starts** | **sound, but a black screen.** Every time (2 of 2). Opening it again by hand helps. |
| **The laptop slept during a video, and woke up** | **Stremio's player is black, and play does nothing.** The phone says "Ready". "This PC" and back to the TV helps. |
| Stremio loads twice at the start | better, but sometimes still visible |
| The app restarts after an update | Stremio doesn't close and open again |
| The settings, with the console open | the settings don't open properly |

Don't touch what works.

## Fix 1: the next episode has sound, but a black screen

**The most important one.**

**What is known.** After "Watch now" there is a picture, and after an episode that ran out there isn't. The difference: with "Watch now" the app closes the video itself, with `menu` (`Vlc.clear`). When a video runs out, VLC stops by itself, and the app only sees `ended`. The log then shows "opened VLC (0.0s)", "sent the video to VLC" and "playing after 2.7s", without "VLC closed the last video".

**Cause (likely, not proven).** VLC 3.7.4 uses its player again for the next video. In its source, the way out differs: `stopPlayback` only calls `stop` on the player when that hasn't stopped yet, and after a video that ran out it has. The picture of the next video probably still belongs to the old screen. The pause of 1.5 seconds (`Vlc.CLOSING`) was kept, so it isn't that the video was sent too soon.

**The fix.** Never let a video run out. 1.5 seconds before the end, close it in the way that works, and tell Stremio that it ended. What it costs: the last 1.5 seconds.

This was tried on a copy of 2.0.1 with the stand-in. The new test fails without it and passes with it. `test_stopping`, `test_switching`, `test_starting`, `test_skipping`, `test_in_charge` and `test_audio_and_subtitles` pass with it too. It is the start of your work, not the end: read it, and improve what isn't right.

```diff
diff --git a/app/follow.py b/app/follow.py
index 295c531..2b12914 100644
--- a/app/follow.py
+++ b/app/follow.py
@@ -284,6 +284,10 @@ class Follower:
                 s.at = p.place()
             if s.stage != "choosing" and does in ("playing", "paused"):
                 s.stage, s.at, self.moving = "playing", p.place(), False
+                if does == "playing" and p.is_almost_over():
+                    log("the video ended")
+                    s.stage, s.why, ended = "over", "ended", True
+                    p.finish()
             elif s.stage == "loading" and does == "stopped":
                 s.stage, self.moving = "over", False  # it could not start
             elif s.stage == "playing" and does == "stopped" and not p.stopping:
diff --git a/app/player.py b/app/player.py
index e17a262..2e37f39 100644
--- a/app/player.py
+++ b/app/player.py
@@ -565,8 +565,17 @@ class Player:
 
     async def _stop(self):
         await asyncio.sleep(1.5)
-        self.stopping, self.shown = None, None
-        generation = self.generation
+        self.stopping = None
+        await self._close()
+
+    def finish(self):
+        """The video is almost over. Close it like someone would, because VLC has no picture after one that ran out."""
+        self.generation += 1
+        self.wish(False)
+        asyncio.create_task(self._close())
+
+    async def _close(self):
+        self.shown, generation = None, self.generation
         try:
             await self.close_video()
         except Exception as e:
@@ -592,6 +601,10 @@ class Player:
             return "loading"  # nobody asked for that, so it goes on in a moment
         return {"idle": "stopped", "closing": "stopped", "opening": "loading"}.get(self.vlc.phase, self.vlc.phase)
 
+    def is_almost_over(self):
+        left = self.vlc.remaining()
+        return self.remote.paired and not self.burned and not self.settling() and left is not None and left < 1500
+
     def is_active(self):
         """Whether VLC has a video that came from here."""
         return self.shown is not None and self.state() in ("playing", "paused")
```

The stand-in has to know that a video that ran out leaves no picture for the next one:

```diff
diff --git a/tests/fake_vlc.py b/tests/fake_vlc.py
index 6ca7c1f..cb2073d 100644
--- a/tests/fake_vlc.py
+++ b/tests/fake_vlc.py
@@ -33,6 +33,7 @@ class FakeVlc:
         self.url, self.playing, self.at, self.stamp = None, False, 0, 0.0
         self.born = self.ended = 0.0
         self.asks = 0  # seconds that the TV asks "Open in VLC?" before VLC gets a link
+        self.ran_out = False
         self.closing = None  # set while VLC closes its player screen
         self.screen = True  # without it, a video has sound but no picture, and menu leaves VLC
 
@@ -118,7 +119,8 @@ class FakeVlc:
             return
         # VLC says "play" as soon as it starts opening a link, before it knows whether there is a picture.
         # This is also the only moment that it opens its screen, but not while the last one is still closing.
-        self.screen = not self.closing and time.monotonic() - self.ended >= self.CLOSES
+        self.screen = not self.closing and not self.ran_out and time.monotonic() - self.ended >= self.CLOSES
+        self.ran_out = False
         if not self.screen:
             self.log.append(("no picture", None))
         self.url = url
@@ -175,7 +177,11 @@ class FakeVlc:
     async def beat(self):
         while True:
             await asyncio.sleep(0.25)
-            if self.playing:
+            if self.playing and self.now() >= self.LENGTH:
+                self.log.append(("ran out", None))
+                await self.close()
+                self.ran_out = True
+            elif self.playing:
                 await self.push(type="seekTo", currentTime=self.now(), media={"id": "x"})
 
     async def answer(self, request):
```

The tests that go with it. Put them in `test_stopping.py`, next to the others about the end:

```python
from stage import FromStremio, until
import asyncio, unittest

class TheEnd(FromStremio):
    async def test_the_next_episode_by_itself(self):
        s = await self.playing(592_000)
        await until(lambda: s.ended == 1, 20)
        await s.stremio("stop", id=s.number)
        s.play_in_stremio("two")
        await until(lambda: s.vlc.count("open") == 2)
        await s.plays(1000)
        self.assertEqual(s.ended, 1)
        self.assertEqual(s.vlc.count("ran out"), 0)
        self.assertEqual(s.vlc.count("button"), 1)
        self.smooth(s)

    async def test_pause_near_the_end(self):
        s = await self.playing(592_000)
        await s.settled()
        await s.stremio("pause", value=True)
        await asyncio.sleep(9)
        self.assertEqual((s.ended, s.vlc.count("button")), (0, 0))

    async def test_not_paired_plays_to_the_end(self):
        s = await self.playing(594_000)
        s.player.remote.paired = False
        await until(lambda: s.ended == 1, 20)
        self.assertEqual(s.vlc.count("button"), 0)

if __name__ == "__main__":
    unittest.main()
```

- [x] Applied, with a doc comment for `is_almost_over`, and 1500 as a named value.
- [x] Not paired, or converted by Stremio (`burned`): as before. `menu` isn't possible, or the length isn't sure.
- [x] Paused in the last seconds: nothing closes until it plays on.
- [x] Skipping to the very end: Stremio hears "ended" once, and the next episode has a picture.
- [x] Stremio hears "ended" **once**, also when VLC says `ended` a moment later.
- [x] A new trap in `CLAUDE.md`: a video that ran out leaves VLC without a picture for the next one.

## Fix 2: nothing works after the laptop slept

**What is known.** After waking up, the app had forgotten the video ("Ready" on the phone, no picture and title in Stremio's player), but Stremio's page still had it. The page then sends play to the app, and `Follower.hear` throws it away, because there is no session (`elif not s or not p: return`). `Follower.linked` only looks at the page's video when the app still has a session too. So nothing gets out of this by itself. Repeated on the stand-in: `let_go`, then `linked` with a video on the page, then `pause: false`. Nothing opens.

**A second way it goes wrong, seen right after the first.** The app did have the video this time. The owner read the log aloud: "play from Stremio", "lost the connection to VLC, trying again", "VLC was closed (… after play)". It still didn't work, and the owner thought that something played on in the background. This fits a dead connection (read, not proven): after the sleep the websocket to VLC still looks open (`Vlc.connected`), so `play` goes into nothing, the connection breaks, and after 1.5 seconds `Vlc.watch` calls it closed. VLC itself may still be there, with the old video. After that the log said "opened VLC", "VLC closed the last video", "opened VLC". So VLC **wasn't** closed: it still had the old video, and "VLC was closed" was wrong. `Player.recover` did start. The second "opened VLC" fits `Player.close_video` after a video that had to be told to end (`Vlc.forced`), but the owner didn't read the rest of that line. Whether "sent the video" and "playing after" came next isn't known.

- [x] After a sleep, don't trust the old websocket. Close it and connect again **before** any command goes out, and only then decide whether VLC still has the video (`Vlc.is_same`).
- [x] When VLC turns out to be gone or in the background: open it again at the same spot, once, with a picture. Never leave the old sound playing.
- [x] After a sleep, 1.5 seconds (`blamed` in `Vlc.watch`) is too short to call VLC closed. Give it the time to connect again. When it is still there with the video, just go on: don't close it and open it again.
- [x] A test on the stand-in with a connection that is silently dead: it takes `play`, answers nothing, and breaks a moment later.

**Not known:** which way the app lost the video. Likely `Follower.look`, which lets go when the link is away for more than 10 seconds, and a sleep counts as that. If the owner's log is with this file, look there first.

- [x] When Stremio's page has a video and the app has none, the app takes it up again, at the spot where it was. Not at `tv.load.start`: that is where it once began. `tv.last['time-pos']` in `bridge.js` has the right one.
- [x] It waits, **paused**. Waking up is no person who pressed play. Play then opens it on the TV.
- [x] Do it in one place, for `linked` and for a command that comes in without a session. `Follower.load` starts a video already, so use that.
- [x] A time jump is no lost link: when far more time passed than the loop waited, count the 10 seconds from then on.
- [x] After a sleep, the old connections to the Apple TV and VLC can be dead. Look at Task 3 of `plan-1.3.0.md`. Only drop the old connection, and never open VLC by itself here.
- [x] **While a video plays on a TV, Windows doesn't put the laptop to sleep.** The laptop sends the video, and Stremio itself plays nothing, so Windows may not notice. `SetThreadExecutionState` with `ES_CONTINUOUS | ES_SYSTEM_REQUIRED`, in `desktop.py`. Not while it is paused or over, and always given back when the app closes. The screen may still go off. Closing the lid still puts it to sleep.
- [x] Tests: asleep while paused and while playing, then play in Stremio, on the phone, and with "This PC" and back.

## Fix 3: the settings don't open while the console is open

**Cause (read, and it fits).** `main.show_window` looks for a window with a title that ends with "Stremio to Apple TV". The console is called "Log of Stremio to Apple TV" (`console.follow`), so that fits too. Then the console comes to the front, and the settings never open.

- [x] Give the console a title that doesn't end like that, such as "Stremio to Apple TV: log".
- [x] A test that `show_window` doesn't take the console for the settings. Use the real title of the console in it, not a copy of the text.

## Fix 4: after an update, Stremio doesn't close and open again

**Cause (read).** `Follower.begin` leaves a Stremio that is already open alone. After an update it only loads its page again.

- [x] When the app starts with `--updated`, Stremio closes and opens again. `Follower.launch` does that already, so don't write a second way.
- [x] A normal start with Stremio open stays as it is.
- [x] `main.until_closed` must not take this for someone who closes Stremio. Look at `Follower.launching`.
- [x] Tests for both.
- [ ] Not tried with the built program: an agent may not start it on this PC (rule 11). The first update from 2.0.2 shows it.

## Fix 5: Stremio sometimes visibly loads twice

**Cause.** `Page.inject` loads the page again, because `bridge.js` has to be there before Stremio looks for its player. `Page.find` only accepts the page once it has Stremio's address, and that can be too late.

- [x] During a start that the app did itself: connect to the page on our own debugging port before it has that address, and add the scripts. If they were in time, no second load is needed. Keep the second load for when they weren't.
- [x] The scripts may only do something on a page that `page.is_stremio` accepts. Test that.
- [x] One line in the log: after how long the page was found, and whether it had to load again.
- [x] Twelve starts in the real Stremio, before and after, with the lock of `tests/only_this_pc.py`.

**Not clearly better? Take it out, and say so.** This is the least important one. Don't spend long on it.

## Docs (rule 13)

- [x] `docs/architecture.md`: "How long VLC stays open" (the end of a video), "Opening and closing", "Updates", "The console", and what happens after a sleep.
- [x] There too, three names that are old: `Player.ask` and `Player.subtitles` are now in `Links`, and `Player.casting` is `links.from_cast`.
- [x] `docs/where-to-change.md`: a row for the end of a video.
- [x] `CLAUDE.md`: "Current work" points to this file, and the new trap.
- [x] `docs/bugs-2.0.0.md`: one line at the top that 2.0.1 was tried, with a link to this file.
- [x] `README.txt`: only if something in it is no longer true.
- [x] `CHANGELOG.md`, under `## 2.0.2`, in plain words. The build fails without it.
- [x] No names, titles or addresses. This repository is public.

## Check, and release

1. No duplicate methods, and nothing left that nobody calls.
2. The whole suite, `tests\measure.py` next to the numbers from the start, and `tests\real_stremio.py`. Starting, switching and skipping may not get slower.
3. `VERSION = "2.0.2"` in the last commit. It is 2.0.2 and not 2.1.0, because it only fixes things.
4. Show the owner a short summary, and merge to `main` after a yes. GitHub then tests, builds, and makes a **draft** release `v2.0.2`. Check that the build is green, and that the draft has the .exe, the .zip and the installer.
5. **Ask the owner for the short test below**, with the installer from the draft.
6. After the owner's yes on that test, publish the draft: `gh release edit v2.0.2 --draft=false --latest`. Not before (rule 10): a published version can't be changed any more.
7. Not good? Fix it, and push to `main` again. The draft is then made again, with the same number.

## The owner's test

1. Play an episode on the TV, skip to the last minute, and let the next one start by itself. It has a picture and sound. Do it twice.
2. Pause an episode on the TV, let the laptop sleep for a few minutes, and wake it. Press play in Stremio. It goes on where it was.
3. Switch the console on under Help, close the settings, and open them again from Stremio.
4. Open Stremio a few times. Does it still visibly load twice?

## Numbers

| | 2.0.1 | 2.0.2 |
|---|---|---|
| Tests, and how long they take | 246 in 107 s | 288 in 88 s, with 32 at a time instead of 16 |
| `measure.py`: start, switch (next episode), skip | 1.4, 2.3, 0.9 s | 1.4, 2.3, 0.8 s |
| Second load, of 12 starts in the real Stremio | 12, and in 7 of them something was drawn already | 0 |
| `real_stremio.py` | | all ok |

## What was added to this plan

A second reading found gaps, and each has a test now:

- The remote connects 20 seconds before the end, because `menu` has to work at once.
- A video that ran out after all: the app goes to the home screen of the TV and opens VLC again before the next one. That is a second exception to rule 3, next to a VLC that hangs.
- Leaving the player after a sleep doesn't open VLC.
- The slow start was one second of waiting in `Follower.run`, which had just begun when Stremio was opened. That, and getting in while the page is still blank, solved fix 5.

## Not checked on a real Apple TV

- That the home screen helps after a video that ran out.
- What VLC says after a real sleep, and whether it plays on by itself. The stand-in only knows what was seen before.
- Whether Windows stays awake on battery too: some laptops ignore that request then.

- That closing the video just before its end really gives the next one a picture. "Watch now" does the same and works, but the owner's test has to prove it.
