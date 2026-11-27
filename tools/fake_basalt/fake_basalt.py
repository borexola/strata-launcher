#!/usr/bin/env python3
"""A stand-in for Basalt, for tests and screenshots. It is NOT Basalt: it loads no model and every figure is made up.

  basalt --version
  basalt serve --config CONFIG.json [--api-key-file FILE]

`serve` runs in the foreground like Basalt's server: it reads the port and the model's name from the config, answers
/health at once (with "loading" and a percent while it pretends to load), then /metrics and /v1/status in Basalt's
shape (both need the key when a key file is given), and pretends to answer one request after another. It writes its
log to its output in Basalt's wording, and ends cleanly on SIGTERM.

Environment switches for tests: FAKE_BASALT_LOAD_S (pretend loading time, default 1.0), FAKE_BASALT_FAIL=1 (the load
fails and the program ends), FAKE_BASALT_HOLD (stay in one phase: idle, reading, generating). SIGUSR1 pretends
that the engine ended: the server keeps answering, with no model loaded.
"""

from __future__ import annotations

import json
import os
import random
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VERSION = "basalt 0.0.0 (stand-in for tests; this is not Basalt)"
CYCLE = (("idle", 5.0), ("reading", 2.0), ("generating", 8.0))
SPEED = 120.0                                                # made-up tokens per second
GIB = 2**30


def say(line: str) -> None:
    print(line, flush=True)


class World:
    def __init__(self, cfg: dict, key: str | None):
        self.cfg, self.key = cfg, key
        model = (cfg.get("models") or [{}])[0]
        self.model = str(model.get("alias") or "demo-basalt-model")
        self.slots = int(model.get("parallel") or 1)
        self.context = int((cfg.get("engine") or {}).get("max-context") or 65536)
        self.port = int((cfg.get("server") or {}).get("port") or 8080)
        self.load_s = float(os.environ.get("FAKE_BASALT_LOAD_S", "1.0"))
        self.hold = os.environ.get("FAKE_BASALT_HOLD", "")
        self.t0 = time.time()
        self.loaded_at = None
        self.engine_gone = False
        self.rng = random.Random(11)
        self.requests: list[dict] = []
        self.totals = {"prompt_tokens": 0, "output_tokens": 0}
        self.cycle_no = -1
        self.lock = threading.Lock()

    # ----- loading -----
    def loading(self) -> bool:
        return self.loaded_at is None

    def percent(self):
        return None if not self.loading() else min(99, int(100 * (time.time() - self.t0) / max(0.01, self.load_s)))

    def load(self):
        say("[server] legend   pp=prompt read  tg=generation  c=cached  acc=drafts accepted  (stand-in for tests)")
        say(f"[server] {self.model}  ctx={self.context}  (this is a stand-in, not Basalt)")
        say(f"[server] ready    http://127.0.0.1:{self.port}/v1  openai+anthropic  stats http://127.0.0.1:{self.port}/ api-key={'on' if self.key else 'off'}")
        say("[server] planning weight allocation")
        time.sleep(self.load_s)
        if os.environ.get("FAKE_BASALT_FAIL"):
            say(f"[server] error: {self.model} did not load: the engine stopped while loading (this failure is pretended, for a test)")
            os._exit(1)
        say(f"[server] loaded   12.4GiB {self.load_s:.1f}s  cuda0=9.8GiB ram=2.6GiB")
        say(f"[server] weights  loaded, ctx={self.context} images=off")
        self.loaded_at = time.time()

    # ----- what it is doing -----
    def phase(self):
        if self.loading():
            return "loading", 0.0, 1.0, -1
        if self.engine_gone:
            return "unloaded", 0.0, 1.0, -1
        if self.hold:
            return self.hold, 1.0 + (time.time() - self.loaded_at) % 5.0, 8.0, 0
        el = time.time() - self.loaded_at
        total = sum(d for _, d in CYCLE)
        n, at = int(el // total), el % total
        for name, dur in CYCLE:
            if at < dur:
                return name, at, dur, n
            at -= dur
        return "idle", 0.0, 1.0, n

    def tick(self):
        _name, _at, _dur, n = self.phase()
        if self.hold or n < 0:
            return
        with self.lock:
            due = n > self.cycle_no >= 0
            self.cycle_no = max(self.cycle_no, n)
        if due:
            self.finish()

    def finish(self):
        r = self.rng
        tokens, tps = r.randint(200, 1500), round(SPEED * r.uniform(0.85, 1.1), 1)
        prompt = r.choice((300, 1800, 6400))
        reused = r.choice((0, prompt // 2))
        read_tps = round(r.uniform(1200, 2600), 1)
        prompt_ms = int((prompt - reused) * 1000 / read_tps)
        hit, offered = round(r.uniform(0.93, 0.99), 3), tokens // 3
        accepted = int(offered * r.uniform(0.5, 0.8))
        with self.lock:
            n = len(self.requests) + 1
            self.requests.append({"id": f"r_{n:04d}", "path": "/v1/chat/completions", "slot": 0, "time": time.time(), "duration_s": round(tokens / tps, 1),
                                  "finish": "stop", "prompt_tokens": prompt, "reused": reused, "output_tokens": tokens, "prompt_ms": prompt_ms,
                                  "decode_tok_s": tps, "hit_rate": hit, "pcie_share": round(1 - hit, 3), "ssd_share": 0.0,
                                  "drafts_offered": offered, "drafts_accepted": accepted, "ttft_s": round(prompt_ms / 1000, 2), "draft_len": 3.1})
            del self.requests[:-50]
            self.totals["prompt_tokens"] += prompt
            self.totals["output_tokens"] += tokens
        say(f"[server] s1 done  pp={prompt}/{reused}c {prompt_ms / 1000:.1f}s {read_tps:.0f}t/s  tg={tokens} {tps:.1f}t/s "
            f"acc={100 * accepted // max(1, offered)}% dl=3.1  ttft={prompt_ms / 1000:.1f}s  end=stop  hit={100 * hit:.1f}%  pcie={100 * (1 - hit):.1f}%")

    # ----- the answers -----
    def health(self):
        return {"status": "ok", "max_context": self.context, "model": self.model, "images": False, "api_key": bool(self.key),
                "loaded": not self.loading() and not self.engine_gone, "loading": self.loading(), "service": "basalt",
                "percent": self.percent(), "swap": None}

    def live(self):
        name, at, dur, _n = self.phase()
        busy = name in ("reading", "generating")
        gen = int(at * SPEED) if name == "generating" else None
        return {"state": name, "load": {"kind": "weights", "percent": self.percent()} if self.loading() else None, "queued": 0,
                "slots": {"total": self.slots, "active": 1 if busy else 0, "queue_depth": 0}, "queue": [],
                "prompt_tokens": 6400 if busy else None, "generated": gen, "elapsed_s": round(at, 1) if busy else None,
                "tok_s": round(SPEED + 4 * ((at * 5) % 1 - 0.5), 1) if gen else None,
                "phase": ("reading the prompt" if name == "reading" else "answering") if busy else None, "prefill_tok_s_mean": None}

    def metrics(self):
        busy = self.phase()[0] in ("reading", "generating")
        with self.lock:
            requests, totals = list(self.requests)[::-1], dict(self.totals)
        experts, kv = int(9.8 * GIB), int(0.7 * GIB)
        used = experts + kv + int(3.1 * GIB)
        return {"engine": {"model": self.model, "max_context": self.context, "version": "0.0.0-stand-in", "batch_slots": self.slots},
                "live": self.live(), "requests": requests, "best": {}, "experts_map": None,
                "totals": {"since": int(self.t0), "requests": len(requests), **totals}, "conversation": {},
                "hardware": {"gpus": [{"index": 0, "util": 88 if busy else 3, "mem_used": used, "mem_total": 32 * GIB, "temp": 61 if busy else 38,
                                       "power": 310.0 if busy else 30.0, "expert_slots": 4100, "h2d_gbps": 25.1,
                                       "vram_parts": {"experts": experts, "kv": kv, "other": used - experts - kv}}],
                             "cpu": 18.0 if busy else 2.0, "ram_used": 20 * GIB, "ram_total": 64 * GIB, "ram_parts": None, "cpu_ccd": None},
                "hardware_static": {"gpus": [{"index": 0, "name": "Demo Card B 32GB", "bus": "0000:01:00.0"}], "cpu_name": "Demo 16-core processor"},
                "history": {}, "models": [{"id": self.model, "status": {"value": "unloaded" if self.loading() else "loaded"}}], "swap": None}

    def status(self):
        h = self.health()
        return {"service": "basalt", "model": self.model, "loaded": h["loaded"], "loading": h["loading"], "load": None, "asleep": False,
                "engine": "0.0.0-stand-in", "started": int(self.t0), "uptime_s": int(time.time() - self.t0), "cache_max_tokens": self.context,
                "context": {"native": self.context, "max_positions": self.context, "elastic_kv_ceiling": None},
                "concurrency": {"serving": self.slots, "requested": self.slots}, "activity": {"requests": len(self.requests)}}


def make_handler(world: World):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def authorized(self) -> bool:
            if world.key and self.headers.get("Authorization") != "Bearer " + world.key:
                self.send(401, {"error": {"message": "an API key is needed"}})
                return False
            return True

        def do_GET(self):
            world.tick()
            path = self.path.split("?")[0].rstrip("/")
            if path in ("/health", "/api/health"):
                return self.send(200, world.health())
            if path == "/metrics":
                return self.send(200, world.metrics()) if self.authorized() else None
            if path == "/v1/status":
                return self.send(200, world.status()) if self.authorized() else None
            if path == "":
                data = b"<html><body><h1>Stand-in for Basalt</h1><p>This is a test server. It loads no model.</p></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return None
            return self.send(404, {"error": {"message": "not found"}})
    return Handler


def serve(args: list[str]) -> int:
    config = args[args.index("--config") + 1] if "--config" in args[:-1] else ""
    key_file = args[args.index("--api-key-file") + 1] if "--api-key-file" in args[:-1] else ""
    try:
        cfg = json.loads(Path(config).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        say(f"[server] error: the config {config!r} could not be read: {e}")
        return 2
    key = Path(key_file).read_text(encoding="utf-8").strip() if key_file else None
    world = World(cfg, key)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", world.port), make_handler(world))
    except OSError as e:
        say(f"[server] error: port {world.port} is in use ({e})")
        return 1
    server.daemon_threads = True

    def end(_signum, _frame):
        say("[server] stopping (Ctrl+C again to force)")
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, end)

    def engine_ends(_signum, _frame):
        world.engine_gone = True
        say("basalt: warning: RAM critical: 1015 MiB free, hard floor 1024 MiB (pretended, for a test)")
    if hasattr(signal, "SIGUSR1"):
        signal.signal(signal.SIGUSR1, engine_ends)
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, end)
    threading.Thread(target=world.load, daemon=True).start()
    server.serve_forever()
    server.server_close()
    say("[server] stopped")
    return 0


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args[0] == "--version":
        print(VERSION)
        return 0
    if args[0] == "serve":
        return serve(args[1:])
    print(f"The stand-in does not know the command: {' '.join(args)}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
