# Bugs in 1.2.0, seen on a real Apple TV

Found on 29 December 2026: the owner tested the published 1.2.0, and the code was read and run on the stand-in afterwards. **No code has been changed yet.**

How sure each cause is:

- **Reproduced**: happens in the 1.2.0 code on the stand-in, once the stand-in behaves like VLC's own source code.
- **Read**: follows from the code, not run.
- **Open**: needs one more piece of information.

## In short

1. The app thinks that VLC still has a video after it was closed. That one mistake makes it leave VLC, say "Paused" and "VLC is playing something else", and makes stopping impossible.
2. Some videos get a 403 (forbidden) when this app asks for them, while Stremio's own player may have them. The app hides that, and says "playing" and then "Stopped on the TV".
3. After switching to "This PC", Stremio thinks that the video is paused while it plays. So its pause button does nothing.

The tests didn't see 1 and 2, because the stand-in is friendlier than the real VLC.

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

- [ ] `{}` never means that there is a video. From `idle`, only `play` or `playing` does. `{}` may still turn `playing` into `loading`.
- [ ] After `ended`, a late `pause` or `{}` changes nothing. `_clear` must remember that it saw `ended`, instead of looking at the phase afterwards.
- [ ] Press `menu` **once**, only for a video that was really seen. Then wait up to about 4 s for `ended`. If it doesn't come, open VLC again by its id rather than pressing more buttons.
- [ ] Close the old video in one place, not in both `make_ready` and `_show`.
- [ ] A video that was paused before the app connected can't be told from no video. Treat it as none: `openURL` replaces a paused one.
- [ ] Stop always ends in "stopped" in the app, whatever VLC answers, and stays there until something is really played.

## Bug 2: a refused video looks like "playing" and "Stopped on the TV"

### Where the 403 comes from

`Stremio: the video can't be loaded yet: 403, message='Forbidden'` is written in one place: `Follower.warm`, when `media.Source.open` asks for the video link itself. So **the server behind the link refuses this app**. It isn't the app's own server refusing the Apple TV: that has a guard with a 403 too, but it writes nothing in the log. The word "Stremio:" in front is misleading. If the link goes through Stremio's own local server, that one can also be passing on a 403.

"This PC" gives the same link to Stremio's own player (mpv), and there the episode played. So the link is fine, and the difference is in how this app asks. Two differences are certain, which one matters is **open**:

- **The app changes the link.** aiohttp rewrites a link before it sends it, and does the same after a redirect. Tried: `%28` becomes `(`, `%3D%3D` becomes `==`, `%2F` in a query becomes `/`. Servers that sign their links can refuse a changed one. This fits "a film worked, the series didn't". It is the first thing to fix.
- **The app says that it is Python.** It sends `User-Agent: Python/... aiohttp/...`. Some servers refuse that.

### What the app does with it

**Reproduced** with a link that answers 403. The app sends it to VLC anyway. VLC sends `play` as soon as it *starts opening* a link, before it has any picture. `Vlc.receive` takes that as playing, so the log says "playing after ...s". VLC then gives up and sends `ended`, and the app says "Stopped on the TV". Play in Stremio repeats all of it and ends on pause. Bug 1 then adds "VLC is playing something else".

**Fix**

- [ ] Send links exactly as they came: `yarl.URL(link, encoded=True)` in `media.Source.request` and `media.relay`, and follow redirects the same way (`requote_redirect_url=False` on the session, and keep the direct link encoded).
- [ ] Send a normal player's `User-Agent`. Don't copy headers from Stremio without looking at what is in them.
- [ ] Log, without the link: the status, whether it went wrong at the first server or after a redirect, and whether that server is this PC. With that, one more test shows which difference it was.
- [ ] `Source` remembers that a link was refused. Then nothing goes to VLC, and the window says "This stream doesn't work. Pick another one in Stremio." with **Try again**. (This is task 1 of the 1.3.0 proposal; it can't wait.)
- [ ] "Playing" only counts after a `playing` answer whose time moves. `play` alone means loading.
- [ ] `ended` within a few seconds after sending, without a picture, means "could not play", never "Stopped on the TV".

## Bug 3: no pause after choosing "This PC"

**Reproduced** by running `bridge.js`. When the TV had stopped or failed, the app told Stremio that the video is paused. `here()` then starts the PC's player and sets its pause off, but doesn't tell Stremio's page. The PC's player was never paused, so it reports no change either. Stremio still believes "paused", and its button sends "play" over and over.

**Fix**

- [ ] In `here()`, also tell the page: `emit('mpv-prop-change', { name: 'pause', data: false })`. Check the same for `paused-for-cache`, or a loading circle can stay.
- [ ] `Follower.choose` first waits until the TV has closed its video, which takes seconds with bug 1, and only then hands over. Meanwhile `tell` already says "off", which pauses Stremio. Hand over to the PC first, then close the TV.

## Make the stand-in as strict as the real VLC

Do this first, and see the tests fail:

- [ ] `push` answers for as long as there has been a video since VLC opened, not only while one is open.
- [ ] A link that answers with an error: `play`, half a second later `ended`, and no picture.
- [ ] Closing can take 0 to 2 seconds (`stopPlayback` waits for the network) before `ended` comes.
- [ ] `menu` without a video leaves VLC. It already notes "left VLC"; every test should check that this never happens.
- [ ] A film server that answers 403, and one that checks that the link arrives unchanged.
- [ ] `bridge.js`: after "This PC", the page knows that it isn't paused.

## Order

Stand-in, bug 1, bug 2, bug 3, and then 1.2.1. Correct the rule about VLC's answers in `CLAUDE.md` and `docs/plan-1.2.0.md` in the same change. The first real test after that: a film, another language, a series, next episode, stop, "This PC", pause.
