# Plan: Stremio and this app as one program

> The owner said yes to the idea, to starting on "This PC", and to the order below. Build one step at a time. The owner tries each step before the next one starts. Bugs that the owner finds in the newest version come first. Write a failing test first, tick the boxes, and run `tests/run.py` and `tests/measure.py` after each step. Never use the real Apple TV (rule 11) and never publish (rule 10).

**Goal:** the owner opens Stremio like always, and the TV controls are there. From then on the owner only sees Stremio, with the TV controls inside it. Closing Stremio closes everything. Nothing changes on the TV.

| Step | What | Version (a suggestion) |
| --- | --- | --- |
| 0 | Tidy the code and the docs. Nothing changes for the user. | none |
| 1 | Always start on "This PC" | 1.3.0 |
| 2 | The controls inside Stremio, and one icon | 1.4.0 |
| 3 | An installer, and Stremio's own icon opens everything | 2.0.0 |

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

- [x] First run all tests and `tests/measure.py`, and write the results here. See "Where step 0 stands".
- [ ] Only move and rename. No new behaviour, no other timing, no fixes on the way: write those down for later. One commit per row of the table, with all tests passing after each one.
- [ ] Leave `vlc.py` and `appletv.py` alone. They are long but do one thing, and their order and timing were found on a real Apple TV.
- [ ] New files go into `build.py` where needed. The .exe has to start in the build.
- [ ] No duplicate methods (rule 2). Look for them once more after the split.
- [ ] **`docs/where-to-change.md`**: "I want to change ..." with the file, the method, the test and what to watch out for. At least: a message, a button in the window, a button inside Stremio, a colour, which TV is chosen, skipping, subtitles, audio tracks, when VLC opens and closes, the phone, updates, a setting, the installer.
- [ ] **`docs/architecture.md`** describes every file, who calls whom, and each state. `CLAUDE.md` links to both and stays short.
- [ ] A comment above every class and every method that isn't obvious says why it is there.
- [ ] Run the tests and `measure.py` again. The times may not be slower.

*Done when:* the same tests pass, the .exe starts, and no file mixes the jobs in the table. Then the owner uses the app for an evening before step 1 is released: moving code can break what only a real TV shows.

### Where step 0 stands

Work is on the branch `one-program-step-0`, not on `main`. The owner asked for step 0 only, and wants to say yes before anything goes further.

**Before (version 1.2.2):** 149 tests OK in 59 s, `bridge_test.js` OK. `measure.py`, normal: first start 1.4 s, four skips 0.8, audio 4.2, next episode 2.3, stop 1.5. VLC quits on a skip: skips 6.1, audio 4.4. Menu does nothing: audio 9.2, next 7.1, stop 5.3.

| Part | State |
| --- | --- |
| 1. `player.py` | Done, 149 tests OK. New: `links.py` (`Links`, `Video`, `from_cast`, `converted_link`). `_show` is short steps now. |
| 2. `follow.py` | Done, 149 tests OK. New: `stremio.py` (the program) and `page.py` (`Page`, the connection). |
| 3. `server.py` | Done, 149 tests OK. New: `window.py` and `share.py`. The routes of phones are in `phone.py`, those of the cast menu in `dlna.py`. `server.py` only puts them together and guards them. |
| 4. `window.html` | Not started |
| 5. `tests/test_playing.py` | Not started |
| Docs, comments, `measure.py` again, the .exe | Not started. `architecture.md` and `CLAUDE.md` still describe the old files. |

`tests/real_stremio.py`: all its checks were ok after parts 1 to 3. The automatic tests don't cover `page.py`, so run it after a change there.

**Duplicates removed so far:** the address of Stremio's server (`stremio.SERVER`, was in three files), finding an Apple TV by its id (`Manager.player`), reading an answer up to a limit (`media.read_all`), and `base.clock`, which nothing used.

**Found for part 4:**

- `window.css` and `window.js` need an explicit `Content-Type`. aiohttp takes it from Windows' registry, and with `nosniff` a wrong one stops the script.
- Relative addresses work for both pages. On a phone they become `/phone/<key>/window.js`, so only paired phones get them. They need `window.HEADERS` (no-store), or an update shows old files.
- Both files have to go into `build.py`. `test_app.Window` reads the styles from `window.html`.
- Idea for checking it: save pictures and computed styles of every panel before and after, with a fixed status, and compare them.

**Found, not changed (for later):** when all 40 tries in `Page.inject` give an error, `works` was never set. That raises an error, so the log says "could not follow it" and the app connects again, instead of saying that this Stremio can't be linked.

**The .exe:** the build only runs on `main` and on pull requests. Nothing was built yet with the new files.

## Step 1: always start on "This PC"

- [ ] Every start of the app begins on "This PC", whatever was chosen last time. Also after an update of the app.
- [ ] `Follower.target` falls back to the first Apple TV when nothing is chosen, or when the chosen one was removed. That becomes "This PC".
- [ ] Picking a TV opens VLC there. `Follower.choose` already does that through `warm_up`. Nothing on the TV is touched before that: someone may be watching something else.
- [ ] Once picked, the TV stays picked: the next episode, another video, an error, a TV that can't be reached, VLC that quits, Stremio that restarts. Only a person changes it, or a new start of the app.
- [ ] Check `here()` in `bridge.js`: it goes on with the video on the PC when someone presses play and the app is silent for 8 seconds. That is right when the app is gone, but not when only the link drops for a moment.
- [ ] Picking "This PC" again closes VLC in the same way as `Manager.release`: only when this app opened it and nothing else plays in it.

*Tests:* a settings file with a TV in `target` still starts on "This PC" and sends nothing to that TV. After picking a TV, each case above leaves `target` alone.

**The owner checks:** open the app and play something: it plays on the PC. Pick the TV: VLC opens and the video moves there. The next episode stays on the TV.

## Step 2: the controls inside Stremio, and one icon

### First look, build nothing

In the real Stremio (`tests/real_stremio.py`, on "This PC"):

- [ ] What closing the window does. Stremio has a setting "quit on close". When it is off, the window is probably only hidden next to the clock. Its page is told when the window changes (`win-visibility-changed`, `win-state-changed`), through the connection that `bridge.js` already stands in. See which message comes with closing, hiding and minimizing. Minimizing must never stop anything.
- [ ] Whether the panel can sit under Stremio's bar and menus. In the web version the layers of the player are siblings with `z-index: 0`, so their order in the page decides: video, background picture, loading logo, then the bars and menus. Class names have a random ending, so never use a full one.
- [ ] Whether Stremio's own background picture can show during a TV video. It exists, but is only drawn until the video is loaded.
- [ ] Write down here what was found. If the picture can't sit under the bar, leave it out and keep the text and buttons.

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

**Subtitles inside the video file:** Stremio's menu doesn't show them during a video on the TV, because `bridge.js` only passes on audio tracks. Our window can't choose them now either, so nothing gets lost: they stay for the TV remote. The size, colour and place of subtitles in Stremio's menu also do nothing on the TV. Say both in `README.txt`.

- [ ] Before taking our own controls away, check in the real Stremio with the stand-in for VLC that its menus really change the audio track, the subtitles, "off" and the timing.

### Build

- [ ] **`panel.js`**, a new file next to `bridge.js`, also in `build.py`. It is separate, so that an error in it can't stop the video. It sits in a shadow root, only adds its own layer and never changes Stremio's elements.
- [ ] **The TV switch** is on every page of Stremio, also in the player, and also while a film plays on this PC. Always at the top right, next to the full screen button. It shows "This PC" or the name of the TV. Its menu: this PC, every Apple TV, "No picture? Start again" (only during a video on a TV) and "Apple TV settings". In the player it hides and shows together with Stremio's own bars. Not at the bottom, because Stremio shows its own notices there.
- [ ] **The panel** in the player, only while a video is on a TV: the message ("Playing on ..."), title, episode, and 30 seconds back and forward. With a problem: one line and one button. The owner wants it clean: **no play button, time bar, volume, subtitles or audio of our own**, because Stremio's do that already.
- [ ] Colours come from Stremio's own variables, such as `--accent-color` and `--modal-background-color`, with the normal colours as a fallback (`#7b5bf5`, `#0c0b11`, `#1a173e`). Stremio has themes and changes its look with the season.
- [ ] Texts come from `situation.message`, and commands go through `Controls.do`, `Follower.choose` and the button of the message. Don't write a second version of any of them. The page may send only: a TV that exists, "This PC", skip, start again, the button of the current message, and "open the settings". Show titles and names with `textContent`.
- [ ] The space bar and arrow keys keep working after a click on our buttons, and full screen too.
- [ ] If the panel can't be placed, log it once and open our own window. The video goes on.
- [ ] **One icon.** Opening the app opens Stremio. If Stremio was already open without the link, our window asks once to restart it, as now.
- [ ] **Closing together.** `main.serve` now stops when its window has been gone for 4 seconds. It has to follow Stremio instead: when Stremio closes, stop the video, close VLC and stop. A link that drops, or Stremio restarting for its own update, must not stop the app. `Follower.look` already waits 10 seconds for that during a video.
- [ ] **Our window** opens for: no Apple TV yet, Stremio that isn't found, doesn't start or can't be linked, an update that is ready while nothing plays, and "Apple TV settings". It loses the time bar, subtitles, audio and the next episode. Only when a video plays without the link, through Stremio's cast button, it still shows the title with pause and stop. Give it Stremio's colours.
- [ ] **The phone page keeps everything it has**, also its bar, subtitles and audio. It shares its page with the window now, so step 0 has to split them in such a way that the shared parts exist once.
- [ ] Opening the app twice brings Stremio to the front.

*Tests:* the TV switch is there on every page, and stays after going to another page; no panel without a video on a TV; a panel that throws leaves the video alone; a title with HTML shows as plain text; an unknown command is refused; closing Stremio stops everything; a short loss of the link and minimizing don't.

**The owner checks:** open one icon. Switch to the TV from the home page and from the player. Play, skip, full screen, another language, other subtitles. Close Stremio: the video stops, VLC closes and nothing keeps running.

## Step 3: an installer, and Stremio's own icon

Made with [Inno Setup](https://jrsoftware.org/isinfo.php).

### Moving over from the .exe

**The automatic update can do this too.** An installed version only looks for a file with the exact name `Stremio-to-Apple-TV.exe` (`read_release` in `update.py`), and leaves every other file in the release alone. So:

1. The release holds the .exe and the .zip as always, plus `Stremio-to-Apple-TV-Setup.exe`.
2. The old version updates itself to the new .exe as usual.
3. The new .exe sees that it isn't installed, and offers it once: "Install it as a normal program?" Yes, or Not now. In the settings it stays possible.
4. After a yes it downloads the installer in the same way as an update, with the same check of size and SHA-256, starts it and closes itself.

Never give the installer the old file name: old versions would put it in the place of the app.

### Build

- [ ] `installer.iss`: for this user only, without administrator rights ([`PrivilegesRequired=lowest`](https://jrsoftware.org/ishelp/topic_setup_privilegesrequired.htm)), in `%LOCALAPPDATA%\Programs\Stremio to Apple TV`. A Start menu entry, and a desktop icon as a choice. **Nothing that starts with Windows.**
- [ ] The settings stay in `%APPDATA%\stremio-appletv.json`, so paired Apple TVs and phones move along by themselves. The installer never touches that file.
- [ ] The app in that folder has the same file name as now, `Stremio to Apple TV.exe`, so updates keep the Start menu entry working.
- [ ] **Updates stay as they are:** `swap` puts the new .exe in place, for an installed app too. That works because the user may write in that folder, and it keeps the previous version. Only add: after an update, write the new version number to the app's entry in Windows' list of programs. Changes to the installer itself don't reach people who already installed it.
- [ ] Uninstalling closes the app and removes the whole folder, also "(previous)" and a half download. It asks whether the paired Apple TVs and phones should be forgotten too. Standard is no.
- [ ] Afterwards the app says that the old .exe can be deleted. It doesn't delete it by itself.
- [ ] `build.py` makes the installer too, and the build tries it: install without questions, start, check the version, uninstall, and see that the folder is gone. Look first whether GitHub's Windows machine has Inno Setup. If not, download a fixed version and check its SHA-256.
- [ ] `README.txt` starts with the installer. The .exe without installing stays possible.

### Stremio's own icon opens everything

The owner doesn't want a second icon. Stremio can't load our controls by itself, so our app has to be what opens it. A shortcut is the only way found that needs no background program and no administrator rights.

- [ ] The installer asks, with yes as the standard: "Show the TV controls when you open Stremio?" Then the app changes the target of Stremio's own shortcuts, in the Start menu and on the desktop, to itself. Name and picture stay the same. The question can be answered again in the settings.
- [ ] First save where Stremio really is and what each shortcut said. The app needs the first to open Stremio, and the second to put everything back. Only change shortcuts that point to Stremio, and only for this user.
- [ ] **Speed.** The app now also opens when someone just watches on the PC. Open Stremio first, before anything else, and measure from the click to Stremio's window, with and without the app. One .exe unpacks itself at every start, which costs time. If the difference is more than a second, tell the owner before going on: an app that is installed as a folder starts faster, but then updates have to work in another way.
- [ ] **After an update of Stremio** its shortcuts probably point to Stremio again: its installer is made with Inno Setup too, installs for this user and [makes two shortcuts](https://addremoveprograms.com/application/stremio/). So the app looks at every start, and again when Stremio has restarted, and changes them back. If an update came at another moment, Stremio opens without our controls one time. Our own icon then puts it right.
- [ ] **Taskbar.** A pinned icon is a shortcut of its own that Windows guards. Try if it can be changed safely, and whether Stremio's window still belongs to that icon. If not, the app says once: unpin Stremio, and pin it again from the Start menu.
- [ ] **Stremio opens in another way**, through a `stremio://` link or its .exe: then it opens without our controls and plays on the PC. When Stremio is already open with our controls, a link should just go there. Leave the link type alone at first: `installed()` in `follow.py` reads it to find Stremio.
- [ ] **Stremio is already open without the link:** as now, ask once to restart it.
- [ ] Switching this off, and uninstalling, put every shortcut back. If our app can't start, Stremio must still open: uninstalling always works from Windows' own list of programs, and Stremio's .exe is never changed.

*Tests:* with shortcuts in an empty test folder: change, put back, change again after a pretended Stremio update, a shortcut of another program stays as it is, and Stremio that moved to another folder.

**What the owner may notice once:** the Windows firewall may ask again, because the program is in a new place: private networks only. Windows may also warn that it doesn't know the installer, as it did for the .exe, because neither is signed.

**The owner checks:** update as usual, press yes, and open Stremio from the Start menu: the TV button is there. The Apple TVs and phones are still there. The next update works as before.

## Not in this plan

| Idea | Why not |
| --- | --- |
| Watching on the iPhone | The owner wants to wait with it |
| Waiting in the background until Stremio opens | The owner doesn't want anything in the background |
| Letting Windows start the app when Stremio starts | Needs Windows to log every program that starts, and probably administrator rights |
| Switching Stremio's debugging port on for good | It doesn't open our app, and leaves the port open for every program on the PC |
| Changing Stremio's own files | An update of Stremio undoes it, or breaks on it |
| A Stremio add-on | Add-ons give films and streams, not buttons |
| Our whole window inside Stremio | Two play buttons and two time bars above each other |
| Updates that run the installer again | A second way to update, next to one that works, and it keeps no previous version |
| Starting with Windows | The owner doesn't want it |

## Not checked

- Everything about Stremio's page was read in the web version on 29 December 2026, not in the Windows app.
- What closing Stremio does on Windows.
- Whether every page of Stremio has room at the top right.
- What an update of Stremio does to its shortcuts, whether a pinned icon can be changed, and how much slower Stremio opens.
- Whether the Windows firewall asks again.
