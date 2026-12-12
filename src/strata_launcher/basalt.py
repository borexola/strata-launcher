"""Basalt, the other server the launcher can look after. Pure functions: finding Basalt, reading its files and its
answers, and building its commands. Nothing here starts a program: serverctl.py does that, through proc.Runner.

Basalt answers on its port like Strata does (/health, /metrics), and says which server it is: its /health has
"service": "basalt", Strata's has "service": "strata". Its /metrics and /v1/status need its API key.
"""

from __future__ import annotations

import os
import shlex
import sys
import time
from pathlib import Path

from . import basaltconf
from .command import printable, split_flags
from .metrics import short_gpu
from .paths import is_windows

MIB = 2**20
RELATIVE = ("bin/basalt", "basalt")
WINDOWS_ENDINGS = (".exe", ".cmd", ".bat")
NAMES = {"basalt": "Basalt", "strata": "Strata"}
PHASES = {"reading": "reading the prompt", "generating": "answering"}


def name(server: str) -> str:
    return NAMES.get(server, "Another server")


def systemctl() -> list[str]:
    """The systemctl command. STRATA_LAUNCHER_SYSTEMCTL replaces it (the tests use a stand-in, never the real one)."""
    return [os.environ.get("STRATA_LAUNCHER_SYSTEMCTL") or "systemctl"]


# ---------- which server answers ----------
def kind_of(health) -> str:
    """Which server sent this /health: "basalt", "strata", "unknown" (one that does not say), or "" (no answer)."""
    if not isinstance(health, dict):
        return ""
    service = str(health.get("service") or "").lower()
    return service if service in NAMES else "unknown"


def is_ours(chosen: str, held: str) -> bool:
    """Whether the server on the port is the one the launcher is set to. A server that does not say which it is counts
    as Strata, as it always did: older Strata versions do not say."""
    if not held:
        return True
    if chosen == "basalt":
        return held == "basalt"
    return held in ("strata", "unknown")


def start_refusal(chosen: str, held: str, port) -> str | None:
    """One plain paragraph when the chosen server cannot start because another one holds the port, else None."""
    if chosen != "basalt" and held == "basalt":
        return (f"Basalt is serving on port {port}, so Strata cannot start there. To stop Basalt, choose Basalt under "
                "Server on the Setup tab and press Stop. Nothing was changed.")
    if chosen == "basalt" and held == "strata":
        return (f"Strata is serving on port {port}, so Basalt cannot start there. To stop Strata, choose Strata under "
                "Server on the Setup tab and press Stop. Nothing was changed.")
    if chosen == "basalt" and held in ("unknown", "silent"):
        return (f"Another program holds port {port}, so Basalt cannot start there. Stop that program first, or give "
                "Basalt another port in its config file. Nothing was changed.")
    return None


def stop_refusal(chosen: str, held: str, port) -> str | None:
    """One plain paragraph when Stop would reach the server the launcher is not set to, else None."""
    if chosen != "basalt" and held == "basalt":
        return (f"Basalt is serving on port {port}, not Strata. Stop leaves it alone while the launcher is set to Strata. "
                "To stop Basalt, choose Basalt under Server on the Setup tab.")
    if chosen == "basalt" and held == "strata":
        return (f"Strata is serving on port {port}, not Basalt. Stop leaves it alone while the launcher is set to Basalt. "
                "To stop Strata, choose Strata under Server on the Setup tab.")
    return None


# ---------- Basalt's files ----------
def find_program(folder, platform: str | None = None) -> str | None:
    """The basalt program in a folder (Basalt's folder, its bin folder, or the program itself)."""
    if not folder:
        return None
    p = Path(str(folder).strip().strip('"')).expanduser()
    if p.is_file() and p.name.lower().split(".")[0] == "basalt":
        return str(p)
    if not p.is_dir():
        return None
    for rel in RELATIVE:
        for ending in (WINDOWS_ENDINGS if is_windows(platform) else ("",)):
            c = p / (rel + ending)
            if c.is_file():
                return str(c)
    return None


_configs: dict[str, tuple[float, dict]] = {}


def read_config(path) -> dict:
    """What the launcher needs from Basalt's config file: {"ok", "problem", "missing", "port", "host", "models",
    "model_files"}. "missing": the file is not there (it was moved or deleted, or the path is wrong).

    The answer is kept until the file changes, so the window may ask every second.
    """
    out = {"ok": False, "problem": "", "missing": False, "port": None, "host": "", "models": [], "model_files": []}
    if not path:
        out["problem"] = "No config file is chosen."
        return out
    p = Path(str(path)).expanduser()
    try:
        stamp = p.stat().st_mtime
    except OSError:
        out["problem"], out["missing"] = "The config file is not there.", True
        return out
    kept = _configs.get(str(p))
    if kept and kept[0] == stamp:
        return dict(kept[1])
    try:
        data = basaltconf.parse(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        out["problem"] = f"The config file could not be read ({e})."
        return out
    if not isinstance(data, dict):
        out["problem"] = "The config file is not a Basalt config."
        return out
    server = data.get("server") if isinstance(data.get("server"), dict) else {}
    port = server.get("port")
    out["port"] = port if isinstance(port, int) and not isinstance(port, bool) and 0 < port < 65536 else None
    out["host"] = str(server.get("host") or "")
    for m in data.get("models") or []:
        if not isinstance(m, dict):
            continue
        if m.get("alias"):
            out["models"].append(str(m["alias"]))
        if isinstance(m.get("model"), str) and m["model"]:
            f = Path(m["model"]).expanduser()
            out["model_files"].append(str(f if f.is_absolute() else p.parent / f))
    out["ok"] = True
    _configs[str(p)] = (stamp, dict(out))
    return out


def default_log(cfg: dict) -> str:
    """Basalt's log: the one chosen, else basalt.log beside its config file."""
    b = cfg.get("basalt") or {}
    if b.get("log"):
        return b["log"]
    return str(Path(b["config"]).expanduser().parent / "basalt.log") if b.get("config") else ""


def model_dir(cfg: dict) -> str | None:
    files = read_config((cfg.get("basalt") or {}).get("config")).get("model_files")
    return str(Path(files[0]).parent) if files else None


def read_key(path) -> str | None:
    """The API key in Basalt's key file: its first line. None when there is no file. It is never logged or shown."""
    if not path:
        return None
    try:
        with open(Path(str(path)).expanduser(), encoding="utf-8") as f:
            text = f.read(4096)
    except (OSError, UnicodeDecodeError):
        return None
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return None


# ---------- systemd ----------
def parse_unit(text: str) -> dict:
    """The parts of a systemd unit (the output of `systemctl --user cat`) that say where Basalt is.

    Returns {"exec": [words of ExecStart], "cwd", "log"}. Later lines win, as in systemd (drop-ins come after the unit).
    """
    out = {"exec": [], "cwd": "", "log": ""}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";", "[")) or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if key == "ExecStart" and value:
            value = value.lstrip("-@+!:")
            try:
                out["exec"] = shlex.split(value)
            except ValueError:
                out["exec"] = value.split()
        elif key == "WorkingDirectory":
            out["cwd"] = value.lstrip("-")
        elif key in ("StandardOutput", "StandardError"):
            for prefix in ("append:", "file:", "truncate:"):
                if value.startswith(prefix) and (key == "StandardOutput" or not out["log"]):
                    out["log"] = value[len(prefix):]
    return out


def flag(words: list[str], name_: str) -> str | None:
    for i, w in enumerate(words):
        if w == name_ and i + 1 < len(words):
            return words[i + 1]
        if w.startswith(name_ + "="):
            return w[len(name_) + 1:]
    return None


def plain(value: str, home: str | None = None) -> str | None:
    """A path as a systemd unit writes it, as a plain path: %h is the home folder and %% a percent sign. None when it
    holds something only systemd can fill in (another % placeholder, or a $VARIABLE)."""
    text = value.replace("%%", "\0").replace("%h", home or str(Path.home()))
    return None if "%" in text or "$" in text else text.replace("\0", "%")


def fields_from_unit(text: str, home: str | None = None) -> dict:
    """The Setup tab's Basalt fields that a systemd unit tells: {"folder", "config", "key_file", "log"}; only those found.
    A path the launcher cannot work out for certain is left out, never guessed."""
    unit = parse_unit(text)
    words, out = unit["exec"], {}
    if not words:
        return out
    cwd_text = plain(unit["cwd"], home) if unit["cwd"] and unit["cwd"] != "~" else None
    cwd = Path(cwd_text).expanduser() if cwd_text else None
    cwd_unknown = bool(unit["cwd"]) and unit["cwd"] != "~" and cwd_text is None

    def absolute(value: str) -> str | None:
        value = plain(value, home)
        if value is None:
            return None
        p = Path(value).expanduser()
        if p.is_absolute() or cwd is None:
            return None if cwd_unknown and not p.is_absolute() else str(p)
        return str(cwd / p)
    program = absolute(words[0])
    if program and Path(program).name.lower().split(".")[0] == "basalt":
        program = Path(program)
        out["folder"] = str(program.parent.parent if program.parent.name == "bin" else program.parent)
    for key, name_ in (("config", "--config"), ("key_file", "--api-key-file"), ("log", "")):
        value = flag(words, name_) if name_ else unit["log"]
        value = absolute(value) if value else None
        if value:
            out[key] = value
    return out


# What a unit can tell, in the words the window uses.
UNIT_FIELDS = {"folder": "the program folder", "config": "the config file", "key_file": "the API-key file", "log": "the log file"}


def same_path(a, b) -> bool:
    def norm(v):
        v = str(v or "").strip()
        return os.path.normpath(os.path.expanduser(v)) if v else ""
    return norm(a) == norm(b)


def follow_unit(b: dict, found: dict) -> tuple[dict, dict]:
    """The Basalt choices with the folder and files that its systemd unit names put in place of the saved ones: the
    service is what starts Basalt, so its file is right and a saved path that differs is out of date.
    Returns (the choices, {field: (the saved path, the service's path)} for each field that differed)."""
    out, changes = dict(b), {}
    for key in UNIT_FIELDS:
        if found.get(key) and not same_path(b.get(key), found[key]):
            changes[key] = (str(b.get(key) or ""), found[key])
            out[key] = found[key]
    return out, changes


def drift_text(unit: str, changes: dict, short=str) -> str:
    """One plain sentence about what the service starts Basalt with, where the launcher had something else."""
    parts = [f"{UNIT_FIELDS[key]} {short(now)}" + (f" (the launcher had {short(was)})" if was else "")
             for key, (was, now) in changes.items()]
    return f"{unit} starts Basalt with " + ", ".join(parts) + ". The launcher now uses the same."


def unit_command(cfg: dict, verb: str) -> list[str]:
    """systemctl --user start|stop|restart|is-active|cat UNIT."""
    return systemctl() + ["--user", verb, (cfg.get("basalt") or {}).get("unit", "").strip()]


# ---------- a command the launcher runs ----------
def direct_command(cfg: dict, windows: bool | None = None, platform: str | None = None) -> list[str]:
    """What the launcher runs to start Basalt itself: the command typed on the Setup tab, else
    <program> serve --config <config> [--api-key-file <key file>]. An empty list: not enough is chosen yet."""
    b = cfg.get("basalt") or {}
    typed = split_flags(b.get("command", ""), windows)
    if typed:
        return typed
    program = find_program(b.get("folder"), platform)
    if not program or not b.get("config"):
        return []
    cmd = [program, "serve", "--config", b["config"]]
    if b.get("key_file"):
        cmd += ["--api-key-file", b["key_file"]]
    return cmd


def problem(cfg: dict, platform: str | None = None) -> str | None:
    """One plain sentence when Basalt cannot be started with these choices yet, else None."""
    b = cfg.get("basalt") or {}
    if b.get("how") == "systemd":
        if not (platform or sys.platform).startswith("linux"):
            return "A systemd service is a Linux thing. Choose \"With a command the launcher runs\" on the Setup tab."
        if not b.get("unit", "").strip():
            return "Enter the name of Basalt's systemd service on the Setup tab first (for example basalt.service)."
        return None
    if direct_command(cfg, platform=platform):
        return None
    if not find_program(b.get("folder"), platform):
        return "Choose Basalt's program folder (the one with bin/basalt in it) on the Setup tab first."
    return "Choose Basalt's config file on the Setup tab first."


def start_text(cfg: dict, platform: str | None = None) -> str:
    """The Setup tab's preview of what Start and Stop run."""
    b = cfg.get("basalt") or {}
    if b.get("how") == "systemd":
        if not b.get("unit", "").strip():
            return "Enter the name of Basalt's systemd service first."
        return (printable(unit_command(cfg, "start")) + "\n" + printable(unit_command(cfg, "stop")) + "   (Stop)\n"
                + printable(unit_command(cfg, "restart")) + "   (Restart)")
    cmd = direct_command(cfg, platform=platform)
    if not cmd:
        return "Choose Basalt's program folder and config file first."
    return printable(cmd) + "\nStop ends the Basalt that serves on the port."


# ---------- Basalt's answers, in the shape the window reads ----------
def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def normalize(m, status=None) -> dict | None:
    """Basalt's /metrics (and /v1/status, when there is one) in the shape of Strata's /metrics, so the Performance tab
    reads both the same way. Fields with no match in Strata are kept under "basalt"."""
    if not isinstance(m, dict):
        return None
    status = status if isinstance(status, dict) else {}
    live = m.get("live") if isinstance(m.get("live"), dict) else {}
    slots = live.get("slots") if isinstance(live.get("slots"), dict) else {}
    state = str(live.get("state") or "idle")
    busy = state in PHASES
    out_live = {"state": "generating" if busy else "idle", "running": (slots.get("active") or 1) if busy else 0,
                "queued": live.get("queued") or 0, "parallel": slots.get("total"),
                "phase": (live.get("phase") or PHASES[state]) if busy else None,
                "generated": live.get("generated") if busy else None, "elapsed_s": live.get("elapsed_s") if busy else None,
                "tok_s": live.get("tok_s") if busy else None, "prompt_tokens": live.get("prompt_tokens") if busy else None,
                "prompt_read": None, "prompt_total": None}

    eng = m.get("engine") if isinstance(m.get("engine"), dict) else {}
    hw = m.get("hardware") if isinstance(m.get("hardware"), dict) else {}
    static = m.get("hardware_static") if isinstance(m.get("hardware_static"), dict) else {}
    names = {g.get("index"): g.get("name") for g in static.get("gpus") or [] if isinstance(g, dict)}
    cards, experts, kv, link, by_card = [], [], None, None, {}
    for g in hw.get("gpus") or []:
        if not isinstance(g, dict) or not _num(g.get("mem_total")):
            continue
        index = g.get("index") if isinstance(g.get("index"), int) else len(cards)
        used = _num(g.get("mem_used"))
        cards.append({"index": index, "name": short_gpu(str(names.get(index) or "Graphics card")), "util": _num(g.get("util")),
                      "used": used / MIB if used is not None else None, "total": g["mem_total"] / MIB,
                      "temp": _num(g.get("temp")), "power": _num(g.get("power"))})
        parts = g.get("vram_parts") if isinstance(g.get("vram_parts"), dict) else {}
        experts.append(_num(parts.get("experts")) or 0)
        # Every card's own figures under its own number: the main card need not be the first one, nor card 0.
        # Basalt numbers the cards as the driver does (NVML's index), and gives no parts for a card its engine does not use.
        by_card[index] = {"model_mib": (_num(parts.get("experts")) or 0) / MIB, "kv_mib": (_num(parts.get("kv")) or 0) / MIB,
                          "link_gbps": _num(g.get("h2d_gbps"))}
        if kv is None:
            kv = _num(parts.get("kv"))
        if link is None:
            link = _num(g.get("h2d_gbps"))
    concurrency = status.get("concurrency") if isinstance(status.get("concurrency"), dict) else {}
    out_eng = {"model": eng.get("model"), "max_context": eng.get("max_context") or (status.get("context") or {}).get("native"),
               "version": status.get("engine") or eng.get("version"), "server": "basalt",
               "conversation_cache_slots": slots.get("total") or concurrency.get("serving")}
    if experts and any(experts):
        own = _num(eng.get("expert_cache_primary_mib"))      # Basalt's own figure for its main card, when it gives one
        out_eng["expert_cache_primary_mib"] = own if own else max(experts) / MIB
        out_eng["expert_cache_mib"] = sum(experts) / MIB
        out_eng["by_card"] = by_card
    ram_parts = hw.get("ram_parts") if isinstance(hw.get("ram_parts"), dict) else {}
    if _num(ram_parts.get("experts")):                       # the part of the model the engine keeps in RAM, in bytes
        out_eng["ram_experts_mib"] = ram_parts["experts"] / MIB
    if kv:
        out_eng["slots_mib"] = kv / MIB
    if link:
        out_eng["link_gbps"] = link
    if _num(status.get("started")):
        out_eng["started"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(status["started"]))

    requests = []
    for r in m.get("requests") or []:
        if not isinstance(r, dict):
            continue
        tokens, tps = r.get("output_tokens") or 0, _num(r.get("decode_tok_s"))
        prompt, reused = r.get("prompt_tokens") or 0, r.get("reused") or 0
        requests.append({**r, "decode_ms": tokens * 1000.0 / tps if tps and tokens else 0.0,
                         "prompt_read": max(0, prompt - reused), "file_mb": None})

    first = cards[0] if cards else {}
    hardware = {"cards": cards}
    if first:
        hardware.update(gpu_util=first["util"], gpu_mem_used=(first["used"] or 0) * MIB, gpu_mem_total=first["total"] * MIB,
                        gpu_temp=first["temp"], gpu_power=first["power"])
    return {"engine": out_eng, "live": out_live, "requests": requests, "totals": m.get("totals") or {},
            "hardware": hardware, "hardware_static": {"gpu_name": names.get(first.get("index")) if first else None,
                                                      "cpu_name": static.get("cpu_name")},
            "basalt": {"state": state, "load": live.get("load"), "uptime_s": status.get("uptime_s"),
                       "models": [x.get("id") for x in m.get("models") or [] if isinstance(x, dict)]}}
