"""Which server holds the port, and starting and stopping Basalt. Used by the window and by the command line.

Strata is started and stopped by its own `strata launch` (see command.py). Basalt is started either as a systemd user
service (systemctl --user start|stop|restart) or with a command the launcher runs; then Stop ends the Basalt program
that listens on the port. Every program goes through proc.Runner, so the self-test counts it.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import psutil

from . import basalt, options
from .proc import Busy, Runner, own_scope
from .sampler import http_json

LOAD_LIMIT = 15 * 60             # how long a start may take to load the model
UNIT_CHECK_EVERY = 10            # seconds between `systemctl --user is-active` questions while Basalt loads
LAZY_AFTER = 30                  # Basalt that answers "not loaded, not loading" this long loads at its first request


def url_for(cfg: dict, opts: dict) -> str:
    """The address of the chosen server. Basalt's port comes from its config file, when that says one."""
    values = dict(cfg.get("values") or {})
    if cfg.get("server") == "basalt":
        port = basalt.read_config((cfg.get("basalt") or {}).get("config")).get("port")
        if port:
            values["port"] = port
    return options.address(opts, values)


def port_of(url: str) -> int | None:
    m = re.search(r":(\d+)$", (url or "").rstrip("/"))
    return int(m.group(1)) if m else None


def holder(url: str, timeout: float = 1.5) -> str:
    """Who holds the port now: "basalt", "strata", "unknown" (a server that does not say which it is), "silent"
    (something accepts connections but gives no answer), or "" (nothing: the port is free)."""
    status, h = http_json(url + "/health", timeout=timeout)
    if status == 200 and isinstance(h, dict):
        return basalt.kind_of(h)
    parts = urlsplit(url)
    try:
        with socket.create_connection((parts.hostname or "127.0.0.1", parts.port or 80), timeout=0.5):
            return "silent"
    except OSError:
        return ""


def basalt_processes(port: int | None) -> list:
    """The Basalt programs that listen on this port (normally one). Only this person's programs can be seen."""
    if not port:
        return []
    try:
        conns = psutil.net_connections(kind="tcp")
    except (psutil.Error, OSError):
        return []
    out = []
    for pid in {c.pid for c in conns if c.pid and c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port}:
        try:
            p = psutil.Process(pid)
            words = " ".join(p.cmdline()).lower()
        except psutil.Error:
            continue
        if "basalt" in words or "serve.server" in words:
            out.append(p)
    return out


def basalt_servers(config) -> list:
    """This person's Basalt servers that were started with this config file, whatever port they serve on. After the
    port in the file was changed, the Basalt that still runs is found this way and not by the port."""
    if not config:
        return []
    want = os.path.realpath(os.path.expanduser(str(config)))
    out = []
    for p in psutil.process_iter(["cmdline"]):
        try:
            words = p.info.get("cmdline") or []
            value = basalt.flag(words, "--config")
            text = " ".join(words).lower()
            if not value or "--serve" in words or ("basalt" not in text and "serve.server" not in text):
                continue
            path = value if os.path.isabs(os.path.expanduser(value)) else os.path.join(p.cwd(), value)
            if os.path.realpath(os.path.expanduser(path)) == want:
                out.append(p)
        except (psutil.Error, OSError):
            continue
    return out


def unit_of(pid: int, proc_root: str = "/proc") -> str:
    """Linux: the systemd user service a program runs in (from its cgroup), or "" when it runs in none."""
    try:
        with open(f"{proc_root}/{pid}/cgroup", encoding="utf-8") as f:
            for line in f:
                path = line.rstrip("\n").split(":", 2)[-1]
                if "/user@" in path:
                    last = path.rstrip("/").rsplit("/", 1)[-1]
                    if last.endswith(".service") and not last.startswith("user@"):
                        return last
    except OSError:
        pass
    return ""


UNIT_FOLDERS = ("~/.config/systemd/user", "~/.local/share/systemd/user", "/etc/systemd/user", "/usr/lib/systemd/user")


def runs_basalt(unit: str, folders=UNIT_FOLDERS) -> bool:
    """Whether a service is Basalt's: its name says so, or its unit file starts Basalt. A program started from a
    terminal inherits that terminal's group, which may be some other service; that one is not taken for Basalt's."""
    if "basalt" in unit.lower():
        return True
    for folder in folders:
        try:
            text = (Path(folder).expanduser() / unit).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        return "basalt" in " ".join(basalt.parse_unit(text)["exec"]).lower()
    return False


def describe_basalt(port: int | None) -> dict:
    """What the Basalt serving on this port tells about itself: {"unit", "folder", "config", "key_file", "log"}, only
    the parts found. Read from its command line, its cgroup and where its output goes; nothing is started or asked."""
    procs = basalt_processes(port)
    if not procs:
        return {}
    p, out = procs[0], {}
    try:
        words, cwd = p.cmdline(), p.cwd()
    except psutil.Error:
        return {}

    def absolute(value: str) -> str:
        v = Path(value).expanduser()
        return str(v if v.is_absolute() else Path(cwd) / v)
    for key, name in (("config", "--config"), ("key_file", "--api-key-file")):
        value = basalt.flag(words, name)
        if value:
            out[key] = absolute(value)
    program = basalt.flag(words, "--engine-bin") or (words[0] if words and Path(words[0]).name.lower().split(".")[0] == "basalt" else "")
    if program:
        prog = Path(absolute(program))
        out["folder"] = str(prog.parent.parent if prog.parent.name == "bin" else prog.parent)
    if sys.platform.startswith("linux"):
        unit = unit_of(p.pid)
        if unit and runs_basalt(unit):
            out["unit"] = unit
        try:
            log = os.readlink(f"/proc/{p.pid}/fd/1")
            if log.startswith("/") and not log.startswith("/dev/") and os.path.isfile(log):
                out["log"] = log
        except OSError:
            pass
    return out


def ask_unit(cfg: dict, runner: Runner) -> tuple[int, str] | None:
    """Asks systemd for the file of Basalt's service (systemctl --user cat): (exit code, the file). One short program
    that changes nothing. None: Basalt is not started by a service here, or the same question is still being asked."""
    b = cfg.get("basalt") or {}
    if b.get("how") != "systemd" or not b.get("unit", "").strip() or not sys.platform.startswith("linux"):
        return None
    try:
        return runner.capture(basalt.unit_command(cfg, "cat"), timeout=15, job="unit-cat")
    except Busy:
        return None


def follow_unit(cfg: dict, answer: tuple[int, str] | None) -> tuple[dict, dict]:
    """The settings with the folder and files that Basalt's service names (see basalt.follow_unit), and what differed
    from the saved ones. An answer that could not be read changes nothing."""
    found = basalt.fields_from_unit(answer[1]) if answer and answer[0] == 0 else {}
    b, changes = basalt.follow_unit(cfg.get("basalt") or {}, found)
    return (dict(cfg, basalt=b) if changes else cfg), changes


def end_processes(procs: list, wait: float = 60.0) -> None:
    """Asks each program to end (as systemd would: a polite signal first), and ends what is left after `wait` seconds,
    the programs they started included."""
    family = []
    for p in procs:
        try:
            family += p.children(recursive=True)
        except psutil.Error:
            pass
    for p in procs:
        try:
            p.terminate()
        except psutil.Error:
            pass
    _gone, alive = psutil.wait_procs(procs, timeout=wait)
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(alive, timeout=5)
    rest = [c for c in family if c.is_running()]
    _gone, alive = psutil.wait_procs(rest, timeout=5)
    for c in alive:
        try:
            c.kill()
        except psutil.Error:
            pass


class BasaltControl:
    """Start, stop and restart Basalt the way the Setup tab says. Each call returns (worked, a sentence for the person)."""

    def __init__(self, runner: Runner | None = None):
        self.runner = runner or Runner()
        self.launched: list[subprocess.Popen] = []       # Basalt programs this launcher started with a command

    def reap(self):
        """Collects the started programs that have ended, so no dead entry stays in the process list."""
        for p in list(self.launched):
            if p.poll() is not None:
                self.launched.remove(p)

    def unit_active(self, cfg: dict) -> bool:
        """Whether systemd says Basalt's service runs now (systemctl --user is-active)."""
        try:
            _code, out = self.runner.capture(basalt.unit_command(cfg, "is-active"), timeout=10, job="unit-state")
        except Busy:
            return False
        return out.strip().splitlines()[-1:] == ["active"]

    def start(self, cfg: dict, url: str, say=print, restart: bool = False, left: str = "") -> tuple[bool, str]:
        """Starts Basalt, or restarts it when it runs. `left`: the address where Basalt still serves after its port was
        changed in its config file. A Basalt that runs with this config is never left running beside a new one: a
        service that is active is restarted, and a program started by the launcher is ended first."""
        b = cfg.get("basalt") or {}
        log = basalt.default_log(cfg)
        if b.get("how") == "systemd":
            unit = b.get("unit", "").strip()
            if not restart and self.unit_active(cfg):
                say(f"{unit} runs already, so it is restarted: Basalt reads its config file when it starts.")
                restart = True
            verb = "restart" if restart else "start"
            code = self.runner.stream(basalt.unit_command(cfg, verb), say, job="launch", timeout=120)
            if code != 0:
                return False, (f"systemd did not {verb} {unit}. Its answer is in the Log tab; "
                               f"systemctl --user status {unit} says more.")
            return self.wait_ready(cfg, url, say, None, log)
        if restart or left:
            ok, message = self.stop(cfg, left or url, say)
            if not ok:
                return False, message
        cmd = basalt.direct_command(cfg)
        if not cmd:
            return False, basalt.problem(cfg) or "Basalt's command is not chosen yet."
        if not b.get("command", "").strip():                 # the launcher's own command: the config file names the Basalt to look for
            still = basalt_servers(b.get("config"))
            if still:
                say(f"A Basalt started with this config file still runs (program {', '.join(str(p.pid) for p in still)}), "
                    "on another port than the file says now. It is stopped first.")
                end_processes(still)
        if cfg.get("own_scope", True):
            cmd = own_scope(cmd, runner=self.runner)
        where = Path(b["config"]).expanduser().parent if b.get("config") else (Path(b["folder"]).expanduser() if b.get("folder") else None)
        if log:
            try:
                Path(log).expanduser().parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
        try:
            p = self.runner.launch(cmd, str(Path(log).expanduser()) if log else None, str(where) if where and where.is_dir() else None)
        except OSError as e:
            return False, f"Basalt could not be started: {e}"
        self.launched.append(p)
        return self.wait_ready(cfg, url, say, p, log)

    def wait_ready(self, cfg: dict, url: str, say, proc, log: str) -> tuple[bool, str]:
        """Waits until Basalt has loaded its model. It answers on its port while it loads, and says how far it is."""
        unit = (cfg.get("basalt") or {}).get("unit", "").strip()
        where = f"Its messages are in {log}." if log else (f"journalctl --user -u {unit} has its messages." if unit else "")
        t0 = time.time()
        next_check, shown, lazy_since = t0 + UNIT_CHECK_EVERY, -1, None
        while time.time() - t0 < LOAD_LIMIT:
            status, h = http_json(url + "/health")
            if status == 200 and isinstance(h, dict):
                kind = basalt.kind_of(h)
                if kind != "basalt":
                    return False, f"{basalt.name(kind)} answers on port {port_of(url)}, not Basalt. Check the port in Basalt's config file."
                if h.get("loaded") is not False and not h.get("loading"):
                    return True, f"Basalt is ready at {url}"
                if not h.get("loading"):
                    lazy_since = lazy_since or time.time()
                    if time.time() - lazy_since > LAZY_AFTER:
                        return True, f"Basalt is ready at {url}. It loads the model at the first request."
                else:
                    lazy_since = None
                pct = h.get("percent")
                if isinstance(pct, (int, float)) and int(pct) // 10 > shown:
                    shown = int(pct) // 10
                    say(f"Basalt is loading the model: {pct:.0f}%")
            if proc is not None and proc.poll() is not None:
                self.reap()
                return False, f"Basalt ended while it was starting (exit code {proc.returncode}). {where}".strip()
            if proc is None and unit and time.time() >= next_check:
                next_check = time.time() + UNIT_CHECK_EVERY
                try:
                    _code, out = self.runner.capture(basalt.unit_command(cfg, "is-active"), timeout=10, job="unit-state")
                except Busy:
                    out = ""
                state = out.strip().splitlines()[-1].strip() if out.strip() else ""
                if state in ("failed", "inactive"):
                    return False, f"The service {unit} is {state}: Basalt did not start. {where}".strip()
            time.sleep(0.5)
        return False, f"Basalt did not finish loading in {LOAD_LIMIT // 60} minutes. {where}".strip()

    def stop(self, cfg: dict, url: str, say=print) -> tuple[bool, str]:
        b = cfg.get("basalt") or {}
        port = port_of(url)
        if b.get("how") == "systemd":
            unit = b.get("unit", "").strip()
            code = self.runner.stream(basalt.unit_command(cfg, "stop"), say, job="launch", timeout=150)
            if code != 0:
                return False, f"systemd did not stop {unit}. Its answer is in the Log tab; systemctl --user status {unit} says more."
        else:
            found = basalt_processes(port)
            if not found:
                self.reap()
                if holder(url) == "basalt":
                    return False, (f"Basalt answers on port {port}, but the launcher cannot see its program (another user "
                                   "may have started it). Stop it the way it was started.")
                return True, "Basalt is not running."
            say(f"Stopping Basalt (program {', '.join(str(p.pid) for p in found)}) …")
            if os.name == "nt":                              # psutil: on Windows "terminate" ends a program at once, there is no polite signal
                say("Windows gives a program without a window no polite stop signal, so Basalt is ended at once, without its own closing steps.")
            end_processes(found)
            if not b.get("command", "").strip():             # on Windows `basalt serve` runs the server as a child: the parent must not stay behind
                left = [p for p in basalt_servers(b.get("config")) if p.is_running()]
                if left:
                    end_processes(left, wait=10)
        for _ in range(60):                                  # the port is free once the server has let go of it
            if holder(url, timeout=0.5) != "basalt":
                break
            time.sleep(0.25)
        self.reap()
        if holder(url, timeout=0.5) == "basalt":
            return False, f"Basalt still answers on port {port}. It may have been started another way than the Setup tab says."
        return True, "Basalt is stopped. Its memory is free again."
