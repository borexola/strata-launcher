#!/usr/bin/env python3
"""A stand-in for `systemctl --user`, for tests only. It is NOT systemd: it knows only the units written as files in
$FAKE_BASALT_HOME/units and runs each one's ExecStart as a plain program in a session of its own.

  systemctl --version
  systemctl --user start|stop|restart|is-active|cat UNIT

It reads ExecStart, WorkingDirectory and StandardOutput=append:FILE. Like systemd with Type=simple, `start` returns
as soon as the program runs; `stop` sends SIGTERM and waits for the program to end.
"""

from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

VERSION = "systemd 0 (stand-in for tests; this is not systemd)"


def home() -> Path:
    p = Path(os.environ.get("FAKE_BASALT_HOME") or Path(tempfile.gettempdir()) / "fake-basalt")
    (p / "units").mkdir(parents=True, exist_ok=True)
    return p


def state() -> dict:
    try:
        return json.loads((home() / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(data: dict) -> None:
    (home() / "state.json").write_text(json.dumps(data), encoding="utf-8")


def alive(pid) -> bool:
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


def unit_text(unit: str) -> str | None:
    try:
        return (home() / "units" / unit).read_text(encoding="utf-8")
    except OSError:
        return None


def parse(text: str) -> dict:
    out = {"exec": [], "cwd": None, "log": None}
    for line in text.splitlines():
        key, _, value = line.strip().partition("=")
        if key == "ExecStart":
            out["exec"] = shlex.split(value)
        elif key == "WorkingDirectory":
            out["cwd"] = value
        elif key == "StandardOutput" and value.startswith("append:"):
            out["log"] = value[len("append:"):]
    return out


def start(unit: str) -> int:
    text = unit_text(unit)
    if text is None:
        print(f"Failed to start {unit}: Unit {unit} not found.", file=sys.stderr)
        return 5
    runs = state()
    if alive(runs.get(unit, {}).get("pid")):
        return 0
    u = parse(text)
    out = open(u["log"], "ab") if u["log"] else subprocess.DEVNULL
    try:
        p = subprocess.Popen(u["exec"], cwd=u["cwd"] or None, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
    finally:
        if out is not subprocess.DEVNULL:
            out.close()
    runs[unit] = {"pid": p.pid, "wanted": "active"}
    save(runs)
    return 0


def stop(unit: str) -> int:
    if unit_text(unit) is None:
        print(f"Failed to stop {unit}: Unit {unit} not loaded.", file=sys.stderr)
        return 5
    runs = state()
    pid = runs.get(unit, {}).get("pid")
    if alive(pid):
        os.kill(pid, signal.SIGTERM)
        for _ in range(200):
            if not alive(pid):
                break
            time.sleep(0.05)
        else:
            os.kill(pid, signal.SIGKILL)
    runs[unit] = {"pid": None, "wanted": "inactive"}
    save(runs)
    return 0


def is_active(unit: str) -> int:
    run = state().get(unit, {})
    if alive(run.get("pid")):
        print("active")
        return 0
    print("failed" if run.get("wanted") == "active" else "inactive")
    return 3


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["--version"]:
        print(VERSION)
        return 0
    args = [a for a in args if a not in ("--user", "--quiet", "--no-pager")]
    if len(args) != 2:
        print("The stand-in knows: systemctl --user start|stop|restart|is-active|cat UNIT", file=sys.stderr)
        return 2
    verb, unit = args
    if verb == "start":
        return start(unit)
    if verb == "stop":
        return stop(unit)
    if verb == "restart":
        stop(unit)
        return start(unit)
    if verb == "is-active":
        return is_active(unit)
    if verb == "cat":
        text = unit_text(unit)
        if text is None:
            print(f"No files found for {unit}.", file=sys.stderr)
            return 1
        print(f"# {home() / 'units' / unit}\n{text}")
        return 0
    print(f"The stand-in does not know: systemctl {verb}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
