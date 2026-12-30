# Plan: which kinds of picture and sound work on a phone

> **A plan, without a yes. Don't build it yet.** It is about watching on a phone (2.1.0). Films on the Apple TV play in VLC and aren't touched by this.

## How it works now

A film file has a picture of some kind (H.264, HEVC, AV1), sound of some kind (AAC, Dolby, DTS) and subtitles. A phone plays only some of these. The phone tells the app what it can play. Stremio's server on the PC then passes the picture and sound on as they are ("copied"), or makes them again in a kind that every phone plays ("converted"). Copying is quick and loses nothing. Converting costs work for the PC and some quality.

## What was tried

Each kind was made as a small film and asked from Stremio's own server 4.25.2, in the same words that the app uses.

| In the film | What the phone gets now | Good? |
|---|---|---|
| H.264, the usual kind | The same picture | Yes |
| **H.264 in 10 bits** (often anime) | The same picture, which iPhones aren't made for. The second try gives **the same picture again**, because "the simplest kind" still copies H.264 | **No. Probably "can't play this video"** |
| HEVC, also 4K | The same picture | Yes, if the phone knows HEVC |
| HDR10 in HEVC | The same picture, still HDR | Probably, see below |
| HDR that has to be converted | A normal picture that is only **called** normal: the server changes the label, not the colours | **No. Expect grey, washed-out colours** |
| AV1 | Converted to H.264 | It works, but for nothing on phones that play AV1 themselves |
| Anything converted | **Always 24 pictures a second.** A film of 50 a second came out as 24 | Films are fine. Sport and some series get jerky |
| AAC sound | The same sound when it is stereo | Yes |
| Dolby Digital 5.1 | Converted to stereo AAC, because the app asks for 2 channels at most | It works, but the surround is lost |
| Dolby Digital Plus, also with Atmos | Converted to stereo AAC, for the same reason | It works, surround and Atmos are lost |
| DTS, DTS-HD, TrueHD, FLAC, Opus | Converted to AAC | Yes. That's right for DTS and TrueHD, which phones don't play |
| Subtitles that Stremio offers as a file | Shown | Yes |
| Subtitles inside the film, as text or as pictures (PGS, from Blu-ray) | Not shown. The server also leaves picture subtitles out by itself | Pick subtitles from an add-on |

Two more from the server's code:

- A picture that is converted because of its colours, 10 bits or AV1 is also made at most 1080p in "Smooth".
- When a file doesn't say where it can be cut, or how long a piece of sound is, the server converts it, whatever the app asks for.

## What phones play

| Kind | iPhone and iPad | Android |
|---|---|---|
| H.264, 8 bits | Yes | Yes |
| H.264, 10 bits | Not in Apple's list, which stops at the "High" kind | Not promised |
| HEVC, 8 and 10 bits | Yes, if it is called `hvc1`. The app takes care of that | Only when the phone has a chip for it |
| HDR10 and HLG | In Apple's list | Depends on the phone |
| Dolby Vision, profile 5 | In Apple's list, but only when the film is labelled as Dolby Vision. The app doesn't do that. Without the label, colours are expected to be wrong (green and purple) | Few phones |
| Dolby Vision, profile 8 | Has normal HDR10 or HLG inside, so it should play as that | The same |
| Dolby Vision, profile 7 (4K Blu-ray) | Not in Apple's list. The HDR10 part should play | The same |
| AV1 | iPhone 15 Pro, the iPhone 16 line and newer. Older ones have no chip for it | Android 14 and newer always has it |
| VP9 | Not in Apple's list for this way of sending | Yes |
| Dolby Digital, Digital Plus, Atmos | In Apple's list | Not promised, most browsers don't |
| FLAC | In Apple's list | Yes |
| DTS, TrueHD | No | No |

## The plan

Each step can go out by itself. The first two repair something. The others make it nicer.

### Step 1. The second try really is the simplest kind

When a phone can't play a film, the app tries once more. That second try has to convert everything (`forceTranscoding` in what `converter.py` asks), not copy H.264 again. The test film in 10 bits then came out as a kind that every phone plays.

Also: the app looks beforehand whether H.264 is in 10 bits, so that nobody waits for a first try that can't work.

*What it gives:* films that now end in "can't play this video" play. **Small, and the most important one.**

### Step 2. Never convert HDR when it isn't needed, and say it when it is

- A phone that plays HEVC keeps getting HDR as it is, also in "Smooth".
- The app reads whether a film is HDR or Dolby Vision profile 5.
- When HDR has to be converted, or a film is Dolby Vision profile 5, the phone shows one line: "The colours may look wrong. Pick a stream without HDR." Repairing the colours isn't possible through Stremio's server: it has no setting for that.

*What it gives:* no more guessing why a film looks grey or green.

### Step 3. Surround sound

The app allows 6 channels in place of 2 for a phone that says that it plays Dolby. In the test, Dolby Digital and Dolby Digital Plus in 5.1 then came through untouched. DTS becomes AAC in 5.1.

AirPods can make room sound of this. On the phone's own speaker there is little to hear, and voices can be softer than in stereo. So it is a choice on the phone: **Sound: Stereo or Surround.** Atmos hides inside Dolby Digital Plus, so it should come along, but no real Atmos film was tried.

*What it gives:* room sound with AirPods.

### Step 4. AV1 without converting

The phone also says whether it plays AV1, and then gets it as it is. The server did that in the test. A phone without the chip keeps getting it converted.

*What it gives:* less work for the PC and a better picture, on newer phones.

### Step 5. Sport at its own speed

The 24 pictures a second are fixed in Stremio's server, so the app can't change that. What it can do is convert less often (steps 2 and 4). Doing the converting ourselves would solve this and the HDR colours, but it means a big program of our own next to Stremio's, with its own problems. **Not advised now.**

### Left out

- **Subtitles as pictures (PGS).** They have to be drawn into the picture, so the whole film gets converted. Subtitles from an add-on are better.
- **Dolby Vision with its own label.** It means changing the film's description in every piece, and only a real iPhone can show whether it works. HDR10 is there already.

## Questions for the owner

1. **Sound:** a choice between Stereo and Surround, with Stereo as the standard? Or never surround?
2. **Colours:** is a short warning enough when HDR can't be shown well?
3. **When:** step 1 still in 2.1.1, or everything in the version after that?

The advice: a choice, with Stereo as standard. A warning is enough. Step 1 in 2.1.1, because it is small and repairs something. The rest in the version after that.

## What only a real iPhone can show

- That a film in 10 bits H.264 really fails now. It isn't in Apple's list, but it wasn't tried.
- That HDR10 looks like HDR, in the page and in full screen. The app's list for the phone doesn't say that a film is HDR, and Apple wants that for its own shops.
- What Dolby Vision profile 5 and 7 look like.
- That HEVC plays on every model. One maker reports a film that plays on some iPhones and not on others, without an answer.
- Dolby 5.1 from a web page to AirPods, and whether voices stay clear.
- AV1 in this way of sending. Apple allows it, and WebKit repaired mistakes in it.

**Good test films for the owner:** one 4K HDR10, one Dolby Vision, one anime in "10bit" (often with "Hi10P" in its name), one with "AV1" in its name, and one with "DDP5.1".
