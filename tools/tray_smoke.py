"""Native tray/window smoke test against the stand-in Basalt, with screenshots.

Run with the development environment: python tools/tray_smoke.py NEW_OUTPUT_FOLDER
The folder must not already exist. No installed launcher settings or real servers are used.
"""
import json
import os
import socket
import sys
import threading
import time
import traceback
from pathlib import Path

import psutil
from make_demo_config import basalt_stand_in

root = Path(sys.argv[1]).resolve()
root.mkdir(parents=True, exist_ok=False)
settings = root / "settings"
settings.mkdir()
for name, folder in (("STRATA_LAUNCHER_CONFIG_DIR", settings), ("XDG_CONFIG_HOME", root / "xdg"),
                     ("XDG_STATE_HOME", root / "state"), ("FAKE_STRATA_HOME", root / "fake-strata"),
                     ("FAKE_BASALT_HOME", settings / "basalt")):
    os.environ[name] = str(folder)
os.environ["FAKE_STRATA_PYTHON"] = sys.executable
os.environ["FAKE_BASALT_LOAD_S"] = "0.5"
tools = Path(__file__).resolve().parent
os.environ["STRATA_LAUNCHER_SYSTEMCTL"] = str(tools / "fake_basalt" / "bin" / "systemctl")
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
cfg = {"version": 2, "server": "basalt", "basalt": basalt_stand_in(settings / "basalt", port, "command"),
       "values": {"port": port}, "check_updates": False, "check_strata_updates": False,
       "nvidia_smi": "off", "own_scope": False}
(settings / "config.json").write_text(json.dumps(cfg), encoding="utf-8")

from PySide6.QtCore import QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QSystemTrayIcon  # noqa: E402

from strata_launcher import serverctl  # noqa: E402
from strata_launcher.ui import app as ui_app  # noqa: E402
from strata_launcher.ui.tray import SERVING_COLOUR, STOPPED_COLOUR  # noqa: E402

app, win = ui_app.create(["tray-smoke"], single=False)
win.setWindowTitle("Strata Launcher — stand-in tray test")
win.show()
state = {"step": "initial", "started": time.monotonic(), "passed": False}
failures = []
timer = QTimer()
timer.setSingleShot(True)


def note(text):
    print(text, flush=True)


def click(action, picture):
    if sys.platform == "win32":
        return click_windows_menu(action, picture)
    menu = win.tray.menu
    menu.popup(QPoint(60, 60))
    QTest.qWait(100)
    assert menu.isVisible()
    assert action.isEnabled()
    menu.grab().save(str(root / (picture + ".png")))
    QTest.mouseClick(menu, Qt.LeftButton, Qt.NoModifier, menu.actionGeometry(action).center())


def click_windows_menu(action, picture):
    """Click our tray/menu in the VM. A worker also handles Windows' modal native-menu loop."""
    import ctypes
    from ctypes import wintypes

    user = ctypes.windll.user32
    user.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user.SendMessageW.restype = ctypes.c_ssize_t
    user.GetMenuItemRect.argtypes = [wintypes.HWND, wintypes.HMENU, wintypes.UINT, ctypes.POINTER(wintypes.RECT)]
    user.GetMenuItemCount.argtypes = [wintypes.HMENU]
    user.GetMenuStringW.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.LPWSTR, ctypes.c_int, wintypes.UINT]
    ratio = app.primaryScreen().devicePixelRatio()
    menus = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def find(hwnd, _):
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        name = ctypes.create_unicode_buffer(256)
        user.GetClassNameW(hwnd, name, len(name))
        if pid.value == os.getpid() and name.value == "#32768" and user.IsWindowVisible(hwnd):
            menus.append(hwnd)
        return True

    errors = []

    def mouse(point, right=False):
        user.SetCursorPos(round(point.x() * ratio), round(point.y() * ratio))
        user.mouse_event(0x0008 if right else 0x0002, 0, 0, 0, 0)
        user.mouse_event(0x0010 if right else 0x0004, 0, 0, 0, 0)

    def work():
        try:
            time.sleep(0.4)                                  # let closing the window settle before opening a popup
            rect = win.tray.geometry()
            assert not rect.isEmpty(), "Native tray icon has no screen rectangle"
            mouse(rect.center(), right=True)
            time.sleep(0.5)
            user.EnumWindows(find, 0)
            if not menus and not win.tray.menu.isVisible():
                # A hidden notification icon's rectangle can be the overflow arrow.
                mouse(rect.center())
                time.sleep(0.5)
                mouse(win.tray.geometry().center(), right=True)
                time.sleep(0.5)
                user.EnumWindows(find, 0)
            if win.tray.menu.isVisible():
                menu = win.tray.menu
                mouse(menu.mapToGlobal(menu.actionGeometry(action).center()))
                return
            assert len(menus) == 1, f"Expected our native popup, found {len(menus)}"
            menu = user.SendMessageW(menus[0], 0x01E1, 0, 0)   # MN_GETHMENU
            for index in range(user.GetMenuItemCount(menu)):
                text = ctypes.create_unicode_buffer(256)
                user.GetMenuStringW(menu, index, text, len(text), 0x0400)
                if text.value.replace("&", "") == action.text():
                    item = wintypes.RECT()
                    assert user.GetMenuItemRect(None, menu, index, ctypes.byref(item))
                    user.SetCursorPos((item.left + item.right) // 2, (item.top + item.bottom) // 2)
                    user.mouse_event(0x0002, 0, 0, 0, 0)
                    user.mouse_event(0x0004, 0, 0, 0, 0)
                    return
            raise AssertionError(f"Native menu has no {action.text()!r} item")
        except Exception as exc:
            errors.append(str(exc))
        finally:
            # Dismiss a failed native popup so its modal loop cannot strand the test.
            if errors:
                user.keybd_event(0x1B, 0, 0, 0)
                user.keybd_event(0x1B, 0, 2, 0)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    while worker.is_alive():
        QTest.qWait(50)
    assert not errors, "; ".join(errors)
    QTest.qWait(150)


def colour():
    return win.tray.icon().pixmap(32, 32).toImage().pixelColor(7, 7).name()


def tick():
    try:
        assert time.monotonic() - state["started"] < 90, "Timed out"
        step = state["step"]
        if step == "initial" and win.sampler.samples:
            assert win.tray.available(), "Desktop has no system tray"
            assert colour() == STOPPED_COLOUR
            note(f"Native tray available ({app.platformName()}); stopped icon is blue.")
            win.close()
            assert win.isHidden() and not win._shutdown_done
            click(win.tray.start_action, "blue-start-menu")
            state["step"] = "starting"
        elif step == "starting" and win.busy is None and win.tray.serving:
            assert win.isHidden()
            assert colour() == SERVING_COLOUR
            count = len(serverctl.basalt_processes(port))
            assert count == 1, f"Expected one stand-in process, got {count}"
            note("Start menu click: one stand-in server, green icon, window remains hidden.")
            state.update(step="hidden-readings", samples=win.sampler.samples)
        elif step == "hidden-readings" and win.sampler.samples >= state["samples"] + 2:
            win.tray.activated.emit(QSystemTrayIcon.DoubleClick)
            assert win.isVisible() and win.isMaximized()
            QTest.qWait(150)
            win.grab().save(str(root / "green-maximized.png"))
            win.showMinimized()
            state["step"] = "minimized"
        elif step == "minimized":
            assert win.isHidden() and not win._shutdown_done
            click(win.tray.open_action, "green-open-menu")
            assert win.isVisible() and win.isMaximized()
            win.close()
            assert win.isHidden()
            note("Hidden polling, double-click signal, Minimize, Open menu and Close passed.")
            click(win.tray.stop_action, "green-stop-menu")
            state["step"] = "stopping"
        elif step == "stopping" and win.busy is None and not win.running:
            assert colour() == STOPPED_COLOUR
            assert not serverctl.basalt_processes(port)
            assert win.runner.most_active <= 3
            note("Stop menu click: blue icon, zero stand-in processes.")
            click(win.tray.quit_action, "blue-quit-menu")
            assert win._shutdown_done
            state["passed"] = True
            return
    except Exception as exc:
        traceback.print_exc(file=sys.stdout)
        failures.append(f"{type(exc).__name__}: {exc}")
        note(f"FAIL: {failures[-1]}")
        app.quit()
        return
    timer.start(100)


timer.timeout.connect(tick)
timer.start(100)
try:
    app.exec()
finally:
    win.shutdown()
    if serverctl.basalt_processes(port):
        win.basalt_ctl.stop(win.cfg, win.url())
    left = [p.pid for p in psutil.Process().children(recursive=True) if p.is_running() and p.status() != psutil.STATUS_ZOMBIE]
    if left:
        failures.append(f"Helper processes remain: {left}")
report = {"passed": state["passed"] and not failures, "failures": failures, "qt_platform": app.platformName(),
          "most_helpers_at_once": win.runner.most_active, "helpers_left": left}
(root / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
note(json.dumps(report))
sys.exit(0 if report["passed"] else 1)
