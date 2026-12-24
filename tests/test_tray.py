"""Real Qt actions and window events, using only stand-in servers."""
import json
import threading
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtWidgets import QSystemTrayIcon  # noqa: E402

from strata_launcher import serverctl  # noqa: E402
from strata_launcher.ui import app as ui_app  # noqa: E402
from strata_launcher.ui.tray import SERVING_COLOUR, STOPPED_COLOUR  # noqa: E402


def pump(check, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if check():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture(params=["strata", "basalt"])
def tray_window(request, basalt_env, monkeypatch):
    env = basalt_env
    env["cfg_dir"].mkdir(parents=True, exist_ok=True)
    cfg = {"version": 2, "server": request.param, "strata_command": env["strata"],
           "source": {"kind": "model", "model": "demo-q4"},
           "basalt": {"folder": env["folder"], "config": env["config"], "key_file": env["key_file"],
                      "log": env["log"], "how": "command", "unit": "", "command": ""},
           "values": {"port": env["port"]}, "check_updates": False, "check_strata_updates": False,
           "nvidia_smi": "off", "own_scope": False}
    (env["cfg_dir"] / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    _app, win = ui_app.create(["test"], single=False)
    win.show()
    yield win
    if serverctl.holder(env["url"]):
        win.on_stop()
        pump(lambda: win.busy is None and not win.sample.get("health"), 30)
    win.shutdown()
    win.close()


def colour(win):
    # A background pixel, away from the white symbol and rounded corners.
    return win.tray.icon().pixmap(32, 32).toImage().pixelColor(7, 7).name()


def test_tray_start_close_minimize_restore_stop(tray_window):
    win = tray_window
    assert colour(win) == STOPPED_COLOUR
    win.close()
    assert win.isHidden() and not win._shutdown_done
    assert win.tray.isVisible() and win.tray.start_action.isEnabled()
    for _ in range(3):
        win.tray.start_action.trigger()
    assert win.busy == "Starting…"
    assert not win.tray.start_action.isEnabled() and not win.tray.stop_action.isEnabled()
    assert not win.tray.quit_action.isEnabled()
    assert sum(t.name == "action" for t in threading.enumerate()) == 1
    assert pump(lambda: win.busy is None and win.tray.serving, 60)
    assert win.isHidden() and colour(win) == SERVING_COLOUR
    assert not win.tray.start_action.isEnabled() and win.tray.stop_action.isEnabled()
    before = win.sampler.samples
    assert pump(lambda: win.sampler.samples > before + 1)
    win.tray.activated.emit(QSystemTrayIcon.DoubleClick)
    assert pump(lambda: win.isVisible() and win.isMaximized())
    win.showMinimized()
    assert pump(win.isHidden)
    win.tray.open_action.trigger()
    assert pump(lambda: win.isVisible() and win.isMaximized())
    win.close()
    assert win.isHidden()
    win.tray.stop_action.trigger()
    assert pump(lambda: win.busy is None and not win.running, 60)
    assert colour(win) == STOPPED_COLOUR and win.tray.start_action.isEnabled()
    assert not win.tray.stop_action.isEnabled()
    assert not serverctl.basalt_processes(serverctl.port_of(win.url()))
    assert win.runner.most_active <= 3


def test_loading_unloaded_wrong_server_and_busy_menu(tray_window):
    win = tray_window
    win.sampler.stop()                                       # feed controlled readings without a competing poll
    for health in ({"service": "basalt", "loading": True}, {"service": "basalt", "loaded": False}):
        win.sample = {"health": health, "server": "basalt", "url": win.url()}
        win.show_status()
        assert colour(win) == STOPPED_COLOUR
    other = "basalt" if win.chosen() == "strata" else "strata"
    win.sample = {"health": {"service": other, "loaded": True}, "server": other, "url": win.url()}
    win.show_status()
    assert colour(win) == SERVING_COLOUR
    assert not win.tray.start_action.isEnabled() and not win.tray.stop_action.isEnabled()
    win.sample = {}
    win.busy = "Starting…"
    win.show_status()
    assert not win.tray.start_action.isEnabled() and not win.tray.stop_action.isEnabled()
    win.busy = None


def test_without_a_tray_minimize_stays_reachable_and_close_exits(tray_window, monkeypatch):
    win = tray_window
    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False))
    win.showMinimized()
    assert win.isVisible()
    win.close()
    assert win._shutdown_done and not win.tray.isVisible()


def test_quit_launcher_leaves_server_running(tray_window, monkeypatch):
    win = tray_window
    win.tray.start_action.trigger()
    assert pump(lambda: win.busy is None and win.tray.serving, 60)
    quit_calls = []
    monkeypatch.setattr(ui_app.QApplication.instance(), "quit", lambda: quit_calls.append(True))
    win.close()
    win.tray.quit_action.trigger()
    assert quit_calls and win._shutdown_done and not win.tray.isVisible()
    assert serverctl.holder(win.url()) == win.chosen()
    if win.chosen() == "basalt":
        ok, _ = win.basalt_ctl.stop(win.cfg, win.url())
        assert ok
    else:
        from strata_launcher import command
        code, _ = win.runner.capture(command.stop_command(win.cfg), timeout=30)
        assert code == 0
