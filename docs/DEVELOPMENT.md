# Working on Strata Launcher

Strata Launcher is a desktop window for two local AI servers, Strata and Basalt. It looks after one at a time, and
both halves are tested the same way: against stand-ins, never against a real server.

```bash
git clone https://github.com/borexola/strata-launcher.git
cd strata-launcher
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m strata_launcher                          # run from source
ruff check . && pytest                             # lint and tests
```

**Your real settings are left alone.** A run from the source tree keeps its settings in `.dev-settings/` in the tree
(not in git) and says so when it starts; `python -m strata_launcher --my-settings` uses your real settings folder
instead. The tests give the whole run folders of its own (settings, state, start at sign-in, home) before anything of
the launcher loads, and the self-test refuses to run unless `STRATA_LAUNCHER_CONFIG_DIR` names a folder. The reason: a
window that closes saves its settings file, so any window a test or a try-out opens would rewrite yours.
`tests/test_no_real_settings.py` proves all three. The self-test's "open when I sign in" step works on an entry of
its own (`autostart.for_selftest`), not on yours. The installed program is not changed by any of this.

On a computer where Strata or Basalt runs, run the tests where they cannot reach it. On Linux a private network does
that (no admin rights needed); the tests also refuse by themselves to connect to any port they did not open:

```bash
unshare -rn sh -c "ip link set lo up; QT_QPA_PLATFORM=offscreen pytest -q"
```

Nothing in the tests needs Strata, Basalt, a model or a graphics card. They use the stand-in in
[`tools/fake_strata`](../tools/fake_strata): a `strata` command that answers like Strata, a small server that pretends
to answer requests, and a stand-in `nvidia-smi`. For Basalt, [`tools/fake_basalt`](../tools/fake_basalt) has a
`basalt` program that serves like Basalt, and a stand-in `systemctl --user`. The tests point the launcher at that
one with `STRATA_LAUNCHER_SYSTEMCTL`, so they never ask the real systemd.

`tests/test_tray.py` exercises the real menu actions, close/minimize/restore events, hidden polling, status colours,
and quitting without stopping a server, against both stand-ins. It simulates tray availability for headless CI.
For a native desktop smoke check, run `python tools/tray_smoke.py NEW_OUTPUT_FOLDER`. It clicks the Qt menu,
checks the double-click activation handler, saves window/menu screenshots, and counts leftover helper processes.
On Linux use `QT_QPA_PLATFORM=xcb` for this scripted menu check: Wayland requires a real user-input serial to open a
popup, while its desktop tray normally renders the exported menu itself. The smoke test requires a real tray host.

| Path | What it is |
| --- | --- |
| `src/strata_launcher/command.py` | Builds the `strata launch` command from the settings. |
| `src/strata_launcher/options.py`, `default_options.json` | The settings list and how your file is laid over it. |
| `src/strata_launcher/config.py` | Your saved choices, and bringing older files up to date. |
| `src/strata_launcher/strata.py` | Finding the `strata` command and reading what it prints. |
| `src/strata_launcher/basalt.py` | Basalt: finding it, its config and systemd unit, its commands, and its answers in Strata's shape. |
| `src/strata_launcher/basaltconf.py`, `basalt_options.json` | Basalt's settings list, and reading and writing Basalt's config file. |
| `src/strata_launcher/serverctl.py` | Which server holds the port, and starting and stopping Basalt. |
| `src/strata_launcher/enginelog.py`, `metrics.py` | Reading the engine log and the server's figures. |
| `src/strata_launcher/sampler.py`, `proc.py` | The once-a-second readings and every program the launcher starts. |
| `src/strata_launcher/autostart.py`, `updates.py` | Opening at sign-in, and the update check. |
| `src/strata_launcher/ui/` | The window (Qt, through PySide6). |
| `packaging/` | The PyInstaller recipe, the WiX installer and its test, the Linux download. |

**Try it without a real server:**

```bash
python tools/make_demo_config.py /tmp/demo-settings                    # the stand-in Strata
STRATA_LAUNCHER_CONFIG_DIR=/tmp/demo-settings python -m strata_launcher
```

```bash
python tools/make_demo_config.py /tmp/demo-basalt --server basalt      # the stand-in Basalt, started by a command
STRATA_LAUNCHER_CONFIG_DIR=/tmp/demo-basalt python -m strata_launcher
```

**The self-test** opens the real window, presses its real buttons (Save, Start three times, every tab, Stop twice, the
sign-in switch) and counts threads and programs before and after. It only runs against the stand-in, and only with a
settings folder of its own (`STRATA_LAUNCHER_CONFIG_DIR`); without one it ends at once and says why:

```bash
STRATA_LAUNCHER_CONFIG_DIR=/tmp/demo-settings python -m strata_launcher --selftest
```

With Basalt chosen it also changes Basalt's context size on the Settings tab and presses Restart, which must write the
stand-in's config file and bring Basalt back with the new size. It refuses unless the Basalt (and, for a service, the `systemctl`) is the
stand-in. For a service, `make_demo_config.py` prints the two variables to set:

```bash
python tools/make_demo_config.py /tmp/demo-basalt --server basalt --how command
STRATA_LAUNCHER_CONFIG_DIR=/tmp/demo-basalt python -m strata_launcher --selftest
```

**Why the readings are built the way they are.** An earlier private version of this tool polled from a window timer.
The poll queued itself again and started hundreds of helper programs until the PC froze. So here one background thread
takes every reading on its own one-second clock, a reading starts no program, the graphics cards come from one
`nvidia-smi` that keeps running, the same kind of command never runs twice at once, and every program the launcher
starts is counted. The self-test fails if any of that stops being true.

**Build the downloads:**

```powershell
packaging\windows\build.ps1                                   # out\StrataLauncher-<version>-x64.msi (needs Python and the .NET SDK)
packaging\windows\test-installer.ps1 -Msi out\StrataLauncher-<version>-x64.msi
```

```bash
pip install . pyinstaller && packaging/linux/build.sh         # out/strata-launcher-<version>-linux-x86_64.tar.gz
```

**The README's pictures:** `QT_QPA_PLATFORM=offscreen python tools/make_screenshots.py docs/screenshots --theme dark --tabs settings,performance,log --max-height 1130`

**CI** (GitHub Actions): lint and tests on Linux and Windows, then the Windows installer is built with WiX, installed,
self-tested, upgraded and uninstalled, and the Linux download is built and self-tested.

**A release:** set the version in `src/strata_launcher/__init__.py`, commit, and push a tag `v<that version>`. The
release workflow tests, builds both downloads and publishes them with their checksums.

## Every setting of both servers

Two tests keep the settings lists complete. `tests/test_coverage.py` compares them with lists taken from the servers
themselves, kept in `tests/data/`:

- `strata-<version>-launch-flags.txt`: every flag of `strata launch`, from Strata's own launch parser. Each must be a
  setting, a field of the Setup tab, something a button does, or be named in the test with the reason it is left out.
- `basalt-<version>-settings.txt`: every name in Basalt's guide and its config parser, with the part of the config it
  belongs to, and every engine flag (`bin/basalt --list-flags`). Each must have a field in the right part, be reachable
  through **Other settings**, or be named in the test as command-line only.

For a newer Strata or Basalt: write the new list beside the old one, point the test at it, run it, and add what it
names to `default_options.json` or `basalt_options.json`. Read the server's own source or guide for where a name
belongs and what it accepts; do not guess. These lists are made by hand: nothing here notices a newer server by
itself.

**What Basalt would refuse is not written.** Basalt reads its config only when it starts, so a wrong value stops it
from coming back. Three checks run before the file is written (`basaltconf.save`):

- Card settings, by the rules of Basalt's guide (`card_problems`). When the launcher cannot count the cards, what
  needs the count is not checked, and the Log says so (`card_unknowns`).
- Values with a limit: `least`, `most`, `above`, `whole`, `words` in `basalt_options.json`. They are Basalt's own
  (`serve/config.py`: `SAMPLING_KEYS`, `answer_room`, `cost_rate`). Settings of the engine itself have no limit in the
  list; only the engine checks those, when it starts.
- Names typed under **Other settings**, against `names` in `basalt_options.json` (the same three lists as in
  `tests/data/`, and the test compares them): a server option only for the whole server, a model option or engine flag
  only for the models, anything else refused. A name the file already held is left alone.

On a PC that has Basalt, the launcher's verdicts can be compared with Basalt's own config reader, used as a library
(no server, no model, no card): build the parser with `serve.config.build_parser()`, write a value with
`basaltconf.save`, and give the file to `serve.config.load_config_file` and `parse_settings`. Run it with a Python
that has Basalt's requirements and with `-B`, so nothing is written into Basalt's folder.

## Windows and several graphics cards

- Strata's command on Windows is a `.cmd` file, which Windows runs through `cmd.exe`. `proc.batch_problem` refuses a
  command with a word `cmd.exe` would read as its own language (`&`, `|`, `<`, `>`, `^` outside quotes; `%` and quote marks anywhere) and says so.
- Windows has no polite stop signal for a program without a window. Stopping a Basalt the launcher started by command
  ends it at once there, and the Log tab says so.
- `tests/test_window_settings.py` starts no server and runs on Windows too. `tests/test_window_basalt.py` starts the
  stand-in Basalt and is Linux only.
- The memory picture takes each card's figures from the server under the card's own number (`metrics.memory_picture`).
  Basalt gives them that way. Strata does not: its engine counts the cards in an order Strata's server sets (helpers
  first, the main card last; without roles the faster card last) and reports "its first card", not a card of the
  driver's numbering. So with Strata on a PC with several cards the model is drawn on a card only when the launcher's
  settings name one card; otherwise the bars say that the model's share is not known. Strata's server does know the
  order (in Strata 0.2.29's source, `GET /v1/telemetry` gives each stage a `device_index`; read, never called); using
  that needs a PC with two cards to check.
  The tests feed the picture two, three and four cards. No test here has ever run on a PC with more than one real card.

