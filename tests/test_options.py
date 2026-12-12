import json

from strata_launcher import options


def write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_built_in_list_is_sound(tmp_path):
    opts, problems = options.load(user_file=tmp_path / "none.json")
    assert problems == []
    keys = [s["key"] for s in opts["settings"]]
    assert len(keys) == len(set(keys)) and "port" in keys and "access" in keys
    for s in opts["settings"]:
        assert options.check_setting(s) is None
        assert options.valid(s, s["default"])


def test_built_in_defaults_name_no_model_or_machine(tmp_path):
    opts, _ = options.load(user_file=tmp_path / "none.json")
    values = options.defaults(opts)
    assert values["access"] == "local"                      # the safe choice
    assert values["context"] == "" and values["gpu"] == "" and values["reserve"] is None


def test_user_file_replaces_adds_and_removes(tmp_path):
    user = write(tmp_path / "options.json", {
        "settings": [
            {"key": "port", "label": "Port", "type": "number", "default": 9000, "min": 2000, "max": 9999, "flags": ["--port", "{value}"]},
            {"key": "low_ram", "group": "Mine", "label": "Low-RAM mode", "type": "switch", "default": True,
             "on": ["--set", "resident-experts=on"], "off": []},
        ],
        "remove": ["feed", "tune"],
        "address": "http://127.0.0.1:{port}/",
    })
    opts, problems = options.load(user_file=user)
    assert problems == []
    by_key = {s["key"]: s for s in opts["settings"]}
    assert by_key["port"]["default"] == 9000
    assert by_key["low_ram"]["on"] == ["--set", "resident-experts=on"]
    assert "feed" not in by_key and "tune" not in by_key
    assert options.address(opts, options.defaults(opts)) == "http://127.0.0.1:9000"


def test_broken_entries_are_left_out_and_named(tmp_path):
    user = write(tmp_path / "options.json", {"settings": [
        {"key": "a", "label": "A", "type": "slider"},
        {"label": "no key", "type": "text"},
        {"key": "c", "label": "C", "type": "choice", "options": []},
        {"key": "d", "label": "D", "type": "number", "min": 5, "max": 1, "default": 3},
        {"key": "ok", "label": "Fine", "type": "text", "flags": ["--x", "{value}"]},
    ], "remove": "feed"})
    opts, problems = options.load(user_file=user)
    assert [s["key"] for s in opts["settings"]][-1] == "ok"
    assert len(problems) == 5
    assert all("options.json" in p for p in problems)


def test_unreadable_user_file_falls_back(tmp_path):
    bad = tmp_path / "options.json"
    bad.write_text("{ not json", encoding="utf-8")
    opts, problems = options.load(user_file=bad)
    assert len(opts["settings"]) > 5 and len(problems) == 1


def test_clean_values_keeps_what_fits(tmp_path):
    opts, _ = options.load(user_file=tmp_path / "none.json")
    values = options.clean_values(opts, {"context": "64k", "parallel": "48", "port": "8080", "reserve": 1024, "gone": 1, "access": "lan",
                                         "kv": "q9", "speed": "full"})
    assert values["context"] == "64k" and values["access"] == "lan" and values["reserve"] == 1024
    assert values["parallel"] == "48"                       # Strata takes 1 to 64: a saved 48 is kept, not dropped
    assert values["kv"] == "" and "speed" not in values     # not a choice: back to the default; a setting that is gone: dropped
    assert values["port"] == 8080                           # text is not a number: back to the default
    assert "gone" not in values
    assert options.clean_values(opts, None) == options.defaults(opts)


def test_template_is_written_once(tmp_path):
    path = tmp_path / "sub" / "options.json"
    options.write_user_template(path)
    first = path.read_text(encoding="utf-8")
    assert json.loads(first)["settings"] == []
    path.write_text('{"settings": [], "remove": ["kv"]}', encoding="utf-8")
    options.write_user_template(path)
    assert "kv" in path.read_text(encoding="utf-8")
    opts, problems = options.load(user_file=path)
    assert problems == [] and "kv" not in [s["key"] for s in opts["settings"]]


def test_values_strata_would_refuse_are_named_before_a_start(tmp_path):
    """What `strata launch` refuses (its own checks, Strata 0.2.29): a card list that is not numbers, roles that are
    not number=role, two main cards, a card list together with roles, a context under 1024 tokens, 65 requests."""
    opts, _ = options.load(user_file=tmp_path / "none.json")
    check = lambda **v: options.problems(opts, options.clean_values(opts, v))
    assert check() == [] and check(gpu="0,1", context="128k", parallel="64", set="a=1 b=2") == []
    assert check(gpu_roles="1=main, 0=helper;2:off") == []
    assert "not a card number" in check(gpu="0 1")[0] and "not a card number" in check(gpu="all")[0]
    assert "listed twice" in check(gpu="0,0")[0]
    assert "number=role" in check(gpu_roles="0=boss")[0] and "number=role" in check(gpu_roles="main")[0]
    assert "only one card can be main" in check(gpu_roles="0=main,1=main")[0] and "named twice" in check(gpu_roles="0=main,0=off")[0]
    both = check(gpu="0,1", gpu_roles="0=main,1=helper")
    assert len(both) == 1 and "not both" in both[0] and "Cards to use" in both[0] and "A role for each card" in both[0]
    assert "too small" in check(context="512")[0] and "not a size" in check(context="big")[0] and check(context="1m") == []
    assert "from 1 to 64" in check(parallel="65")[0] and "from 1 to 64" in check(parallel="two")[0]
    assert "name=value" in check(set="prefill")[0] and "above 0" in check(vram_budget="0")[0] and "not a number" in check(ram_budget="lots")[0]
    assert "one word" in check(listen="192.0.2.5 and more")[0]


def test_settings_for_one_start_are_switches(tmp_path):
    opts, _ = options.load(user_file=tmp_path / "none.json")
    once = {s["key"] for s in opts["settings"] if s.get("once")}
    assert once == {"retune", "new_key", "move_data"} and all(s["type"] == "switch" for s in opts["settings"] if s.get("once"))
