# Strata Launcher

[![CI](https://github.com/borexola/strata-launcher/actions/workflows/ci.yml/badge.svg)](https://github.com/borexola/strata-launcher/actions/workflows/ci.yml)

A small desktop window for [Strata](https://github.com/Niko1221/Strata), the local AI server. Point it at your
Strata folder. It helps you choose a model and its settings, starts and stops the server, and shows what the server
is doing. For Windows and Linux.

**Unofficial.** It is not made or endorsed by the Strata project, and it does not contain Strata. It runs the
`strata` command of the Strata you installed yourself.

![Settings](docs/screenshots/settings.png)

![Performance](docs/screenshots/performance.png)

![Log](docs/screenshots/log.png)

The pictures use a stand-in for Strata. Every name and number in them is made up.

## What it does

- **Settings** with **Save**, **Start** and **Stop**. Each setting is one `strata launch` flag, explained in a sentence.
  Every setting `strata launch` has is there. The ones most people change show first; **Show every setting** shows
  the rest, and **Find a setting** finds one by a word or by Strata's own flag.
- **Performance**, once a second: what the model is doing and how fast, each answer's speed, where the memory goes.
- **Log**: Strata's messages in plain words and in colour. API keys are never shown.
- **Setup**: where Strata is, which model or saved preset to start, and the exact command Start runs.
- **App**: open at sign-in (off by default), update check, light or dark colours.
- **Strata updates**: it looks once a day for a newer Strata and can run Strata's own updater for you.
- It asks you before a start that would download a model, and before any update.
- **Basalt** instead of Strata, if you choose it: the window then starts, stops and watches Basalt. See below.

## Install

You need Strata's Terminal first (the `strata` command):
[how to install Strata](https://github.com/Niko1221/Strata/blob/main/docs/INSTALL.md#the-terminal).

**Windows:** download `StrataLauncher-…-x64.msi` from the [latest release](../../releases/latest) and double-click
it. It installs for you only and needs no administrator rights. The installer is not signed, so Windows may ask:
choose **More info**, then **Run anyway**.

**Linux:** download `strata-launcher-…-linux-x86_64.tar.gz` from the [latest release](../../releases/latest), then:

```bash
tar -xzf strata-launcher-*-linux-x86_64.tar.gz
```

```bash
./strata-launcher-*-linux-x86_64/install.sh
```

No `sudo` and no Python needed. Open **Strata Launcher** from your app menu.

**Linux from source** (needs Python 3.10 or newer):

```bash
git clone https://github.com/borexola/strata-launcher.git
```

```bash
./strata-launcher/install.sh
```

## First start

The launcher looks for `strata` by itself. If it does not find it, it asks **Where is Strata?** Choose the folder
where Strata's Terminal is installed (the one with a `bin` folder that holds `strata`).

On the **Setup** tab pick what to start: a model Strata has set up, model files you already have, or a preset saved
in Strata. Then change what you want on **Settings** and press **Start**.

A setting left on **Strata's default** adds no flag, so Strata decides.

## Basalt instead of Strata

The launcher can look after a Basalt server instead. Strata stays the default; nothing changes until you switch.

1. On the **Setup** tab, under **Server**, choose **Basalt**. The choice is saved at once.
2. Choose how Basalt is started:
   - **As a systemd user service** (Linux): type its name, for example `basalt.service`. The launcher reads the
     service's own file and shows the folder, config file, API-key file and log it starts Basalt with. The service
     decides these, so they cannot be typed over here: to change them, change the service. The launcher reads the
     service again when it opens, when the Setup tab is shown and at Start, so a service that was pointed at
     another config file is followed, and the Log tab says what changed. If the service cannot be read, the saved
     paths stay and the Setup tab says they are not confirmed.
   - **With a command the launcher runs**: choose Basalt's program folder (the one with `bin/basalt`), its config
     file and its API-key file. The launcher runs `bin/basalt serve --config … --api-key-file …`, or the command
     line you type yourself.
3. Press **Save**, then **Start**. Start waits until Basalt has loaded its model and shows how far it is.

**Start**, **Restart** and **Stop** then act on Basalt: `systemctl --user start|restart|stop` for a service; for a
command, Stop ends the Basalt program that serves on the port. Basalt's port comes from its config file. A service
that already runs is restarted by Start, and a Basalt that still serves on an old port is stopped first, so a start
never leaves two Basalts running. Its figures fill the Performance tab, and its messages the Log tab. The launcher reads Basalt's API key from the key
file for that, and for **Copy API key**; the key is never shown or written to a log.

The window always says which server answers on the port. When it is not the one the launcher is set to, Start and
Stop leave it alone and say so: Strata is not started while Basalt holds the port, and Basalt not while Strata does.
To switch, stop the one that runs, choose the other under **Server**, and press Start.

### Basalt's settings

While Basalt is chosen, the **Settings** tab shows Basalt's settings: the model file and its name, context size,
requests at the same time, pictures, memory, parked conversations, thinking, sleep, graphics cards, access and port
first, and with **Show every setting** every setting in Basalt's guide. **Find a setting** finds one by a word or by
Basalt's own name for it. A setting that has no field of its own (an engine flag for diagnosis, say) goes into
**Other settings** as `name = value`.
Basalt keeps its settings in its config file, so that file is where they live:

- The tab shows what the file says. A file changed in an editor is followed by itself; **Read the file again** drops
  changes you have not saved.
- **Save** writes only the settings you changed into the file. Everything else in the file stays as it is. A copy
  of the file as it was is kept beside it (`NAME.before-launcher-DATE-TIME`, the newest five). A setting put on
  **Basalt's default** is taken out of the file, so Basalt decides.
- Basalt reads the file when it starts. **Restart with these settings** saves and restarts in one press. After a
  Save alone, the tab says that Basalt still runs with the settings it started with.
- A value the file cannot hold stops the Save and the start, and the Log tab says which. A file with `//` comments
  is shown but never rewritten, because a rewrite would lose the comments.
- **Graphics cards:** Basalt refuses to start with card settings that do not fit together (two cards and no word on
  what they do together, a share for one card, a card number the PC does not have). The launcher knows these rules,
  says which one is broken and does not save such a change.
- **Put the file back as it was** undoes the launcher's last write, for when Basalt does not start with it.
- A config that names several models: choose the model at the top of the tab; each has its own settings.
- An API key is never put into the config file from here and never shown; Basalt takes it from its key file.

Which settings the tab shows is a list you can change: see [docs/CUSTOMIZE.md](docs/CUSTOMIZE.md).
The launcher does not contain Basalt; it runs the Basalt you installed.

## Update and uninstall

- **Update Strata itself:** on the Setup tab, **Check for Strata updates** asks Strata's own updater
  (`strata update --check`). If there is a newer engine, **Update Strata…** runs `strata update` after you say yes.
  Strata downloads from its own signed feed and keeps the old version if the new one fails its test start. A loaded
  model is only stopped if you agree, and Strata starts it again afterwards.
- **Update the launcher, Windows:** the App tab shows **Download and install** when there is a new version. Your settings stay.
- **Update the launcher, Linux:** download the new version and run its `install.sh` again.
- **Uninstall, Windows:** Settings → Apps → Strata Launcher → Uninstall.
- **Uninstall, Linux:** `./uninstall.sh` (add `--settings` to remove your settings too).

The launcher's own update check is one request to GitHub for this project's latest release. Nothing about you or
your PC is sent. Both daily checks can be switched off on the App tab. Strata, its models and a running server are never touched.

## Where your files are

| What | Windows | Linux |
| --- | --- | --- |
| Your settings | `%APPDATA%\Strata Launcher` | `~/.config/strata-launcher` |
| The launcher's log | `%LOCALAPPDATA%\Strata Launcher\logs` | `~/.local/state/strata-launcher` |
| The program | `%LOCALAPPDATA%\Programs\Strata Launcher` | `~/.local/share/strata-launcher` |

## Make it yours

**Extra flags** on the Setup tab are added to every start. The list of settings itself is data: you can add, change
or hide settings in your own `options.json`. See [docs/CUSTOMIZE.md](docs/CUSTOMIZE.md).

## Limits

- On Windows it was tested end to end against a stand-in for Strata, not with a real Strata.
- Updating Strata was tested against the stand-in. With a real Strata only the check was tried, not an update.
- Graphics cards are read with NVIDIA's `nvidia-smi`. Without it the window shows the one card Strata reports, and
  only while Strata runs.
- The plain sentences in the Log follow the wording of Strata engine 0.1.x. Other lines still show under
  **Engine details**.
- **Stop** runs `strata launch --stop` (for Basalt: see above). One window per person. No tray icon.
- Basalt was tested end to end against a stand-in on Linux. With the real Basalt only reading its status and its
  files was tried, not Start or Stop. A Basalt started by a command was not tried on Windows.

## More

- [Working on the code, tests and builds](docs/DEVELOPMENT.md)
- License: MIT. See [LICENSE](LICENSE).
- [Strata](https://github.com/Niko1221/Strata) is by Niko1221 and the Strata contributors (MIT). This project ships
  none of Strata's code or artwork. The window uses Qt through PySide6 (LGPL v3) and psutil (BSD).
