"""Basalt: finding it, reading its files and answers, its commands, and telling it from Strata. No window, no server."""
import json
import os
import sys
import time

import pytest

from strata_launcher import basalt, config
from strata_launcher.enginelog import Perf
from strata_launcher.metrics import answers_from_requests, cards, live_state, memory_picture

UNIT = """# ~/.config/systemd/user/basalt.service
[Unit]
Description=Basalt LLM server

[Service]
Type=simple
WorkingDirectory=/opt/basalt
Environment=LD_LIBRARY_PATH=/opt/basalt/cuda-lib
ExecStart=/opt/basalt/basalt-v1-linux-x64/bin/basalt serve --config /opt/basalt/daily.json --api-key-file /opt/basalt/api-key
StandardOutput=append:/opt/basalt/basalt.log
StandardError=append:/opt/basalt/basalt.log
"""

# The shape of Basalt's /metrics, as its server writes it (figures made up).
METRICS = {
    "engine": {"model": "demo-q3", "max_context": 131072, "version": "0.5.7", "batch_slots": 1},
    "live": {"state": "generating", "load": None, "queued": 1, "slots": {"total": 2, "active": 1, "queue_depth": 1}, "queue": [],
             "prompt_tokens": 900, "generated": 420, "elapsed_s": 3.5, "tok_s": 301.2, "phase": "answering", "prefill_tok_s_mean": None},
    "requests": [  # newest first
        {"id": "r_0002", "time": 200.0, "prompt_tokens": 6400, "reused": 6000, "output_tokens": 2500, "prompt_ms": 250.0,
         "decode_tok_s": 320.0, "hit_rate": 0.924, "pcie_share": 0.01, "drafts_offered": 900, "drafts_accepted": 700},
        {"id": "r_0001", "time": 100.0, "prompt_tokens": 38, "reused": 0, "output_tokens": 1, "prompt_ms": 10.0, "decode_tok_s": None},
    ],
    "totals": {"requests": 2},
    "hardware": {"gpus": [{"index": 0, "util": 91, "mem_used": 28 * 2**30, "mem_total": 32 * 2**30, "temp": 66, "power": 420.0,
                           "h2d_gbps": 52.3, "vram_parts": {"experts": 20 * 2**30, "kv": 2 * 2**30, "other": 6 * 2**30}}],
                 "cpu": 12.0, "ram_used": 40 * 2**30, "ram_total": 61 * 2**30},
    "hardware_static": {"gpus": [{"index": 0, "name": "NVIDIA GeForce Demo Card 32GB", "bus": "0000:01:00.0"}], "cpu_name": "Demo CPU"},
    "models": [{"id": "demo-q3"}], "swap": None,
}
STATUS = {"service": "basalt", "engine": "0.5.7", "started": 1_700_000_000, "uptime_s": 60, "context": {"native": 131072},
          "concurrency": {"serving": 1, "requested": 1}}


def touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    return path


def test_which_server_answers():
    assert basalt.kind_of({"service": "basalt"}) == "basalt" and basalt.kind_of({"service": "strata"}) == "strata"
    assert basalt.kind_of({"status": "ok"}) == "unknown" and basalt.kind_of(None) == ""
    assert basalt.is_ours("strata", "strata") and basalt.is_ours("strata", "unknown") and basalt.is_ours("strata", "")
    assert not basalt.is_ours("strata", "basalt") and not basalt.is_ours("basalt", "strata") and not basalt.is_ours("basalt", "unknown")
    assert basalt.is_ours("basalt", "basalt") and basalt.is_ours("basalt", "")


def test_refusals_name_the_server_and_the_port():
    assert "Basalt is serving on port 8080, so Strata cannot start" in basalt.start_refusal("strata", "basalt", 8080)
    assert "Strata is serving on port 8080, so Basalt cannot start" in basalt.start_refusal("basalt", "strata", 8080)
    assert "Another program holds port 8080" in basalt.start_refusal("basalt", "silent", 8080)
    for chosen, held in (("strata", ""), ("strata", "strata"), ("strata", "unknown"), ("strata", "silent"), ("basalt", ""), ("basalt", "basalt")):
        assert basalt.start_refusal(chosen, held, 8080) is None, (chosen, held)     # Strata's own path is unchanged
    assert "not Strata" in basalt.stop_refusal("strata", "basalt", 8080) and "not Basalt" in basalt.stop_refusal("basalt", "strata", 8080)
    assert basalt.stop_refusal("basalt", "basalt", 8080) is None and basalt.stop_refusal("strata", "", 8080) is None


def test_find_program(tmp_path):
    prog = touch(tmp_path / "basalt-v1" / "bin" / "basalt")
    assert basalt.find_program(tmp_path / "basalt-v1", "linux") == str(prog)
    assert basalt.find_program(str(prog), "linux") == str(prog)
    assert basalt.find_program(tmp_path / "basalt-v1" / "bin", "linux") == str(prog)
    assert basalt.find_program(tmp_path, "linux") is None and basalt.find_program("", "linux") is None
    win = touch(tmp_path / "w" / "bin" / "basalt.exe")
    assert basalt.find_program(tmp_path / "w", "win32") == str(win)


def test_read_config(tmp_path):
    p = tmp_path / "daily.json"
    assert "not there" in basalt.read_config(p)["problem"] and "No config" in basalt.read_config("")["problem"]
    assert basalt.read_config(p)["missing"] and not basalt.read_config("")["missing"]
    p.write_text(json.dumps({"models": [{"alias": "demo-q3", "model": "models/demo.basalt"}], "server": {"host": "0.0.0.0", "port": 8080}}), encoding="utf-8")
    c = basalt.read_config(p)
    assert c["ok"] and c["port"] == 8080 and c["models"] == ["demo-q3"] and c["model_files"] == [str(tmp_path / "models" / "demo.basalt")]
    time.sleep(0.01)
    p.write_text(json.dumps({"server": {"port": 9090}}), encoding="utf-8")
    os.utime(p, (time.time() + 5, time.time() + 5))         # a changed file is read again
    assert basalt.read_config(p)["port"] == 9090
    p.write_text("{not json", encoding="utf-8")
    os.utime(p, (time.time() + 10, time.time() + 10))
    assert not basalt.read_config(p)["ok"] and "could not be read" in basalt.read_config(p)["problem"]
    assert not basalt.read_config(p)["missing"]
    p.unlink()                                               # a deleted file is not answered from what was read before
    gone = basalt.read_config(p)
    assert gone["missing"] and not gone["ok"] and gone["models"] == [] and gone["port"] is None
    cfg = {"basalt": {"config": str(p), "log": ""}}
    assert basalt.default_log(cfg) == str(tmp_path / "basalt.log")
    assert basalt.default_log({"basalt": {"config": str(p), "log": "/x/b.log"}}) == "/x/b.log"


def test_read_key(tmp_path):
    k = tmp_path / "api-key"
    assert basalt.read_key(k) is None and basalt.read_key("") is None
    k.write_text("\n  some-key-123  \nsecond line\n", encoding="utf-8")
    assert basalt.read_key(k) == "some-key-123"


@pytest.mark.skipif(os.name == "nt", reason="systemd units and their paths are Linux ones")
def test_fields_from_a_systemd_unit():
    found = basalt.fields_from_unit(UNIT)
    assert found == {"folder": "/opt/basalt/basalt-v1-linux-x64", "config": "/opt/basalt/daily.json", "key_file": "/opt/basalt/api-key",
                     "log": "/opt/basalt/basalt.log"}
    relative = "[Service]\nWorkingDirectory=/srv/b\nExecStart=-bin/basalt serve --config=conf.json\nStandardOutput=journal\n"
    assert basalt.fields_from_unit(relative) == {"folder": "/srv/b", "config": "/srv/b/conf.json"}
    assert basalt.fields_from_unit("") == {} and basalt.fields_from_unit("[Service]\nExecStart=/usr/bin/other --x\n") == {}
    # systemd's own placeholders: the home folder is filled in; what only systemd knows is left out, never guessed
    by_home = "[Service]\nWorkingDirectory=%h/b\nExecStart=%h/b/bin/basalt serve --config ${CONF} --api-key-file key --x 100%%\nStandardOutput=append:%t/b.log\n"
    assert basalt.fields_from_unit(by_home, home="/home/demo") == {"folder": "/home/demo/b", "key_file": "/home/demo/b/key"}
    assert basalt.fields_from_unit("[Service]\nWorkingDirectory=%S/b\nExecStart=/opt/b/bin/basalt serve --config c.json\n") == {"folder": "/opt/b"}


def test_the_service_decides_the_folder_and_files():
    """The saved settings name config A, the service starts Basalt with config B: B is right, and the change is told."""
    saved = {"folder": "/opt/b", "config": "/opt/b/a.json", "key_file": "", "log": "/opt/b/basalt.log", "how": "systemd", "unit": "basalt.service", "command": ""}
    found = {"folder": "/opt/b/", "config": "/opt/b/b.json", "key_file": "/opt/b/api-key"}
    now, changes = basalt.follow_unit(saved, found)
    assert now == dict(saved, config="/opt/b/b.json", key_file="/opt/b/api-key")             # the same folder written another way is no change
    assert changes == {"config": ("/opt/b/a.json", "/opt/b/b.json"), "key_file": ("", "/opt/b/api-key")} and saved["config"] == "/opt/b/a.json"
    text = basalt.drift_text("basalt.service", changes)
    assert text == ("basalt.service starts Basalt with the config file /opt/b/b.json (the launcher had /opt/b/a.json), "
                    "the API-key file /opt/b/api-key. The launcher now uses the same.")
    assert basalt.follow_unit(now, found) == (now, {}) and basalt.follow_unit(saved, {}) == (saved, {})     # nothing read: nothing changes
    assert basalt.same_path("~/x/../y.json", "~/y.json") and not basalt.same_path("", "/y.json") and basalt.same_path("", None)
    from strata_launcher import serverctl
    cfg = {"server": "basalt", "basalt": saved}
    unit = "[Service]\nExecStart=/opt/b/bin/basalt serve --config /opt/b/b.json\n"
    if os.name != "nt":                                      # a unit's paths are Linux ones
        assert serverctl.follow_unit(cfg, (0, unit)) == (dict(cfg, basalt=dict(saved, config="/opt/b/b.json")), {"config": ("/opt/b/a.json", "/opt/b/b.json")})
    assert serverctl.follow_unit(cfg, (1, "No files found")) == (cfg, {}) and serverctl.follow_unit(cfg, None) == (cfg, {})
    assert serverctl.ask_unit({"basalt": dict(saved, how="command")}, None) is None and serverctl.ask_unit({"basalt": dict(saved, unit=" ")}, None) is None


def test_commands(tmp_path):
    prog = touch(tmp_path / "b" / "bin" / "basalt")
    cfg = {"basalt": {"folder": str(tmp_path / "b"), "config": "/c/daily.json", "key_file": "/c/key", "how": "command", "unit": "", "command": ""}}
    assert basalt.direct_command(cfg, windows=False, platform="linux") == [str(prog), "serve", "--config", "/c/daily.json", "--api-key-file", "/c/key"]
    assert basalt.problem(cfg, "linux") is None and "Stop ends" in basalt.start_text(cfg, "linux")
    win = touch(tmp_path / "w" / "bin" / "basalt.exe")       # the program is named for its system: bin/basalt.exe on Windows
    wcfg = {"basalt": dict(cfg["basalt"], folder=str(tmp_path / "w"))}
    assert basalt.direct_command(wcfg, windows=True, platform="win32")[0] == str(win)
    assert basalt.problem(wcfg, "win32") is None and "Stop ends" in basalt.start_text(wcfg, "win32")
    assert "program folder" in basalt.problem(cfg, "win32") and "folder and config file first" in basalt.start_text(cfg, "win32")
    assert "program folder" in basalt.problem(wcfg, "linux") and "folder and config file first" in basalt.start_text(wcfg, "linux")
    cfg["basalt"]["command"] = 'env A=1 "/my basalt/bin/basalt" serve --config x.json'
    assert basalt.direct_command(cfg, windows=False) == ["env", "A=1", "/my basalt/bin/basalt", "serve", "--config", "x.json"]
    cfg["basalt"].update(command="", folder=str(tmp_path / "nothing"))
    assert "program folder" in basalt.problem(cfg, "linux")
    cfg["basalt"].update(folder=str(tmp_path / "b"), config="")
    assert "config file" in basalt.problem(cfg, "linux")
    cfg["basalt"].update(how="systemd", unit="")
    assert "systemd service" in basalt.problem(cfg, "linux") and "Linux" in basalt.problem(cfg, "win32")
    cfg["basalt"]["unit"] = "basalt.service"
    assert basalt.problem(cfg, "linux") is None
    assert basalt.unit_command(cfg, "start")[-3:] == ["--user", "start", "basalt.service"]
    from strata_launcher.proc import redact
    assert redact("basalt serve --api-key my-secret --api-key-file /c/key") == "basalt serve --api-key … --api-key-file /c/key"
    assert redact("basalt serve --api-key=my-secret") == "basalt serve --api-key=…"
    assert basalt.start_text(cfg).splitlines()[0].endswith("--user start basalt.service")


def test_settings_file_keeps_strata_the_default():
    for system, how in (("linux", "systemd"), ("win32", "command"), ("darwin", "command")):      # a systemd service exists on Linux only
        fresh = config.fresh(system)
        assert fresh["server"] == "strata" and fresh["basalt"]["how"] == how, system
        cfg, _notes = config.migrate({"version": 2, "server": "llama", "basalt": {"how": "magic", "unit": "basalt.service", "config": 7}}, system)
        assert cfg["server"] == "strata" and cfg["basalt"]["how"] == how, system      # a way of starting nobody knows: this system's own
        assert cfg["basalt"]["unit"] == "basalt.service" and cfg["basalt"]["config"] == ""
        assert config.migrate({"version": 2, "server": "basalt"}, system)[0]["basalt"]["how"] == how, system      # a file that does not say
    assert config.fresh()["basalt"]["how"] == ("systemd" if sys.platform.startswith("linux") else "command")     # and on the system the test runs on
    cfg, _notes = config.migrate({"version": 2, "server": "basalt"})
    assert cfg["server"] == "basalt"
    old, _notes = config.migrate({"version": 1, "strata": "/x/strata", "model": "q2"})     # files from before Basalt
    assert old["server"] == "strata" and old["strata_command"] == "/x/strata"


def test_basalt_metrics_read_like_strata_ones():
    m = basalt.normalize(METRICS, STATUS)
    assert m["live"]["state"] == "generating" and m["live"]["running"] == 1 and m["live"]["parallel"] == 2 and m["live"]["phase"] == "answering"
    assert m["engine"]["version"] == "0.5.7" and m["engine"]["conversation_cache_slots"] == 2 and m["engine"]["link_gbps"] == 52.3
    assert m["engine"]["started"] == time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(1_700_000_000))
    sample = {"health": {"service": "basalt", "model": "demo-q3", "loaded": True, "loading": False, "api_key": True}, "metrics": m}
    state = live_state(sample)
    assert state["kind"] == "busy" and state["phase"] == "answering" and state["generated"] == 420 and state["tok_s"] == 301.2 and state["queued"] == 1
    gpus = cards(sample)
    assert gpus == [{"index": 0, "name": "Demo Card 32GB", "util": 91, "used": 28 * 1024, "total": 32 * 1024, "temp": 66, "power": 420.0}]
    answers = answers_from_requests(m["requests"])
    assert len(answers) == 1                                 # the one-token check is left out
    a = answers[0]
    assert a["out"] == 2500 and a["tps"] == 320.0 and a["read"] == 400 and round(a["read_tps"]) == 1600 and abs(a["ms"] - 7812) <= 1
    bars = dict((name, segs) for name, _total, segs in memory_picture(dict(sample, ram_total=61, ram_avail=20)))
    assert ("the model", 20.0, "model") in bars["Demo Card 32GB"] and ("request slots", 2.0, "slots") in bars["Demo Card 32GB"]


def test_basalt_states_while_it_loads_or_rests():
    loading = {"health": {"service": "basalt", "model": "demo-q3", "loaded": False, "loading": True, "percent": 42}}
    assert live_state(loading) == {"kind": "loading", "model": "demo-q3", "percent": 42, "api_key": False}
    idle = dict(METRICS, live={"state": "unloaded", "slots": {"total": 1, "active": 0}})
    s = {"health": {"service": "basalt", "model": "demo-q3", "loaded": False, "loading": False}, "metrics": basalt.normalize(idle)}
    assert live_state(s) == {"kind": "unloaded", "model": "demo-q3", "api_key": False}     # answers, but no model: not "running"
    asleep = dict(METRICS, live={"state": "asleep", "slots": {"total": 1, "active": 0}})
    s = {"health": {"service": "basalt", "model": "demo-q3", "loaded": True, "loading": False}, "metrics": basalt.normalize(asleep)}
    assert live_state(s)["kind"] == "idle" and "asleep" in live_state(s)["note"]
    strata = {"health": {"service": "strata", "model": "x", "loaded": False, "loading": True}, "metrics": {}}   # Strata's path is unchanged
    assert live_state(strata)["kind"] == "idle"
    assert basalt.normalize(None) is None and basalt.normalize({})["live"]["state"] == "idle"


def test_basalt_log_lines_in_plain_words():
    p = Perf()
    first = lambda line: p.feed(line)[0]
    assert first("[server] ready    http://127.0.0.1:8080/v1  openai+anthropic") == ("start", "──────── Basalt is ready at http://127.0.0.1:8080/v1 ────────")
    kind, text = first("[server] s1 done  pp=6400/6000c 0.3s  tg=2500 327.1t/s acc=76% dl=4.2  ttft=0.1s  end=length  hit=92.4%")
    assert kind == "answer" and "2,500 tokens at 327.1 tok/s" in text and "6,000 reused" in text and "76% accepted" in text
    assert first("[server] s1 done  pp=38/0c  tg=1  end=length")[0] == "detail"         # a one-token check
    assert first("[server] loaded   51.7GiB 10.5s  cuda0=27.3GiB ram=24.4GiB")[0] == "key"
    assert first("[server] error: demo did not load: boom")[0] == "error" and first("[server] warning: max tokens")[0] == "warn"
    assert first("[server] live | s1 tg=661/2500 224.7t/s | total 225t/s")[0] == "detail"
    assert first("[server] stopped") == ("key", "Basalt stopped")
    assert not p.answers                                     # Basalt's answers are counted from its /metrics, not from its log


def test_the_service_a_basalt_runs_in(tmp_path):
    from strata_launcher import serverctl
    (tmp_path / "7").mkdir()
    (tmp_path / "7" / "cgroup").write_text("0::/user.slice/user-1000.slice/user@1000.service/app.slice/basalt.service\n")
    assert serverctl.unit_of(7, str(tmp_path)) == "basalt.service"
    (tmp_path / "7" / "cgroup").write_text("0::/user.slice/user-1000.slice/user@1000.service/app.slice/app-term-123.scope\n")
    assert serverctl.unit_of(7, str(tmp_path)) == "" and serverctl.unit_of(8, str(tmp_path)) == ""
    units = tmp_path / "units"
    units.mkdir()
    (units / "llm.service").write_text("[Service]\nExecStart=/opt/b/bin/basalt serve --config c.json\n")
    (units / "shell.service").write_text("[Service]\nExecStart=/usr/bin/tmux new -d\n")
    assert serverctl.runs_basalt("basalt.service", ()) and serverctl.runs_basalt("llm.service", (str(units),))
    assert not serverctl.runs_basalt("shell.service", (str(units),)) and not serverctl.runs_basalt("other.service", (str(units),))


def test_several_cards_each_keep_their_own_figures():
    """Basalt lists every card the driver has, numbered as the driver numbers them. The engine's parts stand on the
    cards it uses; here the main card is card 1 (gpu "1,0,3"), and card 2 is not used at all."""
    gib = 2**30
    raw = dict(METRICS, hardware={"gpus": [
        {"index": 0, "mem_used": 12 * gib, "mem_total": 16 * gib, "h2d_gbps": 11.0, "vram_parts": {"experts": 9 * gib, "kv": None, "other": 3 * gib}},
        {"index": 1, "mem_used": 28 * gib, "mem_total": 32 * gib, "h2d_gbps": 52.3, "vram_parts": {"experts": 20 * gib, "kv": 2 * gib, "other": 6 * gib}},
        {"index": 2, "mem_used": 1 * gib, "mem_total": 16 * gib, "h2d_gbps": None, "vram_parts": None},
        {"index": 3, "mem_used": 6 * gib, "mem_total": 96 * gib, "h2d_gbps": 24.0, "vram_parts": {"experts": 5 * gib, "kv": 0, "other": 1 * gib}}],
        "ram_parts": {"experts": 7 * gib, "page_cache": 3 * gib, "other": 20 * gib}},
        hardware_static={"gpus": [{"index": i, "name": name} for i, name in enumerate(("Demo 16GB", "Demo 32GB", "Demo 16GB", "Demo 96GB"))]})
    out = basalt.normalize(raw, STATUS)
    eng = out["engine"]
    assert {i: round(c["model_mib"] / 1024) for i, c in eng["by_card"].items()} == {0: 9, 1: 20, 2: 0, 3: 5}
    assert eng["by_card"][1]["kv_mib"] == 2 * 1024 and eng["by_card"][0]["kv_mib"] == 0
    assert eng["expert_cache_mib"] == 34 * 1024 and eng["expert_cache_primary_mib"] == 20 * 1024 and eng["ram_experts_mib"] == 7 * 1024
    from strata_launcher import metrics
    sample = {"health": {"status": "ok"}, "metrics": out, "gpus": []}       # no driver reading: the cards are Basalt's own
    bars = metrics.memory_picture(sample)
    assert [name for name, _t, _s in bars] == ["Card 0 · Demo 16GB", "Card 1 · Demo 32GB", "Card 2 · Demo 16GB", "Card 3 · Demo 96GB"]
    model = [next((g for label, g, _k in segs if label == "the model"), 0.0) for _n, _t, segs in bars]
    assert model == [9.0, 20.0, 0.0, 5.0]
    assert metrics.model_parts(sample) == "card 0 9.0 + card 1 20.0 + card 3 5.0 + RAM 7.0 GiB"
