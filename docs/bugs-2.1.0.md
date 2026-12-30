# What was found in 2.1.0, and fixed in 2.1.1

> **Released as 2.1.1, and tested by the owner on 30 December 2026: it went well.** Something new that comes up gets a line in the table, and a fix needs a new number.

## What the owner found, and where it stands

This is the list to keep. Every new point gets a line here first, and its state changes with the work.
**To do**, **Busy**, **Built** (tested on stand-ins, waits for the owner), **Done** (the owner saw it work), or **Not possible**.

| # | What | State | How |
|---|---|---|---|
| 1 | On an iPhone the full screen button often does nothing, mostly after the first film | Done | Safari refuses it while a film loads, too long after a tap, and while it is busy with the last time, and it counts the small window as full screen. That is in its own code (`HTMLVideoElement.cpp`), and wasn't seen by us on a real one. Now the film fills the page at once with our buttons, and Apple's full screen takes over when the phone allows it. `enter` in `watch.js` |
| 2 | The film on the phone has an AirPlay button | Done | Switched off on the film (`phone.html`). It would go from the PC to the phone to the TV, past VLC. Screen mirroring of the iPhone itself stays possible |
| 3 | Going to "This PC" plays another audio track | Done | The PC player began with the track that the file prefers, and a track picked on the phone wasn't remembered by Stremio. Now the track goes along each way, and a track from the phone goes through Stremio's own function, so that Stremio keeps it. `fresh`, `begin` and `tv.audio` in `bridge.js`. Seen in the real Stremio, with a made-up film |
| 4 | No controls on the phone while This PC plays | Done | `this_pc.py`, with `pcSays` and `pcDo` in `bridge.js`. Stop stays off, because closing the player is up to whoever sits there. The laptop still wins. Seen in the real Stremio: looking, pausing, playing, skipping and the bar |
| 5 | Switching between screens on the phone jumps | Done | The parts of the page slide, the button lights up at once, and the title stays while the film moves. `smoothly` and `between` in `phone.js`. A player that shrinks into a small bar was left out: more risk than it gives |
| 6 | The Dynamic Island shows what plays, also in full screen | Not possible | iOS does that itself for all sound of a web page, also without anything from us (`MediaSessionManagerCocoa.mm`). The only way around it is to call the sound "ambient", and then the film is silent with the silent switch on |
| 7 | Which kinds of picture and sound work on a phone | Plan | [plan-codecs.md](plan-codecs.md) waits for the owner's choices |

## What the check in the real Stremio found

The first version of 2.1.1 was only tried on stand-ins. These were wrong, and are fixed, each with a test in `bridge_test.js` or `real_stremio.py`:

| What | Why | State |
|---|---|---|
| A film that went from the TV or the phone back to This PC didn't play at all | The audio track was added to the options of `loadfile`, and Stremio's player then loads nothing. Now it gets the track once the film is there | Done |
| A track picked on the phone went back to the first one on the next screen | Stremio only keeps a track that came through its own menu function | Done |
| The phone could be refused right after a film moved to This PC | Stremio's own commands at the start counted as someone at the laptop | Done |
| The next film on This PC could show no audio track on the phone | Stremio's player only says what changes, so the last one has to be kept | Done |
| `ThisPc` had its own copies of `skip`, `volume` and `insist` | They come from `Screen` now | Done |

Checked: all 351 tests, and all 35 steps of `real_stremio.py`, which now also has the audio track and the phone as remote. `phone.js` and `watch.js` were read, without finding a mistake.

## Still to do

- [x] `tests\real_stremio.py` on the owner's PC.
- [x] The program is built (`dist\Stremio-to-Apple-TV.exe`).
- [x] The installer: GitHub makes it for the release. Inno Setup 6 isn't on the owner's PC.
- [x] The owner's test of the released version.
- [ ] The owner's choices for [plan-codecs.md](plan-codecs.md).
- [x] The owner's yes to merge and release.

## The owner's test

1. On the iPhone: full screen, close it, play a second film, and press full screen again. Also press it while a film still loads.
2. Pick another audio track on the phone. Move the film to the TV, the phone and the PC. The track stays.
3. While the film plays on This PC: pause, skip, the bar, subtitles and audio on the phone.
4. Move the film a few times, and look at the phone. Does it still jump?
5. In full screen, there is no AirPlay button.
6. Play on the Apple TV like before, also the next episode.

## What we didn't check ourselves

The owner said that the whole test went well, without a report for each step.

- Full screen, AirPlay and the sliding on a real iPhone.
- That Stremio still knows a track from the phone after its player was closed. It only stores that for a film with a title page, and the made-up film has none.
- Subtitles on the phone for a film on This PC: the made-up film has none.
