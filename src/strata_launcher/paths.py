"""Where the launcher keeps its own files. Nothing is ever written next to the program."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_ID, APP_NAME


def is_windows(platform: str | None = None) -> bool:
    return (platform or sys.platform).startswith("win")


def config_dir(env: dict | None = None, platform: str | None = None) -> Path:
    """The per-user settings folder.

    STRATA_LAUNCHER_CONFIG_DIR overrides it (used by the tests and by people who want a portable setup).
    Windows: %APPDATA%\\Strata Launcher.  Linux: $XDG_CONFIG_HOME/strata-launcher (normally ~/.config/strata-launcher).
    """
    env = os.environ if env is None else env
    if env.get("STRATA_LAUNCHER_CONFIG_DIR"):
        return Path(env["STRATA_LAUNCHER_CONFIG_DIR"])
    if is_windows(platform):
        base = env.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / APP_NAME
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or Path.home()) / ".config")
    return Path(base) / APP_ID


def state_dir(env: dict | None = None, platform: str | None = None) -> Path:
    """Where the launcher's own log goes. With STRATA_LAUNCHER_CONFIG_DIR set, it is a folder inside that one."""
    env = os.environ if env is None else env
    if env.get("STRATA_LAUNCHER_CONFIG_DIR"):
        return Path(env["STRATA_LAUNCHER_CONFIG_DIR"]) / "logs"
    if is_windows(platform):
        base = env.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME / "logs"
    base = env.get("XDG_STATE_HOME") or str(Path(env.get("HOME") or Path.home()) / ".local" / "state")
    return Path(base) / APP_ID


DEV_SETTINGS = ".dev-settings"


def source_checkout() -> Path | None:
    """The top folder of the source tree this program runs from, or None when it runs installed or packaged.
    A source tree has the package in src/ beside pyproject.toml; an installed copy sits in site-packages."""
    if getattr(sys, "frozen", False):
        return None
    root = Path(__file__).resolve().parent.parent.parent
    return root if (root / "pyproject.toml").is_file() and (root / "src" / Path(__file__).resolve().parent.name).is_dir() else None


def keep_development_runs_apart(own_settings: bool = False, env=None, checkout: Path | None = None) -> Path | None:
    """A run from a source tree keeps its settings in the tree's own .dev-settings folder, not in the person's real
    settings folder: trying out a change must not rewrite the settings of the launcher they use every day. (Closing
    the window alone saves its size.) `own_settings` (the --my-settings option) and STRATA_LAUNCHER_CONFIG_DIR both
    say which folder is wanted, and are followed. Returns the folder it chose, or None when it changed nothing."""
    env = os.environ if env is None else env
    checkout = source_checkout() if checkout is None else checkout
    if own_settings or env.get("STRATA_LAUNCHER_CONFIG_DIR") or not checkout:
        return None
    env["STRATA_LAUNCHER_CONFIG_DIR"] = str(checkout / DEV_SETTINGS)
    return checkout / DEV_SETTINGS


def config_file(env: dict | None = None, platform: str | None = None) -> Path:
    return config_dir(env, platform) / "config.json"


def user_options_file(env: dict | None = None, platform: str | None = None) -> Path:
    return config_dir(env, platform) / "options.json"


def log_file(env: dict | None = None, platform: str | None = None) -> Path:
    return state_dir(env, platform) / "launcher.log"


def asset(name: str) -> Path:
    return Path(__file__).resolve().parent / "assets" / name


def default_options_file() -> Path:
    return Path(__file__).resolve().parent / "default_options.json"


def short(path) -> str:
    """A path for showing: the person's home folder is written as ~ (shorter, and it keeps their name out of pictures)."""
    text = str(path)
    home = str(Path.home())
    if home and home not in ("/", "\\") and (text == home or text.startswith(home + os.sep)):
        return "~" + text[len(home):]
    return text
