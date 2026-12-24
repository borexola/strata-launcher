# Strata Launcher

[![CI](https://github.com/borexola/strata-launcher/actions/workflows/ci.yml/badge.svg)](https://github.com/borexola/strata-launcher/actions/workflows/ci.yml)

A small desktop window for two local AI servers: [Strata](https://github.com/Niko1221/Strata) and
[Basalt](https://github.com/jesdga95/basalt). It looks after the one you use: it helps you choose a model and its
settings, starts and stops the server, and shows what the server is doing. For Windows and Linux.

**Unofficial.** It is not made or endorsed by the Strata project or the Basalt project, and it contains neither
server. It runs the Strata or the Basalt you installed yourself. It looks after one server at a time: Strata until
you choose Basalt on the Setup tab.

![Settings](docs/screenshots/settings.png)

![Performance](docs/screenshots/performance.png)

![Log](docs/screenshots/log.png)

The pictures show the window with Strata chosen, fed by a stand-in for the real server. Every name and number in
them is made up. With Basalt chosen, the same tabs show Basalt's settings, figures and messages.

## What it does

For Strata and for Basalt alike:

- **Settings** with **Save**, **Start** and **Stop**. Every setting the server has is there, each explained in a
  sentence: for Strata every flag of `strata launch`, for Basalt every setting of its guide, kept in Basalt's own
  config file. The ones most people change show first; **Show every setting** shows the rest, and **Find a setting**
  finds one by a word or by the server's own name for it.
- **Performance**, once a second: what the model is doing and how fast, each answer's speed, where the memory goes.
- **Log**: the server's messages in plain words and in colour. API keys are never shown.
- **Setup**: which server the window looks after, where it is, what it starts, and the exact command Start runs.
- **App**: open at sign-in (off by default), update check, light or dark colours.
- **System tray:** green while serving, blue while stopped or loading. Right-click for **Start**, **Stop**,
  **Open launcher** and **Quit launcher**. Double-click opens the window maximized.
  Minimize and Close hide it in the tray; status readings continue. **Quit launcher** exits the launcher and leaves
  the server running. Without a system tray, Minimize and Close keep their normal window behavior.
- The window always says which of the two servers answers on the port, and never starts one while the other holds it.

For one of them only:

- **Strata:** it asks you before a start that would download a model. It looks once a day for a newer Strata and
  can run Strata's own updater for you, after you say yes.
- **Basalt:** it starts Basalt as a systemd service (Linux only) or with a command (Windows and Linux). What Basalt
  is known to refuse (graphics-card settings that do not fit together, a number outside Basalt's limits, a setting
  name it does not have) is not written into its config file. Basalt is not updated from here.

## Install

You need one of the two servers first. The launcher installs neither.

- **Strata:** Strata's Terminal (the `strata` command):
  [how to install Strata](https://github.com/Niko1221/Strata/blob/main/docs/INSTALL.md#the-terminal).
- **Basalt:** see [Basalt's project page](https://github.com/jesdga95/basalt).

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

## First start with Strata

The launcher opens with Strata chosen and looks for `strata` by itself. If it does not find it, it asks
**Where is Strata?** Choose the folder where Strata's Terminal is installed (the one with a `bin` folder that holds
`strata`). If you use Basalt and not Strata, press **Later** and go on with the next section.

On the **Setup** tab pick what to start: a model Strata has set up, model files you already have, or a preset saved
in Strata. Then change what you want on **Settings** and press **Start**.

A setting left on **Strata's default** adds no flag, so Strata decides.

## First start with Basalt

The launcher looks after a Basalt server in the same way. Strata is chosen until you switch, and nothing changes
until you do.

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
your PC is sent. Both daily checks can be switched off on the App tab.

Updating or removing the launcher changes nothing of Strata, Basalt or their models. A Strata server that runs, and a
Basalt that runs as a service, keep running.

## Where your files are

| What | Windows | Linux |
| --- | --- | --- |
| Your settings | `%APPDATA%\Strata Launcher` | `~/.config/strata-launcher` |
| The launcher's log | `%LOCALAPPDATA%\Strata Launcher\logs` | `~/.local/state/strata-launcher` |
| The program | `%LOCALAPPDATA%\Programs\Strata Launcher` | `~/.local/share/strata-launcher` |

## Make it yours

With Strata chosen, **Extra flags** on the Setup tab are added to every start. With Basalt chosen, **Other settings**
on the Settings tab takes any other setting Basalt has. The lists of settings themselves are data, one for each
server: you can add, change or hide settings in your own `options.json`. See [docs/CUSTOMIZE.md](docs/CUSTOMIZE.md).

## Limits

- On Windows it was tested end to end against a stand-in for Strata, not with a real Strata.
- Updating Strata was tested against the stand-in. With a real Strata only the check was tried, not an update.
- Graphics cards are read with NVIDIA's `nvidia-smi`. Without it the window shows the one card Strata reports, and
  only while Strata runs.
- The plain sentences in the Log follow the wording of Strata engine 0.1.x. Other lines still show under
  **Engine details**.
- **Stop** runs `strata launch --stop` (for Basalt: see above). One launcher per person and settings folder.
  Some Linux tray hosts open the menu on a click instead of forwarding double-clicks; **Open launcher** also maximizes.
- Basalt was tested end to end against a stand-in on Linux. With the real Basalt only reading its status and its
  files was tried, not Save, Start or Stop.
- On Windows, Basalt started and stopped by a command was tested against the stand-in, by this project's automatic
  checks only. Nobody has tried it by hand on a Windows PC, and not with a real Basalt.
- Several graphics cards were only simulated. Nothing was run on a PC with two or more real cards.

## More

- [Working on the code, tests and builds](docs/DEVELOPMENT.md)
- License: MIT. See [LICENSE](LICENSE).
- [Strata](https://github.com/Niko1221/Strata) is by Niko1221 and the Strata contributors (MIT).
  [Basalt](https://github.com/jesdga95/basalt) is by jesdga95 and the Basalt contributors (MIT). This project ships
  neither server and none of their artwork. Of their code it holds only lists of the names of their settings, so the
  window can show and check them. The window uses Qt through PySide6 (LGPL v3) and psutil (BSD).
