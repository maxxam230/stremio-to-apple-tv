# What was found in 2.1.0, and fixed in 2.1.1

> **Built, and waiting for the owner's test**, which is below. It is on the branch `version-2.1.1`. Nothing of it is on `main`, and nothing is published.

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

- [ ] `tests\real_stremio.py` on the owner's PC, with Stremio closed, because `bridge.js` changed.
- [ ] The owner's test.
- [ ] The owner's choices for [plan-codecs.md](plan-codecs.md).
- [ ] After a yes: merge to `main`. GitHub makes the draft, and the owner publishes it.

## The owner's test

1. On the iPhone: full screen, close it, play a second film, and press full screen again. Also press it while a film still loads.
2. Pick another audio track on the phone. Move the film to the TV, the phone and the PC. The track stays.
3. While the film plays on This PC: pause, skip, the bar, subtitles and audio on the phone.
4. Move the film a few times, and look at the phone. Does it still jump?
5. In full screen, there is no AirPlay button.
6. Play on the Apple TV like before, also the next episode.

## Not checked on a real phone or in the real Stremio

- Full screen, AirPlay and the sliding on a real iPhone.
- That Stremio's own player takes the audio track with the film, and that Stremio remembers a track from the phone. This follows from its code, and was tried on a stand-in only.
