"""Every setting the two servers have is reachable in the launcher. The servers' own lists are in tests/data (names
only): `strata launch`'s flags from Strata 0.2.29's launch parser; Basalt 0.7.3's settings from its guide's tables,
its `basalt serve` parser and its engine's own flag list. A new server version means new files there, and this test
then says which setting has no place in the launcher yet."""
import json
from pathlib import Path

from strata_launcher import basaltconf, command, config, options

DATA = Path(__file__).resolve().parent / "data"

# ---------------------------------------------------------------- Strata
SETUP_TAB = {"--preset", "--model", "--family", "--model-path", "--data-dir"}          # "What to start" on the Setup tab
# What the launcher's own buttons give Strata: Start, the plan before it, Stop, the status and preset lists, Copy API key.
BUTTONS = {"--save-preset", "--restart", "--no-tui", "--yes", "--plan", "--output", "--status", "--stop", "--list-presets", "--show-key"}
NOT_A_SETTING = {
    "--api-key": "a key typed here would be stored in the launcher's settings and shown in the Log tab; the launcher never keeps a key. "
                 "Strata makes one, or reads it from the variable named in \"Take the API key from this environment variable\"",
    "--delete-preset": "an action on Strata's saved presets, not a setting of a start",
}


def strata_flags():
    lines = [x.strip() for x in (DATA / "strata-0.2.29-launch-flags.txt").read_text(encoding="utf-8").splitlines()]
    lines = [x for x in lines if x and not x.startswith("#")]
    return [x for x in lines if not x.endswith("*")], [x.split()[0] for x in lines if x.endswith("*")]


def test_every_strata_launch_flag_has_a_place():
    flags, refused = strata_flags()
    assert len(flags) == 64 and sorted(refused) == ["--dspark", "--dsv41-package", "--full-quality", "--speed"]
    opts, problems = options.load(user_file=Path("does-not-exist.json"))
    assert problems == []
    by_setting = set()
    for s in opts["settings"]:
        for words in (s.get("flags", []), s.get("on", []), s.get("off", []), *s.get("flags_for", {}).values()):
            by_setting.update(w for w in words if str(w).startswith("--"))
    cfg = config.fresh()
    cfg["strata_command"] = "strata"
    by_button = set()
    for cmd in (command.launch_command(cfg, opts), command.plan_command(cfg, opts), command.stop_command(cfg), command.status_command(cfg),
                command.key_command(cfg), command.presets_command(cfg)):
        by_button.update(w for w in cmd if w.startswith("--"))
    assert BUTTONS <= by_button
    source = set()
    for kind in ({"kind": "preset", "preset": "p"}, {"kind": "files", "model_path": "m", "data_dir": "d"}, {"kind": "model", "family": "f", "model": "m"}):
        source.update(w for w in command.source_flags(kind) if w.startswith("--"))
    assert source == SETUP_TAB
    missing = [f for f in flags if f not in by_setting | SETUP_TAB | BUTTONS | set(NOT_A_SETTING)]
    assert missing == [], f"`strata launch` flags with no place in the launcher: {missing}"
    assert not (by_setting & set(refused)), "a setting adds a flag Strata refuses"
    unknown = sorted(f for f in by_setting if f not in flags and f != "--no-resident-experts")
    assert unknown == [], f"settings add flags `strata launch` does not have: {unknown}"


# ---------------------------------------------------------------- Basalt
def basalt_lists():
    out, name = {}, None
    for line in (DATA / "basalt-0.7.3-settings.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("["):
            name = line.strip("[]")
            out[name] = []
        elif line and not line.startswith("#"):
            out[name].append(line)
    return out


# Guide rows and parser options that are no setting of the config file.
NOT_IN_CONFIG = {
    "api-key": "command line only", "api-key-file": "command line only: the API-key file on the Setup tab", "config": "the config file itself, on the Setup tab",
    "totals-reset": "command line only", "engine-bin": "set by `basalt serve` itself",
    "resident": "the guide's row for what Basalt chooses by itself; the settings are resident-experts and resident-budget-gib",
    "no-grammar": "the off side of grammar", "no-kv-pool": "the off side of kv-pool",
}


def test_every_basalt_setting_has_a_field_in_the_right_part_of_the_file():
    lists = basalt_lists()
    assert len(lists["guide"]) == 143 and len(lists["server"]) == 73 and len(lists["engine"]) == 149
    settings, problems = basaltconf.load_settings(user_file=Path("does-not-exist.json"), platform="linux")
    assert problems == []
    names = {s["name"]: s for s in settings}
    assert len(names) == len(settings)
    missing = [n for n in dict.fromkeys(lists["guide"] + lists["server"]) if n not in names and n not in NOT_IN_CONFIG]
    assert missing == [], f"Basalt settings with no field: {missing}"
    assert set(basaltconf.NOT_IN_FILE) <= set(NOT_IN_CONFIG)
    for s in settings:                                       # Basalt refuses a setting in the wrong part of its file
        n = s["name"]
        if n in lists["model"]:
            assert s["where"] in ("model", "engine"), n
        elif n in lists["server"]:
            assert s["where"] == "server", n
        else:
            assert s["where"] in ("engine", "model") and n in lists["engine"], n
    # What has no field (the engine's diagnostic flags, a later version's settings) goes through "Other settings".
    for n in lists["engine"]:
        if n not in names:
            assert basaltconf.other_lines(f"{n} = 1", "engine", settings) == {n: 1}


def sample(s):
    if s["type"] == "number":
        return s["max"]
    if s["type"] == "choice":
        values = [o[0] for o in s["options"] if o[0] != ""]
        return values[-1] if values else "models/x.basalt"
    if s["as"] == "number" and s.get("whole"):
        return "7"
    return {"number": "0.25", "list": "1,20" if s.get("count") == 2 else "a.example,b.example", "auto": "auto", "int": "7"}.get(s["as"], "some text")


def test_every_basalt_setting_is_written_where_basalt_reads_it_and_read_back(tmp_path):
    settings, _ = basaltconf.load_settings(user_file=Path("does-not-exist.json"), platform="linux")
    conf = tmp_path / "basalt.json"
    conf.write_text(json.dumps({"version": 2, "models": [{"model": "models/demo.basalt"}]}), encoding="utf-8")
    edits = {s["key"]: sample(s) for s in settings if s["name"] not in ("gpu", "gpu-mode", "gpu-share")}
    edits.update(gpu="0,1", gpu_mode="split", gpu_share="3,1")
    result = basaltconf.save(conf, settings, edits, cards=2)
    assert result["ok"], result["problem"]
    assert len(result["changes"]) == len(settings)
    data = json.loads(conf.read_text(encoding="utf-8"))
    for s in settings:
        part = data["server"] if s["where"] == "server" else data["engine"] if s["where"] == "engine" else data["models"][0]
        assert s["name"] in part, s["name"]
        value = part[s["name"]]
        if s.get("as") == "bool":
            assert isinstance(value, bool), s["name"]
        elif s.get("as") == "list":
            assert isinstance(value, list), s["name"]
        elif s["type"] == "number" or s.get("as") in ("int", "number"):
            assert isinstance(value, (int, float)) and not isinstance(value, bool), s["name"]
    assert data["engine"]["control-vector-layer-range"] == [1, 20] and data["server"]["allowed-host"] == ["a.example", "b.example"]
    assert basaltconf.values(basaltconf.read(conf)["data"], settings) == {k: (v if not isinstance(v, str) else v) for k, v in edits.items()}
    assert basaltconf.save(conf, settings, edits, cards=2)["changes"] == []             # the same again: nothing to write
    cleared = basaltconf.save(conf, settings, {s["key"]: basaltconf.empty(s) for s in settings if not s.get("required")}, cards=2)
    assert cleared["ok"] and json.loads(conf.read_text(encoding="utf-8")) == {"version": 2, "models": [{"model": "models/x.basalt"}], "server": {}, "engine": {}}


def test_the_names_basalt_knows_are_those_of_its_own_tables():
    """"Other settings" refuses a name Basalt does not have. The names it goes by are the three lists taken from Basalt
    itself (its option parser, its model options, its engine's --list-flags), kept beside the tests."""
    names = basaltconf.load_names(user_file=Path("does-not-exist.json"))
    assert names["version"] == "0.7.3" and names["added"] == set()
    lists = basalt_lists()
    for part in ("server", "model", "engine"):
        assert names[part] == set(lists[part]), part
    settings, _ = basaltconf.load_settings(user_file=Path("does-not-exist.json"), platform="linux")
    for s in settings:                                       # every listed setting stands where Basalt takes it
        part = "server" if s["where"] == "server" else "engine"
        assert basaltconf.name_problem(s["name"], part, names) is None, s["name"]
