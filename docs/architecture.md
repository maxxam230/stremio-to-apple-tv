# How the app works

Update this in the same commit as the code. [where-to-change.md](where-to-change.md) says which file to open for which change.

## In one picture

```
Stremio (WebView2 page)                         this app                               Apple TV
  bridge.js, panel.js <-- debugging port, 127.0.0.1 -->  page.py -- follow.py
                                                   |  Follower: what Stremio wants
  window.html (Edge) <-- http, 127.0.0.1 -->    window.py -- manager.py
  phone browser <-- http, home network -->      phone.py  |
                                                   v
                                                player.py  Player: one Apple TV
                                                   |-- appletv.py -- Companion --->  wakes it, opens VLC, buttons
                                                   |-- vlc.py ------ websocket --->  VLC "Remote Playback"
                                                   |-- links.py                     what VLC gets: links, subtitles, audio track
                                                   |-- share.py, media.py -- http <-- VLC fetches the video from this PC
```

Everything runs in one asyncio loop, started by `main.serve`. The only other thread is `keys.py`.

## What happens when something is played

1. `Follower.launch` starts Stremio (`stremio.restart`) with `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=<random>`. The port is saved, so a Stremio that is still open can be found again.
2. `Follower.run` finds the page through `/json/list` (`Page.find`), connects to it (`Page.follow`), and injects `bridge.js` and `panel.js` (`Page.inject`). The bridge takes the place of `chrome.webview`. When they came too late, or the page has them from another version of the app, it loads again.
3. Stremio's web page sends `loadfile` for its PC player (mpv). The bridge keeps it from the PC and sends `{type: "load", url, start}` to the app. It answers Stremio with fake mpv events, so Stremio believes that its own player is running.
4. `Follower.load` lets the TV get ready (`Player.make_ready`), asks Stremio's server for the audio tracks (`probe`), asks for the link (`warm`), and waits up to 3.2 s for Stremio to choose subtitles and audio.
5. `Follower.show` calls `Player.open`, which runs `Player._show`: subtitles (`subtitles_for`), VLC and closing the old video (`next_room`), the audio track (`pick_track`), sending the link (`send_link` or `send_directly`), waiting until it plays (`wait_for_picture`), and moving to the start position (`arrive`).
6. VLC loads `http://<this PC>:<port>/share/<token>/video.mkv`. `share.py` finds the token and `media.Source.send` streams it.
7. `Vlc.receive` follows what VLC says. `Follower.tell` passes it on to Stremio every half second, or at once when `poke` is set.

## The files in `app/`

| File | What it is for | Main parts |
| --- | --- | --- |
| `main.py` | Starts and stops everything | `main`, `serve`, `look_around`, `offer_cast`, `until_closed`, `open_window`, `choose_port`, `tell`, `for_installer`, `keep_icon` |
| `shortcuts.py` | Lets Stremio's own shortcuts open this app, and puts them back | `change`, `put_back`, `pinned` |
| `desktop.py` | The windows of programs on this PC, and keeping Windows awake | `bring_to_front`, `stay_awake` |
| `console.py` | A console that follows the log, as a program of its own | `Console`, `follow` |
| `base.py` | Settings, log, addresses | `CONFIG`, `save_config`, `log`, `without_links`, `networks`, `address_for` |
| `manager.py` | Owns the Apple TVs, the follower, phones and updates; builds the status that the window draws | `Manager.status`, `notice_sleep`, `watch_this_pc`, `panel`, `message`, `fix`, `needs_window`, `finished`, `warm_up`, `release`, `scan`, `pair`, `code` |
| `server.py` | Puts all routes together, and decides who may use them | `make_app`, `guard`, `from_this_pc` |
| `window.py` | The window: its files, what it hears and what its buttons do. The phones use parts of it. | `routes`, `pages`, `keep_telling`, `command`, `manage` |
| `share.py` | Sends the TV the video and its subtitles | `routes` |
| `controls.py` | The one way to give a command, wherever it comes from | `Controls`: `player`, `do` |
| `stremio.py` | Stremio as a program | `running`, `updating`, `installed`, `start`, `restart`, `show`, `SERVER` |
| `page.py` | The connection with Stremio's page | `is_stremio`, `is_here`; `Page`: `find`, `follow`, `inject`, `js` |
| `follow.py` | Follows what Stremio plays | `Session`; `Follower`: `begin`, `launch`, `run`, `look`, `take_up`, `is_closed`, `set_up`, `tell`, `panel_loop`, `hear`, `pressed`, `load`, `show`, `choose` |
| `panel.js` | Our controls inside Stremio's page: the switch, and the screen in the player | `drawSwitch`, `drawScreen`, `place`, `show` |
| `bridge.js` | Stands in for the PC player, inside Stremio's page | `begin`, `take`, `tv.state`, `tv.now`, `tv.info`, `tv.pick`, `tv.next` |
| `player.py` | One Apple TV as a player | `Player`: `open`, `_show`, `prepare`, `close_video`, `finish`, `go_on`, `state` |
| `links.py` | What VLC gets from this PC | `Video`; `Links`: `link`, `subtitles`, `pick_track`; `converted_link` |
| `vlc.py` | VLC's websocket | `Vlc`: `turn`, `connect`, `receive`, `watch`, `woke`, `clear`, `seek`, `gather` |
| `appletv.py` | Apple's Companion protocol through pyatv | `Remote`: `connect`, `drop`, `use`, `open`, `press`; `Unreachable` |
| `media.py` | Sends the video, loads ahead, hides audio tracks | `Source`, `mkv_audio`, `mp4_audio`, `relay` |
| `situation.py` | Decides which message is shown, for the window and phones | `Facts`, `message` |
| `dlna.py` | Backup: shows up in Stremio's own cast menu | `Ssdp`, `act`, `watch_stremio` |
| `keys.py` | Windows hotkeys while Stremio is in front during a cast (backup route only) | `StremioKeys` |
| `phone.py` | Phone remote: pairing, checks, a status without links | `Phones` |
| `update.py` | Looks for, checks and installs a new version | `Updates`, `check`, `read_release`, `installed`, `download`, `swap`, `restart` |
| `window.html`, `.css`, `.js` | The window: Apple TVs, phones, updates and help | `draw`, `update`, `drawList` |
| `phone.html`, `.css`, `.js` | The page of a phone: what plays, and all buttons for it | `draw`, `options`, `control` |
| `shared.css`, `shared.js` | What those two share. The colours are in their own files. | `drawTvs`, `openSheet`, `connect` |
| `icons.js` | The icons and the drawn picture | `ICONS`, `scene` |
| `version.py` | `VERSION` and `REPO` | |

`base.PORT` and `base.CONFIG` change after import, so always write `base.PORT`, never `from base import PORT`.

## One state per part

- `Vlc.phase`: `idle`, `opening`, `loading`, `playing`, `paused` or `closing`. Only `Vlc.turn` changes it. `Vlc.why` says how the last video ended: `ended`, `tv`, `quit` or `app`.
- `Player.paused`: whether someone wants it paused. Only a person changes it (`Player.wish`): in the window, on a phone, in Stremio, or with the TV remote during normal play (`Player.heard`). Until 5 seconds after a video is at its place (`Player.settling`), VLC can pause by itself. That counts as loading, and `Player.insist` sends `play` again, at most twice.
- `Player.state()`: `loading`, `playing`, `paused` or `stopped`. It is worked out from `Vlc.phase` and from whether a video is being prepared, and never set.
- `Session.stage`: `choosing`, `loading`, `playing` or `over`, for the video that Stremio plays.
- `Vlc.receive` only believes in a video after `play` or `playing`, and in a picture once the time in the answers moves (`Vlc.started`). A video that ends before that has `why` `failed`.
- Every new video and every stop gets a new `Player.generation`. Work for an older one ends at the next `Player.check`, which raises `Replaced`.

Every command goes through `Controls.do`. It gives it to the `Follower` when the video comes from Stremio, and otherwise to the `Player`. Both have `play`, `pause`, `skip`, `go`, `halt` and `reload`.

## How long VLC stays open

Every start begins on this PC (`Follower.chosen`, which isn't saved), and nothing on a TV is touched before someone picks it. `Follower.choose` picks one. Then `Manager.warm_up` opens VLC, or `tv.move` in `bridge.js` sends the video that plays on the PC there. `Manager.leave_tvs` closes VLC with `home` (`Player.leave`) when someone picks "This PC" or when the app closes, but only if this app opened it, VLC still answers, and it has no video from somewhere else. In between, `Player.make_room` opens VLC and closes the last video, and is the only place that does so before a new one. It waits until the TV says that VLC is open, also when VLC answers already, because it can answer from the background (`Player.prepare`). After a video that closed properly, VLC is still in front, so nothing is opened then. `Vlc.clear` presses `menu` once and waits up to 12 seconds (`Vlc.PATIENCE`) until VLC says `ended`. That is the only proof that its screen is gone: a video that is sent sooner has sound but no picture. If it doesn't come, `Player.close_video` goes to the home screen and opens VLC again. The websocket's `ended` is only used when VLC still plays 4 seconds after `menu`, and for "Sound but no picture" (`Player.distrust`), because `menu` leaves VLC when it has no screen. After that, VLC is opened again (`Vlc.forced`). VLC keeps its last video, so `Player.order` never sends `play` or `pause` when it has none, and `Follower.play` and `pause` only remember the wish while Stremio still chooses. `Vlc.ours` tells whether VLC's video came from this PC. When VLC quits right after a command, `Player.recover` opens it again, once a minute at most. The setting `sent` of a TV holds the length of the last video, so that a video from before a crash of the app can be closed.

**The end of a video.** VLC shows no picture of the next video after one that ran out. So `Follower.tell` asks `Player.is_almost_over`, and 1.5 seconds (`Player.ALMOST`) before the end `Player.finish` closes it with `menu`, like every other video. Stremio hears that it ended, once. The remote is connected 20 seconds before that (`Player.connect_in_time`), because the button has to work at once. When a video ran out after all (`Vlc.ran_out`), `Player.go_home` goes to the home screen and opens VLC again before the next one. A TV that isn't paired has no `menu`, and the length of a video that Stremio converts isn't sure, so those play to the end. So does a video from the cast menu.

## After a sleep

When this PC wakes up, all clocks jump ahead and connections that look fine can be dead. `Manager.notice_sleep` sees that jump. Everything that sends a command or draws a conclusion from how long something took calls it first (`Controls.do`, `Follower.hear`, `tell` and `look`, `Vlc.listen` and `watch`), because after waking up everything runs at once. Then `Player.woke` drops the old connections, and the video counts as paused at the place where the PC fell asleep (`Vlc.slept_at`), until VLC says that it plays. Nothing opens by itself, also not when someone leaves the player (`close_video` with `following=False`). VLC gets 10 seconds (`Vlc.BACK`) to answer again.

The first `play` after that goes to `Player.go_on`. It waits until it is known whether VLC is there, opens VLC so that it is in front, and lets it go on. VLC answers `{}` with and without a video, so `Player.plays_on` looks at the time: a VLC that closed the video starts it at the beginning, without a picture. In that case, in the first 10 seconds of a video, or when nothing moves within 8 seconds, the video opens again at the same spot.

When Stremio's page still has a video but the app doesn't, `Follower.take_up` takes it from the page (`tv.now`), at the place where it is, and waits until someone presses play. That happens when the page is linked, and when a command comes in without a video.

`Manager.watch_this_pc` keeps Windows awake while a TV gets a video (`desktop.stay_awake`). Not while it is paused or over.

## The laptop wins

`Controls.do` knows where a command came from. For 3 seconds after pause, play, skip, seek or stop on the laptop, a command from a phone that clashes raises `LaptopWins`. When the TV remote does the opposite in that time, `Player.insist` gives the command again, at most twice. What Stremio does while it is still choosing doesn't count as the laptop. `Vlc.receive` ignores an opposite answer for 0.7 seconds, because it can be a moment behind. Every answer to a command holds the real position, so that a phone can correct its bar.

## Messages

`Manager.message` collects the `Facts`, and `situation.message` picks the first situation that applies: a title, a line of text and at most one button. The window and the phones only show it. `Player.changing` says why a video opens again (audio or subtitles), `Player.trouble` says what is wrong with a TV, and `Follower.state` how it is going with Stremio. When the link to Stremio drops, `Follower.look` keeps the video for 10 seconds, and `Follower.linked` goes on with it if Stremio's page still has it.

## What comes in

`server.guard` looks at every request: the address it comes from, the Host and Origin it names, and whether a browser says that another website asks. `window.asked` reads what a page sent, `controls.check` the value of a command, and `follow.understood` what Stremio's page says. `page.is_stremio` decides which page is linked. An Apple TV that is found at another address keeps its old one until a connection with its stored keys worked there (`Remote.found_at`). `base.describe` puts an error into words without links, and `base.without_links` keeps links and keys out of the log. None of this happens for each piece of a video.

## Features, and where they are

**Skipping.** `Player.skip` adds to the latest position. `Vlc.seek` sends the first press at once; `gather` turns quick presses after it into one jump. Until VLC knows the length, `wait_for_length` holds a skip back.

**Loading ahead.** `Source` reads blocks of 256 KB, 64 MB ahead, remembers 192 MB, and always keeps the first 1 MB. It remembers where the link leads, so a skip doesn't ask the add-on again. `media.fetch` sends a link exactly as it came, and introduces itself like Stremio's own player.

**A video that is refused.** `Source.open` asks again after 1 and 3 seconds, and then raises `Refused`. `Links.ask` does this before anything goes to VLC, so the window can say that the stream doesn't work. The log says which server refused it, without the link.

**Audio tracks.** VLC can't be told which track to play. So `Source.only_audio` changes a few bytes in the header while sending: other tracks in an .mkv get another track type, and in an .mp4 `trak` becomes `free`. Nothing moves, so skipping keeps working. Other files go through Stremio's own converter (`converted_link`), where each skip opens the video again (`burned`).

**Subtitles from add-ons.** Only a `vlc-x-callback://` link can carry them. The Apple TV may ask "Open in VLC?", which `Player.confirm` answers with one press of select. If a TV keeps refusing (`link_failures`), Stremio's converter draws them into the picture. `Links.subtitles` makes them UTF-8 and applies the delay. Subtitles inside the file are for the TV remote.

**Several Apple TVs.** `Follower.target` is the chosen one, or `"pc"`. Only `Follower.choose` changes it, for a person. It moves a playing video, at the same spot. With "This PC", Stremio goes on first, and then the TV closes its video and VLC. When a video is wanted there again in the meantime, VLC stays open. When only the link with Stremio drops, the page waits 15 seconds before it goes on by itself on the PC (`gone` in `bridge.js`), and after the link is back `Follower.linked` picks up a next episode that began without it.

**The bar.** On a phone, `#bar` is an invisible slider under the drawn line (`.track`), which lets the mouse through. Stremio only hears one length per video (`tv.length` in `bridge.js`), also when the video goes to the PC and back: it takes a changing length for live television. While Stremio chooses, the player still holds the last video, so `Follower.length` only gives a length that belongs to this one. The window and the phones use it too.

**Volume.** Only from Stremio: its slider, and the up and down keys during a cast. `Player.volume` presses the buttons of the remote.

**Phone remote.** `Phones.invite` makes a QR code with a code that works once, for 10 minutes. The phone trades it for its own key; the PC only stores a fingerprint. Only the PC's own subnets get in, and the Host header is checked. `Phones.status` leaves out links and the log, and `Phones.command` only lets `CONTROLS` through.

**Updates.** `update.Updates` looks at the start, sooner again after a failure, and every hour, and `look` always answers in words. `update.check` reads the latest published GitHub release. The download has to match the size and SHA-256 that GitHub lists, and may only come from GitHub. There are two kinds of the app, and `update.installed` tells them apart. The single .exe: `swap` renames the running one to "(previous)" and puts the new one in its place. The installed one is a folder, because that opens Stremio about a second sooner. It downloads the new installer, `restart` checks that once more and runs it without questions, and the installer opens the app again. The single .exe offers once to install itself (`Updates.setup`). The new version starts with `--updated`, and then `Follower.begin` closes a Stremio that is open and opens it again.

**The installer.** `installer.iss`, for Inno Setup. It installs for this user in `%LOCALAPPDATA%\Programs`. It asks the app itself to stop (`--quit`), to change Stremio's shortcuts or not (`--icon on` or `off`), and to put them back (`--uninstall`). These go through `main.for_installer`, only in the installed app.

**Stremio's own icon.** `Manager.check_icon` looks at the shortcuts at the start and each time that Stremio opened, because its installer makes them new. `shortcuts.change` keeps the whole old file in the settings, so that `put_back` gives exactly that back. When the settings are gone, the picture of the shortcut still says where Stremio is. A pinned icon on the taskbar isn't changed, because Windows guards those. Only one that opens this app is put back.

**Controls inside Stremio.** `Manager.panel` says what they show, `Follower.panel_loop` sends it when it changes, and `panel.js` draws it in two layers with styles of their own. The switch is placed left of the last buttons of Stremio's bar, measured every 150 ms. In the player it hangs inside Stremio's player, and on other pages in the page itself: outside the player, Stremio would think that the mouse left. The screen in the player sits between the video layer and Stremio's bars. A button only sends one of the words in `SAYS`. If there is no place for them, `Follower.panel` is false: our window opens, and has the switch.

**The window.** Edge in app mode. It keeps `/window` open (server-sent events). It opens by itself for the reasons in `Manager.needs_window`, once for each, and otherwise from the menu of the switch.

**Opening and closing.** `Follower.begin` opens Stremio first. `bridge.js` has to be in its page before Stremio looks for its player. A Stremio that just opened has a blank page for less than 0.1 s, so `Follower.run` looks for that every 0.02 s for the first 30 seconds, and `Page.inject` puts the scripts in. They do nothing on a page that isn't Stremio's (`page.is_here`), and nothing that the page says counts before that (`Page.known`). Only when they were too late, the page loads a second time. The log says which it was. `main.until_closed` then waits for `Follower.is_closed`: Stremio's program is gone for 3 seconds, or its window hides next to the clock for 2 (`win-visibility-changed`, which minimizing doesn't send). While Stremio's own installer runs (`stremio.updating`), the app waits. A second start asks the first one what to show (`Manager.again`), and waits when that one is just closing. When the app stops, our window hears `closing` and closes too.

**The home network.** The app starts on 127.0.0.1 only, so Windows has nothing to ask when someone just watches on this PC. `Manager.use_network` opens the same pages to the network, once. `Follower.choose` calls it for a TV, `Phones.invite` for a phone, and `main.offer_cast` when Stremio can't be linked. Only then does the app follow VLC on the TVs, and `main.look_around` searches for VLC and for TVs with another address. It stays on the network until it closes.

**What the log says.** Who pressed what (`Controls.do`), how a video closed and whether VLC had to be told to end or quit (`Vlc._clear`), what VLC was asked last before it closed (`Vlc.last_asked`), and after a lost connection whether it is still the same VLC (`Vlc.is_same`). No titles and no links.

**The console.** `Console` starts this program again with `--console`, which reads `/status` and prints what is new. Switched on under Help (`console` in the settings) or with `--debug`. Its title (`console.TITLE`) may not end like that of our window, because `main.show_window` finds the window by that.

**The cast menu.** When Stremio can't be followed, the app still poses as a DLNA TV that only this PC sees. `links.from_cast` takes the original link out of the converted one.

## The tests

`tests/only_this_pc.py` locks the network: every test file imports it first, and nothing can reach another device. `tests/test_app.py` holds the tests of the separate parts, and `test_situation.py` those of the messages. These play from start to end: `test_starting.py`, `test_skipping.py`, `test_audio_and_subtitles.py`, `test_stopping.py`, `test_switching.py` (from one video to another, on a VLC that keeps its last one), `test_in_charge.py`, `test_asleep.py` for what happens after this PC slept, and `test_vlc.py` for what VLC says. `test_checks.py` has what comes in: who asks, values and texts. `test_inside_stremio.py` has our controls in Stremio's page and closing together, `test_panel.py` draws them in a hidden Edge (`tests/edge.py`), and `test_page.py` gets into a page there while it is still blank. `test_install.py` and `test_shortcuts.py` have the installer's side and Stremio's shortcuts, in an empty folder. `test_home_network.py` checks that the app stays off the network until it is needed. `tests/fake_vlc.py` behaves like VLC 3.7.4, `tests/stage.py` puts films and a stand-in for Stremio around it, and fails every test in which `menu` was pressed without a video. `tests/bridge_test.js` runs `bridge.js` in Node, and `tests/measure.py` times the steps. `tests/run.py` runs all tests at the same time. Two checks are run by hand: `tests/real_stremio.py` opens the real Stremio, and `tests/real_vlc.py` uses VLC for Windows.

## The settings file

`%APPDATA%\stremio-appletv.json`, or the path in the environment variable `CONFIG`. It holds `tvs` (id, name, identifier, address, credentials, port, link_failures, sent), `phones` (id, name, key fingerprint), `pc` (part of the PC's network name), `stremio_port`, `window`, `console`, `ignored_update`, `setup_asked`, `old_exe`, `stremio_icon`, `shortcuts` (the old ones of Stremio) and `stremio_exe`. The pairing keys in it are secret.

## Environment variables for testing

`CONFIG` (settings file), `PORT` (first port, 8787), `STREMIO_EXE` (another program instead of Stremio), `STREMIO_PAGE` (pattern of the page to follow).
