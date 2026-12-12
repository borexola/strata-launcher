# Runbook

How to build, test, install, update and roll back Strata Launcher, how to check it against a running server, what
has gone wrong before, and a dated log of changes. Keep it current: add to the log at the end of each piece of work.

Nothing in this file is specific to one computer. Paths are the launcher's defaults; `~` is your home folder.

## Where things are

| What | Linux | Windows |
| --- | --- | --- |
| The program | `~/.local/share/strata-launcher/` (`app/` from a release download, `venv/` from source) | the folder the installer chose |
| The command | `~/.local/bin/strata-launcher` | Start menu entry |
| Your settings | `~/.config/strata-launcher/config.json` | `%APPDATA%\Strata Launcher\config.json` |
| Your own settings lists | `options.json` beside `config.json` | the same |
| The launcher's log | `~/.local/state/strata-launcher/launcher.log` | `%LOCALAPPDATA%\Strata Launcher\logs\launcher.log` |
| Start at sign-in | `~/.config/autostart/strata-launcher.desktop` | a `Run` entry in the registry |

`STRATA_LAUNCHER_CONFIG_DIR=FOLDER` makes the launcher use another settings folder (its log then goes to
`FOLDER/logs`). Use it for every try-out, so your real settings are never touched. A run from the source tree
(`python -m strata_launcher`) does this by itself: it uses `.dev-settings/` in the tree unless `--my-settings` is given.
The installed program always uses the real folder above.

Basalt's settings are not in the launcher's files. They are in Basalt's own config file, the one its service or
command names. The launcher writes that file only when you press Save or Start with a Basalt setting changed, and
keeps a copy of the file as it was beside it: `NAME.before-launcher-DATE-TIME` (the newest five).

## Test

```bash
pip install -e ".[dev]"          # once; the tests start `python -m strata_launcher`, so the launcher must be installed
ruff check .
pytest                           # about three minutes; needs no Strata, Basalt, model or graphics card
```

On a computer where Strata or Basalt is running, run the tests where they cannot reach it (Linux, no admin rights):

```bash
unshare -rn sh -c "ip link set lo up; QT_QPA_PLATFORM=offscreen pytest -q"
```

The tests and the self-test only ever start the stand-ins in `tools/fake_strata` and `tools/fake_basalt`, and the
stand-in `systemctl`. They never start, stop or change a real server.

The self-test opens the real window, presses its real buttons and counts threads and programs. Run it in each mode
before handing a build over:

```bash
python tools/make_demo_config.py /tmp/demo-strata
STRATA_LAUNCHER_CONFIG_DIR=/tmp/demo-strata python -m strata_launcher --selftest

python tools/make_demo_config.py /tmp/demo-basalt --server basalt --how command
STRATA_LAUNCHER_CONFIG_DIR=/tmp/demo-basalt python -m strata_launcher --selftest

python tools/make_demo_config.py /tmp/demo-service --server basalt --how systemd     # prints two variables: set them
STRATA_LAUNCHER_CONFIG_DIR=/tmp/demo-service python -m strata_launcher --selftest
```

Each must end with `PASS` and `helper programs still running: 0`. Without a screen add `QT_QPA_PLATFORM=offscreen`.
With Basalt chosen the self-test refuses to run unless the Basalt (and for a service, the `systemctl`) is the stand-in.

## Build

```bash
pip install . pyinstaller
packaging/linux/build.sh         # out/strata-launcher-<version>-linux-x86_64.tar.gz
```

```powershell
packaging\windows\build.ps1                                   # out\StrataLauncher-<version>-x64.msi
packaging\windows\test-installer.ps1 -Msi out\StrataLauncher-<version>-x64.msi
```

The packaged program must pass the self-test too (`STRATA_LAUNCHER_CONFIG_DIR=FOLDER
out/dist/strata-launcher/strata-launcher --selftest`, with a demo folder as above): it proves
that the data files (`default_options.json`, `basalt_options.json`, the icon) were packed with it.

CI (GitHub Actions) runs lint and tests on Linux and Windows, builds the Windows installer, installs, self-tests,
upgrades and uninstalls it, and builds and self-tests the Linux download. A change that touches Windows behaviour
is only confirmed on Windows by those jobs, unless it was run on a Windows machine by hand.

## Install and update

Close the launcher first (a running server keeps running; the launcher only watches it).

```bash
tar -xzf strata-launcher-<version>-linux-x86_64.tar.gz
cd strata-launcher-<version>-linux-x86_64
./install.sh
```

`./install.sh` from the source folder installs from source instead. Running it again updates; settings are kept.
On Windows run the `.msi`; a newer one replaces the older.

Before an update, keep the old program, so a roll-back is one move:

```bash
cp -a ~/.local/share/strata-launcher/app ~/.local/share/strata-launcher/app.before-<what>
cp ~/.config/strata-launcher/config.json ~/.config/strata-launcher/config.json.before-<what>
```

After an update: open the launcher, look at the Setup tab's check line and the Settings tab, and confirm the status
line names the server that really runs. Do not press Start or Stop to "try it" on a server that is in use.

## Roll back

```bash
rm -rf ~/.local/share/strata-launcher/app
mv ~/.local/share/strata-launcher/app.before-<what> ~/.local/share/strata-launcher/app
cp ~/.config/strata-launcher/config.json.before-<what> ~/.config/strata-launcher/config.json
```

A newer launcher may have added keys to `config.json`; an older one ignores keys it does not know, so putting the
old settings file back is only needed if something looks wrong.

To undo a change the launcher wrote into Basalt's config file, copy the newest `NAME.before-launcher-DATE-TIME`
over the config file, then restart Basalt (the file is read at Basalt's start).

`./uninstall.sh` removes the program, the menu entry and the start-at-sign-in entry; `--settings` also removes the
settings and the log. Neither touches Strata, Basalt, their models or a running server.

## Check it against a running server (reads only)

```bash
strata-launcher --status         # which server answers on the port the launcher is set to
strata-launcher --print          # what Start would run; starts nothing
curl -s http://127.0.0.1:8080/health
systemctl --user cat basalt.service      # what a Basalt service really starts (folder, config, key file, log)
systemctl --user is-active basalt.service
```

What to compare:

- The Setup tab's folder, config file, API-key file and log against the service file. With "As a systemd user
  service" the launcher reads the service itself and shows these read-only.
- The Settings tab's values against Basalt's config file. They must be the same; the tab's first line names the file.
- The status line's model and port against `/health`.

`--start` and `--stop` do what the buttons do. Never run them, or press Start, Restart or Stop, on a server somebody
is using without asking first.

## Pitfalls

- **Runaway polling froze a PC.** An earlier private version polled from a window timer that queued itself again
  and started hundreds of helper programs. Every reading now comes from one background thread, a reading starts no
  program, and the self-test fails if programs or threads pile up. After any change to the sampler, the window's
  timers or anything that starts a program: run the self-test and read its counts.
- **Two servers on one port.** Strata and Basalt both default to 8080. The launcher refuses to start one while the
  other answers there, and Start and Stop leave the server it is not set to alone.
- **Two Basalts.** Basalt's port is in its config file. After the port is changed, the Basalt that still runs is no
  longer on "the port". Start therefore restarts a service that is active, and for a launcher-run command ends a
  Basalt that was started with the same config file before it starts a new one.
- **Saved but not in use.** Basalt reads its config file only when it starts. After Save without Restart the Settings
  tab says that Basalt still runs with the settings it started with.
- **A service decides its own paths.** For a systemd service the unit's `ExecStart` names the folder, config and key
  file. The launcher follows the unit; a path typed in the launcher cannot overrule it.
- **Comments in Basalt's config.** Basalt allows `//` comments. The launcher reads such a file but never rewrites it,
  because a rewrite would lose the comments.
- **The API key.** It is read from the key file for Basalt's figures and for Copy API key. It is never shown, logged
  or written anywhere; keep it out of bug reports, pictures and this file.
- **Tests without the launcher installed.** One test runs `python -m strata_launcher`; in an environment that has the
  test tools but not the launcher it fails with "No module named strata_launcher". Install with `pip install -e ".[dev]"`.
- **Tests that reached a real server.** The stand-ins' ports are picked at random, and a test that asks "which
  server holds the port" could once get an answer from a real Basalt or Strata on the same PC. Every test now refuses
  to connect to a port the tests did not open (`tests/conftest.py`), and `tests/test_no_real_server.py` proves it.
  Still run them in the private network shown under Test on a PC where a real server runs.
- **Card settings Basalt refuses.** With two or more cards Basalt needs to be told what they do together, a share
  needs one number per card, and one card takes neither. A config that breaks a rule stops Basalt at the start.
  The launcher checks these before it writes; **Put the file back as it was** undoes its last write.
- **Windows command files.** Strata's command on Windows is a `.cmd`. A model folder or value with `&`, `|`, `<`,
  `>`, `^`, `%` or a quote mark would be cut apart by Windows; the launcher refuses the start and names the word.
- **The settings lists follow one version.** `tests/data/` holds the lists of Strata's flags and Basalt's settings
  the launcher was checked against. After a server update, renew them (docs/DEVELOPMENT.md) before trusting the tab.
- **Test windows that pile up.** A test that opens a window must not leave it behind: Qt keeps a closed window and
  restyles it whenever the next one opens, so a full run slows down more and more until it looks stuck. The fixture
  `no_window_left_behind` in `tests/conftest.py` frees them. If a full run crawls, look there first.
- **Stand-ins left running.** A test or self-test that was killed half-way can leave a stand-in server behind:
  `pgrep -af 'fake_basalt|fake_strata'`. End only the ones you started.

- **Test runs that rewrote the real settings file.** Until 2026-12-11 every run of the whole test suite rewrote
  `config.json` in the real settings folder: the saved window size became the test window's (760×740), the Log tab's
  three switches were reset, and names the running build did not know yet were added. Cause: a window saves its
  settings file when it closes; some tests left a window open, and it was closed after the test's own settings folder
  was taken away, so it saved to the real one. The fault was older than that day's work. Since then the test run has a
  home and settings folders of its own from its first line (`tests/conftest.py`), the self-test refuses to run
  without `STRATA_LAUNCHER_CONFIG_DIR`, and a run from the source tree uses `.dev-settings/`. If the window opens at
  an odd size after old test runs: resize it once; the launcher saves the size when it closes.
- **The self-test and the real start-at-sign-in entry.** Until 2026-12-11 the self-test switched the person's real
  entry on or off and put it back a moment later, byte for byte. Ended half-way it would have left it changed. It now
  switches an entry of its own: a file inside its settings folder on Linux, a Run value named
  "Strata Launcher self-test" on Windows, which it removes again.

## Log

Newest first. One entry per piece of work: what changed, how it was checked, what was not checked.

### 2026-12-12: the tile test no longer races the window's refresh (branch `fix-tile-test`)

Pull request 8's Windows / Python 3.10 job failed `test_the_tiles_stay_in_one_row_whatever_they_say`: the test
paused 0.2 s after putting a long word in a tile, the window's once-a-second refresh set the tile back to "Stopped"
in that pause, and the test then read "Stopped". The app was not at fault. The test now reads the tile back at once.
Passed five runs in a row on Linux.

### 2026-12-12: version 0.1.1 (branch `release-0.1.1`)

Pull requests 6 (a time on every Log line, when the last answer ended) and 7 (the Performance tiles stay in one
row) were merged into `main` by the owner. The version is now 0.1.1. Nothing else changed: the number is still read
from `src/strata_launcher/__init__.py` alone, and the settings file is still version 2. People on 0.0.1 or 0.1.0
are offered 0.1.1 by the same update check as before.

The README's three pictures were made again from this code with `tools/make_screenshots.py` (dark, 1000 wide,
at most 1130 high), against the stand-in Strata in a private network. The old ones still showed a setting that is
gone ("Speed or quality (DeepSeek models)") and had no times in the Log. Each new picture was looked at in full:
only the stand-in's made-up names and figures, `127.0.0.1`, and the time of day the pictures were made appear. The
files hold no text chunks or other metadata.

After this is merged and `main`'s checks pass, the tag `v0.1.1` publishes the release.

### 2026-12-11: the Performance tiles stay in one row (branch `steady-tiles`)

The owner saw the tiles of the Performance tab disappear and reappear. Cause: a tile was as wide as its big word,
and the tiles go into rows of two when four do not fit. While Basalt wrote a tool call the word was "Writing a tool
call: shell", too wide for four in a row, so the "Right now" row became two rows and back again whenever an answer
started or ended, and everything under it jumped (128 pixels in a recording against a real Basalt).

- The big word no longer decides a tile's width. A word that does not fit is shortened with "…" and shown whole
  when the pointer rests on it. The rows change only when the window's width changes.
- "Writing a tool call: shell" shows "Writing a tool call" big and "shell · 1 of 2 slots busy" under it.

Checked on Linux: the whole suite, lint, and a new test that the "Right now" row stays four across at 1000 pixels
whatever the tiles say.

### 2026-12-11: a time on every Log line, and when the last answer ended (branch `log-times`)

Version 0.1.0 was released (tag `v0.1.0`, published by the release workflow). After it, on the owner's request:

- **Every line of the Log tab starts with a time.** Engine lines carry the time the launcher read them, which is the
  time they were written give or take a second (the log is read once a second). A line that carries its own time
  (Basalt's "12-11 22:51:00 basalt serve: ..." lines, Strata's "engine started" line) keeps that one. Lines that
  were already in the log when the launcher opened mostly carry no time; they show `--:--:--`, and one line under
  them says so. Nothing is made up.
- **The top says when the last answer ended**: "last answer at 23:26:02 · average 563.4", with the date in front
  when it was not today. For Basalt the time comes from its /metrics: a request's "time" is when it started (two
  answers of one slot only follow each other that way round), so the end is "time" plus "duration_s". For Strata
  it is the time the launcher read the answer's line; for an answer from before the launcher opened no time is shown.

Note: Basalt counts every request as an answer, also short checks a client sends (on the owner's PC one arrived
every five minutes with 16 tokens and "max tokens reached while thinking"). Those move "last answer at" too.

Checked on Linux: 245 tests pass, lint clean; new tests for the times in `tests/test_enginelog.py`,
`tests/test_metrics.py` and `tests/test_window.py`.

### 2026-12-11: version 0.1.0 (branch `release-0.1.0`)

Pull request 4 was merged into `main` by the owner. The version is now 0.1.0, the first release since 0.0.1: the
Settings tab for both servers, several graphics cards, the Windows fixes and the new wording.

- The number lives in one place, `src/strata_launcher/__init__.py`. The package, both builds and the release
  workflow read it from there; the installer's upgrade check builds its own higher version (99.0.0).
- A person on 0.0.1 is told: the update check of 0.0.1 is the same code as now. It asks GitHub for the latest
  release at most once a day, a few seconds after the window opens, and sees 0.1.0 as newer. On Windows it offers
  **Download and install** (the `.msi`), on Linux **Open the download page**. Drafts and pre-releases are ignored.
- The settings file is still version 2, so 0.0.1's settings are read as they are.
- Before the release everything public was checked for personal details: the files, the README's pictures, commit
  messages and the pull requests. None: no contact details, machine names, home paths, addresses other than
  `127.0.0.1`, `0.0.0.0` and the documentation address `192.0.2.5`, or keys other than made-up test values. The
  owner's name in GitHub's merge commits stays; the owner does not hide it. The "Generated with" line was taken out
  of the texts of pull requests 1 and 2.

Not changed: `docs/screenshots/settings.png` still shows "Speed or quality (DeepSeek models)", a Strata setting
that was taken out. The pictures are made by `tools/make_screenshots.py` against the stand-in Strata; remaking them
needs a screen or the offscreen platform and a look at each picture.

A release: once this is on `main`, push the tag `v0.1.0`. The release workflow checks that the tag matches the
version, runs the tests, builds the Windows installer and the Linux download, and publishes them with
`SHA256SUMS.txt`.

### 2026-12-11: the repo says it is for both servers (branch `describe-both-servers`, not merged)

Pull request 3 was merged into `main` by the owner. After it the texts that describe the launcher still said
"a Strata server", with Basalt as an extra. They now say Strata or Basalt. Wording only: the program does what it
did.

- `README.md`: the opening, the "Unofficial" paragraph, the picture caption, "What it does", Install, the two
  first-start sections (Strata, Basalt), Limits and the credits. The link to Basalt's project is the address
  Basalt's own README gives.
- Short descriptions: `pyproject.toml`, the menu entry of `install.sh`, the installer and Start-menu texts of
  `packaging/windows/Package.wxs`, `--help`, the package's docstring, the comment of `uninstall.sh`.
- In the window: the About card on the App tab names and links both servers. The first-start question "Where is
  Strata?" now also says what to do with Basalt and no Strata (press Later, choose Basalt on the Setup tab).
- `docs/CUSTOMIZE.md` and `docs/DEVELOPMENT.md` say at the top that there are two servers; the try-out commands
  cover the stand-in Basalt too.
- The repo's About line on GitHub (description and topics) was set by the owner's side at the same time.

Checked on Linux: 241 tests pass, lint clean, the test run left a stand-in home unchanged. The About card and the
first-start question were drawn without a screen and looked at. No test reads these texts.

Not checked: the installer and Start-menu texts on Windows (the checks build the installer; nobody reads the
texts there). The README's pictures still show the window with Strata chosen; there is no picture with Basalt yet.

Pushed the same day, after the same check of everything that leaves the PC as before pull request 3 (the tests on
an export, lint, no keys or personal details, and that the link to Basalt is the one Basalt's own README gives),
and opened as [pull request 4](https://github.com/borexola/strata-launcher/pull/4) into `main`: two commits, this
one and the runbook entry below it. Not merged. A picture with Basalt chosen is a suggestion that waits for the
owner's word.

### 2026-12-11: all checks of pull request 3 pass

The two commits after the first run were checked like the first push (tests on an export, lint, no keys or personal
details) and pushed. The second run of the checks, at the commit "Windows checks: two tests said Linux ...":

- Tests on Windows, Python 3.10 and 3.13: pass, 220 passed and 21 skipped on both. The four Basalt window tests
  opened for every system ran there for the first time and passed, the one about a new port that must not leave two
  Basalts included. So did the start and stop of Basalt by command through the real window.
- Tests on Linux, Python 3.10 and 3.13: pass.
- Windows installer (WiX): pass. It builds the installer, installs it, runs the installed program's self-test,
  upgrades to a second build and uninstalls.
- Linux download: pass, and the packaged program passes its self-test.

The pull request was open and could be merged when this was written; the owner merged it afterwards (entry above).

Still not verified, by anyone or anything:

- Nothing was run by hand on a Windows PC with a real Basalt or Strata. The checks use the stand-ins.
- Nothing was run on a PC with two or more real graphics cards.
- Save, Start, Restart and Stop were not pressed against a real server.
- The 21 tests skipped on Windows: 15 need a systemd service, 2 a POSIX signal or process tree, 4 are about Linux
  things (a systemd unit's fields, file modes, the autostart folder).

### 2026-12-11: first Windows checks of pull request 3, and an install on one PC

**The checks** (GitHub Actions, at the commit "After the second review: ..."): the tests passed on Linux (Python 3.10
and 3.13) and failed on Windows (both): 2 failed, 214 passed, 25 skipped. Because the tests failed, the Windows
installer and the Linux download were not built in that run.

- Both failures were tests that still expected Linux on every system, not faults of the program: one expected a first
  run to start Basalt as a systemd service everywhere, one read a setting Basalt has on Linux only. Both now say what
  holds on each system. Found beside them and fixed: a saved start method that cannot be read fell back to "systemd
  service" on Windows too; it now falls back to the system's own (`config.migrate`).
- New on Windows in that run, and passed: Basalt started and stopped by command through the real window
  (`tests/test_window_basalt_command.py`), the narrow-window test, the settings-folder tests, the self-test.
- The 25 skipped on Windows: 21 in `tests/test_window_basalt.py` (the whole file was Linux only), and 4 that are about
  Linux things (a systemd unit's fields, file modes, the autostart folder twice). Of the 21, four need no systemd
  service and now run on every system: a start that fails, a new port that must not leave two Basalts, a config file
  that is gone, and Strata as the default. Fifteen need a systemd service and two a POSIX signal or process tree; each
  carries its reason. The four have not run on Windows yet; the next run of the checks shows it.

Checked on Linux: 241 tests pass, lint clean; the two fixed tests were also called with the system name set to
Windows and macOS by hand.

**The install.** After the owner said so, the branch (with the runbook commit after the pull request) was built with
`packaging/linux/build.sh` and installed on one Linux PC with the release folder's `install.sh`. Before that the
packaged program passed the self-test in all three modes on stand-ins. The program that was installed before is kept
as `app.before-settings-tab` beside `app`, the settings as `config.json.before-settings-tab`. To go back: "Roll back"
above, with those names. Basalt was not restarted for it.

### 2026-12-11: after the second review (branch `basalt-settings-tab`, not merged)

Committed on the branch on 2026-12-11 as one commit ("After the second review: ..."). Pushed the same day, after a
check of everything that left the PC (commit messages, author lines and every added line: no keys, names, addresses
or paths of the PC), and opened as [pull request 3](https://github.com/borexola/strata-launcher/pull/3) into `main`,
so that the Windows checks run. Not merged, not installed anywhere.

The pull request also carries the change of pull request 2 (the Setup tab follows the systemd service). That one was
merged into the branch of pull request 1 after pull request 1 had gone into `main`, so `main` did not have it. When
pull requests are stacked like that, look at what a merge goes into before pressing the button.

A second review of the commit below found one fault outside the code under review and nine in it. What changed:

- **Test runs no longer touch the real settings.** See Pitfalls, "Test runs that rewrote the real settings file".
  The test run has folders of its own, the self-test needs `STRATA_LAUNCHER_CONFIG_DIR`, a run from the source tree
  uses `.dev-settings/`. `tests/test_no_real_settings.py` proves it. The self-test no longer switches the real
  start-at-sign-in entry either (Pitfalls).
- **A Basalt value Basalt would refuse is not written.** Top-p, temperature, seed, answer room and 16 more have
  Basalt's own limits in the settings list. A name typed under **Other settings** that Basalt 0.7.3 does not have, or
  has in another part of the config, is refused with a sentence that says where it belongs.
- **Several models in one config.** A new value is written for the chosen model alone. Emptying a field removes that
  model's own value, not the one all models share. The Log says "for this model" or "for every model".
- **Card count not known** (no driver tool): what needs the count is not checked, and the Log says what was not.
- **Strata on several cards.** Strata's engine counts the cards in an order of its own, so its figures cannot be put
  on a card of the driver's numbering without guessing. The model is drawn on a card only when the settings name one
  card; otherwise the bars say that the model's share is not known. Before, card 0 was taken for the main card, which
  was wrong with roles such as `1=main,0=helper`. Basalt is not affected: it reports every card under its number.
- **The window.** At 640×520 the Performance page is no longer cut off (a drive's long name wraps). The boxes of
  **Other settings** have a frame. Cards of the same make carry their number under "Hardware now". A file Basalt would
  refuse lists its faults one on a line. "Model not loaded" no longer says it twice. The note above Basalt's settings
  says when a Save would re-lay a hand-made file or drop a name the file writes twice.
- **A Basalt start and stop test that also runs on Windows** (`tests/test_window_basalt_command.py`). It has run on
  Linux only so far.

- Checked on Linux, one graphics card: 241 tests pass (3 minutes, in a private network) and lint is clean. The whole
  suite was also run with a stand-in home that held a marker settings file and a marker start-at-sign-in entry: both
  were unchanged afterwards, byte for byte and by time stamp, and no file was added. The self-test passes with the
  stand-in Strata, the stand-in Basalt by command and the stand-in Basalt as a service, each ending with 0 helper
  programs running; without a settings folder it refuses. The launcher's verdict on 340 values of the 20 settings
  with limits was compared with Basalt 0.7.3's own config reader (used as a library; no server, no model): the same
  verdict on all 340, and the three lists of names are the same as Basalt's own. The width of every tab was measured
  at 640×520: Performance is as wide as the window (it was 141 points too wide); Setup and App are 7 and 3 points too
  wide, as before. New pictures of the changed parts were looked at by eye.
- Not checked: anything on Windows (the new start and stop test for Basalt has run on Linux only; the question
  whether Strata's own `strata.cmd` hands on words with a comma or an equals sign needs a Windows PC with Strata);
  a PC with two or more real cards; Save, Start, Restart and Stop against a real Basalt or Strata; values of the
  engine's own settings, which only the engine checks when it starts; the packaged program.
- Left as it is: Basalt stopped by command on Windows is ended at once (the Log says so). The lists of the servers'
  settings and names are made by hand for one version of each server.


### 2026-12-11: every setting of both servers, several graphics cards, Windows (branch `basalt-settings-tab`, not merged)

Committed on the branch on 2026-12-11 as one commit together with the first version below ("Settings tab: every
setting of Basalt and Strata ..."). Pushed with the entry above as pull request 3.

After a review of the first version of the tab. What changed:

- **Every setting.** Strata: all flags of `strata launch` (0.2.29) are settings, fields of the Setup tab or buttons;
  `--speed`, which Strata now refuses, is gone. Basalt: every setting in Basalt 0.7.3's guide has a field, and
  **Other settings** takes any other name. The common ones show first; **Show every setting** and **Find a setting**
  reach the rest. `tests/test_coverage.py` fails when a flag or setting of the lists in `tests/data/` has no place.
- **Several models in one Basalt config:** a chooser at the top of the tab; each model has its own settings.
- **Graphics cards.** The launcher checks Basalt's card rules before it writes the config, and Strata's card list and
  card roles before a start. The memory picture and "The model's parts" show each card's own figures under the card's
  number, for any number of cards and whichever card is the main one. With Strata on three or more cards, the cards
  after the main one say that Strata does not tell how the rest of the model is divided.
- **Put the file back as it was** undoes the launcher's last write to Basalt's config.
- **Windows.** A start through a `.cmd` file refuses words Windows would cut apart. Stopping a command-started Basalt
  says that Windows ends it at once. A first run off Linux starts Basalt by command, not as a systemd service.
  Settings Basalt has on Linux only are left out elsewhere.
- **Once-only switches** (new API key, measure again, move the models) go off again after a start that worked.
- **Tests cannot reach a real server** any more (see Pitfalls).
- Smaller: text in the Performance tiles is no longer cut off in a small window; "Stopped" names the server; the
  row for Strata's health checks is hidden while Basalt is chosen.

- Checked on Linux, one graphics card: 207 tests pass (2.5 minutes, run in a private network) and lint is clean. The
  self-test passes with the stand-in Strata, the stand-in Basalt by command and the stand-in Basalt as a service, each
  ending with 0 helper programs running. The window was opened read-only on a real Basalt 0.7.3 setup: all 140 settings
  listed, every value in the file shown as the file has it, nothing written, the server not touched. Pictures of the
  window with made-up readings of four cards (main card not card 0, one card unused) were looked at by eye.
- Not checked: anything on Windows (the Windows code paths are only tested on Linux by telling the functions "this is
  Windows"; a pull request's checks run the tests there). Anything with two or more real cards. Save, Restart, Start
  or Stop against a real Basalt or Strata. The packaged build.
- Not solved: on Windows, stopping a command-started Basalt still ends it at once (the window now says so). Save still
  rewrites Basalt's config with its own indentation.
- Test run time: closed test windows were never freed, and each next one opened slower. `tests/conftest.py` now frees
  them after every test; the whole run went from about seven minutes to about two and a half.
- Found, not fixed: with Basalt, the RAM bar's "the model, locked by the engine" and Basalt's own figure for the
  model's part in RAM are different measures. Strata's `--delete-preset` has no button.

### 2026-12-11: Basalt's settings on the Settings tab, first version

- New: with Basalt chosen, the Settings tab shows Basalt's settings, read from Basalt's config file; Save writes the
  changed ones back and keeps a copy of the old file. New files `basaltconf.py` and `basalt_options.json`; your
  `options.json` may add or hide Basalt settings with `basalt_settings` and `basalt_remove`.
- Start no longer leaves an old Basalt beside a new one after a port change (see Pitfalls).
- The launcher reads Basalt config files that hold `//` comments.
- The self-test changes Basalt's context size before Restart and checks that the stand-in came back with it.
- Checked: 172 tests and lint on Linux; self-test PASS with the stand-in Basalt by command and as a service; the tab
  opened read-only on a real Basalt 0.7.3 config showed every value and wrote nothing.
- Not checked: Save or Restart on a real Basalt; the packaged build; Windows.
- Found, not fixed: Basalt 0.7.3's `/v1/status` field `started` is not the start of the running process, so the
  Performance tab's "started ..." text is wrong with it.

### 2026-11-30: pull requests 1 and 2

- PR 1 (a Basalt command test that named no system) is in `main`.
- PR 2 (for a systemd service the Setup tab shows what the service starts) was merged into the branch
  `fix-basalt-start-text-windows`, not into `main`. `main` gets it with the next merge of a branch built on it.
