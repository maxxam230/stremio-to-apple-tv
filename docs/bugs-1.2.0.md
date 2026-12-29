# Bugs in 1.2.0, seen on a real Apple TV

Found on 29 December 2026: the owner tested the published 1.2.0, and the code was read and run on the stand-in afterwards. **Fixed in 1.2.1, on the stand-in.** Not yet confirmed on a real Apple TV. That version can also test the update (see the end).

How sure each cause is:

- **Reproduced**: happens in the 1.2.0 code on the stand-in, once the stand-in behaves like VLC's own source code.
- **Read**: follows from the code, not run.
- **Open**: needs one more piece of information.

## In short

1. The app thinks that VLC still has a video after it was closed. That one mistake makes it leave VLC, say "Paused" and "VLC is playing something else", and makes stopping impossible.
2. Some videos get a 403 (forbidden) when this app asks for them, while Stremio's own player can play them. The app hides that, and says "playing" and then "Stopped on the TV".
3. After switching to "This PC", Stremio thinks that the video is paused while it plays. So its pause button does nothing.

The tests didn't see 1 and 2, because the stand-in is friendlier than the real VLC.

## The test, run by run

1. **Everything closed, then only the app.** VLC opened almost at once, Open Stremio worked, a film played. Another language: VLC quit and came back, "Stopped on the TV". Play: "VLC is playing something else", and nothing could be stopped. A series: VLC opened and closed, "VLC is playing something else". The status in the settings kept jumping.
2. **App and Stremio started again, a series.** Nothing for a while, then VLC came and went. The log said "sent the video to VLC" and "playing after 9 s", while VLC showed its Local Network menu. The log had a 403.
3. **VLC closed on the TV first, a series.** "Stopped on the TV", then "Paused". Play in Stremio jumped back to pause. The 403 was in the log of this run too.
4. **"Sound but no picture", Start again.** VLC closed, the video was sent, "playing after 7 s", nothing on the TV.
5. **"This PC".** VLC closed, and the same episode played on the laptop at once. Pausing it in Stremio didn't work.
6. **Stremio alone first (fine), then the app.** Stremio had to restart once. The series was started with "This PC" still chosen, and then the TV was picked. VLC closed, opened, closed to the home screen, opened, waited, and ended in its menu: "Stopped on the TV". In the log: the 403, "sent the video to VLC", "playing after 8.9 s", "the video was stopped on the TV". Stremio's play button no longer worked.
7. **Another film.** The log showed a 403 again, but after a while the film did play.

## What the owner saw, and why

| What happened | Bug |
| --- | --- |
| Another audio language: VLC goes to the home screen and comes back | 1 |
| "VLC is playing something else", while VLC only shows its Local Network menu | 1 |
| Status in the settings jumps between "Paused" and "VLC is open" | 1 |
| Stop does nothing | 1 |
| A series opens VLC, which closes again | 1 when something played before, 2 otherwise |
| "Stopped on the TV", though nobody touched the TV | 2 |
| Play in Stremio jumps back to pause at once | 2 |
| "playing after 7 s" or "9 s", while nothing plays | 2 |
| "Start again" sends the video, but nothing plays | 2 |
| Picking the TV during a video: VLC closes, opens and closes | 1 and 2 |
| Pause in Stremio does nothing after choosing "This PC" | 3 |

## Bug 1: the app sees a video that isn't there

**Reproduced.** The rule about VLC's answers in `CLAUDE.md` and the plan is wrong. It says that VLC doesn't answer `playing` when it has no video, and answers `{}` when it is paused. That only holds until the first video.

In VLC 3.7.4, `sendDataWithDict` answers as long as `currentlyPlayingMedia` exists, and that is `_mediaPlayer.media`. `stopPlayback` stops the player and empties the list, but nothing there clears that media. So after the first video, VLC answers `{}` for as long as it is open, also in its menu. (Read in VLC's source; what happens on the TV fits. A log of the raw messages would settle it.)

What goes wrong with that in 1.2.0:

- `Vlc.receive`: `elif not kind and before == "idle": self.turn("paused")`. Every `{}` after a video was closed becomes a paused video that isn't ours. That gives "Paused" and "VLC is playing something else". Closing it makes it `idle`, the next question a second later makes it `paused` again: the jumping status, and a stop that never lasts.
- `Vlc._clear` presses `menu`, and `until_closed` asks VLC what it does. VLC sends `ended`, and right after it `{}`. The phase goes `idle` and back to `paused` before anyone looks. So it presses `menu` a second time, now in VLC's own menu, and **that leaves VLC**.
- `Follower.load` closes the old video in `make_ready`, and `Player._show` closes again. The second time there is only the ghost, so `menu` is pressed there too.
- When closing takes VLC longer than 1.2 s, the second press comes too early as well. The second press was a mistake in the plan, not in how it was built.

On the stand-in, with only that answer changed: switching audio pressed `menu` twice and left VLC, the next video never opened within 12 seconds, and after Stop and "Close it" the ghost came back within 7 seconds.

**Fix**

- [x] `{}` never means that there is a video. From `idle`, only `play` or `playing` does. `{}` may still turn `playing` into `loading`.
- [x] After `ended`, a late `pause` or `{}` changes nothing. `_clear` must remember that it saw `ended`, instead of looking at the phase afterwards.
- [x] Press `menu` **once**, only for a video that was really seen. Then wait up to about 4 s for `ended`. If it doesn't come, open VLC again by its id rather than pressing more buttons.
- [x] Close the old video in one place, not in both `make_ready` and `_show`.
- [x] A video that was paused before the app connected can't be told from no video. Treat it as none: `openURL` replaces a paused one.
- [x] Stop always ends in "stopped" in the app, whatever VLC answers, and stays there until something is really played.

## Bug 2: a refused video looks like "playing" and "Stopped on the TV"

### Where the 403 comes from

`Stremio: the video can't be loaded yet: 403, message='Forbidden'` is written in one place: `Follower.warm`, when `media.Source.open` asks for the video link itself. So **the server behind the link refuses this app**. It isn't the app's own server refusing the Apple TV: that has a guard with a 403 too, but it writes nothing in the log. The word "Stremio:" in front is misleading. If the link goes through Stremio's own local server, that one can also be passing on a 403.

"This PC" gives the same link to Stremio's own player (mpv), and there the episode played. So the link works, and something differs in how or when this app asks. Why is **open**. In run 7 a video played although its log had a 403, so the refusal may also come and go. (`Source.open` runs again when VLC asks, so a second try can succeed.) The candidates:

- **The app changes the link** (certain that it does, not that it matters). aiohttp rewrites a link before it sends it, and does the same after a redirect. Tried: `%28` becomes `(`, `%3D%3D` becomes `==`, `%2F` in a query becomes `/`. Servers that sign their links can refuse a changed one. This would refuse the same link every time.
- **The app says that it is Python** (certain that it does). It sends `User-Agent: Python/... aiohttp/...`. Some servers refuse that, also every time.
- **Too many questions at once** (a guess, fits run 7). `Follower.load` starts `probe`, which lets Stremio's server open the link, and `warm`, which opens it here, at the same moment. When the TV is picked during a video, the PC's player has only just let go of it. A server that allows one connection per link can refuse the second one for a moment.

The new log line below tells them apart: if the same link is refused every time, it is one of the first two; if a second try works, it is the third.

**Checked afterwards** in the real Stremio on Windows, with a made-up film on the PC: its own player introduces itself as `libmpv` and sends the link unchanged, apart from spaces. 1.2.1 does the same. Which of the three it was is still **open**: the log now says which server refused it, and how often.

### What the app does with it

**Reproduced** with a link that answers 403. The app sends it to VLC anyway. VLC sends `play` as soon as it *starts opening* a link, before it has any picture. `Vlc.receive` takes that as playing, so the log says "playing after ...s". VLC then gives up and sends `ended`, and the app says "Stopped on the TV". Play in Stremio repeats all of it and ends on pause. Bug 1 then adds "VLC is playing something else".

**Fix**

- [x] Send links exactly as they came: `yarl.URL(link, encoded=True)` in `media.Source.request` and `media.relay`, and follow redirects the same way (`requote_redirect_url=False` on the session, and keep the direct link encoded).
- [x] Send a normal player's `User-Agent`. Don't copy headers from Stremio without looking at what is in them.
- [x] Log, without the link: the status, whether it went wrong at the first server or after a redirect, and whether that server is this PC. With that, one more test shows which difference it was.
- [x] After a 403, try twice more, after about 1 and 3 seconds, one request at a time. **Not done yet:** start `probe` after `warm` has its answer, if the log shows that the third candidate is right.
- [x] `Source` remembers that a link was refused after those tries. Then nothing goes to VLC, and the window says "This stream doesn't work. Pick another one in Stremio." with **Try again**. (This is task 1 of the 1.3.0 proposal; it can't wait.)
- [x] "Playing" only counts after a `playing` answer whose time moves. `play` alone means loading.
- [x] `ended` within a few seconds after sending, without a picture, means "could not play", never "Stopped on the TV".

## Bug 3: no pause after choosing "This PC"

**Reproduced** by running `bridge.js`. When the TV had stopped or failed, the app told Stremio that the video is paused. `here()` then starts the PC's player and sets its pause off, but doesn't tell Stremio's page. The PC's player was never paused, so it reports no change either. Stremio still believes "paused", and its button sends "play" over and over.

**Fix**

- [x] In `here()`, also tell the page: `emit('mpv-prop-change', { name: 'pause', data: false })`. Check the same for `paused-for-cache`, or a loading circle can stay.
- [x] `Follower.choose` first waits until the TV has closed its video, which takes seconds with bug 1, and only then hands over. Meanwhile `tell` already says "off", which pauses Stremio. Hand over to the PC first, then close the TV.

## Make the stand-in as strict as the real VLC

Do this first, and see the tests fail:

- [x] `push` answers for as long as there has been a video since VLC opened, not only while one is open.
- [x] A link that answers with an error: `play`, half a second later `ended`, and no picture.
- [x] Closing can take 0 to 2 seconds (`stopPlayback` waits for the network) before `ended` comes.
- [x] `menu` without a video leaves VLC. It already notes "left VLC"; every test should check that this never happens.
- [x] A film server that answers 403, and one that checks that the link arrives unchanged.
- [x] `bridge.js`: after "This PC", the page knows that it isn't paused.

How to make both bugs happen in `tests/fake_vlc.py`, as it was done for this report:

```python
# FakeVlc.__init__: whether there has been a video since VLC opened
self.media = False
# push(): answer while self.media, instead of while self.url
# show(): self.media = True as soon as a video opens. For a refused link (r.status >= 400):
self.media = True
await self.push(type="play", currentTime=0)
await asyncio.sleep(0.5)
await self.push(type="ended")
self.ended = time.monotonic()
return
# close(): first self.url, self.playing = None, False, then await asyncio.sleep(self.stop_takes), then push "ended"
# quit(): self.media = False
```

Then play a film, send `audio` with track 2, play a second film, and stop. Look for "left VLC" in the log of the stand-in.

## The update from 1.2.0 to 1.2.1

This is the first real test of updating with the new settings. Read in the code of 1.2.0, not tried on Windows:

- The app looks at the start and every hour. Opening the settings shows the version, and **Updates > Check for updates** always answers.
- A video that is only a ghost (bug 1) doesn't hold the pop-up back, because it doesn't count as a video of this app.
- After Yes it downloads, checks the size and SHA-256, keeps "Stremio to Apple TV (previous).exe", and starts the new version in the same window.
- The update itself runs in the code of **1.2.0**. A mistake in that part can't be fixed by 1.2.1.

What the owner does, after publishing 1.2.1:

1. Open the installed 1.2.0, not a newly downloaded file. Within about 15 seconds the pop-up should show 1.2.1. If not: settings, Updates, Check for updates, and write down the answer.
2. Press Yes. The button counts up, says "Restarting…", and the window comes back by itself.
3. Check that the settings say 1.2.1, that the Apple TV is still paired, and that a film plays.

If it fails: close the app and open "(previous).exe", or download the zip from the Releases page. The error in the pop-up and the log say what went wrong.

## Order

Stand-in, bug 1, bug 2, bug 3, and then 1.2.1. Correct the rule about VLC's answers in `CLAUDE.md` and `docs/plan-1.2.0.md` in the same change. Never test on the real Apple TV yourself (rule 11): ask the owner. Their test: a film, another language, the series that failed, next episode, stop, "This PC", pause, and picking the TV again during a video.
