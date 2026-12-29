# Plan: watch on the iPhone ("This phone")

> **This is a proposal. Don't build it yet.** First 1.2.2 (the bug fixes) has to be finished, and then the owner has to say yes to this plan. Read `CLAUDE.md` and `docs/architecture.md` first. Write a failing test before each step, and never publish (rule 10).

**The wish:** the phone page gets the choice "This phone". What Stremio on the PC plays then shows on the iPhone and not on the Apple TV.

**The answer:** it can be done, inside the page in Safari. Stremio's own server on the PC already turns videos into what an iPhone can play, mostly without converting the picture. Whether a real iPhone plays it all is not checked. So step 1 is a small trial, and the rest only follows if that works.

How sure something is: **tried** means tested on 29 December 2026 with Stremio's server 4.25.3 on Linux and made-up films of 3 minutes. **Read** means read in code or on a website. Nothing was tested on an iPhone.

## The routes

| | A. In the phone page (Safari) | B. In VLC on the iPhone | C. Stremio on the iPhone, without this app |
|---|---|---|---|
| Works today | No, has to be built | No, has to be built | Yes (read) |
| PC has to be on | Yes | Yes | No, with a debrid service. Torrents need Stremio's server on a PC. |
| Outside the house | No (rule 6) | No (rule 6) | Yes |
| Stremio on the PC follows: pause, place, next episode | Yes | No | Not needed. Whether it remembers the place is unknown. |
| Audio tracks and subtitles | From the app, as now | In VLC itself | In VLC itself |
| Screen locks | The video pauses | VLC can go on with only the sound, if its setting allows it | The same as B |
| Work for the PC | Little for most films, a lot for some | None | None |

**B is rejected: the owner doesn't want VLC to open on the iPhone.** It wouldn't be worth building either. A link can open VLC on the iPhone with the video and subtitles, but after that the app is blind. VLC's release notes mention "Remote Playback", which this app uses to follow and control VLC, only for the Apple TV (read; the source code could not be opened). No position means no saved place, no pausing from the laptop and no next episode. It would do less than C, which already exists.

**C is the way for outside the house.** Stremio's iPhone app left the App Store, but `web.stremio.com` works in Safari and can be put on the home screen. In its settings, "Play in external player" can be set to VLC. ([guide](https://troypoint.com/stremio-on-ios/), [more on players](https://docs.elfhosted.com/stremio-addons/guide/external-players/))

## Recommendation

Build A, and start with the trial. C needs no code, but opens VLC, so the owner doesn't want it for this.

## How A works

```
Stremio on the PC -> bridge.js -> follow.py -> a new kind of player: the phone
                                                  |-- commands --> phone page (its open connection)
                                                  |<- position --- phone page
phone page -> /phone/<key>/video/... on this app -> Stremio's server (/hlsv2) -> media.Source -> the internet
```

Stremio's server cuts the video into pieces of some seconds (HLS), which Safari plays by itself. **Tried:**

| In the film | What the server does | First piece ready after |
|---|---|---|
| H.264 or HEVC picture, Dolby Digital sound | Copies both | 0.1 s |
| The same picture, sound the iPhone can't play | Copies the picture, converts the sound | 0.6 s |
| HEVC, when asked for H.264 | Converts everything | 0.6 s |

A jump to the middle took 0.1 to 0.2 seconds with a copied picture, and about 1 second with a converted one. These are times on one computer, with a local file and no internet or Wi-Fi in between.

- **Sound:** all tracks are in the list the server makes, so another language needs no reopening. Apple allows AAC, Dolby Digital and Dolby Digital Plus, and doesn't list DTS or TrueHD ([Apple](https://developer.apple.com/streaming/hls-authoring-specification-for-apple-devices.html)). Those have to be converted.
- **Subtitles inside the file** are in the list too. **From add-ons:** the page adds them itself as WebVTT, so other subtitles or another timing need no reopening either. Reuse `Player.subtitles` and `shift_subtitles`.
- **Skipping:** the page sets the time. The 30-second buttons and the laptop's arrow keys work as now.
- **Next episode:** Stremio sends a new `load`, and the page changes the video in the same player.
- **Leaving the page or locking the phone:** Safari pauses the video (read). The app sees that and pauses Stremio too. Unlocking and pressing play goes on at the same spot.

### What the trial showed that must be handled

- **HEVC gets the wrong label.** The server calls it `hev1`, and Apple asks for `hvc1`. Changing those 4 bytes in `init.mp4` gave a file that still plays in ffmpeg. The app has to do it while sending.
- **The server's lists hold the original link**, which can contain a private key. They may never go to the phone like that. The app replaces every link with its own.
- **The source must allow starting halfway.** Without that, the server converted everything, also what could be copied. Let it read from `media.Source`, which also keeps the loaded part and asks the way add-ons expect.
- **Some HEVC films get converted for no good reason**, and stutter on a slow PC ([Stremio bug 2994](https://github.com/Stremio/stremio-bugs/issues/2994)). It depends on how the film was made. Say "This film is heavy for your PC" when pieces come slower than they play.
- **The server forgets a video after 2 minutes without requests.** Keep the full question in every request, so that it starts again by itself after a long pause.

## Step 1: the trial

On a separate branch. A bare test page, no changes to the app's main screens.

- [ ] A page that plays through the app's own address, with the links replaced and `hvc1` fixed.
- [ ] Four made-up films of a few minutes, made with ffmpeg: H.264 + AAC, H.264 + Dolby Digital 5.1, HEVC 10-bit + Dolby Digital Plus, HEVC + DTS. Each with two audio tracks, and subtitles in and next to the file.
- [ ] The owner opens it on the iPhone once, and the page itself writes down what worked: picture, sound, time until it starts, a skip, the other track, the subtitles also in full screen, locking and unlocking, and a second video without touching the screen.
- [ ] Look at the processor on the PC during each film.

**Go on only if** the first three films play with picture and sound, and a skip takes less than about 3 seconds. Otherwise stop, and tell the owner what failed.

## Step 2: a phone is a player

Files: `follow.py`, `player.py`, `manager.py`, a new `screen.py`, tests.

- [ ] First, without changing behaviour: `Follower` and `Controls` read `player.vlc.lost`, `player.vlc.why` and `player.vlc.LATE`. Move those behind methods of the player, so that both kinds can answer them.
- [ ] `PhoneScreen` with the same methods as `Player` (`open`, `play`, `pause`, `skip`, `go`, `halt`, `reload`, `place`, `length`, `state`, `make_ready`). What both share goes in one place (rule 2).
- [ ] `target` can also be a paired phone. When its page closes or stays silent for 10 seconds, the video is paused and keeps its place. It never jumps to the Apple TV by itself.
- [ ] Changing between Apple TV, This PC and phone goes on at the same spot, through `Follower.choose`. VLC stays open on the Apple TV (rule 3).
- [ ] The laptop wins (rule 4), with the same 3 seconds.

## Step 3: the video for the phone

Files: `server.py`, `media.py`, tests.

- [ ] `/phone/{key}/video/{token}/...` passes on the lists and pieces of `/hlsv2`. The same checks as the rest of the phone page: home network, right address, paired phone. Only the phone that was chosen gets the video.
- [ ] Replace links in the lists, and `hev1` by `hvc1`. A test makes sure that no original link ever reaches the phone, also in errors.
- [ ] Ask for H.264, HEVC, AAC, Dolby Digital and Dolby Digital Plus. Everything else is converted.

## Step 4: the phone page

Files: `window.html`, `situation.py`, tests.

- [ ] "This phone" next to the Apple TVs and "This PC". The laptop shows the phone by its name, and only while its page is open.
- [ ] The video on top, the buttons that exist now below it, and full screen.
- [ ] **"Tap to watch here."** When this phone is chosen and Stremio starts a video, the open page shows the poster, the title and one large button. The tap is needed anyway, because Safari doesn't start sound by itself. `situation.message` decides about this message, as always.
- [ ] The page never opens VLC or another app, also not when a video doesn't work. Then it says so, and offers the Apple TV.
- [ ] When the phone was locked or the page was in the background, the message is there as soon as the page is seen again. The laptop shows "Open the remote on your phone" meanwhile.
- [ ] Safari hides our own buttons in full screen and shows its own. What someone does there also has to reach the app.
- [ ] Show the owner pictures before going on.

### Why not a real notification on the locked phone

Looked into, and left out. On an iPhone, a website can only send one when it was added to the home screen, and through Apple's servers ([WebKit](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/)). MDN lists it as only for secure (https) pages, "in some or all" browsers ([MDN](https://developer.mozilla.org/en-US/docs/Web/API/Notifications_API)). The phone page is plain http on the home network. Making it https needs a certificate that the iPhone trusts, so a domain name or something to install on every phone. A separate notification app would send what is being watched through someone else's server. Neither fits "simple, and only on the home network".

## Step 5: finish

- [ ] A stand-in for the phone in the tests, like `fake_vlc.py`: play, pause, skip, next episode, lock, lost connection, two phones.
- [ ] Docs, `README.txt`, `CHANGELOG.md`. Then a draft; only the owner publishes.

## Not checked, only a real iPhone can show it

- Whether Safari plays these lists smoothly, also in 4K, HDR and Dolby Vision, and over Wi-Fi.
- Whether the `hvc1` change is enough.
- Whether the next episode starts without a tap.
- Whether pressing play on the lock screen goes on with only the sound, and what a small floating video does when the phone locks.
- Whether subtitles from add-ons show in full screen.

## Decided by the owner

On 29 December 2026: it is for at home, with the PC on. So route A. VLC must never open on the iPhone, and the phone should tell when there is something to watch: that became "Tap to watch here". This is not yet a yes to building; that comes after 1.2.2.
