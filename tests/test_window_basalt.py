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
# Most tests here run Basalt as a systemd service, which exists on Linux only, through the stand-in systemctl (a shell
# script). The tests without a mark start Basalt by command or start nothing, and run on every system.
needs_systemd = pytest.mark.skipif(os.name == "nt", reason="Basalt as a systemd service exists on Linux only")
needs_posix = pytest.mark.skipif(os.name == "nt", reason="uses a POSIX signal or the POSIX process tree; "
                                                         "tests/test_window_basalt_command.py starts and stops Basalt by command on every system")

from conftest import free_port  # noqa: E402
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


@needs_systemd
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


@needs_posix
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


@needs_posix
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
        under = win.last_line.text()                         # the status says it; the line under it adds only where to look
        assert "may say why" in under and "no longer loaded" not in under and "no model is loaded" not in under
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


@needs_systemd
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


@needs_systemd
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


@needs_systemd
def test_with_nothing_running_the_last_choice_stays(basalt_env):
    write_config(basalt_env)
    win = open_window()
    try:
        pump(lambda: False, 2.0)
        assert win.chosen() == "basalt" and not said(win, "is serving, so the launcher is set to")
    finally:
        close(win)


def other_config(env, name, alias, port=None):
    """A second Basalt config beside the first, and its path."""
    path = env["home"] / name
    path.write_text(json.dumps({"version": 2, "models": [{"alias": alias, "model": "models/demo.basalt"}],
                                "server": {"host": "127.0.0.1", "port": port or env["port"]}}), encoding="utf-8")
    return str(path)


def point_service_at(env, config_path):
    """Rewrites the stand-in service so that it starts Basalt with another config file."""
    unit_file = env["home"] / "units" / env["unit"]
    text = unit_file.read_text(encoding="utf-8")
    assert f"--config {env['config']} " in text
    unit_file.write_text(text.replace(f"--config {env['config']} ", f"--config {config_path} "), encoding="utf-8")


def saved_basalt(env):
    return config.load(env["cfg_dir"] / "config.json")[0]["basalt"]


@needs_systemd
def test_the_setup_tab_shows_what_the_service_starts_not_an_old_saved_config(basalt_env):
    """The service was pointed at another config after the launcher saved the first one. The window must not go on
    showing the first one as if Basalt used it."""
    old_port = free_port()
    old = other_config(basalt_env, "old.json", "old-model", old_port)
    write_config(basalt_env, config=old, key_file="")
    win = open_window()
    try:
        assert "old-model" in win.basalt_note.text() and "has not been read yet" in win.basalt_note.text()      # before systemd answered
        assert "not confirmed" in win.basalt_note.text() and not win.basalt_config_edit.isReadOnly()
        assert pump(lambda: win.basalt_config_edit.text() == basalt_env["config"], 10)
        assert win.basalt_key_edit.text() == basalt_env["key_file"] and not win.dirty                          # following the service is no edit
        assert saved_basalt(basalt_env)["config"] == basalt_env["config"] and saved_basalt(basalt_env)["key_file"] == basalt_env["key_file"]
        assert said(win, f"{basalt_env['unit']} starts Basalt with", "warn") and said(win, f"the config file {basalt_env['config']} (the launcher had {old})", "warn")
        note = win.basalt_note.text()
        assert f"Read from {basalt_env['unit']}" in note and "demo-basalt-q3" in note and "old-model" not in note and "not confirmed" not in note
        assert win.url() == basalt_env["url"]                # the port is the one of the config the service uses
        for key in ("folder", "config", "key_file", "log"):  # what the service names cannot be typed over
            edit, button = win.unit_boxes[key]
            assert edit.isReadOnly() and not button.isEnabled() and basalt_env["unit"] in edit.toolTip(), key
        win.basalt_how.setCurrentIndex(win.basalt_how.findData("command"))       # with a command, the boxes are the person's again
        assert not win.basalt_config_edit.isReadOnly() and win.btn_basalt_config.isEnabled() and "Read from" not in win.basalt_note.text()
        assert all(not edit.isReadOnly() and button.isEnabled() for edit, button in win.unit_boxes.values())
    finally:
        close(win)


@needs_systemd
def test_a_service_changed_while_the_window_is_open_a_config_that_is_gone_and_a_service_that_cannot_be_read(basalt_env, monkeypatch):
    from strata_launcher.ui import window
    monkeypatch.setattr(window, "UNIT_ASK_EVERY", 0.0)        # the test does in a second what a person does in minutes
    write_config(basalt_env)
    win = open_window()
    try:
        assert pump(lambda: "Read from" in win.basalt_note.text(), 10) and "demo-basalt-q3" in win.basalt_note.text()
        assert not said(win, "starts Basalt with", "warn") and not said(win, "the launcher had")     # nothing saved was out of date
        newer = other_config(basalt_env, "newer.json", "newer-model")
        point_service_at(basalt_env, newer)                  # somebody points the service at another config ...
        Path(basalt_env["config"]).unlink()                  # ... and deletes the first one
        win.tabs.setCurrentIndex(window.TABS.index("log"))
        win.tabs.setCurrentIndex(window.TABS.index("setup")) # the Setup tab is looked at again
        note = win.basalt_note.text()                        # at once: the file that is gone is not described as serving a model
        assert f"The config file is not there: {basalt_env['config']}." in note and "serves" not in note and "demo-basalt-q3" not in note
        assert pump(lambda: win.basalt_config_edit.text() == newer, 10)          # then the service's answer arrives
        note = win.basalt_note.text()
        assert "newer-model" in note and "not there" not in note and saved_basalt(basalt_env)["config"] == newer and not win.dirty
        assert said(win, f"the config file {newer} (the launcher had {basalt_env['config']})", "warn")
        Path(newer).unlink()                                 # the config the service itself names is gone
        win.btn_basalt_unit.click()
        assert pump(lambda: f"{basalt_env['unit']} names it, so Basalt cannot start" in win.basalt_note.text(), 10)
        assert f"The config file is not there: {newer}." in win.basalt_note.text() and said(win, "was read again")

        win.basalt_unit_edit.setText("no-such.service")      # a service systemd does not know
        win.basalt_unit_edit.editingFinished.emit()
        assert "no-such.service has not been read yet" in win.basalt_note.text() and not win.basalt_config_edit.isReadOnly()
        assert pump(lambda: "no-such.service could not be read" in win.basalt_note.text(), 10)
        assert "are the saved ones and are not confirmed" in win.basalt_note.text()
        assert win.basalt_config_edit.text() == newer and not win.basalt_config_edit.isReadOnly() and win.btn_basalt_config.isEnabled()
        assert saved_basalt(basalt_env)["unit"] == basalt_env["unit"]            # nothing was saved for a service that could not be read

        win.basalt_how.setCurrentIndex(win.basalt_how.findData("command"))       # with a command: the same plain words
        nowhere = str(basalt_env["home"] / "nowhere.json")
        win.basalt_config_edit.setText(nowhere)
        note = win.basalt_note.text()
        assert f"The config file is not there: {nowhere}. It was moved or deleted." in note and "serves" not in note
    finally:
        close(win)


@needs_systemd
def test_start_follows_a_service_that_was_pointed_at_another_port(basalt_env):
    """The service is changed while the window is open and Start is pressed without a look at the Setup tab: Start waits
    for Basalt where the service's config says, not where the saved one said."""
    port = free_port()
    write_config(basalt_env)
    win = open_window()
    try:
        assert pump(lambda: "Read from" in win.basalt_note.text(), 10) and win.url() == basalt_env["url"]
        moved = other_config(basalt_env, "moved.json", "moved-model", port)
        point_service_at(basalt_env, moved)
        win.btn_start.click()
        assert pump(lambda: ready(win), 30), [t for _k, t in win.records][-10:]
        assert win.url() == f"http://127.0.0.1:{port}" and said(win, f"Basalt is ready at http://127.0.0.1:{port}")
        assert win.basalt_config_edit.text() == moved and saved_basalt(basalt_env)["config"] == moved and not win.dirty
        assert said(win, f"the config file {moved} (the launcher had {basalt_env['config']})", "warn")
        assert "Basalt: moved-model" in win.status_sub.text()
        win.btn_stop.click()
        assert pump(lambda: win.busy is None and not win.sample.get("health"), 30) and unit_state() == "inactive"
    finally:
        close(win)
        from conftest import stop_basalt_stand_ins
        stop_basalt_stand_ins(port)


@needs_systemd
def test_fill_in_from_the_service_and_copy_the_key(basalt_env):
    write_config(basalt_env, config="", key_file="", log="")
    win = open_window()
    try:
        assert "Choose Basalt's config file" in win.basalt_note.text()
        assert pump(lambda: win.basalt_config_edit.text() == basalt_env["config"], 10)       # read from the service without a button
        assert win.basalt_key_edit.text() == basalt_env["key_file"] and win.basalt_log_edit.text() == basalt_env["log"]
        assert win.basalt_folder_edit.text() == basalt_env["folder"] and not win.dirty
        assert saved_basalt(basalt_env)["config"] == basalt_env["config"] and said(win, f"{basalt_env['unit']} starts Basalt with the program folder")
        assert not said(win, "starts Basalt with", "warn")   # empty boxes filled in: nothing was out of date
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


@needs_systemd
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


# ----- Basalt's settings on the Settings tab: read from its config file, written back on Save -----
def basalt_file(env):
    return json.loads(Path(env["config"]).read_text(encoding="utf-8"))


def other_port():
    return free_port()


def one_basalt(config, port):
    """Exactly one Basalt runs with this config file, and it listens on this port. On Windows the stand-in is a command
    file, so the command reader that runs it has the same words in its command line: it is the server's parent, not a
    second Basalt, and it ends with it."""
    listening = serverctl.basalt_processes(port)
    found = serverctl.basalt_servers(config)
    if len(listening) != 1 or not found:
        return False
    family = {listening[0].pid} | {p.pid for p in listening[0].parents()}
    return all(p.pid in family for p in found)


@needs_systemd
def test_basalt_settings_come_from_the_config_file_and_save_writes_them(basalt_env):
    from strata_launcher import basaltconf
    write_config(basalt_env)
    config_file = Path(basalt_env["config"])
    win = open_window()
    try:
        get = lambda key: win.get_field(key, win.bfields)
        assert all(card.isHidden() for card in win.settings_cards)
        assert not any(win.brows[key][2].isHidden() or win.brows[key][1].isHidden() for key in ("model", "context", "gpu", "port"))
        assert all(card.isEnabled() for card in win.basalt_cards) and basalt_env["config"] in win.settings_note.text()
        assert get("context") == "65536" and get("port") == basalt_env["port"] and get("alias") == "demo-basalt-q3"
        assert get("running") == "" and get("vram_reserve") is None and get("model") == "models/demo.basalt"
        assert not win.dirty and not win.basalt_edits()
        before = config_file.read_text(encoding="utf-8")
        win.set_field("context", "32768", win.bfields)
        win.set_field("vram_reserve", 1024, win.bfields)
        assert win.dirty and win.btn_save.isEnabled() and config_file.read_text(encoding="utf-8") == before     # nothing is written before Save
        win.btn_save.click()
        after, was = basalt_file(basalt_env), json.loads(before)
        assert after["engine"] == {"max-context": 32768, "vram-reserve-mib": 1024}
        assert after["models"] == was["models"] and after["server"] == was["server"]                       # the rest is as it was
        copies = basaltconf.backups(config_file)
        assert len(copies) == 1 and copies[0].read_text(encoding="utf-8") == before
        assert said(win, "Wrote Basalt's config file") and said(win, "65536 → 32768") and said(win, copies[0].name)
        assert not win.dirty and not win.basalt_edits() and get("context") == "32768"
        stamp = basaltconf.stamp(config_file)
        win.dirty = True                                     # a Save with no Basalt setting changed never touches Basalt's file
        win.refresh_buttons()
        win.btn_save.click()
        assert not win.dirty
        assert basaltconf.stamp(config_file) == stamp and len(basaltconf.backups(config_file)) == 1
        data = basalt_file(basalt_env)                       # changed in an editor: the window follows by itself
        data["engine"]["max-context"] = 8192
        config_file.write_text(json.dumps(data), encoding="utf-8")
        assert pump(lambda: get("context") == "8192", 10) and not win.dirty
        win.set_field("context", "65536", win.bfields)       # "Read the file again" drops what is not saved
        win.btn_basalt_reload.click()
        assert get("context") == "8192" and not win.basalt_edits() and basalt_file(basalt_env)["engine"]["max-context"] == 8192
    finally:
        close(win)


@needs_systemd
def test_restart_with_these_settings_writes_basalts_file_first(basalt_env):
    write_config(basalt_env)
    win = open_window()
    try:
        win.btn_start.click()
        assert pump(lambda: ready(win), 30), [t for _k, t in win.records][-10:]
        assert win.sample["health"]["max_context"] == 65536
        win.set_field("context", "lots", win.bfields)        # a value Basalt's file cannot hold: nothing is written, nothing restarts
        win.btn_start.click()
        assert win.busy is None and said(win, '"lots" is not a whole number', "warn") and win.dirty
        assert basalt_file(basalt_env)["engine"]["max-context"] == 65536 and not said(win, "Restarting Basalt")
        win.set_field("context", "32768", win.bfields)
        assert win.btn_start.text() == "Restart with these settings"
        win.btn_start.click()
        assert basalt_file(basalt_env)["engine"]["max-context"] == 32768 and win.busy == "Starting…"       # written before the restart
        assert pump(lambda: win.busy is None and ready(win) and win.sample["health"].get("max_context") == 32768, 40), [t for _k, t in win.records][-10:]
        assert len(serverctl.basalt_processes(basalt_env["port"])) == 1 and unit_state() == "active" and not win.dirty
    finally:
        close(win)


@needs_systemd
def test_a_new_port_restarts_the_service_on_it(basalt_env):
    write_config(basalt_env)
    new_port = other_port()
    win = open_window()
    try:
        win.btn_start.click()
        assert pump(lambda: ready(win), 30), [t for _k, t in win.records][-10:]
        win.set_field("port", new_port, win.bfields)
        win.btn_start.click()                                # Save and Restart in one press
        assert basalt_file(basalt_env)["server"]["port"] == new_port and said(win, "Restarting Basalt")
        assert pump(lambda: win.busy is None and ready(win) and win.url().endswith(f":{new_port}"), 40), [t for _k, t in win.records][-10:]
        assert serverctl.holder(basalt_env["url"]) == "" and len(serverctl.basalt_processes(new_port)) == 1 and win.moved_from == ""
        assert unit_state() == "active"
    finally:
        close(win)
        subprocess.run([sys.executable, str(ROOT / "tools" / "fake_basalt" / "fake_systemctl.py"), "--user", "stop", basalt_env["unit"]], capture_output=True)


def test_a_new_port_never_leaves_two_basalts(basalt_env):
    """Basalt started by the launcher's own command: after the port is changed and saved, the Basalt that still runs
    on the old port is the one Stop and Restart mean, and a start never puts a second Basalt beside it."""
    write_config(basalt_env, how="command")
    new_port = other_port()
    win = open_window()
    try:
        win.btn_start.click()
        assert pump(lambda: ready(win), 30), [t for _k, t in win.records][-10:]
        old = serverctl.basalt_processes(basalt_env["port"])
        assert len(old) == 1
        win.set_field("port", new_port, win.bfields)
        win.btn_save.click()
        assert win.moved_from == basalt_env["url"] and f"still serves on port {basalt_env['port']}" in win.settings_note.text()
        assert win.btn_stop.isEnabled() and win.btn_start.text() == "Restart with these settings"
        win.btn_start.click()
        assert pump(lambda: win.busy is None and ready(win), 40), [t for _k, t in win.records][-10:]
        assert not old[0].is_running() and serverctl.holder(basalt_env["url"]) == "" and win.moved_from == ""
        assert one_basalt(basalt_env["config"], new_port)
        win2_cfg = dict(win.cfg)                             # and without the window's memory of it: the config file names the Basalt to end
        data = basalt_file(basalt_env)
        data["server"]["port"] = basalt_env["port"]
        Path(basalt_env["config"]).write_text(json.dumps(data), encoding="utf-8")
        ok, message = serverctl.BasaltControl().start(win2_cfg, basalt_env["url"], lambda line: None)
        assert ok, message
        assert not serverctl.basalt_processes(new_port) and one_basalt(basalt_env["config"], basalt_env["port"])
        win.btn_stop.click() if win.btn_stop.isEnabled() else None
    finally:
        close(win)
        for port in (new_port, basalt_env["port"]):
            serverctl.end_processes([p for p in serverctl.basalt_processes(port) if "fake_basalt" in " ".join(p.cmdline())], wait=5)


@needs_systemd
def test_a_config_file_with_comments_is_shown_and_never_rewritten(basalt_env):
    write_config(basalt_env)
    config_file = Path(basalt_env["config"])
    text = "// my notes\n" + json.dumps(basalt_file(basalt_env), indent=2) + "\n"
    config_file.write_text(text, encoding="utf-8")
    win = open_window()
    try:
        assert win.get_field("context", win.bfields) == "65536" and "comments" in win.settings_note.text()
        assert win.url() == basalt_env["url"]                # the port is read from a file with comments too
        win.set_field("context", "32768", win.bfields)
        win.btn_save.click()
        assert said(win, "holds // comments", "warn") and win.dirty and config_file.read_text(encoding="utf-8") == text
        win.btn_start.click()                                # and a start does not go on with settings that are not in the file
        assert win.busy is None and unit_state() != "active"
    finally:
        close(win)


@needs_systemd
def test_the_settings_tab_says_when_basalt_runs_with_older_settings(basalt_env):
    write_config(basalt_env)
    win = open_window()
    try:
        win.btn_start.click()
        assert pump(lambda: ready(win), 30), [t for _k, t in win.records][-10:]
        win.sample = dict(win.sample, server_started=time.time() + 5)     # Basalt started after the file was last written
        win.refresh_settings_note()
        assert "after Basalt started" not in win.settings_note.text()
        win.sample = dict(win.sample, server_started=time.time() - 3600)  # the file is newer than the Basalt that runs
        win.refresh_settings_note()
        assert "after Basalt started" in win.settings_note.text() and "Restart with these settings" in win.settings_note.text()
    finally:
        close(win)


def test_a_config_file_that_is_gone_greys_basalts_settings_out(basalt_env):
    write_config(basalt_env, how="command", config=str(Path(basalt_env["config"]).with_name("gone.json")))
    win = open_window()
    try:
        assert not any(card.isEnabled() for card in win.basalt_cards) and "cannot be shown" in win.settings_note.text()
        win.basalt_config_edit.setText(basalt_env["config"])                # the right file is chosen: its settings appear
        assert all(card.isEnabled() for card in win.basalt_cards) and win.get_field("context", win.bfields) == "65536"
    finally:
        close(win)


@needs_systemd
def test_with_strata_chosen_basalts_settings_are_out_of_the_way(basalt_env):
    write_config(basalt_env, server="strata")
    stamp = Path(basalt_env["config"]).stat().st_mtime_ns
    win = open_window()
    try:
        assert all(card.isHidden() for card in win.basalt_cards) and win.basalt_other_card.isHidden() and win.btn_basalt_back.isHidden()
        assert not any(win.rows[key][2].isHidden() or win.rows[key][1].isHidden() for key in ("context", "gpu", "port"))
        win.set_field("context", "16k")
        win.btn_save.click()
        assert Path(basalt_env["config"]).stat().st_mtime_ns == stamp and not said(win, "Wrote Basalt's config file")
    finally:
        close(win)
