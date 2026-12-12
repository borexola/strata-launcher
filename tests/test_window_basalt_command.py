"""Basalt started and stopped by the launcher itself (by command, not as a systemd service), through the real window.
This file runs on every system, Windows too: there the stand-in Basalt is a command file (tools/fake_basalt/bin/basalt.cmd),
as Strata's command is, and a stop ends the program at once. Only stand-ins run here."""
import json
import os
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication  # noqa: E402

from strata_launcher import serverctl  # noqa: E402


def pump(check, seconds=20.0):
    end = time.time() + seconds
    while time.time() < end:
        QCoreApplication.processEvents()
        if check():
            return True
        time.sleep(0.02)
    return False


def said(win, text, kind=None):
    return any(text in t and (kind is None or k == kind) for k, t in win.records)


def test_basalt_by_command_starts_shows_its_figures_and_stops(basalt_env):
    basalt_env["cfg_dir"].mkdir(parents=True, exist_ok=True)
    cfg = {"version": 2, "server": "basalt", "strata_command": basalt_env["strata"], "source": {"kind": "model", "model": "demo-q4"},
           "basalt": {"folder": basalt_env["folder"], "config": basalt_env["config"], "key_file": basalt_env["key_file"], "log": basalt_env["log"],
                      "how": "command", "unit": "", "command": ""},
           "values": {"port": basalt_env["port"]}, "check_updates": False, "check_strata_updates": False, "nvidia_smi": "off", "own_scope": False}
    (basalt_env["cfg_dir"] / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    from strata_launcher.ui import app as ui_app
    _app, win = ui_app.create(["test"], single=False)
    win.show()
    try:
        win.btn_start.click()
        ready = lambda: win.busy is None and win.sample.get("health") and not win.sample["health"].get("loading")
        assert pump(ready, 60), [t for _k, t in win.records][-10:]
        assert serverctl.basalt_processes(basalt_env["port"])                                # the stand-in runs, and the launcher finds it
        assert pump(lambda: win.status_title.text() in ("Running", "Reading the prompt…", "Answering…"), 10), win.status_title.text()
        assert win.server_badge.text() == "Basalt"
        win.btn_stop.click()
        assert pump(lambda: win.busy is None and not win.sample.get("health"), 60), [t for _k, t in win.records][-10:]
        assert said(win, "Basalt is stopped"), [t for _k, t in win.records][-10:]
        assert not serverctl.basalt_processes(basalt_env["port"])                            # nothing of it is left behind
        if os.name == "nt":
            assert said(win, "Basalt is ended at once")                                      # Windows has no polite stop; the Log says so
        assert pump(lambda: win.status_title.text() == "Stopped", 10)
    finally:
        win.close()
        pump(lambda: False, 0.2)
