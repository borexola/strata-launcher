"""The real window with Basalt chosen, and with Basalt and Strata taking turns on one port. Only stand-ins run here:
the stand-in Basalt (tools/fake_basalt), started by the stand-in systemctl or by the launcher itself, and the
stand-in Strata."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytestmark = pytest.mark.skipif(os.name == "nt", reason="Basalt and its systemd service are tested on Linux")

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from strata_launcher import basalt, config, serverctl  # noqa: E402
from strata_launcher.sampler import http_json  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FAKE_STRATA = ROOT / "tools" / "fake_strata" / "fake_strata.py"


def write_config(env, server="basalt", how="systemd", **basalt_fields):
    env["cfg_dir"].mkdir(parents=True, exist_ok=True)
    b = {"folder": "", "config": env["config"], "key_file": env["key_file"], "log": env["log"], "how": how,
         "unit": env["unit"] if how == "systemd" else "", "command": ""}
    if how == "command":
        b["folder"] = env["folder"]
    b.update(basalt_fields)
    cfg = {"version": 2, "server": server, "basalt": b, "strata_command": env["strata"], "source": {"kind": "model", "model": "demo-q4"},
           "values": {"port": env["port"], "context": "32k", "parallel": "2"}, "check_updates": False, "check_strata_updates": False,
           "nvidia_smi": "off", "own_scope": False}
    (env["cfg_dir"] / "config.json").write_text(json.dumps(cfg), encoding="utf-8")


def pump(check, seconds=20.0):
    end = time.time() + seconds
    while time.time() < end:
        QCoreApplication.processEvents()
        if check():
            return True
        time.sleep(0.02)
    return False


def open_window():
    from strata_launcher.ui import app as ui_app
    _app, win = ui_app.create(["test"], single=False)
    win.show()
    return win


def close(win):
    win.close()
    pump(lambda: False, 0.2)


def said(win, text, kind=None):
    return any(text in t and (kind is None or k == kind) for k, t in win.records)


def ready(win):
    return win.busy is None and win.sample.get("health") and not win.sample["health"].get("loading")


def unit_state():
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "fake_basalt" / "fake_systemctl.py"), "--user", "is-active", "stand-in-basalt.service"],
                         capture_output=True, text=True).stdout
    return out.strip()


def test_basalt_as_a_systemd_service_start_restart_stop(basalt_env):
    write_config(basalt_env)
    win = open_window()
    try:
        assert win.server_buttons["basalt"].isChecked() and not win.basalt_box.isHidden() and not win.unit_row.isHidden()
        assert win.card_source.isHidden() and win.btn_plan.isHidden() and not win.settings_note.isHidden()
        assert win.url() == basalt_env["url"]                # the port comes from Basalt's config file
        assert "--user start stand-in-basalt.service" in win.preview.text()
        win.btn_start.click()
        win.btn_start.click()                                # the second press is refused while the first runs
        assert win.busy == "Starting…"
        assert pump(lambda: ready(win), 30), [t for _k, t in win.records][-10:]
        assert said(win, "Basalt is ready at") and unit_state() == "active"
        assert win.server_badge.text() == "Basalt" and win.server_badge.isVisible()
        assert "Basalt: demo-basalt-q3" in win.status_sub.text() and basalt_env["url"] in win.status_sub.text()
        assert win.btn_stop.isEnabled() and win.btn_start.text() == "Restart with these settings"
        assert pump(lambda: bool(win.sample.get("metrics")), 10)                      # the key file opened Basalt's figures
        assert win.cards_label.text().startswith("Card 0: Demo Card B 32GB")
        assert pump(lambda: win.run_rows["engine"].text().startswith("Basalt 0.0.0-stand-in, started"), 10)
        assert pump(lambda: said(win, "Basalt is ready at http", "start"), 10)        # Basalt's own log reached the Log tab
        first = [p.pid for p in serverctl.basalt_processes(basalt_env["port"])]
        win.btn_start.click()                                # Restart
        assert pump(lambda: win.busy is None, 30) and pump(lambda: ready(win), 10)
        assert [p.pid for p in serverctl.basalt_processes(basalt_env["port"])] != first
        win.btn_stop.click()
        win.btn_stop.click()
        assert pump(lambda: win.busy is None and not win.sample.get("health"), 30)
        assert said(win, "Basalt is stopped") and unit_state() == "inactive"
        assert win.status_title.text() == "Stopped" and not win.server_badge.isVisible()
        pump(lambda: False, 2.5)
        assert not said(win, "stopped by itself")            # a wanted stop is never reported as a crash
        assert win.runner.most_active <= 3
    finally:
        close(win)


def test_basalt_started_by_the_launcher_with_a_command(basalt_env):
    write_config(basalt_env, how="command")
    win = open_window()
    try:
        assert not win.command_row.isHidden() and win.unit_row.isHidden()
        assert "fake_basalt" in win.preview.text() and "--api-key-file" in win.preview.text()
        win.btn_start.click()
        assert pump(lambda: ready(win), 30), [t for _k, t in win.records][-10:]
        procs = serverctl.basalt_processes(basalt_env["port"])
        assert len(procs) == 1 and procs[0].ppid() == os.getpid()          # the launcher started it itself
        assert "[server] ready" in Path(basalt_env["log"]).read_text(encoding="utf-8")
        win.btn_stop.click()
        assert pump(lambda: win.busy is None and not win.sample.get("health"), 30)
        assert said(win, "Basalt is stopped") and not serverctl.basalt_processes(basalt_env["port"])
        assert not win.basalt_ctl.launched                   # the ended program was collected
    finally:
        close(win)


def test_a_basalt_whose_engine_ended_is_not_called_running(basalt_env):
    import signal
    write_config(basalt_env, how="command")
    win = open_window()
    try:
        win.btn_start.click()
        assert pump(lambda: ready(win), 30) and pump(lambda: win.was_ready, 5)
        serverctl.basalt_processes(basalt_env["port"])[0].send_signal(signal.SIGUSR1)       # the engine ends, the server answers on
        assert pump(lambda: win.status_title.text() == "Model not loaded", 10)
        assert "no model is loaded" in win.status_sub.text() and "Press Restart" in win.status_sub.text()
        assert said(win, "its model is no longer loaded", "error") and win.now_tiles["state"].value.text() == "Not loaded"
        assert win.btn_stop.isEnabled() and win.btn_start.text() == "Restart with these settings"
        win.btn_start.click()                                # Restart loads it again
        assert pump(lambda: win.busy is None and win.status_title.text() in ("Running", "Reading the prompt…", "Answering…"), 30)
        win.btn_stop.click()
        assert pump(lambda: win.busy is None and not win.sample.get("health"), 30)
    finally:
        close(win)


def test_a_failed_basalt_start_says_so(basalt_env, monkeypatch):
    monkeypatch.setenv("FAKE_BASALT_FAIL", "1")
    write_config(basalt_env, how="command")
    win = open_window()
    try:
        win.btn_start.click()
        assert pump(lambda: win.busy is None and said(win, "Basalt ended while it was starting", "error"), 30)
        assert said(win, "did not load", "error") or pump(lambda: said(win, "did not load", "error"), 5)   # its own words, from its log
        assert win.btn_start.isEnabled() and win.status_title.text() == "Stopped"
    finally:
        close(win)


def test_opens_set_to_strata_when_strata_runs_and_basalt_then_will_not_start(basalt_env):
    write_config(basalt_env)                                 # set to Basalt last time
    r = subprocess.run([sys.executable, str(FAKE_STRATA), "launch", "--model", "demo-q4", "--port", str(basalt_env["port"]), "--restart", "--yes", "--no-tui"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
    win = open_window()
    try:
        assert pump(lambda: win.chosen() == "strata", 10)    # a PC runs one: the window follows the one that runs
        assert said(win, "Strata is serving, so the launcher is set to Strata now (it was set to Basalt)")
        assert config.load(basalt_env["cfg_dir"] / "config.json")[0]["server"] == "strata"
        assert pump(lambda: win.btn_stop.isEnabled(), 10) and win.server_badge.text() == "Strata"
        win.server_buttons["basalt"].click()                  # the person's own choice afterwards is kept
        pump(lambda: False, 1.5)
        assert win.chosen() == "basalt" and "set to Basalt" in win.status_sub.text()
        assert not win.btn_stop.isEnabled() and win.btn_start.text() == "Start"
        win.btn_start.click()
        assert said(win, "Strata is serving on port", "warn") and win.busy is None
        win.on_stop()                                        # even called directly, Stop leaves Strata alone
        assert said(win, f"Strata is serving on port {basalt_env['port']}, not Basalt", "warn") and win.busy is None
        assert http_json(basalt_env["url"] + "/health")[1]["service"] == "strata" and unit_state() == "inactive"
    finally:
        close(win)
        subprocess.run([sys.executable, str(FAKE_STRATA), "launch", "--stop"], capture_output=True)


def test_opens_set_to_basalt_when_basalt_runs_and_reads_its_settings_from_it(basalt_env):
    write_config(basalt_env, server="strata", config="", key_file="", log="", unit="")    # Basalt never set up here
    r = subprocess.run([basalt_env["systemctl"], "--user", "start", basalt_env["unit"]], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert pump(lambda: (http_json(basalt_env["url"] + "/health")[1] or {}).get("loaded"), 15)
    win = open_window()
    try:
        assert pump(lambda: win.chosen() == "basalt", 10)
        assert said(win, "Basalt is serving, so the launcher is set to Basalt now (it was set to Strata). Read from the running Basalt:")
        saved = config.load(basalt_env["cfg_dir"] / "config.json")[0]
        assert saved["server"] == "basalt" and saved["basalt"]["config"] == basalt_env["config"]
        assert saved["basalt"]["key_file"] == basalt_env["key_file"] and saved["basalt"]["log"] == basalt_env["log"]
        assert not win.dirty                                 # filling in is not an unsaved edit
        assert pump(lambda: bool(win.sample.get("metrics")), 10)     # the key file found this way opens Basalt's figures
        assert pump(lambda: win.btn_stop.isEnabled(), 5) and "set to" not in win.status_sub.text()
        win.server_buttons["strata"].click()                  # the person picks Strata: kept, and Strata is refused
        pump(lambda: False, 1.5)
        assert win.chosen() == "strata" and "The launcher is set to Strata" in win.status_sub.text() and not win.btn_stop.isEnabled()
        win.btn_start.click()
        assert said(win, f"Basalt is serving on port {basalt_env['port']}, so Strata cannot start there", "warn")
        assert win.busy is None and not said(win, "Starting. Strata is asked")
        win.on_stop()
        assert said(win, "not Strata", "warn") and win.busy is None and serverctl.basalt_processes(basalt_env["port"])
        win.server_buttons["basalt"].click()
        assert pump(lambda: win.btn_stop.isEnabled(), 5)
        win.btn_stop.click()                                 # Stop ends the Basalt on the port
        assert pump(lambda: win.busy is None and not win.sample.get("health"), 30)
        assert said(win, "Basalt is stopped") and not serverctl.basalt_processes(basalt_env["port"])
    finally:
        close(win)


def test_with_nothing_running_the_last_choice_stays(basalt_env):
    write_config(basalt_env)
    win = open_window()
    try:
        pump(lambda: False, 2.0)
        assert win.chosen() == "basalt" and not said(win, "is serving, so the launcher is set to")
    finally:
        close(win)


def test_fill_in_from_the_service_and_copy_the_key(basalt_env):
    write_config(basalt_env, config="", key_file="", log="")
    win = open_window()
    try:
        assert "Choose Basalt's config file" in win.basalt_note.text()
        win.btn_basalt_unit.click()
        assert pump(lambda: win.basalt_config_edit.text() == basalt_env["config"], 10)
        assert win.basalt_key_edit.text() == basalt_env["key_file"] and win.basalt_log_edit.text() == basalt_env["log"]
        assert win.basalt_folder_edit.text() == basalt_env["folder"] and win.dirty
        assert f"on port {basalt_env['port']}" in win.basalt_note.text()
        win.basalt_unit_edit.setText("no-such.service")
        win.btn_basalt_unit.click()
        assert pump(lambda: said(win, "systemd has no user service no-such.service", "warn"), 10)
        win.btn_save.click()
        QGuiApplication.clipboard().setText("")
        win.on_key()
        assert QGuiApplication.clipboard().text() == basalt_env["key"] and said(win, "The API key is on the clipboard")
        from strata_launcher import paths
        assert basalt_env["key"] not in paths.log_file().read_text(encoding="utf-8")       # the key is never logged
        assert not any(basalt_env["key"] in t for _k, t in win.records)
    finally:
        close(win)


def test_strata_stays_the_default_and_unchanged(fake_env):
    fake_env["cfg_dir"].mkdir(parents=True, exist_ok=True)
    (fake_env["cfg_dir"] / "config.json").write_text(json.dumps({"version": 2, "strata_command": fake_env["strata"],
                                                                  "source": {"kind": "model", "model": "demo-q4"},
                                                                  "values": {"port": fake_env["port"]}, "nvidia_smi": "off",
                                                                  "check_updates": False, "check_strata_updates": False}), encoding="utf-8")
    win = open_window()
    try:
        assert win.chosen() == "strata" and win.server_buttons["strata"].isChecked()
        assert win.basalt_box.isHidden() and win.settings_note.isHidden() and not win.btn_plan.isHidden()
        assert all(card.isEnabled() for card in win.settings_cards)
        win.btn_start.click()
        assert pump(lambda: win.busy is None and bool(win.sample.get("health")), 30)
        assert win.server_badge.text() == "Strata" and "Strata: demo-model-q4" in win.status_sub.text()
        assert basalt.is_ours("strata", win.held()) and win.btn_stop.isEnabled()
        win.btn_stop.click()
        assert pump(lambda: win.busy is None and not win.sample.get("health"), 30)
        assert said(win, "Strata is stopped")
    finally:
        close(win)
        subprocess.run([sys.executable, str(FAKE_STRATA), "launch", "--stop"], capture_output=True)


def test_the_command_line_follows_the_choice(basalt_env):
    write_config(basalt_env)
    env = dict(os.environ)
    run = lambda *a: subprocess.run([sys.executable, "-m", "strata_launcher", *a], capture_output=True, text=True, env=env, timeout=90)
    assert "--user start stand-in-basalt.service" in run("--print").stdout
    assert "Nothing is serving" in run("--status").stdout
    r = run("--start")
    assert r.returncode == 0 and "Basalt is ready" in r.stdout, r.stdout + r.stderr
    assert "Basalt is serving at" in run("--status").stdout
    r = run("--stop")
    assert r.returncode == 0 and "Basalt is stopped" in r.stdout, r.stdout + r.stderr
    assert unit_state() == "inactive"
