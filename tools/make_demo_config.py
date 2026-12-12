#!/usr/bin/env python3
"""Writes a settings folder that points the launcher at a stand-in server: Strata's (tools/fake_strata) or Basalt's.

    python tools/make_demo_config.py FOLDER [--port 18431] [--access local|lan] [--server basalt [--how command|systemd]]

Then run the launcher with STRATA_LAUNCHER_CONFIG_DIR=FOLDER. Used by the self-test, the screenshots and manual tries.
Nothing here touches a real Strata, a real Basalt or the real systemd.

With --server basalt the launcher is set to the stand-in Basalt (tools/fake_basalt). Its config, key file, log and a
systemd unit for the stand-in systemctl are written to FOLDER/basalt. For --how systemd, also set the two variables
this prints, so the launcher asks the stand-in systemctl and never the real one.
"""
import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def basalt_stand_in(home: Path, port: int, how: str) -> dict:
    """The stand-in Basalt's files, and the launcher's Basalt settings that point at them."""
    (home / "units").mkdir(parents=True, exist_ok=True)
    config, key, log = home / "basalt.json", home / "api-key", home / "basalt.log"
    config.write_text(json.dumps({"version": 2, "models": [{"alias": "demo-basalt-q3", "model": "models/demo.basalt", "parallel": 2}],
                                  "engine": {"max-context": 65536}, "server": {"host": "127.0.0.1", "port": port}}, indent=1), encoding="utf-8")
    key.write_text("stand-in-basalt-key-0000\n", encoding="utf-8")
    program = HERE / "fake_basalt" / "bin" / ("basalt.cmd" if os.name == "nt" else "basalt")
    (home / "units" / "stand-in-basalt.service").write_text(
        "[Unit]\nDescription=Stand-in Basalt for tests\n\n[Service]\nType=simple\n"
        f"WorkingDirectory={home}\nExecStart={program} serve --config {config} --api-key-file {key}\n"
        f"StandardOutput=append:{log}\nStandardError=append:{log}\n", encoding="utf-8")
    return {"folder": str(HERE / "fake_basalt"), "config": str(config), "key_file": str(key), "log": str(log), "how": how,
            "unit": "stand-in-basalt.service" if how == "systemd" else "", "command": ""}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--port", type=int, default=18431)
    ap.add_argument("--access", default="local")
    ap.add_argument("--no-strata", action="store_true", help="leave the Strata folder unset, to try the first run")
    ap.add_argument("--server", choices=("strata", "basalt"), default="strata")
    ap.add_argument("--how", choices=("command", "systemd"), default="command", help="how the stand-in Basalt is started")
    a = ap.parse_args()
    folder = Path(a.folder)
    folder.mkdir(parents=True, exist_ok=True)
    command = HERE / "fake_strata" / "bin" / ("strata.cmd" if os.name == "nt" else "strata")
    cfg = {"version": 2, "strata_command": "" if a.no_strata else str(command),
           "source": {"kind": "model", "family": "", "model": "demo-q4", "model_path": "", "preset": "", "data_dir": ""},
           "preset_name": "Strata Launcher", "values": {"context": "32k", "parallel": "2", "access": a.access, "port": a.port},
           "check_updates": False, "nvidia_smi": str(HERE / "fake_strata" / "nvidia-smi.py")}
    if a.server == "basalt":
        cfg["server"], cfg["basalt"] = "basalt", basalt_stand_in(folder / "basalt", a.port, a.how)
        cfg["check_strata_updates"] = False
    (folder / "config.json").write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    print(folder / "config.json")
    if a.server == "basalt" and a.how == "systemd":
        print(f"export STRATA_LAUNCHER_SYSTEMCTL={HERE / 'fake_basalt' / 'bin' / 'systemctl'}")
        print(f"export FAKE_BASALT_HOME={folder / 'basalt'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
