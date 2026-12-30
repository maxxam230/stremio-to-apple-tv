# Version 2.1.0: a Status tab, and watching on a phone

> **Built, and waiting for the owner's test**, which is below. It is on the branch `version-2.1.0`, with a draft pull request. Nothing is on `main`. How it works is in [architecture.md](architecture.md), under "Watching on a phone" and "The Status tab".

## What the owner decided

- iPhone and iPad first, Android too.
- Films are still chosen in Stremio on the PC. The phone doesn't browse.
- Any connected phone may take the film over. A phone sees itself and the TVs, not other phones. Stremio on the PC shows every connected phone. A phone is only in the list while its page is open.
- Smooth is the standard: 1080p when it has to be converted. "Best" is a choice on the phone.
- When the phone locks, its page closes or a screen drops out: pause, and keep the spot. It goes on wherever someone picks. Never to the PC by itself.
- Tap Play: full screen right away. A button for a small floating window. Two taps at the side: 10 seconds. Subtitles small, normal or large. The next episode starts by itself.
- A phone can get a name of its own, in the settings on the PC.
- The Status tab is only on the PC.
- The PC stays awake while a film really plays, on a TV or a phone. It may sleep when the film is paused.
- Both parts come out together.

## What was decided while building

- After a start, the app isn't on the network, so no phone could connect and none could be picked. So the menu in Stremio got "Watch on a phone". That is a person who asks for it, as rule 6 wants.
- The sound comes from the audio track that Stremio's server names, not from a hidden track in the file. That works for every kind of file.
- A film that the phone can't play is asked once more in the simplest kind, before a message says so.
- With two pages of the same phone open, the newest one plays.
- An iPad says that it is a Mac, so a Mac that scans the code is called "iPad" too.
- "Can't keep up" shows as "Still loading…" after 15 seconds, and in the Status tab as the video that isn't loaded far enough ahead.

## What was tried

- The whole way in a real browser (Chromium, as on Android), with Stremio's own server 4.25.2 and made-up films: starting at a place, skipping, subtitles, another language, pausing on both sides, and a 4K HEVC film turned into 1080p.
- Each connection of the phone, on stand-ins: `test_phone_video.py`, `test_watch.py`, `test_status.py`.

| | 2.0.2 | 2.1.0 |
|---|---|---|
| Tests | 288 | 341 |
| `measure.py` on the same PC: start, switch (next episode), skip | 1.4, 2.3, 0.8 s | 1.4, 2.3, 0.8 s |
| Phone, H.264 film: from picking to playing | | about 1.5 s |
| Phone: a skip | | about 1 s |

What Stremio's server does, for whoever changes `converter.py`:

- The playlist covers the whole film at once. `maxWidth` sets the widest picture when it converts, `/hlsv2/<id>/destroy` stops it, and it stops by itself after 2 minutes without a question. It makes one film at a time.
- H.264 is copied. 4K HEVC to 1080p took about 1.8 s for 6 seconds of film on 2 cores.
- It answers 500 for a piece that it gives up after a skip, and it calls HEVC `hev1`.

## What the owner found, and where it stands

This is the list to keep. Every new point gets a line here first, and its state changes with the work.
**To do**, **Busy**, **Built** (tested on stand-ins, waits for the owner), **Done** (the owner saw it work), or **Not possible**.

| # | What | State | How |
|---|---|---|---|
| 1 | On an iPhone the full screen button often does nothing, mostly after the first film | Built | Safari refuses it while a film loads, too long after a tap, and while it is busy with the last time, and it counts the small window as full screen. That is in its own code (`HTMLVideoElement.cpp`), and wasn't seen by us on a real one. Now the film fills the page at once with our buttons, and Apple's full screen takes over when the phone allows it. `enter` in `watch.js` |
| 2 | The film on the phone has an AirPlay button | Built | Switched off on the film (`phone.html`). It would go from the PC to the phone to the TV, past VLC. Screen mirroring of the iPhone itself stays possible |
| 3 | Going to "This PC" plays another audio track | Built | The PC player began with the track that the file prefers, and a track picked on the phone wasn't remembered by Stremio. Now the track goes along each way, and Stremio remembers it. `from`, `begin` and `remember` in `bridge.js` |
| 4 | No controls on the phone while This PC plays | Built | `this_pc.py`, with `pcSays` and `pcDo` in `bridge.js`. Stop stays off, because closing the player is up to whoever sits there. The laptop still wins |
| 5 | Switching between screens on the phone jumps | Built | The parts of the page slide, the button lights up at once, and the title stays while the film moves. `smoothly` and `between` in `phone.js`. A player that shrinks into a small bar was left out: more risk than it gives |
| 6 | The Dynamic Island shows what plays, also in full screen | Not possible | iOS does that itself for all sound of a web page, also without anything from us (`MediaSessionManagerCocoa.mm`). The only way around it is to call the sound "ambient", and then the film is silent with the silent switch on |
| 7 | Which kinds of picture and sound work on a phone | Plan | [plan-codecs.md](plan-codecs.md) waits for the owner's choices |

## Still to do

- [ ] `tests\real_stremio.py` on the owner's PC, because `panel.js` and `bridge.js` changed: a phone in the menu, "Watch on a phone", and points 3 and 4.
- [ ] The owner's test.
- [ ] After a yes: merge to `main`. GitHub makes the draft, and the owner publishes it.

## The owner's test

1. Open the app. In Stremio, click "This PC" at the top right, then "Watch on a phone". Open the page on the phone. The phone shows up in that menu.
2. Pick the phone, and play a film. Tap once if the phone asks for it. It has a picture and sound, and goes full screen.
3. Pause and skip on the PC, on the phone, and in full screen. Tap twice at the side of the film.
4. Other subtitles, their size, and another language.
5. A 4K film. If the picture doesn't come, does it come a moment later?
6. Let the next episode start by itself.
7. Lock the phone for a minute, and unlock it. The film waits at the same spot.
8. The small window: leave the page, and the film goes on.
9. Move the film: PC, phone, Apple TV, phone, PC.
10. "Apple TV settings", Status: is everything there, and is it right? Give the phone another name under Phones.
11. Play on the Apple TV like before, also the next episode. Nothing is different.
12. While it plays on This PC: use the buttons on the phone. Pick another language there, and move the film to the TV, the phone and back. The language stays.
13. Full screen on the phone, also for the second film.
14. Close Stremio. The phone stops.

If something is wrong: "Copy text" under Help, before closing the app.

## Not checked on a real phone or Apple TV

- **Everything that only an iPhone or iPad does:** that Safari takes these pieces, HEVC with the name `hvc1`, the next film without a tap, full screen with Apple's buttons, the small window, subtitles in Apple's player, and what happens when it locks.
- A real Android phone.
- How well the owner's PC converts 4K, and whether the Wi-Fi keeps up with "Best".
- The menu in the real Stremio.
