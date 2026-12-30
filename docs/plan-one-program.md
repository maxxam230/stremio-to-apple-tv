# Plan: Stremio and this app as one program

> The owner said yes to the idea, to starting on "This PC", and to the order below. The owner wants to test only once: **steps 1 to 3 are built one after the other and ship together as 2.0.0.** There is no 1.3 or 1.4. Bugs that the owner finds in the newest version come first. Write a failing test first, tick the boxes, and run `tests/run.py` and `tests/measure.py` after each step. Never use the real Apple TV (rule 11) and never publish (rule 10).

**Goal:** the owner opens Stremio like always, and the TV controls are there. From then on the owner only sees Stremio, with the TV controls inside it. Closing Stremio closes everything. Nothing changes on the TV.

| Step | What | Release |
| --- | --- | --- |
| 0 | Tidy the code and the docs. Nothing changes for the user. | none |
| 1 | Always start on "This PC" | none |
| 2 | The controls inside Stremio, and one icon | none |
| 3 | An installer, and Stremio's own icon opens everything | 2.0.0 |

## How to work without the owner testing in between

- [x] After each step: all tests, `tests/measure.py`, and every check of that step under "The agent checks on the laptop". Go on only when all of it is right. Write what was seen under the step.
- [x] Commit each part on its own, and give the end of each step a git tag (`step-1`, `step-2`, `step-3`). When the owner's test shows a problem, this makes it possible to find the step that caused it.
- [ ] `VERSION` stays as it is until everything is finished (it becomes 2.0.0 in the last commit). Until then a push to `main` makes no release.
- [ ] **Stop and ask the owner only for:** Stremio that opens more than a second slower; a menu of Stremio that doesn't really control the audio or subtitles on the TV; safety that costs noticeable speed; or something that can only be built by breaking a wish of the owner. Everything else: choose, and write down why.
- [x] Put Stremio's shortcuts, its settings and the owner's own settings file back after every try on the laptop. Use an empty settings file (`CONFIG`) and the lock of `tests/only_this_pc.py`, so that nothing looks for the Apple TV.

**Order:** the stricter checks from the owner's prompt first, then steps 1, 2 and 3.

## Rules for safety in 2.0

- Stremio's page may only ask for the fixed list in step 2, and the app checks every value again. It can't pair, update, remove, or name a link or a file.
- The page never gets keys, the log, a pairing code, or the address of our window. Its commands use the connection that is already there, and never our http server.
- Titles, names and texts are text, never HTML or code: `textContent` in the page, `json.dumps` for everything that goes into it.
- The debugging port stays random, on this PC only, and closes with Stremio. It is never put in a shortcut.
- The installer comes only from our own release, with the same checks as an update, right before it starts and only after a yes. It makes no firewall rule.
- Only shortcuts that point to Stremio's own .exe are changed, for this user only. Stremio is started by its full path.
- When Stremio closes, the app stops listening too.
- Checks happen when linking, pairing and updating, not on each skip or piece of video. `tests/measure.py` may not get slower.

[plan-1.3.0.md](plan-1.3.0.md) is an older proposal without a yes. It isn't part of this plan, and needs another number if it is ever built.

**Every step ends with the docs:** `architecture.md`, `where-to-change.md` (new in step 0), `CLAUDE.md`, `README.txt` and `CHANGELOG.md` say what the code does now. A step isn't finished before that.

## Rules in CLAUDE.md that change

Change each one in the step that builds it, not sooner.

| Rule | Now | After |
| --- | --- | --- |
| 3 | VLC opens when the app opens and closes when the app closes | VLC opens when someone picks a TV. It closes when the app closes, or when someone picks "This PC" again. In between it still never closes. (step 1) |
| 5 | Closing the app's window stops the app | Closing Stremio stops the app. Closing the app's window only puts it away, unless Stremio isn't linked: then it still stops the app. Still nothing in the background. (step 2) Opening Stremio with its own icon opens the app too, if the owner chose that. That is the only way it starts without its own icon, and never with Windows. (step 3) |

## Step 0: tidy up first

The owner wants code that is split into clear parts and documented in full, so that a later change is no bother. Most of `app/` already is: small files with one job each. These parts are too big or do too much for the work below. The numbers are from version 1.2.2.

| Now | Problem | Split into |
| --- | --- | --- |
| `player.py`: `Player` has 55 methods in 621 lines, and `_show` alone has 119 | Links, subtitles, opening a video and the commands are mixed | One file that prepares a video (links, subtitles, the audio track), and `Player` with the commands and the state. `_show` becomes short steps with a name. |
| `follow.py`: `Follower` has 436 lines | Finding and starting Stremio, the connection to its page, and what its videos do are mixed. Step 2 needs the first two apart. | Stremio as a program (`running`, `installed`, `start`, `launch`), the connection to its page (`find_page`, `ask`, `js`), and `Follower` |
| `server.py`: `make_app` has 177 lines | Every route is inside one method | The window and its commands, phones, the video for VLC, the cast menu |
| `window.html`: 41 KB in 346 lines | Styles, page and code in one file, with very long lines. Step 2 needs its colours and icons too. | `window.html`, `window.css` and `window.js`, with one instruction per line, and the icons in one place. Still no framework. Mind the phone page: it has its own addresses and only gets what it may see. |
| `tests/test_playing.py`: 1064 lines | Hard to find a test | One file per subject: starting, skipping, audio and subtitles, stopping, who is in charge |

- [x] First run all tests and `tests/measure.py`, and write the results here.
- [x] Only move and rename. No new behaviour, no other timing, no fixes on the way: write those down for later. One commit per row of the table, with all tests passing after each one.
- [x] Leave `vlc.py` and `appletv.py` alone. They are long but do one thing, and their order and timing were found on a real Apple TV.
- [x] New files go into `build.py` where needed. The .exe has to start in the build.
- [x] No duplicate methods (rule 2). Look for them once more after the split.
- [x] **`docs/where-to-change.md`**: "I want to change ..." with the file, the method, the test and what to watch out for. At least: a message, a button in the window, a button inside Stremio, a colour, which TV is chosen, skipping, subtitles, audio tracks, when VLC opens and closes, the phone, updates, a setting, the installer.
- [x] **`docs/architecture.md`** describes every file, who calls whom, and each state. `CLAUDE.md` links to both and stays short.
- [x] A comment above every class and every method that isn't obvious says why it is there.
- [x] Run the tests and `measure.py` again. The times may not be slower.

*Done when:* the same tests pass, the .exe starts, and no file mixes the jobs in the table.

### Where step 0 stands

Finished, on 29 December 2026. The end of it has the tag `step-0`.

**Before (version 1.2.2):** 149 tests OK in 59 s, `bridge_test.js` OK. `measure.py`, normal: first start 1.4 s, four skips 0.8, audio 4.2, next episode 2.3, stop 1.5. VLC quits on a skip: skips 6.1, audio 4.4. Menu does nothing: audio 9.2, next 7.1, stop 5.3.

| Part | State |
| --- | --- |
| 1. `player.py` | Done, 149 tests OK. New: `links.py` (`Links`, `Video`, `from_cast`, `converted_link`). `_show` is short steps now. |
| 2. `follow.py` | Done, 149 tests OK. New: `stremio.py` (the program) and `page.py` (`Page`, the connection). |
| 3. `server.py` | Done, 149 tests OK. New: `window.py` and `share.py`. The routes of phones are in `phone.py`, those of the cast menu in `dlna.py`. `server.py` only puts them together and guards them. |
| 4. `window.html` | Done. New: `window.css`, `window.js` and `icons.js`. All styles and places of every element are the same as before, in 30 views of the window and the phone page. |
| 5. `tests/test_playing.py` | Done, the same tests in six files: `test_starting.py`, `test_skipping.py`, `test_audio_and_subtitles.py`, `test_stopping.py`, `test_in_charge.py` and `test_vlc.py`. |
| Docs, comments | Done |

`tests/real_stremio.py`: all its checks were ok after parts 1 to 3. The automatic tests don't cover `page.py`, so run it after a change there.

**Duplicates removed so far:** the address of Stremio's server (`stremio.SERVER`, was in three files), finding an Apple TV by its id (`Manager.player`), reading an answer up to a limit (`media.read_all`), and `base.clock`, which nothing used.

**Found, not changed (for later):** when all 40 tries in `Page.inject` give an error, `works` was never set. That raises an error, so the log says "could not follow it" and the app connects again, instead of saying that this Stremio can't be linked.

**After:** 150 tests OK. `measure.py`: every step within 0.1 s of before. The .exe builds.

## Step 1: always start on "This PC"

- [x] Every start of the app begins on "This PC", whatever was chosen last time. Also after an update of the app.
- [x] `Follower.target` falls back to the first Apple TV when nothing is chosen, or when the chosen one was removed. That becomes "This PC".
- [x] Picking a TV opens VLC there. `Follower.choose` already does that through `warm_up`. Nothing on the TV is touched before that: someone may be watching something else.
- [x] Once picked, the TV stays picked: the next episode, another video, an error, a TV that can't be reached, VLC that quits, Stremio that restarts. Only a person changes it, or a new start of the app.
- [x] Check `here()` in `bridge.js`: it goes on with the video on the PC when someone presses play and the app is silent for 8 seconds. That is right when the app is gone, but not when only the link drops for a moment.
- [x] Picking "This PC" again closes VLC in the same way as `Manager.release`: only when this app opened it and nothing else plays in it.

*Tests:* a settings file with a TV in `target` still starts on "This PC" and sends nothing to that TV. After picking a TV, each case above leaves `target` alone.

**The agent checks on the laptop**, with the stand-in for VLC as the TV: the app opens on "This PC" and nothing is sent to the TV. After switching, VLC opens and the video moves there. The next episode, an error and a restart of Stremio leave it on the TV.

**How it went:** 174 tests OK, and `measure.py` as before. Found on the way: changing your mind while VLC still closes gave sound without a picture. Now closing always finishes, and only going to the home screen is left out. Besides the plan: a next episode that begins while the link is gone is picked up when it is back, and the phone's QR code uses the network of the first TV when none is picked.

## Step 2: the controls inside Stremio, and one icon

### First look, build nothing

In the real Stremio (`tests/real_stremio.py`, on "This PC"):

- [x] What closing the window does. Stremio has a setting "quit on close". When it is off, the window is probably only hidden next to the clock. Its page is told when the window changes (`win-visibility-changed`, `win-state-changed`), through the connection that `bridge.js` already stands in. See which message comes with closing, hiding and minimizing. Minimizing must never stop anything.
- [x] Whether the panel can sit under Stremio's bar and menus. In the web version the layers of the player are siblings with `z-index: 0`, so their order in the page decides: video, background picture, loading logo, then the bars and menus. Class names have a random ending, so never use a full one.
- [x] Whether Stremio's own background picture can show during a TV video. It exists, but is only drawn until the video is loaded.
- [x] Write down here what was found. If the picture can't sit under the bar, leave it out and keep the text and buttons.

**Found on 30 December 2026, in Stremio 5.0.31 for Windows:**

- With "quit on close" on, Stremio is gone right after its window closes. With it off, the program stays, its window hides, and the page hears `win-visibility-changed` with `visible: false`. Minimizing only sends `win-state-changed`. A second start shows the hidden window again, but doesn't bring a minimized one back, so the app does that itself.
- The layers of the player are siblings with `z-index: 0`, also on Windows. A layer of our own right after the video layer sits under the bars and menus, and goes away with the player.
- During a video on the TV, Stremio draws nothing itself. The picture of the film can be shown there, so we show it.
- Stremio's menus change the audio track, the subtitles, "off" and the timing on the TV. Each opens the video again once, at the same spot.
- Every page has room left of the full screen button. In a small window there is only room for the icon. The page to log in has no bar, so there the switch is in the corner.
- Stremio's rules for a `div` cut our menu off, until its outer element got styles of its own.

### Where everything of our window goes

Checked in the code of 1.2.2.

| In our window now | After step 2 |
| --- | --- |
| Which TV, or this PC | The TV switch |
| What is going on, and the button to fix it | The panel. Without a video: the TV switch gets a dot, and its menu shows the line and the button. |
| Title, episode, picture | The panel |
| Back and forward 30 seconds | The panel, and the arrow keys |
| Play, pause, time bar, next episode | Stremio |
| Stop | Leaving the video in Stremio, as now |
| Audio track | Stremio's menu. It gets the tracks from the app, and a choice there goes to the TV. |
| Subtitles from add-ons, and their timing | Stremio's menu. The app follows the choice and the delay. |
| Sound but no picture? Start again | The menu of the TV switch, and still under Help |
| Apple TVs and pairing, phones, updates, help, copy text | Our window, through "Apple TV settings" |
| Full screen | Stremio's own button |

**Asked for by the owner later:** the QR code for phones stays, in our window under Phones. And there is a console to look for problems with: see "A console" under Build.

**Subtitles inside the video file:** Stremio's menu doesn't show them during a video on the TV, because `bridge.js` only passes on audio tracks. Our window can't choose them now either, so nothing gets lost: they stay for the TV remote. The size, colour and place of subtitles in Stremio's menu also do nothing on the TV. Say both in `README.txt`.

- [x] Before taking our own controls away, check in the real Stremio with the stand-in for VLC that its menus really change the audio track, the subtitles, "off" and the timing.
### Build

- [x] **`panel.js`**, a new file next to `bridge.js`, also in `build.py`. It is separate, so that an error in it can't stop the video. It sits in a shadow root, only adds its own layer and never changes Stremio's elements.
- [x] **The TV switch** is on every page of Stremio, also in the player, and also while a film plays on this PC. Always at the top right, next to the full screen button. It shows "This PC" or the name of the TV. Its menu: this PC, every Apple TV, "No picture? Start again" (only during a video on a TV) and "Apple TV settings". In the player it hides and shows together with Stremio's own bars. Not at the bottom, because Stremio shows its own notices there.
- [x] **The panel** in the player, only while a video is on a TV: the message ("Playing on ..."), title, episode, and 30 seconds back and forward. With a problem: one line and one button. The owner wants it clean: **no play button, time bar, volume, subtitles or audio of our own**, because Stremio's do that already.
- [x] Colours come from Stremio's own variables, such as `--accent-color` and `--modal-background-color`, with the normal colours as a fallback (`#7b5bf5`, `#0c0b11`, `#1a173e`). Stremio has themes and changes its look with the season.
- [x] Texts come from `situation.message`, and commands go through `Controls.do`, `Follower.choose` and the button of the message. Don't write a second version of any of them. A button that would pair, look for TVs or update only opens our window. The page may send only: a TV that exists, "This PC", skip, start again, the button of the current message, and "open the settings". Show titles and names with `textContent`.
- [x] The space bar and arrow keys keep working after a click on our buttons, and full screen too.
- [x] If the panel can't be placed, log it once and open our own window. The video goes on.
- [x] **One icon.** Opening the app opens Stremio. If Stremio was already open without the link, our window asks once to restart it, as now.
- [x] **Closing together.** `main.serve` now stops when its window has been gone for 4 seconds. It has to follow Stremio instead: when Stremio closes, stop the video, close VLC and stop. A link that drops, or Stremio restarting for its own update, must not stop the app. `Follower.look` already waits 10 seconds for that during a video.
- [x] **Our window** opens for: no Apple TV yet, Stremio that isn't found, doesn't start or can't be linked, an update that is ready while nothing plays, and "Apple TV settings". It loses the time bar, subtitles, audio and the next episode. Only when a video plays without the link, through Stremio's cast button, it still shows the title with pause and stop. Give it Stremio's colours.
- [x] **The phone page keeps everything it has**, also its bar, subtitles and audio. It shares its page with the window now, so step 0 has to split them in such a way that the shared parts exist once.
- [x] Opening the app twice brings Stremio to the front.
- [x] **A console**, for whoever looks for a problem: it follows the log while the app runs. Off by default, switched on under Help in our window, or with `--debug`. It only shows what the log may hold, so no links and no keys, and it takes no commands. Stremio's page never gets it.

*Tests:* the TV switch is there on every page, and stays after going to another page; no panel without a video on a TV; a panel that throws leaves the video alone; a title with HTML shows as plain text; an unknown command is refused; closing Stremio stops everything; a short loss of the link and minimizing don't.

**The agent checks on the laptop**, in the real Stremio with the stand-in for VLC as the TV: the switch on every page and in the player, the menus of Stremio over the panel, full screen, the keys, another language, other subtitles. Close Stremio with "quit on close" on and off, and minimize it. Then look in the task manager that nothing keeps running. Save pictures of each page and compare them with the ones the owner agreed to.

**How it went:** all tests OK, and `measure.py` as before. Tried in the real Stremio with the stand-in for VLC: the switch on every page and in the player, clicks, the space bar, arrows and Escape, Stremio's menus over our screen, Continue after a stop on the TV, full screen, a small window, minimizing, and closing with "quit on close" on and off. Not tried: Stremio zoomed in. From closing Stremio to the end of the app takes about 3 seconds. The page of the phone looks the same as before in every view. Not tried: a real update of Stremio. That the app waits for its installer is only tested with a stand-in.

**Decided while building:** an update only opens our window in the first 20 seconds, because later someone may be watching on the PC. After that, the switch has a dot.

**Asked for by the owner on 30 December 2026:** the app stays off the home network until someone picks a TV, looks for one or connects a phone, so that nobody who just watches on the PC is asked for it. The controls in Stremio are there from the start, because the TV is picked with them.

**Told by the owner:** with two phones and the laptop, VLC on the TV sometimes closed. It was not found: 22 rounds with two phones and a laptop on the stand-in, about 2,000 presses on this version and on 1.2.2, never closed VLC by themselves. The log now says who pressed what, and what VLC was asked last before it closed.

## Step 3: an installer, and Stremio's own icon

Made with [Inno Setup](https://jrsoftware.org/isinfo.php).

### Moving over from the .exe

**The automatic update can do this too.** An installed version only looks for a file with the exact name `Stremio-to-Apple-TV.exe` (`read_release` in `update.py`), and leaves every other file in the release alone. So:

1. The release holds the .exe and the .zip as always, plus `Stremio-to-Apple-TV-Setup.exe`.
2. The old version updates itself to the new .exe as usual.
3. The new .exe sees that it isn't installed, and offers it once: "Install it as a normal program?" Yes, or Not now. In the settings it stays possible.
4. After a yes it downloads the installer in the same way as an update, with the same check of size and SHA-256, checks it once more right before starting it, and closes itself.

Never give the installer the old file name: old versions would put it in the place of the app.

### Build

- [x] `installer.iss`: for this user only, without administrator rights ([`PrivilegesRequired=lowest`](https://jrsoftware.org/ishelp/topic_setup_privilegesrequired.htm)), in `%LOCALAPPDATA%\Programs\Stremio to Apple TV`. A Start menu entry, and a desktop icon as a choice. **Nothing that starts with Windows.**
- [x] The settings stay in `%APPDATA%\stremio-appletv.json`, so paired Apple TVs and phones move along by themselves. The installer never touches that file.
- [x] The app in that folder has the same file name as now, `Stremio to Apple TV.exe`, so updates keep the Start menu entry working.
- [x] **Updates stay as they are:** `swap` puts the new .exe in place, for an installed app too. That works because the user may write in that folder, and it keeps the previous version. Only add: after an update, write the new version number to the app's entry in Windows' list of programs. Changes to the installer itself don't reach people who already installed it.
- [x] Uninstalling closes the app and removes the whole folder, also "(previous)" and a half download. It asks whether the paired Apple TVs and phones should be forgotten too. Standard is no.
- [x] Afterwards the app says that the old .exe can be deleted. It doesn't delete it by itself.
- [x] `build.py` makes the installer too, and the build tries it: install without questions, start, check the version, uninstall, and see that the folder is gone. Look first whether GitHub's Windows machine has Inno Setup. If not, download a fixed version and check its SHA-256.
- [x] The offer to install downloads from the newest published release. A draft isn't one, so the owner tests a draft with the installer itself.
- [x] `README.txt` starts with the installer. The .exe without installing stays possible.

### Stremio's own icon opens everything

The owner doesn't want a second icon. Stremio can't load our controls by itself, so our app has to be what opens it. A shortcut is the only way found that needs no background program and no administrator rights.

- [x] The installer asks, with yes as the standard: "Show the TV controls when you open Stremio?" Then the app changes the target of Stremio's own shortcuts, in the Start menu and on the desktop, to itself. Name and picture stay the same. The question can be answered again in the settings.
- [x] First save where Stremio really is and what each shortcut said. The app needs the first to open Stremio, and the second to put everything back. Only change shortcuts that point to Stremio, and only for this user.
- [x] **Speed.** The app now also opens when someone just watches on the PC. Open Stremio first, before anything else, and measure from the click to Stremio's window, with and without the app. One .exe unpacks itself at every start, which costs time. If the difference is more than a second, tell the owner before going on: an app that is installed as a folder starts faster, but then updates have to work in another way. **Measured on 30 December 2026** on the laptop of the owner, four times each, from the click to the window of Stremio: Stremio alone 0.2 s, through the app as one .exe 1.9 s, through the app as a folder 0.8 s. That is more than a second for one .exe, so the owner decided, on the same day: **as a folder**.
- [x] **After an update of Stremio** its shortcuts probably point to Stremio again: its installer is made with Inno Setup too, installs for this user and [makes two shortcuts](https://addremoveprograms.com/application/stremio/). So the app looks at every start, and again when Stremio has restarted, and changes them back. If an update came at another moment, Stremio opens without our controls one time. Our own icon then puts it right.
- [x] **Taskbar.** A pinned icon is a shortcut of its own that Windows guards. Try if it can be changed safely, and whether Stremio's window still belongs to that icon. If not, the app says once: unpin Stremio, and pin it again from the Start menu.
- [x] **Stremio opens in another way**, through a `stremio://` link or its .exe: then it opens without our controls and plays on the PC. When Stremio is already open with our controls, a link should just go there. Leave the link type alone at first: `installed()` in `follow.py` reads it to find Stremio.
- [x] **Stremio is already open without the link:** as now, ask once to restart it.
- [x] Switching this off, and uninstalling, put every shortcut back. If our app can't start, Stremio must still open: uninstalling always works from Windows' own list of programs, and Stremio's .exe is never changed.

*Tests:* with shortcuts in an empty test folder: change, put back, change again after a pretended Stremio update, a shortcut of another program stays as it is, and Stremio that moved to another folder.

**What the owner may notice once:** the Windows firewall may ask again, because the program is in a new place: private networks only. Windows may also warn that it doesn't know the installer, as it did for the .exe, because neither is signed.

**The agent checks on the laptop**: install, open Stremio from the Start menu and the desktop, measure how much slower it opens, pretend an update of Stremio, switch the question off and on, uninstall, and see that every shortcut is back and the folder is gone. A settings file with a TV and a phone from 1.2.2 still works. An update from 1.2.2 to the new .exe, the offer to install, and an update of the installed app are tried with a pretended release.

**How it went:** all tests OK, and `measure.py` as before. Tried on the laptop with a version that has the lock of the tests, and with a pretended release: installing (3.5 seconds), opening Stremio with its own icon (0.9 seconds), a second click, closing, a shortcut that Stremio's installer made new, an update of the installed app (Stremio stays open), the icon off and on, installing over a running app, and removing it while it ran. Afterwards every shortcut was the same, byte for byte, and the folder was gone. A real 1.2.2 updated itself to the new .exe, kept its TV and phone, and opened the installer.

**Different from the plan above:**

- The installed app is a folder instead of one file. So it updates with the new installer, without questions, and keeps no previous version. The owner chose this for the speed. The single .exe updates as before.
- Windows' list of programs gets the new version number from the installer itself.
- Icons on the taskbar are left alone. None was pinned on the laptop, so nothing could be tried. The settings say what to do when Stremio is pinned.
- The debugging port is in no shortcut, and the link type `stremio://` stays as it was.

**Not tried:** a real update of Stremio, a pinned icon, a second user on the same PC, and whether the firewall asks again.

## Finish: one draft, 2.0.0

- [x] The whole change read once more: duplicate methods, personal information, leftovers of the old window.
- [x] All docs, `README.txt` and `CHANGELOG.md` in words for users. `VERSION` to 2.0.0 in the last commit. The build makes the draft with the .exe, the zip and the installer.
- [ ] Tell the owner in a few lines what was found on the laptop, and give them the list below. Then stop. Only the owner publishes.

**The last read**, on 30 December 2026, by an agent that hadn't seen the work, found two things that had to be fixed: an update that can't start left the app hanging, and an open console stopped an update. Both are fixed, with a test, and so are the smaller ones it found. An update now closes VLC on the TV too, because the new version starts on this PC again.

## The owner's test of 2.0 on the real Apple TV

About half an hour. Go from top to bottom, and write down the number where something goes wrong. After a problem: "Apple TV settings", Help, "Copy text".

**Install**

1. Keep the old .exe. Close it, download `Stremio-to-Apple-TV-Setup.exe` from the draft on the Releases page, and open it.
2. Open Stremio with its own icon. The TV switch is there and says "This PC".
3. Open "Apple TV settings". The Apple TVs and phones are still there.

**Start on this PC**

4. Play a film. It plays on the PC, and nothing happens on the TV.
5. Switch to the TV in the player. Windows may ask about the network now: allow private networks only. VLC opens, and the film goes on there at the same spot, with picture and sound.
6. The player shows the title and which TV, and it looks clean.

**On the TV**

7. Pause, play, drag the bar, and skip 30 seconds a few times quickly.
8. Choose another language in Stremio, then other subtitles, then no subtitles. The film goes on each time.
9. Let the next episode start. It stays on the TV.
10. Go back and play something else. It goes to the TV too.
11. Pause and stop with the TV remote. Stremio shows it.
12. Pause with the phone. It can only connect after a TV was picked.
13. Switch back to "This PC". The film goes on there, and VLC closes on the TV.

**Close**

14. Play on the TV and minimize Stremio. The film goes on.
15. Close Stremio. The film stops, and VLC closes on the TV.
16. Open Stremio again. It says "This PC" again.

**After publishing**

17. Open the old .exe, and update. The new version asks to install itself, and that works. On a PC that has 2.0 already, it only brings back what is there.

If something important is broken, don't publish. The old .exe still works, and uninstalling 2.0 puts Stremio's icons back.

## Not in this plan

| Idea | Why not |
| --- | --- |
| Watching on the iPhone | The owner wanted to wait with it. Since 2.1.0 it is there: [plan-2.1.0.md](plan-2.1.0.md) |
| Waiting in the background until Stremio opens | The owner doesn't want anything in the background |
| Letting Windows start the app when Stremio starts | Needs Windows to log every program that starts, and probably administrator rights |
| Switching Stremio's debugging port on for good | It doesn't open our app, and leaves the port open for every program on the PC |
| Changing Stremio's own files | An update of Stremio undoes it, or breaks on it |
| A Stremio add-on | Add-ons give films and streams, not buttons |
| Our whole window inside Stremio | Two play buttons and two time bars above each other |
| Starting with Windows | The owner doesn't want it |

## Not checked on a real Apple TV

Everything on the TV was only tried with the stand-in for VLC. What to look at is in the owner's test above. Most of all: picking a TV when the app just went on the network, moving a video from this PC to the TV, and VLC that closes together with Stremio.

## Not checked on a PC

- A real update of Stremio: whether the app waits for it, and what happens to the shortcuts.
- An icon of Stremio on the taskbar.
- Whether the Windows firewall asks again, and Windows' warning about the installer.
- Stremio zoomed in, and a PC that slept with the TV controls open.
