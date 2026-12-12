"""No test, self-test or run from the source tree writes the real settings folder of the person at the keyboard.

Until 2026-12-11 a full test run did: the windows of a few tests were closed after their test had ended and its own
settings folder had been taken away again, and a closing window saves its size into the settings file it then finds.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REAL_HOME, ROOT, SANDBOX

from strata_launcher import paths

MARK = '{"version": 2, "server": "basalt", "window": {"width": 111, "height": 222}, "mine": "do not touch"}\n'


def inside(path, folder) -> bool:
    return Path(folder).resolve() in (Path(path).resolve(), *Path(path).resolve().parents)


def a_home_with_settings(tmp_path) -> tuple[dict, Path]:
    """A stand-in for somebody's real home folder with a launcher settings file in it, and the environment of a
    program started by that person: nothing in it names another settings folder."""
    home = tmp_path / "somebody"
    env = {k: v for k, v in os.environ.items() if k not in ("STRATA_LAUNCHER_CONFIG_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")}
    env.update(HOME=str(home), APPDATA=str(home / "AppData" / "Roaming"), LOCALAPPDATA=str(home / "AppData" / "Local"),
               PYTHONPATH=str(ROOT / "src"), QT_QPA_PLATFORM="offscreen")
    settings = paths.config_file(env)
    assert inside(settings, home)
    settings.parent.mkdir(parents=True)
    settings.write_text(MARK, encoding="utf-8")
    return env, settings


def untouched(settings: Path) -> bool:
    return settings.read_text(encoding="utf-8") == MARK and [p.name for p in settings.parent.iterdir()] == ["config.json"]


def test_the_test_run_has_folders_of_its_own(monkeypatch):
    """What a test finds once its own settings folder is taken away again: the run's scratch folders, never the real ones."""
    assert SANDBOX != REAL_HOME and not inside(REAL_HOME, SANDBOX)
    monkeypatch.delenv("STRATA_LAUNCHER_CONFIG_DIR", raising=False)
    assert inside(paths.config_file(), SANDBOX) and inside(paths.log_file(), SANDBOX)
    if os.name != "nt":
        for name in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME"):
            monkeypatch.delenv(name, raising=False)
        assert Path.home() != REAL_HOME and inside(Path.home(), SANDBOX)
        assert inside(paths.config_file(), SANDBOX) and inside(paths.log_file(), SANDBOX)


def test_a_test_run_leaves_the_real_settings_file_alone(tmp_path):
    """The proof by doing it: the two tests that used to rewrite the file, run the way a person runs them."""
    env, settings = a_home_with_settings(tmp_path)
    p = subprocess.run([sys.executable, "-m", "pytest", "tests/test_window.py", "-q", "-p", "no:cacheprovider",
                        "-k", "first_run_without_strata_opens_on_setup or first_setup_picks_a_model_that_is_there"],
                       cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    assert p.returncode == 0 and "2 passed" in p.stdout, p.stdout + p.stderr
    assert untouched(settings)


def test_the_self_test_does_not_run_on_a_settings_folder_nobody_named(tmp_path):
    env, settings = a_home_with_settings(tmp_path)
    before = (ROOT / paths.DEV_SETTINGS).exists()
    p = subprocess.run([sys.executable, "-m", "strata_launcher", "--selftest"], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode == 2 and "REFUSED" in p.stdout and "STRATA_LAUNCHER_CONFIG_DIR" in p.stdout, p.stdout + p.stderr
    assert untouched(settings) and (ROOT / paths.DEV_SETTINGS).exists() == before


def test_a_run_from_the_source_tree_keeps_its_settings_in_the_tree(tmp_path):
    env, settings = a_home_with_settings(tmp_path)
    dev = ROOT / paths.DEV_SETTINGS
    before = dev.exists()
    run = lambda *a: subprocess.run([sys.executable, "-m", "strata_launcher", *a], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    p = run("--print")                                       # the settings it reads are the tree's own: none yet, so no Basalt
    assert "run from the source tree" in p.stderr and str(dev) in p.stderr and "--my-settings" in p.stderr, p.stdout + p.stderr
    assert "basalt" not in (p.stdout + p.stderr).lower().replace(str(dev).lower(), "")
    assert untouched(settings) and dev.exists() == before    # reading makes no folder
    mine = run("--print", "--my-settings")                   # asked for: the person's own settings (here: set to Basalt, not set up)
    assert "run from the source tree" not in mine.stderr and "basalt" in (mine.stdout + mine.stderr).lower()
    assert untouched(settings)


def test_which_folder_a_run_from_the_source_tree_uses(tmp_path):
    tree = tmp_path / "tree"
    env: dict = {}
    assert paths.keep_development_runs_apart(env=env, checkout=tree) == tree / ".dev-settings"
    assert env == {"STRATA_LAUNCHER_CONFIG_DIR": str(tree / ".dev-settings")} and paths.config_dir(env) == tree / ".dev-settings"
    named = {"STRATA_LAUNCHER_CONFIG_DIR": "elsewhere"}
    assert paths.keep_development_runs_apart(env=named, checkout=tree) is None and named == {"STRATA_LAUNCHER_CONFIG_DIR": "elsewhere"}
    asked: dict = {}
    assert paths.keep_development_runs_apart(own_settings=True, env=asked, checkout=tree) is None and asked == {}
    assert paths.source_checkout() in (None, ROOT)           # None for an installed copy, which always uses the real folder


@pytest.mark.skipif(os.name == "nt", reason="reads the autostart folder of Linux")
def test_the_start_at_sign_in_entry_of_a_test_is_not_the_real_one():
    from strata_launcher import autostart
    assert inside(autostart.LinuxAutostart().path, SANDBOX)
