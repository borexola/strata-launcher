import json
import os
import socket
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
FAKE = ROOT / "tools" / "fake_strata"


def pytest_sessionfinish(session, exitstatus):
    """Closes every window and ends Qt in order before Python exits. Without this, Qt and Python can tear each other's
    objects down in the wrong order at exit and crash after the last test has passed."""
    import gc
    import threading
    import time
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return
    app = QApplication.instance()
    if app is None:
        return
    for w in app.topLevelWidgets():
        w.close()
        w.deleteLater()
    end = time.time() + 5
    while time.time() < end and any(t.name in ("sampler", "gpu", "action", "info", "why", "copy-key", "strata-update-check", "update-check",
                                                                "unit-cat", "follow")
                                    for t in threading.enumerate()):
        app.processEvents()
        time.sleep(0.05)
    app.processEvents()
    gc.collect()
    app.processEvents()
    app.shutdown()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def fake_env(tmp_path, monkeypatch):
    """A settings folder and a stand-in Strata of their own for one test. Returns a dict with the paths and the port."""
    port = free_port()
    cfg_dir, fake_home = tmp_path / "settings", tmp_path / "fake"
    monkeypatch.setenv("STRATA_LAUNCHER_CONFIG_DIR", str(cfg_dir))
    monkeypatch.setenv("FAKE_STRATA_HOME", str(fake_home))
    monkeypatch.setenv("FAKE_STRATA_PYTHON", sys.executable)
    monkeypatch.setenv("FAKE_STRATA_LOAD_S", "0.2")
    # Tests never read or write the real start-at-sign-in entry of the person running them.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    from strata_launcher import autostart

    class NoRegistry(dict):
        get = dict.get

        def set(self, name, value):
            self[name] = value

        def delete(self, name):
            self.pop(name, None)
    sandbox = (autostart.WindowsAutostart(NoRegistry()) if os.name == "nt"
               else autostart.LinuxAutostart(env={"XDG_CONFIG_HOME": str(tmp_path / "xdg-config"), "XDG_DATA_HOME": str(tmp_path / "xdg-data")}))
    monkeypatch.setattr(autostart, "get", lambda *a, **k: sandbox)
    monkeypatch.setenv("STRATA_LAUNCHER_UPDATE_URL", "http://127.0.0.1:9/latest")      # tests never ask GitHub
    command = FAKE / "bin" / ("strata.cmd" if os.name == "nt" else "strata")
    return {"port": port, "cfg_dir": cfg_dir, "fake_home": fake_home, "strata": str(command), "url": f"http://127.0.0.1:{port}",
            "nvidia_smi": str(FAKE / "nvidia-smi.py")}


FAKE_BASALT = ROOT / "tools" / "fake_basalt"
BASALT_UNIT = "stand-in-basalt.service"
BASALT_KEY = "stand-in-basalt-key-0000"


@pytest.fixture
def basalt_env(fake_env, tmp_path, monkeypatch):
    """A stand-in Basalt next to the stand-in Strata, on the same port: its config, key file, log, and a systemd unit
    that only the stand-in systemctl knows. The launcher is pointed at that systemctl, never at the real one."""
    home = tmp_path / "basalt"
    (home / "units").mkdir(parents=True)
    config, key, log = home / "basalt.json", home / "api-key", home / "basalt.log"
    config.write_text(json.dumps({"version": 2, "models": [{"alias": "demo-basalt-q3", "model": "models/demo.basalt", "parallel": 2}],
                                  "engine": {"max-context": 65536}, "server": {"host": "127.0.0.1", "port": fake_env["port"]}}), encoding="utf-8")
    key.write_text(BASALT_KEY + "\n", encoding="utf-8")
    program = FAKE_BASALT / "bin" / ("basalt.cmd" if os.name == "nt" else "basalt")
    (home / "units" / BASALT_UNIT).write_text(
        "[Unit]\nDescription=Stand-in Basalt for tests\n\n[Service]\nType=simple\n"
        f"WorkingDirectory={home}\nExecStart={program} serve --config {config} --api-key-file {key}\n"
        f"StandardOutput=append:{log}\nStandardError=append:{log}\n", encoding="utf-8")
    monkeypatch.setenv("FAKE_BASALT_HOME", str(home))
    monkeypatch.setenv("FAKE_BASALT_LOAD_S", "0.5")
    monkeypatch.setenv("STRATA_LAUNCHER_SYSTEMCTL", str(FAKE_BASALT / "bin" / "systemctl"))
    yield dict(fake_env, home=home, config=str(config), key_file=str(key), log=str(log), unit=BASALT_UNIT, key=BASALT_KEY,
               folder=str(FAKE_BASALT), systemctl=str(FAKE_BASALT / "bin" / "systemctl"))
    stop_basalt_stand_ins(fake_env["port"])


def stop_basalt_stand_ins(port):
    """Ends every stand-in Basalt on this port, however it was started."""
    import subprocess
    subprocess.run([sys.executable, str(FAKE_BASALT / "fake_systemctl.py"), "--user", "stop", BASALT_UNIT], capture_output=True)
    from strata_launcher import serverctl
    serverctl.end_processes([p for p in serverctl.basalt_processes(port) if "fake_basalt" in " ".join(p.cmdline())], wait=5)
