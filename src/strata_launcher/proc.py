"""The one place that starts other programs. It counts them, so the self-test can prove nothing runs away.

Rules kept here:
  - every started program is counted (`spawned`) and tracked while it runs (`active`);
  - a named job ("start", "status", "key" ...) never runs twice at the same time;
  - an API key never reaches the log or the window.
"""

from __future__ import annotations

import locale
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

KEY = re.compile(r"sk-strata-[A-Za-z0-9_\-]+")
KEY_FLAG = re.compile(r"(--api-key[= ])\S+")             # a key typed into a command line (not --api-key-file)


def redact(text: str) -> str:
    return KEY_FLAG.sub(r"\1…", KEY.sub("sk-strata-…", text))


def no_window_flags() -> int:
    """On Windows: do not flash a console window for every command."""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform.startswith("win") else 0


SCOPE = ["systemd-run", "--user", "--scope", "--quiet", "--collect"]
KEEP_ON_OOM = ["-p", "OOMPolicy=continue"]                   # scopes know this from systemd 253 on
_scope_head: list[str] | None = None
_scope_asked = False


def scope_head(runner=None) -> list[str] | None:
    """Linux: the start of a command that runs a program in a systemd scope of its own, or None where that cannot be done.

    systemd-run can be installed and still not usable (a container, a session without a user manager), and an older
    systemd does not know the OOMPolicy setting for scopes. So it is tried once with a command that does nothing:
    first with the setting, then without it. The answer is remembered.
    """
    global _scope_head, _scope_asked
    if not _scope_asked:
        _scope_asked = True
        for head in (SCOPE + KEEP_ON_OOM, SCOPE):
            probe = head + ["--", "true"]
            try:
                if runner is not None:
                    code, _out = runner.capture(probe, timeout=8)
                else:
                    code = subprocess.run(probe, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8).returncode
            except (OSError, subprocess.SubprocessError):
                code = -1
            if code == 0:
                _scope_head = head
                break
    return _scope_head


def own_scope(cmd: list[str], which=shutil.which, head=scope_head, runner=None) -> list[str]:
    """Linux with systemd: run Strata in a scope of its own.

    A program started from the desktop shares one scope with everything it starts. When Linux kills a process
    there for lack of memory, systemd ends the whole scope, the launcher included. In its own scope only Strata ends.
    Where a scope cannot be made, the command is returned as it is and Strata starts the plain way.
    """
    if not (sys.platform.startswith("linux") and which("systemd-run")):
        return cmd
    start = head(runner)
    if not start:
        return cmd
    return list(start) + [f"--unit=strata-launcher-{int(time.time())}", "--"] + cmd


_spawn_lock = threading.Lock()


def clean_frozen_environment() -> None:
    """Linux, packaged program only: give the programs we start the library path the person's system had.

    The packaged program runs with LD_LIBRARY_PATH pointing into its own folder. Strata and the web browser must
    not inherit that, or they would load this program's copies of system libraries instead of their own.
    Changing the variable here does not affect the launcher itself: its libraries are loaded already.
    """
    if not getattr(sys, "frozen", False) or not sys.platform.startswith("linux"):
        return
    original = os.environ.get("LD_LIBRARY_PATH_ORIG")
    if original is not None:
        os.environ["LD_LIBRARY_PATH"] = original
    else:
        os.environ.pop("LD_LIBRARY_PATH", None)


BATCH_ENDINGS = (".cmd", ".bat")
CMD_SPECIAL = "&|<>^"                                      # what cmd.exe reads as part of its own language outside quotes


def batch_problem(cmd: list, windows: bool | None = None) -> str | None:
    """Windows runs a .cmd or .bat file (Strata's command is one there) through cmd.exe, and cmd.exe reads the line
    by its own rules: outside quotes & | < > ^ end or change the command, so the rest of a path such as
    D:\\R&D\\model would be run as a command of its own; %NAME% is replaced by a variable, quoted or not; and a quote
    inside a word cannot be passed on at all. Python puts a word in quotes only when it holds a space. Returns one
    plain sentence when a word of this command would not arrive as written, else None. Nothing is changed about a
    command that is fine, so every start that worked before runs exactly as it did."""
    windows = (os.name == "nt") if windows is None else windows
    if not windows or not cmd or not str(cmd[0]).lower().endswith(BATCH_ENDINGS):
        return None
    for word in (str(w) for w in cmd):
        quoted = not word or any(c in word for c in " \t")
        bad = next((c for c in word if c in "\"%\r\n" or (c in CMD_SPECIAL and not quoted)), None)
        if bad:
            what = {"\"": "a quote mark", "%": "a percent sign", "\r": "a line break", "\n": "a line break"}.get(bad, f"the character {bad}")
            return (f"\"{word}\" holds {what}. {Path(str(cmd[0])).name} is a Windows command file, and Windows would not pass that on as "
                    "written: it reads the character as part of the command. Use a name or folder without & | < > ^ % and quote marks.")
    return None


def popen(cmd: list[str], **kwargs) -> subprocess.Popen:
    """subprocess.Popen for every program the launcher starts.

    A command that Windows would not pass on as written is not run (batch_problem): OSError with the reason.

    Windows, packaged program only: the packaged program tells Windows to look for DLLs in its own folder first, and
    a program started from it would inherit that. So for the moment of the start the setting is taken away, and the
    started program (Strata, with its own Python) finds its own DLLs.
    """
    kwargs.setdefault("creationflags", no_window_flags())
    why = batch_problem(cmd)
    if why:
        raise OSError(why)
    if not (getattr(sys, "frozen", False) and sys.platform.startswith("win")):
        return subprocess.Popen(cmd, **kwargs)
    import ctypes
    kernel32 = ctypes.windll.kernel32
    with _spawn_lock:
        kernel32.SetDllDirectoryW(None)
        try:
            return subprocess.Popen(cmd, **kwargs)
        finally:
            kernel32.SetDllDirectoryW(getattr(sys, "_MEIPASS", None))


def decode(data: bytes) -> str:
    """Program output as text: UTF-8 when it is that, else the system's own encoding, never an error."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode(locale.getpreferredencoding(False) or "utf-8", "replace")


class Busy(Exception):
    """The same job is already running."""


class Runner:
    def __init__(self, log=None):
        self.log = log or (lambda text: None)
        self.spawned = 0
        self.active = 0
        self.most_active = 0
        self._lock = threading.Lock()
        self._jobs: set[str] = set()

    # ----- bookkeeping -----
    def _enter(self, job: str | None):
        with self._lock:
            if job:
                if job in self._jobs:
                    raise Busy(job)
                self._jobs.add(job)
            self.spawned += 1
            self.active += 1
            self.most_active = max(self.most_active, self.active)

    def _leave(self, job: str | None):
        with self._lock:
            self.active -= 1
            if job:
                self._jobs.discard(job)

    def running(self, job: str) -> bool:
        with self._lock:
            return job in self._jobs

    # ----- running things -----
    def _run(self, cmd: list[str], timeout: float | None, on_line=None) -> tuple[int, str]:
        """Runs cmd with its output going to a temporary file, and reads that file while it runs.

        A file, not a pipe: a server that the command leaves running may keep the output open for days. With a pipe
        the launcher would wait for it; with a file it only waits for the command itself to end.
        Returns (exit code, the whole output). Exit code -1: it took too long. -2: it could not start (the output
        is then the reason).
        """
        fd, path = tempfile.mkstemp(prefix="strata-launcher-", suffix=".out")
        text: list[str] = []
        try:
            with os.fdopen(fd, "wb") as out:
                try:
                    p = popen(cmd, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
                except OSError as e:
                    return -2, str(e)
            started, rest, code = time.time(), b"", None
            with open(path, "rb") as f:
                while True:
                    ended = p.poll() is not None
                    chunk = f.read()
                    if chunk:
                        *lines, rest = (rest + chunk).split(b"\n")
                        for raw in lines:
                            line = decode(raw).rstrip("\r")
                            text.append(line)
                            if on_line:
                                on_line(line)
                    if ended:
                        code = p.returncode
                        break
                    if timeout is not None and time.time() - started > timeout:
                        p.kill()
                        p.wait()
                        code = -1
                        break
                    if not chunk:
                        time.sleep(0.05)
            if rest:
                line = decode(rest).rstrip("\r")
                text.append(line)
                if on_line:
                    on_line(line)
            return code, "\n".join(text)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass                                         # still open in a program that kept running: left in the temp folder

    def capture(self, cmd: list[str], timeout: float = 30, job: str | None = None) -> tuple[int, str]:
        """Runs a short command and returns (exit code, its output). Exit code -1: it could not run or took too long.

        The output is returned as it is (it may hold an API key); it is not logged.
        """
        self._enter(job)
        try:
            code, text = self._run(cmd, timeout)
            return (-1, text) if code == -2 else (code, text)
        finally:
            self._leave(job)

    def launch(self, cmd: list[str], log_path: str | None = None, cwd: str | None = None) -> subprocess.Popen:
        """Starts a server that keeps running after this call (Basalt, started with a command). It is counted in
        `spawned` but not in `active`, because nobody waits for it. Its output goes to the end of its log file, in a
        session of its own, so closing the launcher's terminal or desktop session does not end it.
        Raises OSError when it cannot be started."""
        with self._lock:
            self.spawned += 1
        self.log("$ " + redact(" ".join(f'"{c}"' if " " in c else c for c in cmd)))
        out = open(log_path, "ab") if log_path else subprocess.DEVNULL
        try:
            if sys.platform.startswith("win"):
                extra = {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | no_window_flags()}
            else:
                extra = {"start_new_session": True}
            return popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, cwd=cwd or None, **extra)
        finally:
            if out is not subprocess.DEVNULL:
                out.close()

    def stream(self, cmd: list[str], on_line=None, job: str | None = None, timeout: float | None = None) -> int:
        """Runs a command and passes its output on line by line (to on_line, else to the log). Returns the exit code.

        API keys are cut out of every line first.
        """
        self._enter(job)
        try:
            self.log("$ " + redact(" ".join(f'"{c}"' if " " in c else c for c in cmd)))

            def each(line: str):
                line = redact(line).strip()
                if not line:
                    return
                if on_line:
                    on_line(line)                            # the receiver writes it to the log too
                else:
                    self.log(line)
            code, text = self._run(cmd, timeout, each)
            if code == -2:
                self.log(f"could not start: {redact(text)}")
                if on_line:
                    on_line(f"Could not start it: {redact(text)}")
                return -1
            if code == -1:
                self.log("it took too long and was stopped")
            return code
        finally:
            self._leave(job)
