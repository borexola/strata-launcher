"""Basalt's settings: the list the Settings tab shows, and reading and writing Basalt's config file."""
import json
import os
from pathlib import Path

import pytest

from strata_launcher import basalt, basaltconf

CONFIG = {
    "version": 2,
    "models": [{"alias": "demo", "model": "models/demo.basalt", "gpu": "0", "kv": "int8", "max-running": 2, "vision": "dynamic",
                "something-else": [1, 2]}],
    "engine": {"max-context": 524288, "ple-io": "ram", "vram-reserve-mib": 2048, "fit-max-tokens": True, "a-flag-the-list-does-not-know": 7},
    "server": {"host": "0.0.0.0", "port": 8080},
}


@pytest.fixture
def conf(tmp_path):
    path = tmp_path / "basalt.json"
    path.write_text(json.dumps(CONFIG, indent=1) + "\n", encoding="utf-8")
    (tmp_path / "models").mkdir()
    for name in ("demo.basalt", "other.basalt", "notes.txt"):
        (tmp_path / "models" / name).write_text("", encoding="utf-8")
    return path


@pytest.fixture
def settings(tmp_path):
    found, problems = basaltconf.load_settings(user_file=tmp_path / "no-options.json")
    assert not problems
    return found


def by_key(settings):
    return {s["key"]: s for s in settings}


def test_the_built_in_list_is_usable(settings):
    keys = [s["key"] for s in settings]
    assert {"model", "context", "running", "vision", "kv", "vram_reserve", "port", "host"} <= set(keys) and len(keys) == len(set(keys))
    for s in settings:
        assert s["where"] in basaltconf.WHERE and s["name"] == basaltconf.config_name(s["name"]) and s["help"] and s["label"]
        assert s["type"] != "switch" and (s["type"] != "number" or s["optional"])


def test_your_own_file_adds_replaces_and_removes(tmp_path):
    mine = tmp_path / "options.json"
    mine.write_text(json.dumps({"settings": [], "basalt_remove": ["drafter"], "basalt_settings": [
        {"key": "stall", "label": "Stalled request (seconds)", "type": "number", "optional": True, "min": 0, "max": 3600, "where": "engine", "name": "stall-seconds"},
        {"key": "port", "label": "My port", "type": "number", "optional": True, "min": 1, "max": 65535, "where": "server", "name": "port"},
        {"key": "broken", "label": "No place", "type": "text", "name": "x"},
        {"key": "switch", "label": "A switch", "type": "switch", "where": "engine", "name": "y"}]}), encoding="utf-8")
    found, problems = basaltconf.load_settings(user_file=mine)
    keys = by_key(found)
    assert "drafter" not in keys and keys["stall"]["as"] == "int" and keys["port"]["label"] == "My port"
    assert "broken" not in keys and "switch" not in keys and len(problems) == 2
    assert "'where' must be one of" in problems[0] and "cannot be a switch" in problems[1]


def test_the_values_are_read_where_basalt_reads_them(conf, settings):
    read = basaltconf.read(conf)
    assert read["ok"] and read["indent"] == 1 and not read["comments"] and read["models"] == 1
    v = basaltconf.values(read["data"], settings)
    assert v["context"] == "524288" and v["running"] == "2" and v["kv"] == "int8" and v["vision"] == "dynamic"     # entry and "engine"
    assert v["vram_reserve"] == 2048 and v["ram_reserve"] is None and v["fit_max_tokens"] == "true"
    assert v["host"] == "0.0.0.0" and v["port"] == 8080 and v["drafter"] == "" and v["gpu"] == "0"
    data = json.loads(json.dumps(CONFIG))
    data["engine"]["KV"] = "fp16"                          # the model entry's own value wins over "engine", as in Basalt
    data["models"][0]["Max_Context"] = 8192                 # and a key is the same in any spelling Basalt takes
    v = basaltconf.values(data, settings)
    assert v["kv"] == "int8" and v["context"] == "8192"
    assert basaltconf.model_files(conf, read["data"]) == ["models/demo.basalt", "models/other.basalt"]


def test_save_changes_only_what_was_edited(conf, settings):
    before = conf.read_text(encoding="utf-8")
    result = basaltconf.save(conf, settings, {"context": "262144", "running": "", "ram_reserve": 4096, "fit_max_tokens": "false",
                                              "kv": "int8", "port": 8080, "model": "models/other.basalt"})
    assert result["ok"] and result["copy"].read_text(encoding="utf-8") == before and result["copy"].name.startswith("basalt.json.before-launcher-")
    assert result["changes"] == ["Model file: models/demo.basalt → models/other.basalt", "Context size (tokens): 524288 → 262144",
                                 "Requests at the same time: 2 → Basalt's default", "Memory (RAM) kept free (MiB): Basalt's default → 4096",
                                 "Shorten answers that would not fit: on → off"]
    after = json.loads(conf.read_text(encoding="utf-8"))
    want = json.loads(json.dumps(CONFIG))
    want["models"][0]["model"] = "models/other.basalt"
    del want["models"][0]["max-running"]
    want["engine"].update({"max-context": 262144, "fit-max-tokens": False, "ram-reserve-mib": 4096})
    assert after == want                                    # the rest is as it was, what the list does not know included
    assert list(after["engine"])[:3] == ["max-context", "ple-io", "vram-reserve-mib"] and conf.read_text(encoding="utf-8").startswith('{\n "version"')
    assert basalt.read_config(conf)["models"] == ["demo"]


def test_nothing_to_change_writes_nothing(conf, settings):
    stamp = basaltconf.stamp(conf)
    result = basaltconf.save(conf, settings, {"context": "524288", "port": 8080, "drafter": "", "vision": "dynamic"})
    assert result["ok"] and result["changes"] == [] and result["copy"] is None
    assert basaltconf.stamp(conf) == stamp and basaltconf.backups(conf) == []


def test_a_value_that_cannot_be_written_stops_the_save(conf, settings):
    before = conf.read_text(encoding="utf-8")
    result = basaltconf.save(conf, settings, {"ram_reserve": 4096, "context": "512k"})
    assert not result["ok"] and '"512k" is not a whole number' in result["problem"]
    result = basaltconf.save(conf, settings, {"model": ""})
    assert not result["ok"] and "cannot be empty" in result["problem"]
    assert conf.read_text(encoding="utf-8") == before and basaltconf.backups(conf) == []


def test_a_setting_goes_out_of_the_entry_and_out_of_engine(conf, settings):
    data = json.loads(json.dumps(CONFIG))
    data["engine"]["kv"] = "fp16"
    conf.write_text(json.dumps(data), encoding="utf-8")
    assert basaltconf.save(conf, settings, {"kv": ""})["ok"]
    after = json.loads(conf.read_text(encoding="utf-8"))
    assert "kv" not in after["models"][0] and "kv" not in after["engine"]


def test_comments_are_read_and_never_lost(conf, settings):
    text = '{\n  // the daily config\n  "version": 2,\n  "models": [{"model": "m.basalt", "alias": "http://not-a-comment"}],\n  "server": {"port": 8123} // the port\n}\n'
    conf.write_text(text, encoding="utf-8")
    read = basaltconf.read(conf)
    assert read["ok"] and read["comments"] and read["data"]["models"][0]["alias"] == "http://not-a-comment"
    assert basalt.read_config(conf)["port"] == 8123         # the launcher reads such a file like Basalt does
    result = basaltconf.save(conf, settings, {"port": 9000})
    assert not result["ok"] and "comments" in result["problem"] and conf.read_text(encoding="utf-8") == text
    assert basaltconf.save(conf, settings, {"port": 8123})["ok"]     # nothing to change: no complaint


def test_files_that_are_not_a_basalt_config(tmp_path, settings):
    assert basaltconf.read("")["problem"] == "No config file is chosen."
    missing = basaltconf.read(tmp_path / "gone.json")
    assert missing["missing"] and not missing["ok"] and basaltconf.stamp(tmp_path / "gone.json") is None
    for text in ("{", "[]", '{"models": []}', '{"models": [1]}', '{"models": [{}], "engine": 3}'):
        (tmp_path / "bad.json").write_text(text, encoding="utf-8")
        read = basaltconf.read(tmp_path / "bad.json")
        assert not read["ok"] and read["problem"] and not read["missing"], text
        assert not basaltconf.save(tmp_path / "bad.json", settings, {"port": 9000})["ok"]
        assert (tmp_path / "bad.json").read_text(encoding="utf-8") == text


def test_only_the_newest_copies_are_kept(conf, settings):
    for i in range(basaltconf.BACKUPS_KEPT + 3):
        assert basaltconf.save(conf, settings, {"port": 9000 + i}, now=1_800_000_000 + i)["ok"]
    kept = basaltconf.backups(conf)
    assert len(kept) == basaltconf.BACKUPS_KEPT
    assert json.loads(kept[-1].read_text(encoding="utf-8"))["server"]["port"] == 9000 + basaltconf.BACKUPS_KEPT + 1
    newest = kept[-1].read_text(encoding="utf-8")
    again = basaltconf.save(conf, settings, {"port": 1234}, now=1_800_000_000 + basaltconf.BACKUPS_KEPT + 2)    # the same second as the newest copy
    assert again["ok"] and again["copy"].exists() and again["copy"] != kept[-1] and kept[-1].read_text(encoding="utf-8") == newest
    back = basaltconf.save(conf, settings, {"port": 1235}, now=1_000_000_000)       # a clock set back: the copy just made still stays
    assert back["ok"] and back["copy"].exists() and len(basaltconf.backups(conf)) == basaltconf.BACKUPS_KEPT


@pytest.mark.skipif(os.name == "nt", reason="file modes are a POSIX matter")
def test_the_file_keeps_its_mode(conf, settings):
    os.chmod(conf, 0o600)
    assert basaltconf.save(conf, settings, {"port": 9001})["ok"]
    assert (os.stat(conf).st_mode & 0o777) == 0o600


def test_values_the_list_did_not_foresee(settings):
    s = by_key(settings)
    assert basaltconf.shown(s["vram_reserve"], True, "1024") == 1024 and basaltconf.shown(s["vram_reserve"], True, True) is None
    assert basaltconf.shown(s["vram_reserve"], True, 90.5) is None and basaltconf.shown(s["vram_reserve"], True, 90.0) == 90
    on_linux = by_key(basaltconf.load_settings(user_file=Path("does-not-exist.json"), platform="linux")[0])
    assert "idle_sleep" in on_linux and basaltconf.shown(on_linux["idle_sleep"], True, 90.0) == 90      # a setting Basalt has on Linux only
    assert "idle_sleep" not in by_key(basaltconf.load_settings(user_file=Path("does-not-exist.json"), platform="win32")[0])
    assert basaltconf.shown(s["gpu"], True, [0, 1]) == "0,1" and basaltconf.shown(s["gpu"], True, 0) == "0"
    assert basaltconf.shown(s["fit_max_tokens"], True, False) == "false" and basaltconf.shown(s["context"], False, None) == ""
    data = json.loads(json.dumps(CONFIG))
    data["models"][0]["gpu"] = 0
    out, said = basaltconf.apply(data, settings, {"gpu": "0", "context": "524288"})      # the same values, written another way
    assert out == data and said == []


# ---------- everything Basalt has: more kinds of value, several models, other settings, cards, putting a file back ----------
def all_settings():
    settings, problems = basaltconf.load_settings(user_file=Path("does-not-exist.json"), platform="linux")
    assert problems == []
    return settings


def scratch(tmp_path, data, name="basalt.json"):
    conf = tmp_path / name
    conf.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return conf


def test_numbers_lists_and_auto_values_are_written_in_basalts_own_form(tmp_path):
    settings = all_settings()
    conf = scratch(tmp_path, {"version": 2, "models": [{"model": "m.basalt"}]})
    result = basaltconf.save(conf, settings, {"temperature": "0.7", "seed": "42", "allowed_host": "a.example, b.example", "control_vector_layers": "1, 20",
                                              "relaxed_drafting": "true", "route_tail_skip": "3", "prefill": "auto:8192", "answer_room": "auto",
                                              "expert_cache": "512", "kv_pool": "false", "gbnf_grammar": "on", "adapt_decay": ".85"})
    assert result["ok"], result["problem"]
    data = json.loads(conf.read_text(encoding="utf-8"))
    assert data["models"][0] == {"model": "m.basalt", "temperature": 0.7, "seed": 42, "answer-room": "auto", "kv-pool": False}
    assert data["server"] == {"allowed-host": ["a.example", "b.example"], "gbnf-grammar": "on"}
    assert data["engine"] == {"control-vector-layer-range": [1, 20], "relaxed-drafting": True, "route-tail-skip": 3, "prefill": "auto:8192",
                              "expert-cache": 512, "adapt-decay": 0.85}
    shown = basaltconf.values(data, settings)
    assert shown["temperature"] == "0.7" and shown["allowed_host"] == "a.example,b.example" and shown["relaxed_drafting"] == "true"
    assert shown["control_vector_layers"] == "1,20" and shown["kv_pool"] == "false" and shown["adapt_decay"] == "0.85"
    for edits, words in (({"temperature": "warm"}, "not a number"), ({"control_vector_layers": "5"}, "2 values are needed"),
                         ({"control_vector_layers": "a,b"}, "not a number"), ({"top_p": "nan"}, "not a number")):
        bad = basaltconf.save(conf, settings, edits)
        assert not bad["ok"] and words in bad["problem"], bad


def test_a_setting_basalt_has_on_linux_only_is_left_out_elsewhere():
    linux = {s["key"] for s in basaltconf.load_settings(user_file=Path("none.json"), platform="linux")[0]}
    windows = {s["key"] for s in basaltconf.load_settings(user_file=Path("none.json"), platform="win32")[0]}
    assert linux - windows == {"idle_sleep", "model_cache", "shared_arena"} and windows <= linux


def test_several_models_each_have_their_own_settings(tmp_path):
    settings = all_settings()
    conf = scratch(tmp_path, {"version": 2, "engine": {"max-context": 65536, "kv": "int8"},
                              "models": [{"model": "models/a.basalt", "alias": "first"}, {"model": "models/b.basalt", "max-running": 4, "kv": "fp16"}]})
    data = basaltconf.read(conf)["data"]
    assert basaltconf.entries(data) == ["1. first", "2. b.basalt"]
    one, two = basaltconf.values(data, settings, 0), basaltconf.values(data, settings, 1)
    assert one["alias"] == "first" and one["running"] == "" and one["kv"] == "int8" and one["context"] == "65536"
    assert two["alias"] == "" and two["running"] == "4" and two["kv"] == "fp16" and two["context"] == "65536"
    assert basaltconf.save(conf, settings, {"running": "2", "kv": "nvfp4", "vision": "dynamic"}, entry=1)["ok"]
    data = json.loads(conf.read_text(encoding="utf-8"))
    assert data["models"][0] == {"model": "models/a.basalt", "alias": "first"}                    # the other model is untouched
    assert data["models"][1] == {"model": "models/b.basalt", "max-running": 2, "kv": "nvfp4", "vision": "dynamic"}
    assert data["engine"] == {"max-context": 65536, "kv": "int8"}
    gone = basaltconf.save(conf, settings, {"running": "1"}, entry=5)
    assert not gone["ok"] and "model 6 is not there" in gone["problem"]


def test_settings_without_a_field_are_name_value_lines(tmp_path):
    settings = all_settings()
    conf = scratch(tmp_path, {"version": 2, "server": {"port": 8080}, "engine": {"max-context": 8192, "gap-warnings": True, "eos-ids": "1,2", "trace-ring": 64},
                              "models": [{"model": "m.basalt", "greedy": True, "tokens": "12"}]})
    data = basaltconf.read(conf)["data"]
    other = basaltconf.others(data, settings)
    assert other == {"server": "", "engine": "gap-warnings = true\neos-ids = 1,2\ntrace-ring = 64", "model": "greedy = true\ntokens = \"12\""}
    assert basaltconf.apply_others(data, settings, other) == (data, [])                 # as read: nothing changes
    result = basaltconf.save(conf, settings, {}, other={"engine": "gap-warnings = false\n# a note\nreproducible = true\ntrace-ring=64\n",
                                                        "model": "tokens = \"12\"", "server": ""})
    assert result["ok"] and len(result["changes"]) == 4, result
    data = json.loads(conf.read_text(encoding="utf-8"))
    assert data["engine"] == {"max-context": 8192, "gap-warnings": False, "trace-ring": 64, "reproducible": True}
    assert data["models"] == [{"model": "m.basalt", "tokens": "12"}] and data["server"] == {"port": 8080}
    for text, part, words in (("max-context = 1", "engine", "has a field of its own, \"Context size (tokens)\""), ("port = 1", "server", "has a field of its own"),
                              ("api-key = abc", "server", "cannot be in Basalt's config file"), ("config = x.json", "server", "command line only"),
                              ("just words", "engine", "not written as name = value"), ("a = 1\na = 2", "model", "is there twice")):
        bad = basaltconf.save(conf, settings, {}, other={part: text})
        assert not bad["ok"] and words in bad["problem"], bad
    assert json.loads(conf.read_text(encoding="utf-8")) == data


def test_a_key_in_the_file_is_never_shown_and_never_lost(tmp_path):
    settings = all_settings()
    conf = scratch(tmp_path, {"version": 2, "server": {"api-key": "do-not-show-me", "API_KEY_file": "/somewhere"}, "models": [{"model": "m.basalt"}]})
    data = basaltconf.read(conf)["data"]
    assert basaltconf.others(data, settings)["server"] == ""
    assert basaltconf.save(conf, settings, {"port": 9000}, other={"server": "session-ttl = 5"})["ok"]
    after = json.loads(conf.read_text(encoding="utf-8"))["server"]
    assert after == {"api-key": "do-not-show-me", "API_KEY_file": "/somewhere", "session-ttl": 5, "port": 9000}


CARDS = {"version": 2, "models": [{"model": "m.basalt", "gpu": "0"}]}


def test_card_settings_basalt_refuses_are_not_written(tmp_path):
    """Basalt's guide (docs/configuration/gpus.md): a card list needs a mode, a mode or shares with one card are errors,
    a card listed twice or past the visible cards stops the start, no model runs "tensor", pool has no shares."""
    settings = all_settings()
    conf = scratch(tmp_path, CARDS)
    before = conf.read_text(encoding="utf-8")
    for edits, cards, words in (
            ({"gpu": "0,1"}, 2, "names 2 cards, so \"What the cards do together\" must be set"),
            ({"gpu_mode": "peer"}, 2, "is set, but \"Cards to use\" names one card"),
            ({"gpu": "zero, one", "gpu_mode": "split"}, 2, "is not a card number like 0"),
            ({"gpu": "auto"}, 2, "is not a card number like 0"),
            ({"gpu": "0,0", "gpu_mode": "peer"}, 2, "card 0 is listed twice"),
            ({"gpu": "0,2", "gpu_mode": "peer"}, 2, "names card 2, but this computer has cards 0 to 1"),
            ({"gpu": "1"}, 1, "names card 1, but this computer has only card 0"),
            ({"gpu": "all"}, 2, "must be set"),
            ({"gpu": "0,1", "gpu_mode": "peer", "gpu_share": "3,1,1"}, 3, "has 3 numbers for 2 cards"),
            ({"gpu": "0,1", "gpu_mode": "peer", "gpu_share": "3,0"}, 2, "is not one number above 0 for each card"),
            ({"gpu": "0,1", "gpu_mode": "pool", "gpu_share": "1,1"}, 2, "\"pool\" has no shares"),
            ({"gpu_share": "3,1"}, 2, "is set, but \"Cards to use\" names one card")):
        result = basaltconf.save(conf, settings, edits, cards=cards)
        assert not result["ok"] and "Basalt would refuse to start" in result["problem"] and words in result["problem"], (edits, result)
        assert conf.read_text(encoding="utf-8") == before and basaltconf.backups(conf) == []
    for edits, cards in (({"gpu": "0,1", "gpu_mode": "peer"}, 2), ({"gpu": "1,0", "gpu_mode": "split", "gpu_share": "3,1"}, 2),
                         ({"gpu": "all", "gpu_mode": "pool", "gpu_share": ""}, 3), ({"gpu": "0,1,2", "gpu_mode": "peer"}, None), ({"gpu": "", "gpu_mode": "", "gpu_share": ""}, 2)):
        assert basaltconf.save(conf, settings, edits, cards=cards)["ok"], edits
        assert basaltconf.card_problems(json.loads(conf.read_text(encoding="utf-8")), settings, cards=cards) == []


def test_shares_that_no_longer_fit_the_cards_are_named(tmp_path):
    """The two cases the review found: a third card added while two shares stay, and one card again while shares stay."""
    settings = all_settings()
    conf = scratch(tmp_path, {"version": 2, "models": [{"model": "m.basalt", "gpu": [0, 1], "gpu-mode": "peer", "gpu-share": "3,1"}],
                              "engine": {"peer-reserve-mib": 900}})
    data = basaltconf.read(conf)["data"]
    shown = basaltconf.values(data, settings)
    assert shown["gpu"] == "0,1" and shown["gpu_share"] == "3,1" and shown["peer_reserve"] == 900 and basaltconf.card_problems(data, settings, cards=3) == []
    more = basaltconf.save(conf, settings, {"gpu": "0,1,2"}, cards=3)
    assert not more["ok"] and "has 2 numbers for 3 cards" in more["problem"]
    less = basaltconf.save(conf, settings, {"gpu": "0", "gpu_mode": ""}, cards=3)
    assert not less["ok"] and "\"Each card's share\" is set, but \"Cards to use\" names one card" in less["problem"]
    assert basaltconf.save(conf, settings, {"gpu": "0,1,2", "gpu_share": "3,1,1"}, cards=3)["ok"]
    assert basaltconf.save(conf, settings, {"gpu": "0", "gpu_mode": "", "gpu_share": ""}, cards=3)["ok"]
    assert json.loads(conf.read_text(encoding="utf-8"))["models"] == [{"model": "m.basalt", "gpu": "0"}]


def test_a_file_that_is_already_wrong_about_cards_can_still_be_changed_elsewhere(tmp_path):
    settings = all_settings()
    conf = scratch(tmp_path, {"version": 2, "models": [{"model": "m.basalt", "gpu": "0,1"}]})          # no mode: Basalt refuses it as it is
    assert len(basaltconf.card_problems(basaltconf.read(conf)["data"], settings, cards=2)) == 1
    assert basaltconf.save(conf, settings, {"context": "32768"}, cards=2)["ok"]                        # another setting: not held back
    assert basaltconf.save(conf, settings, {"gpu_mode": "peer"}, cards=2)["ok"]                        # and the fix itself


def test_the_file_as_it_was_can_be_put_back_and_that_can_be_undone(tmp_path):
    settings = all_settings()
    conf = scratch(tmp_path, {"version": 2, "models": [{"model": "m.basalt"}], "server": {"port": 8080}})
    first = conf.read_bytes()
    assert not basaltconf.restore(conf)["ok"]                                                           # nothing was written yet: no copy
    assert basaltconf.save(conf, settings, {"port": 9000}, now=1_800_000_000)["ok"]
    second = conf.read_bytes()
    back = basaltconf.restore(conf, now=1_800_000_100)
    assert back["ok"] and conf.read_bytes() == first and len(basaltconf.backups(conf)) == 1
    assert basaltconf.backups(conf)[0].read_bytes() == second
    again = basaltconf.restore(conf, now=1_800_000_200)                                                 # pressing again undoes it
    assert again["ok"] and conf.read_bytes() == second and basaltconf.backups(conf)[0].read_bytes() == first


def test_a_value_the_field_cannot_show_is_named_and_left_alone(tmp_path):
    settings = all_settings()
    conf = scratch(tmp_path, {"version": 2, "models": [{"model": "m.basalt"}], "engine": {"vram-reserve-mib": 2048.5, "max-context": 8192}})
    data = basaltconf.read(conf)["data"]
    assert basaltconf.not_shown(data, settings) == ['"Graphics memory kept free (MiB)" (2048.5)']
    assert basaltconf.save(conf, settings, {"context": "16384"})["ok"]
    assert json.loads(conf.read_text(encoding="utf-8"))["engine"] == {"vram-reserve-mib": 2048.5, "max-context": 16384}


def test_model_files_keep_the_configs_own_slashes(tmp_path):
    """A Windows config writes models\\name.basalt. The list of model files must offer the others written the same way."""
    (tmp_path / "models").mkdir()
    for name in ("a.basalt", "b.basalt"):
        (tmp_path / "models" / name).write_text("x", encoding="utf-8")
    conf = tmp_path / "basalt.json"
    slash = {"models": [{"model": "models/a.basalt"}]}
    assert basaltconf.model_files(conf, slash) == ["models/a.basalt", "models/b.basalt"]
    back = {"models": [{"model": "models\\a.basalt"}]}
    files = basaltconf.model_files(conf, back)
    assert files[0] == "models\\a.basalt" and (files == ["models\\a.basalt", "models\\b.basalt"] or os.name != "nt" and files == ["models\\a.basalt"])
    assert basaltconf.model_files(conf, {"models": [{"model": "a.basalt"}]}) == ["a.basalt"]


# ---------- what Basalt would refuse is not written (second review: N1, N3, N5) ----------
@pytest.mark.parametrize("key,bad,good", [
    ("top_p", ["2", "0", "-0.1", "1.01"], ["1", "0.95", "0.01"]),
    ("temperature", ["-1", "-0.01"], ["0", "0.7", "2"]),
    ("seed", ["0.5", "1.5"], ["42", "0", "-1"]),
    ("answer_room", ["word", "-1", "2.5", "true"], ["auto", "AUTO", "0", "4096"]),
    ("min_p", ["2", "-0.1"], ["0", "1", "0.05"]),
    ("tfs", ["2", "-1"], ["0", "1", "0.9"]),
    ("typical", ["2"], ["0.5"]),
    ("top_a", ["2"], ["0", "0.2"]),
    ("xtc_threshold", ["2", "0.51"], ["0", "0.5", "0.1"]),
    ("xtc_probability", ["2"], ["1", "0.5"]),
    ("repetition_penalty", ["0", "-1"], ["1", "1.1"]),
    ("thinking_temperature", ["-1"], ["0", "0.6"]),
    ("cost_in", ["-1"], ["0", "2.5"]),
])
def test_a_value_basalt_would_refuse_is_not_written(tmp_path, key, bad, good):
    """The limits are Basalt 0.7.3's own (serve/config.py: SAMPLING_KEYS, answer_room, cost_rate)."""
    settings = all_settings()
    conf = scratch(tmp_path, {"version": 2, "models": [{"model": "m.basalt"}]})
    before = conf.read_text(encoding="utf-8")
    label = next(s["label"] for s in settings if s["key"] == key)
    for value in bad:
        result = basaltconf.save(conf, settings, {key: value})
        assert not result["ok"] and result["problem"].startswith(label + ":") and "Basalt would refuse to start with it." in result["problem"], (value, result)
        assert conf.read_text(encoding="utf-8") == before and not basaltconf.backups(conf)
    for i, value in enumerate(good):
        assert basaltconf.save(conf, settings, {key: value}, now=1_800_000_000 + i)["ok"], value


def test_the_sentence_for_a_refused_value_says_what_basalt_takes():
    by_key = {s["key"]: s for s in all_settings()}
    said = lambda key, value: basaltconf.bound_problem(by_key[key], value)
    assert said("top_p", 2) == "Top-p: 2 is not a number above 0 and at most 1. Basalt would refuse to start with it."
    assert said("xtc_threshold", 2).startswith(f"{by_key['xtc_threshold']['label']}: 2 is not a number from 0 to 0.5.")
    assert said("temperature", -1).startswith(f"{by_key['temperature']['label']}: -1 is not a number 0 or more.")
    assert said("seed", 0.5).startswith(f"{by_key['seed']['label']}: 0.5 is not a whole number.")
    assert "\"word\" is not \"auto\" or a whole number 0 or more." in said("answer_room", "word")
    assert said("context", "anything") is None               # no limit in the list: the engine says it at its start
    for wrong in ({"least": "0"}, {"most": True}, {"whole": 1}, {"words": "auto"}):
        assert basaltconf.check_setting({**by_key["top_p"], **wrong}), wrong


def test_other_settings_take_only_names_basalt_has(tmp_path):
    settings, names = all_settings(), basaltconf.load_names(user_file=tmp_path / "none.json")
    conf = scratch(tmp_path, {"version": 2, "server": {"port": 8080}, "engine": {"an-old-name": 1}, "models": [{"model": "m.basalt"}]})
    before = conf.read_text(encoding="utf-8")
    for part, text, words in (("engine", "no-such-flag = 1", "Basalt 0.7.3 has no setting named \"no-such-flag\""),
                              ("model", "gap-warning = true", "has no setting named \"gap-warning\""),          # one letter short
                              ("server", "gap-warnings = true", "is a setting of the engine, not of the whole server"),
                              ("server", "max-context = 1", "has a field of its own"),
                              ("server", "reasoning-effort = high", "has a field of its own, \"Thinking effort\""),
                              ("engine", "no-kv-pool = true", "is a setting of the whole server"),
                              ("server", "nonsense = 1", "has no setting named \"nonsense\"")):
        result = basaltconf.save(conf, settings, {}, other={part: text}, known=names)
        assert not result["ok"] and words in result["problem"], (text, result)
        assert conf.read_text(encoding="utf-8") == before
    # a name Basalt has is written; one the file already held is left alone, whatever it is
    ok = basaltconf.save(conf, settings, {}, other={"engine": "an-old-name = 2\ngap-warnings = false\ntrace_ring = 64", "server": "no-kv-pool = true"}, known=names)
    assert ok["ok"], ok
    data = json.loads(conf.read_text(encoding="utf-8"))
    assert data["engine"] == {"an-old-name": 2, "gap-warnings": False, "trace-ring": 64} and data["server"] == {"port": 8080, "no-kv-pool": True}
    # a newer Basalt: the person adds its new name in their own options.json
    mine = tmp_path / "options.json"
    mine.write_text(json.dumps({"basalt_names": ["brand-new-flag"]}), encoding="utf-8")
    newer = basaltconf.load_names(user_file=mine)
    assert basaltconf.save(conf, settings, {}, other={"engine": "an-old-name = 2\ngap-warnings = false\ntrace-ring = 64\nbrand-new-flag = 3"}, known=newer)["ok"]
    assert basaltconf.name_problem("anything", "engine", {}) is None and basaltconf.name_problem("anything", "engine", None) is None   # no list: no check


def test_several_models_a_change_says_whom_it_is_for(tmp_path):
    """The second review's case: model 1 has kv fp16, all models share kv q4_0. Emptying model 1's field used to take
    the shared value away too, so model 2 changed without a word."""
    settings = all_settings()
    start = {"version": 2, "engine": {"max-context": 65536, "kv": "int8"},
             "models": [{"model": "a.basalt", "kv": "fp16"}, {"model": "b.basalt"}]}
    conf = scratch(tmp_path, start)
    kv, context = (next(s["label"] for s in settings if s["key"] == k) for k in ("kv", "context"))
    gone = basaltconf.save(conf, settings, {"kv": ""}, entry=0, now=1_800_000_000)
    assert gone["changes"] == [f"{kv}: fp16 → int8, the value all models share, for this model"]
    data = json.loads(conf.read_text(encoding="utf-8"))
    assert data["engine"] == start["engine"] and data["models"] == [{"model": "a.basalt"}, {"model": "b.basalt"}]      # model 2 is as it was
    again = basaltconf.save(conf, settings, {"kv": ""}, entry=0, now=1_800_000_001)      # emptied once more: now it is the shared value that goes
    assert again["changes"] == [f"{kv}: int8 → Basalt's default, for every model (the file sets it for all models at once)"]
    shared = basaltconf.save(conf, settings, {"context": "32768"}, entry=1, now=1_800_000_002)
    assert shared["changes"] == [f"{context}: 65536 → 32768, for every model (the file sets it for all models at once)"]
    own = basaltconf.save(conf, settings, {"kv": "nvfp4", "running": "3"}, entry=1, now=1_800_000_003)      # new values: this model's own
    assert sorted(own["changes"]) == sorted([f"{kv}: Basalt's default → nvfp4, for this model",
                                            f"{next(s['label'] for s in settings if s['key'] == 'running')}: Basalt's default → 3, for this model"])
    data = json.loads(conf.read_text(encoding="utf-8"))
    assert data["engine"] == {"max-context": 32768} and data["models"] == [{"model": "a.basalt"}, {"model": "b.basalt", "kv": "nvfp4", "max-running": 3}]
    # one model in the file: as before, a model-wide setting goes where all models share it, and nothing is added to the sentence
    single = scratch(tmp_path, {"version": 2, "models": [{"model": "a.basalt"}]}, name="single.json")
    one = basaltconf.save(single, settings, {"kv": "nvfp4"})
    assert one["changes"] == [f"{kv}: Basalt's default → nvfp4"] and json.loads(single.read_text(encoding="utf-8"))["engine"] == {"kv": "nvfp4"}


def test_when_the_cards_cannot_be_counted_the_save_says_what_it_could_not_check(tmp_path):
    """No driver tool, or it is switched off: the card count is not known. What needs no count is still refused; the
    rest is written, and the Log is told what nobody checked."""
    settings = all_settings()
    conf = scratch(tmp_path, {"version": 2, "models": [{"model": "m.basalt"}]})
    refused = basaltconf.save(conf, settings, {"gpu": "0,1"}, cards=None)                # two cards and no mode: wrong with any count
    assert not refused["ok"] and "must be set" in refused["problem"]
    high = basaltconf.save(conf, settings, {"gpu": "0,5", "gpu_mode": "peer"}, cards=None, now=1_800_000_000)
    assert high["ok"] and len(high["unchecked"]) == 1 and "could not check that card 5" in high["unchecked"][0]
    every = basaltconf.save(conf, settings, {"gpu": "all", "gpu_mode": ""}, cards=None, now=1_800_000_001)
    assert every["ok"] and len(every["unchecked"]) == 1 and "is \"all\"" in every["unchecked"][0] and "cannot count" in every["unchecked"][0]
    same = basaltconf.save(conf, settings, {"context": "8192"}, cards=None, now=1_800_000_002)      # said when it changes, not at every Save
    assert same["ok"] and same["unchecked"] == []
    known = basaltconf.save(conf, settings, {"gpu": "0"}, cards=2, now=1_800_000_003)
    assert known["ok"] and known["unchecked"] == []
    assert basaltconf.save(conf, settings, {"gpu": "0,5", "gpu_mode": "peer"}, cards=2)["ok"] is False      # with a count it is refused, as before
