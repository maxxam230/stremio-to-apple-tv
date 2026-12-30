# Where to change what

For whoever changes the app. [architecture.md](architecture.md) says how it works. Every change comes with its test, and with the docs, `README.txt` and `CHANGELOG.md` when a user notices it.

| I want to change… | File and method | Test | Watch out |
| --- | --- | --- | --- |
| A message, or the button under it | `situation.py`: `message`. The facts for it come from `Manager.message`. | `test_situation.py` | The first situation that applies wins, so the order counts. A phone only gets the button for `play`. |
| A button inside Stremio | `panel.js`. What it may send: `SAYS` and `Follower.pressed`. What it shows: `Manager.panel`. | `test_panel.py`, `test_inside_stremio.py`, and by hand `real_stremio.py` | Only add layers of our own, and in the player only inside Stremio's player. Put their place in `style`, because Stremio's rules for a `div` win from `:host`. |
| The Status tab | `connections.py`. It is drawn by `drawConnections` in `window.js`. | `test_status.py` | Only say what is known already. Never open or search something for it. |
| A button in the window | `window.html`, `window.css`, `window.js`, and `window.py`: `routes`, `manage` when it isn't about the video | `test_app.py` | |
| A button on the phone | `phone.html`, `phone.css`, `phone.js`. About the film itself: `watch.js`. | `test_app.py`: `Window`, `Phone`, and `test_watch.py` | What a phone may do is in `phone.py`: `CONTROLS`. |
| When the app goes on the home network | `Manager.use_network`, and `join_network` in `main.py` | `test_home_network.py` | Never before someone wants a TV or a phone. |
| When our window opens by itself | `Manager.needs_window` | `test_inside_stremio.py`: `OurWindow` | |
| When the app stops | `Follower.is_closed`, `main.until_closed` | `test_inside_stremio.py`: `Closing` | Minimizing or a dropped link must not stop it. |
| An icon | `icons.js`: `ICONS` | | `scene` in it is the drawn picture for films without one. |
| A colour | `window.css` or `phone.css`, at the top under `:root`. Inside Stremio: `panel.js`, from Stremio's own variables. | | `PAIR_PAGE` in `phone.py` has its own. |
| What a command does | `controls.py`: `Controls.do`, and then the same name in `Follower` and `Player` | `test_in_charge.py` | Both have it: `Follower` for a video from Stremio, `Player` for any other. |
| Who wins when two people press something | `controls.py`: `CLASHES`, `IN_CONTROL`. `Player.insist` for the TV remote. | `test_in_charge.py`: `TheLaptopWins`, `Paused` | VLC also pauses by itself. That is not a person. |
| What every screen does the same | `screen.py` | all that play | `Player` and `PhonePlayer` build on it. Put something there only when it is the same for both. |
| How a phone plays the video | `phone_player.py` for what it should do, `watch.js` for doing it | `test_phone_video.py`, `test_watch.py` | Never make a second film element: a phone only plays in one that was tapped. |
| The phone as remote for a film on this PC | `this_pc.py`, and `pcSays` and `pcDo` in `bridge.js` | `test_phone_video.py`: `OnThisPc`, `bridge_test.js`, and by hand `real_stremio.py` | Stremio plays it, so only ask and pass on. |
| What a phone gets of a film | `converter.py` | `test_phone_video.py`: `Choices`, `Safe` | The phone may never decide what Stremio's server is asked. |
| Which TV or phone is chosen, and which ones are in the list | `follow.py`: `chosen`, `target`, `choose`. The list: `Manager.listed`. | `test_starting.py`: `ThisPc` | Every start begins on this PC. |
| Skipping | `Player.skip` and `go`, `Vlc.seek` and `gather` | `test_skipping.py` | Moving before VLC knows the length crashes it. |
| Subtitles | `links.py`: `subtitles`, and `webvtt_for` for a phone. Which ones: `info_loop` in `follow.py`, from `info` in `bridge.js`. | `test_audio_and_subtitles.py` | Only a link to VLC can carry them. |
| Audio tracks | `links.py`: `pick_track`. In the file: `Source.only_audio` in `media.py`. | `test_audio_and_subtitles.py`, `test_app.py` | Never change the length of a file while sending it. |
| Loading ahead | `media.py`: `Source`, with `AHEAD` and `KEEP` | `test_app.py` | Ask for links with `media.fetch`. |
| When VLC opens and closes | `Manager.warm_up`, `Manager.leave_screens`, `Player.prepare`, `Player.leave` | `test_stopping.py`: `StaysOpen` | Rule 3 in `CLAUDE.md`. |
| Closing one video before the next | `Player.close_video`, `Vlc.clear` | `test_switching.py`, `test_stopping.py`, `test_audio_and_subtitles.py`: `SlowToClose` | Read the traps in `CLAUDE.md` first. |
| The end of a video | `Player.is_almost_over` and `finish`, called by `Follower.tell` | `test_stopping.py`: `TheEnd` | A video that runs out leaves the next one without a picture. |
| What happens after this PC slept | `Manager.notice_sleep`, `Vlc.woke`, `Player.go_on`, `Follower.take_up` | `test_asleep.py` | Nothing opens or plays before someone presses play. |
| What Stremio hears | `Follower.tell`, `Follower.length`, and `tv.state` in `bridge.js` | `bridge_test.js`, and by hand `real_stremio.py` | One length per video. |
| How Stremio is found and opened | `stremio.py` | `real_stremio.py`, by hand | |
| The connection with Stremio's page | `page.py` | `test_page.py`, and by hand `real_stremio.py` | The scripts have to be there while the page is still blank, or it loads twice. |
| The phone: pairing, and what it may see | `phone.py`: `Phones` | `test_app.py`: `Phone` | A phone never gets a link or the log. |
| Who may open which address | `server.py`: `guard` | `test_checks.py`: `WhoAsks` | |
| Which values a command may have | `controls.py`: `check`. From Stremio's page: `SAYS` in `follow.py`. | `test_checks.py` | |
| What the log leaves out | `base.py`: `without_links`, `describe` | `test_checks.py`: `Texts` | Normal lines have to stay readable. |
| Updates | `update.py` | `test_app.py`, `test_install.py` | The names of the files in a release can't change. The single .exe and the installed app update in their own way. |
| The installer | `installer.iss`, `build.py`, and `main.for_installer` for what it asks | `test_install.py`, and the build installs and removes it | Keep `AppId`. Whoever has it installed only gets changes to it with the next update. |
| Stremio's own icon | `shortcuts.py`, `Manager.check_icon` | `test_shortcuts.py` | Only ever test it in an empty folder. |
| A setting | `base.CONFIG["name"]`, and then `base.save_config()` | `test_app.py`: `Config` | Give it a value for people who don't have it yet. Describe it in `architecture.md`. |
| A new file next to the program | `build.py`: `DATA`, and read it with `base.resource` | the build | |
| The cast menu, the backup | `dlna.py` | `test_starting.py`: `CastMenu` | It only answers while Stremio isn't linked. |
