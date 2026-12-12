"""Basalt's settings in the window: the list of settings the Settings tab shows while Basalt is chosen, and reading
and writing Basalt's own config file. Pure functions, no window and no program.

Strata takes its settings as flags of `strata launch`, so the launcher keeps them itself. Basalt reads a config file
when it starts ({"version": 2, "server": {...}, "engine": {...}, "models": [{...}]}), so that file is the one place
its settings live: the window shows what the file says and Save writes the changed settings back into it. Nothing is
kept a second time in the launcher's own settings, so the file and the window cannot disagree.

Where a setting is found: a server setting in "server". Every other setting in the chosen entry of "models", else in
"engine" (Basalt lets a model entry overrule "engine", which every model shares). A setting is written back where it
was found; a new one goes where the settings list says ("where"). What the list does not name is shown as
"name = value" lines (others) and is left exactly as it is unless such a line is changed.

Basalt reads the file only when it starts and refuses to start with a file it does not accept. So what Basalt's own
guide says it refuses about graphics cards is checked here before the file is written (card_problems), and the file
as it was can be put back (restore).
"""

from __future__ import annotations

import copy
import json
import math
import os
import shutil
import sys
import time
from pathlib import Path

from . import options, paths

WHERE = ("server", "engine", "model")
KINDS = ("text", "int", "bool", "number", "list", "auto")    # how a value is written into the file ("as")
GPU_MODES = ("peer", "split", "tensor", "pool")              # Basalt's guide, docs/configuration/gpus.md
# Names Basalt takes on its command line only, or sets itself; its config file may not hold them.
NOT_IN_FILE = ("api-key", "api-key-file", "config", "totals-reset", "engine-bin")
BACKUP_MARK = ".before-launcher-"
BACKUPS_KEPT = 5
MODEL_ENDING = ".basalt"


# ---------- the settings list ----------
BOUNDS = ("least", "most", "above")


def check_setting(s) -> str | None:
    """None for a usable Basalt setting, else one plain sentence that says what is wrong with it."""
    why = options.check_setting(s)
    if why:
        return why
    key = s["key"]
    if s["type"] == "switch":
        return f"setting '{key}': a Basalt setting cannot be a switch; use a choice with \"as\": \"bool\""
    if s.get("where") not in WHERE:
        return f"setting '{key}': 'where' must be one of {', '.join(WHERE)}"
    if not isinstance(s.get("name"), str) or not s["name"].strip():
        return f"setting '{key}': 'name' (the setting's name in Basalt's config file) is missing"
    if s.get("as", "text") not in KINDS:
        return f"setting '{key}': 'as' must be one of {', '.join(KINDS)}"
    if s["type"] == "number" and not s.get("optional"):
        return f"setting '{key}': a Basalt number needs 'optional': true (empty means Basalt's own default)"
    systems = s.get("systems")
    if systems is not None and not (isinstance(systems, list) and all(isinstance(x, str) for x in systems)):
        return f"setting '{key}': 'systems' must be a list such as [\"linux\"]"
    for bound in BOUNDS:
        if bound in s and (isinstance(s[bound], bool) or not isinstance(s[bound], (int, float))):
            return f"setting '{key}': '{bound}' must be a number"
    if "whole" in s and not isinstance(s["whole"], bool):
        return f"setting '{key}': 'whole' must be true or false"
    words = s.get("words")
    if words is not None and not (isinstance(words, list) and all(isinstance(x, str) for x in words)):
        return f"setting '{key}': 'words' must be a list of words such as [\"auto\"]"
    return None


def bounds_text(s: dict) -> str:
    """What Basalt takes for this setting, as the end of a sentence: "a number above 0 and at most 1"."""
    parts = []
    if "above" in s:
        parts.append(f"above {s['above']:g}")
    if "least" in s:
        parts.append(f"from {s['least']:g}" if "most" in s else f"{s['least']:g} or more")
    if "most" in s:
        parts.append(f"to {s['most']:g}" if "least" in s else f"at most {s['most']:g}")
    what = ("a whole number" if s.get("whole") else "a number") + (" " + (" " if "least" in s and "most" in s else " and ").join(parts) if parts else "")
    return " or ".join([f'"{w}"' for w in s.get("words") or []] + [what])


def bound_problem(s: dict, value) -> str | None:
    """One plain sentence when Basalt would refuse this value at its start, by the limits the settings list gives
    ('least', 'most', 'above', 'whole', and 'words' for the words it takes instead of a number). None when it is
    fine, or when the list gives no limit: then only Basalt's engine knows, and says so when it starts."""
    if not any(k in s for k in (*BOUNDS, "whole", "words")):
        return None
    items = value if isinstance(value, list) else [value]
    for v in items:
        if isinstance(v, str):
            if v.strip().lower() in [w.lower() for w in s.get("words") or []]:
                continue
            return f"{s['label']}: \"{v}\" is not {bounds_text(s)}. Basalt would refuse to start with it."
        if isinstance(v, bool):
            if "words" in s and not any(k in s for k in BOUNDS):
                continue
            return f"{s['label']}: {text_of(v)} is not {bounds_text(s)}. Basalt would refuse to start with it."
        bad = (("above" in s and not v > s["above"]) or ("least" in s and v < s["least"]) or ("most" in s and v > s["most"])
               or (s.get("whole") and v != int(v)))
        if bad:
            return f"{s['label']}: {v:g} is not {bounds_text(s)}. Basalt would refuse to start with it."
    return None


def on_this_system(s: dict, platform: str | None = None) -> bool:
    """Whether Basalt has this setting on this system ('systems' lists the beginnings of sys.platform it exists on)."""
    systems = s.get("systems")
    return not systems or any((platform or sys.platform).startswith(x) for x in systems)


def _normalise(s: dict) -> dict:
    s = options._normalise(s)
    s["name"] = config_name(s["name"])
    s["as"] = "int" if s["type"] == "number" else s.get("as", "text")
    return s


def default_file() -> Path:
    return Path(__file__).resolve().parent / "basalt_options.json"


def load_settings(user_file: Path | None = None, built_in: Path | None = None, platform: str | None = None) -> tuple[list[dict], list[str]]:
    """The built-in Basalt settings with the person's own on top: in their options.json, 'basalt_settings' replaces or
    adds entries and 'basalt_remove' hides some. Returns (settings, problems in plain words); a broken entry is left
    out and named, it never stops the launcher from opening. A setting Basalt does not have on this system is left
    out without a word (a file that holds it shows it among the other settings)."""
    problems: list[str] = []
    settings: list[dict] = []
    try:
        base = options._read(built_in or default_file())
    except (OSError, ValueError) as e:
        return [], [f"The built-in list of Basalt settings could not be read ({e})."]
    for s in base.get("settings", []):
        why = check_setting(s)
        if why:
            problems.append(f"Built-in Basalt settings: {why}.")
        else:
            settings.append(_normalise(s))
    user_file = paths.user_options_file() if user_file is None else user_file
    user = None
    if user_file.exists():
        try:
            user = options._read(user_file)
        except (OSError, ValueError):
            user = None                                      # options.load() already says that the file is unreadable
    if user:
        mine = user.get("basalt_settings", [])
        if not isinstance(mine, list):
            problems.append("Your options.json: 'basalt_settings' must be a list. It was ignored.")
            mine = []
        for s in mine:
            why = check_setting(s)
            if why:
                problems.append(f"Your options.json, Basalt settings: {why}. That entry was left out.")
                continue
            s = _normalise(s)
            for i, old in enumerate(settings):
                if old["key"] == s["key"]:
                    settings[i] = s
                    break
            else:
                settings.append(s)
        remove = user.get("basalt_remove", [])
        if isinstance(remove, list):
            settings = [s for s in settings if s["key"] not in remove]
        else:
            problems.append("Your options.json: 'basalt_remove' must be a list of keys. It was ignored.")
    seen, unique = set(), []
    for s in settings:
        if s["key"] in seen:
            problems.append(f"The Basalt setting '{s['key']}' is listed twice. The first one is used.")
            continue
        seen.add(s["key"])
        if on_this_system(s, platform):
            unique.append(s)
    return unique, problems


def empty(s: dict):
    """The value a field holds when the file does not have the setting: Basalt's own default applies."""
    return None if s["type"] == "number" else ""


# ---------- reading the file ----------
def config_name(key) -> str:
    """A key as Basalt reads it: lower case, dashes, no leading dashes ("Max_Context" and "--max-context" are one)."""
    return str(key).strip().lower().replace("_", "-").removeprefix("--")


def strip_comments(text: str) -> tuple[str, bool]:
    """Basalt lets its config hold // comments. Returns (the text with each comment blanked, whether there were any)."""
    if "//" not in text:
        return text, False
    parts, start, i, quoted, found = [], 0, 0, False, False
    while i < len(text):
        if quoted and text[i] == "\\":
            i += 2
            continue
        if text[i] == '"':
            quoted = not quoted
        elif not quoted and text.startswith("//", i):
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            parts.extend((text[start:i], " " * (end - i)))
            start = i = end
            found = True
            continue
        i += 1
    parts.append(text[start:])
    return "".join(parts), found


def stamp(path):
    """What changes when the file does (its time and size), or None while there is no such file. One stat, nothing read."""
    if not path or not str(path).strip():
        return None
    try:
        st = Path(str(path).strip()).expanduser().stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def parse(text: str):
    """The JSON in a Basalt config file's text, comments allowed. ValueError when it is not JSON."""
    return json.loads(strip_comments(text)[0])


def read(path) -> dict:
    """Basalt's config file as the window needs it:
    {"ok", "problem", "missing", "path", "data", "comments", "indent", "stamp", "models", "twice", "relaid"}.
    "stamp" changes when the file does; "models" is how many models the file names; "twice" lists names the file
    writes twice in one place (the last one counts, for Basalt and here, and a rewrite keeps only that one); "relaid"
    says that a rewrite would change the file's layout, because it is laid out by hand."""
    out = {"ok": False, "problem": "", "missing": False, "path": "", "data": None, "comments": False, "indent": 2, "stamp": None, "models": 0,
           "twice": [], "relaid": False}
    if not path or not str(path).strip():
        out["problem"] = "No config file is chosen."
        return out
    p = Path(str(path).strip()).expanduser()
    out["path"] = str(p)
    try:
        st = p.stat()
        text = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        out["problem"], out["missing"] = "The config file is not there.", True
        return out
    except (OSError, UnicodeDecodeError) as e:
        out["problem"] = f"The config file could not be read ({e})."
        return out
    out["stamp"] = (st.st_mtime_ns, st.st_size)
    twice: list[str] = []

    def pairs(items):
        seen = set()
        for key, _value in items:
            if key in seen and key not in twice and not _secret(str(key)):
                twice.append(key)
            seen.add(key)
        return dict(items)
    try:
        plain, out["comments"] = strip_comments(text)
        data = json.loads(plain, object_pairs_hook=pairs)
    except ValueError as e:
        out["problem"] = f"The config file is not valid JSON ({e})."
        return out
    if not isinstance(data, dict) or not isinstance(data.get("models"), list) or not data["models"] or \
            not all(isinstance(m, dict) for m in data["models"]) or \
            any(k in data and not isinstance(data[k], dict) for k in ("server", "engine")):
        out["problem"] = "The file is not a Basalt config: it needs \"models\", a list with at least one model."
        return out
    out.update(ok=True, data=data, indent=_indent(text), models=len(data["models"]), twice=twice)
    out["relaid"] = not out["comments"] and json.dumps(data, indent=out["indent"], ensure_ascii=False).strip() != text.strip()
    return out


def _indent(text: str):
    """How the file is indented (a number of spaces, or a tab), so a rewrite keeps its look."""
    for line in text.splitlines()[1:]:
        lead = line[:len(line) - len(line.lstrip())]
        if lead and line.strip():
            return "\t" if lead[0] == "\t" else len(lead)
    return 2


def _find(section, name: str):
    """The key in this section that Basalt reads as `name`, or None."""
    if isinstance(section, dict):
        for key in section:
            if config_name(key) == name:
                return key
    return None


def _entry(data: dict, entry: int) -> dict:
    models = data["models"]
    return models[entry if 0 <= entry < len(models) else 0]


def entries(data: dict) -> list[str]:
    """One name per model the file holds, for choosing between them: its alias, else its file's name."""
    out = []
    for i, m in enumerate(data["models"]):
        alias, model = m.get(_find(m, "alias") or ""), m.get(_find(m, "model") or "")
        name = alias if isinstance(alias, str) and alias.strip() else str(model or "").replace("\\", "/").rsplit("/", 1)[-1]
        out.append(f"{i + 1}. {name or 'a model without a name'}")
    return out


def _sections(data: dict, s: dict, entry: int = 0) -> list[dict]:
    """The parts of the file where this setting may stand, the one that wins first."""
    if s["where"] == "server":
        return [data.get("server")]
    return [_entry(data, entry), data.get("engine")]


def raw_value(data: dict, s: dict, entry: int = 0):
    """(whether the file has the setting, its value as the file writes it)."""
    for section in _sections(data, s, entry):
        key = _find(section, s["name"])
        if key is not None:
            return True, section[key]
    return False, None


def shown(s: dict, there: bool, raw):
    """A file's value as the setting's field holds it: text for a choice or a text, a whole number or None for a number."""
    if not there or raw is None:
        return empty(s)
    if s["type"] == "number":
        if isinstance(raw, bool):
            return None
        if isinstance(raw, int):
            return raw
        if isinstance(raw, float) and raw == int(raw):
            return int(raw)
        if isinstance(raw, str) and raw.strip().lstrip("-").isdigit():
            return int(raw.strip())
        return None
    if isinstance(raw, bool):
        return "true" if raw else "false"
    if isinstance(raw, list):
        return ",".join(_plain(x) for x in raw)
    return _plain(raw, whole=s["as"] == "int")


def _plain(raw, whole: bool = False) -> str:
    if isinstance(raw, float) and math.isfinite(raw) and raw == int(raw) and (whole or abs(raw) < 1e15):
        return str(int(raw)) if whole else repr(raw).removesuffix(".0")
    return json.dumps(raw, ensure_ascii=False) if isinstance(raw, dict) else str(raw)


def values(data: dict, settings: list[dict], entry: int = 0) -> dict:
    """{key: the value the field shows} for every setting, read from the file's data."""
    return {s["key"]: shown(s, *raw_value(data, s, entry)) for s in settings}


def not_shown(data: dict, settings: list[dict], entry: int = 0) -> list[str]:
    """Settings whose value in the file the field cannot hold (a number field and 2048.5 in the file, say), as
    '"Label" (value)'. Such a value stays in the file as it is until the field is changed."""
    out = []
    for s in settings:
        there, raw = raw_value(data, s, entry)
        if there and raw is not None and s["type"] == "number" and shown(s, there, raw) is None:
            out.append(f"\"{s['label']}\" ({text_of(raw)})")
    return out


def model_files(path, data: dict, entry: int = 0) -> list[str]:
    """The model files beside the one the config names, written the way the config writes its own (relative to the
    config file when that one is, and with the config's own slashes). The config's own model comes first."""
    m = _entry(data, entry)
    current = m.get(_find(m, "model") or "")
    if not isinstance(current, str) or not current.strip():
        return []
    cut = max(current.rfind("/"), current.rfind("\\"))
    lead, own = current[:cut + 1], current[cut + 1:]         # "models/" and "demo.basalt"; the lead keeps its own slashes
    here = Path(str(path)).expanduser().parent
    folder = Path(os.path.expanduser(lead.replace("\\", os.sep).replace("/", os.sep))) if lead else Path()
    folder = folder if folder.is_absolute() else here / folder
    out = [current]
    try:
        names = sorted(f.name for f in folder.iterdir() if f.name.lower().endswith(MODEL_ENDING) and f.is_file())
    except OSError:
        names = []
    out.extend(lead + name_ for name_ in names if name_ != own)
    return out


# ---------- what the settings list does not name ----------
def _listed(settings: list[dict], part: str) -> dict:
    """{name in the file: label} of the listed settings that belong in this part of the file."""
    return {s["name"]: s["label"] for s in settings if (s["where"] == "server") == (part == "server")}


def _part(data: dict, part: str, entry: int = 0):
    return data.get("server") if part == "server" else data.get("engine") if part == "engine" else _entry(data, entry)


def _secret(name: str) -> bool:
    """A name whose value must never be shown. Basalt refuses such a name in its config anyway."""
    return "".join(c for c in name.lower() if c.isalpha()).startswith("apikey")


def _line_value(value) -> str:
    """A value as an "other setting" line shows it. Text stands as it is, unless it would then be read as something
    else (the text "true", the text "12"): that is quoted."""
    if isinstance(value, str):
        return value if value.strip() == value and value and _typed(value) == value else json.dumps(value, ensure_ascii=False)
    return json.dumps(value, ensure_ascii=False)


def _typed(text: str):
    """The value an "other setting" line means: true, false, a number, a quoted text, a [list], else the text itself."""
    text = text.strip()
    try:
        value = json.loads(text)
    except ValueError:
        return text
    if value is None or isinstance(value, dict) or (isinstance(value, float) and not math.isfinite(value)):
        return text
    return value


def others(data: dict, settings: list[dict], entry: int = 0) -> dict:
    """{"server" | "engine" | "model": text} with one "name = value" line for each setting of that part of the file
    that the settings list does not name. A name that would hold a key is never shown."""
    out = {}
    for part in WHERE:
        section, listed = _part(data, part, entry), _listed(settings, part)
        lines = [f"{key} = {_line_value(value)}" for key, value in (section or {}).items()
                 if config_name(key) not in listed and not _secret(str(key))] if isinstance(section, dict) else []
        out[part] = "\n".join(lines)
    return out


def load_names(user_file: Path | None = None, built_in: Path | None = None) -> dict:
    """The names Basalt knows, for checking what is typed under "Other settings": {"version", "server", "model",
    "engine": sets of names}. They come with the settings list ('names', taken from Basalt's own option tables and its
    engine's own list of flags) and are those of one Basalt version. A newer Basalt may have more: 'basalt_names' in
    the person's options.json adds names. An empty dict when the list has none: then no name is checked."""
    try:
        base = options._read(built_in or default_file()).get("names")
    except (OSError, ValueError):
        base = None
    if not isinstance(base, dict):
        return {}
    out = {part: {config_name(str(n)) for n in base.get(part) or []} for part in WHERE}
    out["version"] = str(base.get("version") or "")
    user_file = paths.user_options_file() if user_file is None else user_file
    try:
        more = options._read(user_file).get("basalt_names") if user_file.exists() else None
    except (OSError, ValueError):
        more = None
    out["added"] = {config_name(str(n)) for n in more} if isinstance(more, list) else set()
    return out


def name_problem(name: str, part: str, names: dict | None) -> str | None:
    """Why Basalt would refuse this name in this part of its config file, by Basalt's own rules (serve/config.py):
    a server option only under "server"; a model setting or an engine flag under "engine" or in a model's entry;
    any other name is not one Basalt has."""
    if not names or name in names.get("added", ()):
        return None
    if part == "server":
        if name in names["model"]:
            return f"Other settings: \"{name}\" is a setting of a model, not of the whole server. Write it in the box for every model or for this model."
        if name in names["server"]:
            return None
        if name in names["engine"]:
            return f"Other settings: \"{name}\" is a setting of the engine, not of the whole server. Write it in the box for every model or for this model."
    else:
        if name in names["model"]:
            return None
        if name in names["server"]:
            return f"Other settings: \"{name}\" is a setting of the whole server. Write it in that box."
        if name in names["engine"]:
            return None
    version = f"Basalt {names['version']}" if names.get("version") else "Basalt"
    return (f"Other settings: {version} has no setting named \"{name}\", and Basalt does not start with a name it does not know. "
            "Check the spelling. If your Basalt is newer and has it, add the name to \"basalt_names\" in your options.json "
            "(App tab, Change the settings list).")


def other_lines(text: str, part: str, settings: list[dict]) -> dict:
    """{name: value} from the lines of an "other settings" box. ValueError with one plain sentence for a line that is
    not "name = value", a name twice, a name that has a field of its own, or one Basalt takes on its command line only."""
    names = {"server": "the whole server", "engine": "every model", "model": "this model"}
    listed, out = _listed(settings, part), {}
    for line in str(text or "").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "//")):
            continue
        name, eq, value = line.partition("=")
        name = name.strip().strip('"')
        if not eq or not name or not value.strip():
            raise ValueError(f"Other settings for {names[part]}: \"{line}\" is not written as name = value.")
        key = config_name(name)
        if _secret(key) or key in NOT_IN_FILE:
            raise ValueError(f"Other settings: \"{name}\" cannot be in Basalt's config file. Basalt takes it on its command line only"
                             + (" (the API-key file is on the Setup tab)." if _secret(key) else "."))
        if key in listed:
            raise ValueError(f"Other settings: \"{name}\" has a field of its own, \"{listed[key]}\". Set it there.")
        if key in out:
            raise ValueError(f"Other settings for {names[part]}: \"{name}\" is there twice.")
        out[key] = _typed(value)
    return out


def unknown_names(want: dict, have, part: str, known: dict | None, settings: list[dict] = ()) -> None:
    """ValueError for the first name typed now that Basalt does not take here (`known`, from load_names; without it
    nothing is checked). A name the file already had is left alone: the launcher did not put it there, and Basalt
    runs with it or the person knows."""
    fields = {s["name"]: s["label"] for s in settings}
    for name in want:
        if not known or name in have:
            continue
        if name in fields and name not in known.get("added", ()):      # in the wrong box, and it has a field
            raise ValueError(f"Other settings: \"{name}\" has a field of its own, \"{fields[name]}\". Set it there.")
        why = name_problem(name, part, known)
        if why:
            raise ValueError(why)


def apply_others(data: dict, settings: list[dict], texts: dict, entry: int = 0, known: dict | None = None) -> tuple[dict, list[str]]:
    """The file's data with the "other settings" boxes put in: {"server" | "engine" | "model": the box's text}. A line
    that is gone takes its setting out of the file. Returns (new data, one phrase per change). ValueError as other_lines."""
    out, said = copy.deepcopy(data), []
    for part in WHERE:
        if part not in texts:
            continue
        want = other_lines(texts[part], part, settings)
        listed = _listed(settings, part)
        section = _part(out, part, entry)
        if not isinstance(section, dict):
            if not want:
                continue
            section = out.setdefault(part, {})
        have = {config_name(k): k for k in section if config_name(k) not in listed and not _secret(str(k))}
        unknown_names(want, have, part, known, settings)
        for name, key in have.items():
            if name not in want:
                said.append(f"{key}: {text_of(section[key])} → taken out")
                del section[key]
        for name, value in want.items():
            key = have.get(name)
            if key is None:
                section[name] = value
                said.append(f"{name}: added as {text_of(value)}")
            elif key in section and section[key] != value:
                said.append(f"{key}: {text_of(section[key])} → {text_of(value)}")
                section[key] = value
    return out, said


# ---------- graphics cards: what Basalt refuses at its start ----------
def _numbers(raw) -> list | None:
    """The numbers of a card list or a share list, as the file may write it: 0, "0,1", [0, 1]. None when it is not one."""
    items = raw if isinstance(raw, list) else str(raw).split(",") if isinstance(raw, str) else [raw]
    out = []
    for x in items:
        if isinstance(x, bool) or not isinstance(x, (int, float, str)):
            return None
        try:
            n = float(str(x).strip())
        except ValueError:
            return None
        if not math.isfinite(n):
            return None
        out.append(int(n) if n == int(n) else n)
    return out or None


def card_unknowns(data: dict, settings: list[dict] = (), entry: int = 0, cards: int | None = None) -> list[str]:
    """What could not be checked about the card settings because the launcher does not know how many graphics cards
    this computer has (`cards` is None: the driver's tool is switched off or not there). Plain sentences for the Log;
    they do not stop a Save."""
    if cards is not None:
        return []
    label = {s["name"]: s["label"] for s in settings}
    there, gpu = raw_value(data, {"where": "model", "name": "gpu"}, entry)
    if not there or gpu in ("", None):
        return []
    name = f"\"{label.get('gpu', 'gpu')}\""
    if isinstance(gpu, str) and gpu.strip().lower() == "all":
        return [f"{name} is \"all\", and the launcher cannot count this computer's graphics cards, so it could not check what the "
                "other card settings need. With two or more cards Basalt needs to be told what the cards do together; with one it refuses that."]
    numbers = _numbers(gpu)
    if numbers and any(isinstance(n, int) and n > 0 for n in numbers):
        return [f"The launcher cannot count this computer's graphics cards, so it could not check that card {max(n for n in numbers if isinstance(n, int))} "
                f"of {name} is there. Basalt refuses a card number the computer does not have."]
    return []


def card_problems(data: dict, settings: list[dict] = (), entry: int = 0, cards: int | None = None) -> list[str]:
    """What Basalt's guide (docs/configuration/gpus.md) says Basalt refuses at its start about the card settings of
    this model: plain sentences, none when all is well. `cards` is how many graphics cards this computer has, when
    that is known. Whether the model itself runs a mode with so many cards is Basalt's to say; that is not checked."""
    label = {s["name"]: s["label"] for s in settings}
    name = lambda key, fallback: f"\"{label.get(key, fallback)}\""
    raw = {key: raw_value(data, {"where": "model", "name": key}, entry) for key in ("gpu", "gpu-mode", "gpu-share")}
    gpu, mode, share = (v if there and v not in ("", None) else None for there, v in raw.values())
    out, count = [], 1                                       # no card named: Basalt uses card 0 alone
    if gpu is not None:
        if isinstance(gpu, str) and gpu.strip().lower() == "all":
            count = cards                                    # not known: what "all" needs cannot be said (card_unknowns says so)
        else:
            numbers = _numbers(gpu)
            if numbers is None or any(not isinstance(n, int) or n < 0 for n in numbers):
                out.append(f"{name('gpu', 'gpu')}: \"{text_of(gpu)}\" is not a card number like 0, a list like 0,1 (the first is the main card), or all.")
                count = None
            else:
                count = len(numbers)
                twice = sorted({n for n in numbers if numbers.count(n) > 1})
                if twice:
                    out.append(f"{name('gpu', 'gpu')}: card {twice[0]} is listed twice.")
                past = [n for n in numbers if cards is not None and n >= cards]
                if past:
                    have = "only card 0" if cards == 1 else f"cards 0 to {cards - 1}"
                    out.append(f"{name('gpu', 'gpu')} names card {past[0]}, but this computer has {have}.")
    if mode is not None:
        word = str(mode).strip().lower()
        if word not in GPU_MODES:
            out.append(f"{name('gpu-mode', 'gpu-mode')}: \"{text_of(mode)}\" is not one of peer, split and pool.")
        elif word == "tensor":
            out.append(f"{name('gpu-mode', 'gpu-mode')}: no model runs \"tensor\" (Basalt keeps the name for later). Choose peer, split or pool.")
        if count == 1:
            out.append(f"{name('gpu-mode', 'gpu-mode')} is set, but {name('gpu', 'gpu')} names one card. Basalt refuses that: "
                       "name two or more cards, or clear it.")
    elif count is not None and count > 1:
        out.append(f"{name('gpu', 'gpu')} names {count} cards, so {name('gpu-mode', 'gpu-mode')} must be set. Basalt does not choose it by itself.")
    if share is not None:
        numbers = _numbers(share)
        if numbers is None or any(n <= 0 for n in numbers):
            out.append(f"{name('gpu-share', 'gpu-share')}: \"{text_of(share)}\" is not one number above 0 for each card, such as 3,1.")
        elif count == 1:
            out.append(f"{name('gpu-share', 'gpu-share')} is set, but {name('gpu', 'gpu')} names one card. Basalt refuses that: clear it.")
        elif count is not None and len(numbers) != count:
            out.append(f"{name('gpu-share', 'gpu-share')} has {len(numbers)} number{'s' if len(numbers) != 1 else ''} for {count} cards. "
                       "It needs one for each card, in the same order.")
        if mode is not None and str(mode).strip().lower() == "pool":
            out.append(f"{name('gpu-share', 'gpu-share')} is set, but \"pool\" has no shares: clear it.")
    return out


# ---------- writing the file ----------
EVERY_MODEL = ", for every model (the file sets it for all models at once)"


def _number(s: dict, text: str):
    try:
        n = float(text.replace("_", ""))
        if not math.isfinite(n):
            raise ValueError
    except ValueError:
        raise ValueError(f"{s['label']}: \"{text}\" is not a number.") from None
    return int(n) if n == int(n) and "." not in text and "e" not in text.lower() else n


def to_file(s: dict, value):
    """A field's value as the file holds it. ValueError with one plain sentence when it cannot be written, or when
    the settings list knows that Basalt would refuse it."""
    new = _to_file(s, value)
    why = bound_problem(s, new)
    if why:
        raise ValueError(why)
    return new


def _to_file(s: dict, value):
    if s["type"] == "number":
        return int(value)
    text = str(value).strip()
    kind = s["as"]
    if kind == "int":
        try:
            return int(text.replace(",", "").replace("_", ""))
        except ValueError:
            raise ValueError(f"{s['label']}: \"{text}\" is not a whole number.") from None
    if kind == "bool":
        if text.lower() in ("true", "on", "yes"):
            return True
        if text.lower() in ("false", "off", "no"):
            return False
        raise ValueError(f"{s['label']}: \"{text}\" is neither on nor off.")
    if kind == "number":
        return _number(s, text)
    if kind == "list":
        parts = [x.strip() for x in text.split(",") if x.strip()]
        if not parts:
            raise ValueError(f"{s['label']}: nothing is written between the commas.")
        if s.get("count") and len(parts) != s["count"]:
            raise ValueError(f"{s['label']}: {s['count']} values are needed, separated by commas; \"{text}\" has {len(parts)}.")
        return [_number(s, x) for x in parts] if s.get("items") == "number" else parts
    if kind == "auto":
        if text.lower() in ("true", "false"):
            return text.lower() == "true"
        try:
            return _number(s, text)
        except ValueError:
            return text
    return text


def text_of(value) -> str:
    """A file's value for a sentence in the Log tab."""
    if isinstance(value, bool):
        return "on" if value else "off"
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else str(value)


def apply(data: dict, settings: list[dict], edits: dict, entry: int = 0) -> tuple[dict, list[str]]:
    """The file's data with the edited settings put in: {key: the field's new value}; an empty value takes the setting
    out, so Basalt's own default applies. Returns (new data, one phrase per setting that changed the file).
    ValueError with a plain sentence for a value that cannot be written; then nothing is changed."""
    out, said = copy.deepcopy(data), []
    several = isinstance(out.get("models"), list) and len(out["models"]) > 1
    for s in settings:
        if s["key"] not in edits:
            continue
        value = edits[s["key"]]
        gone = value is None or (isinstance(value, str) and not value.strip())
        places = [sec for sec in _sections(out, s, entry) if isinstance(sec, dict)]
        held = [(sec, _find(sec, s["name"])) for sec in places]
        held = [(sec, key) for sec, key in held if key is not None]
        before = held[0][0][held[0][1]] if held else None
        shared = out.get("engine") if several and s["where"] != "server" else None      # the part all models share, when that matters
        if gone:
            if s.get("required"):
                raise ValueError(f"{s['label']} cannot be empty: Basalt needs it.")
            if not held:
                continue
            if several and held[0][0] is not shared:         # this model's own value goes; what all models share stays, and applies
                del held[0][0][held[0][1]]
                rest = held[1][0][held[1][1]] if len(held) > 1 else None
                said.append(f"{s['label']}: {text_of(before)} → " + (f"{text_of(rest)}, the value all models share" if len(held) > 1
                                                                      else "Basalt's default") + ", for this model")
                continue
            for sec, key in held:                            # out of the model entry and out of "engine": else that one would apply
                del sec[key]
            said.append(f"{s['label']}: {text_of(before)} → Basalt's default" + (EVERY_MODEL if shared is not None else ""))
            continue
        new = to_file(s, value)
        if held:
            sec, key = held[0]
            if shown(s, True, sec[key]) == shown(s, True, new):
                continue                                     # the same value, written another way: left as it is
            sec[key] = new
            said.append(f"{s['label']}: {text_of(before)} → {text_of(new)}"
                        + (EVERY_MODEL if sec is shared else ", for this model" if several and s["where"] != "server" else ""))
            continue
        if s["where"] == "server":
            sec = out.setdefault("server", {})
        elif s["where"] == "model" or several:               # several models: a new value is this model's own, so models can differ
            sec = _entry(out, entry)
        else:
            sec = out.setdefault("engine", {})
        sec[s["name"]] = new
        said.append(f"{s['label']}: Basalt's default → {text_of(new)}" + (", for this model" if several and s["where"] != "server" else ""))
    return out, said


def backups(path: Path) -> list[Path]:
    """The copies the launcher made of this config file before it wrote it, oldest first."""
    try:
        return sorted(f for f in path.parent.iterdir() if f.name.startswith(path.name + BACKUP_MARK))
    except OSError:
        return []


def write(path, data: dict, indent=2, now: float | None = None) -> Path:
    """Writes Basalt's config file: first a copy of the file as it is (NAME.before-launcher-DATE-TIME, the newest few
    are kept), then the new file in one step, so a crash never leaves half a file. Returns the copy. OSError when the
    folder cannot be written; ValueError when what was written does not read back the same (the old file is then put
    back)."""
    p = Path(str(path)).expanduser()
    stamp = time.strftime("%Y-%m-%d-%H%M%S", time.localtime(now))
    copy_ = p.with_name(p.name + BACKUP_MARK + stamp)
    n = 1
    while copy_.exists():
        n += 1
        copy_ = p.with_name(f"{p.name}{BACKUP_MARK}{stamp}-{n}")
    shutil.copy2(p, copy_)
    tmp = p.with_name(p.name + ".launcher-tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=indent, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        shutil.copymode(p, tmp)
        os.replace(tmp, p)
    finally:
        if tmp.exists():
            tmp.unlink()
    try:
        same = parse(p.read_text(encoding="utf-8")) == data
    except (OSError, ValueError):
        same = False
    if not same:
        shutil.copy2(copy_, p)
        raise ValueError("the file did not read back as written, so the old file was put back")
    older = [b for b in backups(p) if b != copy_]            # the copy just made always stays, whatever the clock says
    for old in older[:max(0, len(older) - (BACKUPS_KEPT - 1))]:
        try:
            old.unlink()
        except OSError:
            pass
    return copy_


def save(path, settings: list[dict], edits: dict, now: float | None = None, entry: int = 0, other: dict | None = None,
         cards: int | None = None, known: dict | None = None) -> dict:
    """Reads the file as it is now, puts the edited settings in and writes it. `entry` is the model the edits are
    for, `other` the "other settings" boxes that were changed ({"server" | "engine" | "model": text}), `cards` how
    many graphics cards this computer has, when known.
    Returns {"ok", "problem", "changes": [phrases], "copy": the copy made of the old file or None}.
    Nothing is written when nothing would change, when a value cannot be written, when a card setting was changed to
    something Basalt refuses at its start, or when the file holds // comments (a rewrite would lose them)."""
    out = {"ok": False, "problem": "", "changes": [], "copy": None, "unchecked": []}
    conf = read(path)
    if not conf["ok"]:
        out["problem"] = conf["problem"]
        return out
    if not 0 <= entry < conf["models"]:
        out["problem"] = f"The config file names {conf['models']} model{'s' if conf['models'] != 1 else ''} now, so model {entry + 1} is not there. Read the file again."
        return out
    try:
        data, changes = apply(conf["data"], settings, edits, entry)
        data, more = apply_others(data, settings, other or {}, entry, known)
    except ValueError as e:
        out["problem"] = str(e)
        return out
    changes += more
    if not changes:
        out["ok"] = True
        return out
    wrong = card_problems(data, settings, entry, cards)
    if wrong and wrong != card_problems(conf["data"], settings, entry, cards):
        out["problem"] = "Basalt would refuse to start with these card settings. " + " ".join(wrong)
        return out
    unknown = [u for u in card_unknowns(data, settings, entry, cards) if u not in card_unknowns(conf["data"], settings, entry, cards)]
    if conf["comments"]:
        out["problem"] = ("The config file holds // comments, and writing it from here would lose them. Change it in an editor, "
                          "or take the comments out and press Save again.")
        return out
    try:
        out["copy"] = write(conf["path"], data, conf["indent"], now)
    except (OSError, ValueError) as e:
        out["problem"] = f"The config file could not be written ({e})."
        return out
    out.update(ok=True, changes=changes, unchecked=unknown)
    return out


def restore(path, now: float | None = None) -> dict:
    """Puts back the newest copy the launcher made of this config file (the file as it was before the last Save from
    here). The file as it is now is kept as a copy first, so pressing again undoes this.
    Returns {"ok", "problem", "back": the copy that was put back or None}."""
    out = {"ok": False, "problem": "", "back": None}
    p = Path(str(path)).expanduser()
    kept = backups(p)
    if not kept:
        out["problem"] = "The launcher has no copy of this config file: it has not written it yet."
        return out
    back = kept[-1]
    try:
        old = back.read_bytes()
        parse(old.decode("utf-8"))
    except (OSError, ValueError) as e:
        out["problem"] = f"The copy {back.name} could not be read ({e})."
        return out
    stamp_ = time.strftime("%Y-%m-%d-%H%M%S", time.localtime(now))
    copy_ = p.with_name(p.name + BACKUP_MARK + stamp_)
    n = 1
    while copy_.exists():
        n += 1
        copy_ = p.with_name(f"{p.name}{BACKUP_MARK}{stamp_}-{n}")
    tmp = p.with_name(p.name + ".launcher-tmp")
    try:
        if p.exists():
            shutil.copy2(p, copy_)
        with open(tmp, "wb") as f:
            f.write(old)
            f.flush()
            os.fsync(f.fileno())
        if p.exists():
            shutil.copymode(p, tmp)
        os.replace(tmp, p)
    except OSError as e:
        out["problem"] = f"The config file could not be put back ({e})."
        return out
    finally:
        if tmp.exists():
            tmp.unlink()
    try:
        back.unlink()                                        # it is the file again; the file it replaced is the newest copy now
    except OSError:
        pass
    out.update(ok=True, back=back)
    return out
