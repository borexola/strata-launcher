"""The list of settings the window shows. It is data: the built-in list plus the person's own options.json."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from . import paths

TYPES = ("choice", "number", "switch", "text")
# What a value can be checked for before a start ("check"); see problems().
CHECKS = ("card_list", "card_roles", "context", "whole", "number", "above_zero", "name_value", "no_spaces")
ROLES = ("main", "helper", "off")
DEFAULT_ADDRESS = "http://127.0.0.1:{port}"


def _flag_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(x, (str, int, float)) and not isinstance(x, bool) for x in value)


def check_setting(s) -> str | None:
    """Returns None for a usable setting, else one plain sentence that says what is wrong with it."""
    if not isinstance(s, dict):
        return "an entry in 'settings' is not an object"
    key = s.get("key")
    if not isinstance(key, str) or not key:
        return "a setting has no 'key'"
    kind = s.get("type")
    if kind not in TYPES:
        return f"setting '{key}': 'type' must be one of {', '.join(TYPES)}"
    if not isinstance(s.get("label"), str) or not s["label"]:
        return f"setting '{key}': 'label' is missing"
    if s.get("check") is not None and s["check"] not in CHECKS:
        return f"setting '{key}': 'check' must be one of {', '.join(CHECKS)}"
    not_with = s.get("not_with", [])
    if not isinstance(not_with, list) or not all(isinstance(x, str) for x in not_with):
        return f"setting '{key}': 'not_with' must be a list of keys"
    if kind == "switch":
        if not _flag_list(s.get("on", [])) or not _flag_list(s.get("off", [])):
            return f"setting '{key}': 'on' and 'off' must be lists of flags"
        if not isinstance(s.get("default", False), bool):
            return f"setting '{key}': 'default' must be true or false"
        return None
    if not _flag_list(s.get("flags", [])):
        return f"setting '{key}': 'flags' must be a list"
    flags_for = s.get("flags_for", {})
    if not isinstance(flags_for, dict) or not all(_flag_list(v) for v in flags_for.values()):
        return f"setting '{key}': 'flags_for' must map values to lists of flags"
    if kind == "choice":
        opts = s.get("options")
        if not isinstance(opts, list) or not opts:
            return f"setting '{key}': 'options' must be a list with at least one choice"
        for o in opts:
            if not (isinstance(o, list) and len(o) == 2 and all(isinstance(x, str) for x in o)):
                return f"setting '{key}': every option must be [value, text shown]"
        if not s.get("editable") and s.get("default", opts[0][0]) not in [o[0] for o in opts]:
            return f"setting '{key}': 'default' is not one of its options"
    if kind == "number":
        for name in ("min", "max"):
            if not isinstance(s.get(name), int) or isinstance(s.get(name), bool):
                return f"setting '{key}': '{name}' must be a whole number"
        if s["min"] > s["max"]:
            return f"setting '{key}': 'min' is larger than 'max'"
        if not isinstance(s.get("step", 1), int) or s.get("step", 1) < 1:
            return f"setting '{key}': 'step' must be a whole number above 0"
        d = s.get("default")
        if d is None:
            if not s.get("optional"):
                return f"setting '{key}': 'default' is missing"
        elif not isinstance(d, int) or isinstance(d, bool) or not s["min"] <= d <= s["max"]:
            return f"setting '{key}': 'default' must be a whole number between 'min' and 'max'"
    if kind == "text" and not isinstance(s.get("default", ""), str):
        return f"setting '{key}': 'default' must be text"
    return None


def _normalise(s: dict) -> dict:
    s = dict(s)
    s.setdefault("help", "")
    s.setdefault("group", "Other")
    if s["type"] == "switch":
        s.setdefault("default", False)
        s.setdefault("on", [])
        s.setdefault("off", [])
    else:
        s.setdefault("flags", [])
        s.setdefault("flags_for", {})
        if s["type"] == "choice":
            s.setdefault("default", s["options"][0][0])
        elif s["type"] == "number":
            s.setdefault("step", 1)
            s.setdefault("default", None)
        else:
            s.setdefault("default", "")
    return s


def _read(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("the file must hold one JSON object")
    return data


def merge(base: dict, user: dict | None) -> tuple[dict, list[str]]:
    """Puts the person's file on top of the built-in one. Returns (options, problems in plain words).

    A broken entry is left out and named in the problems; it never stops the launcher from opening.
    """
    problems: list[str] = []
    settings: list[dict] = []
    for s in base.get("settings", []):
        why = check_setting(s)
        if why:
            problems.append(f"Built-in settings: {why}.")
        else:
            settings.append(_normalise(s))
    address = base.get("address") or DEFAULT_ADDRESS
    if user:
        mine = user.get("settings", [])
        if not isinstance(mine, list):
            problems.append("Your options.json: 'settings' must be a list. It was ignored.")
            mine = []
        for s in mine:
            why = check_setting(s)
            if why:
                problems.append(f"Your options.json: {why}. That entry was left out.")
                continue
            s = _normalise(s)
            for i, old in enumerate(settings):
                if old["key"] == s["key"]:
                    settings[i] = s
                    break
            else:
                settings.append(s)
        remove = user.get("remove", [])
        if isinstance(remove, list):
            settings = [s for s in settings if s["key"] not in remove]
        else:
            problems.append("Your options.json: 'remove' must be a list of keys. It was ignored.")
        if isinstance(user.get("address"), str) and user["address"].startswith("http"):
            address = user["address"]
    seen, unique = set(), []
    for s in settings:
        if s["key"] in seen:
            problems.append(f"The setting '{s['key']}' is listed twice. The first one is used.")
            continue
        seen.add(s["key"])
        unique.append(s)
    return {"address": address, "settings": unique}, problems


def load(user_file: Path | None = None, default_file: Path | None = None) -> tuple[dict, list[str]]:
    """Reads the built-in settings list and, if it exists, the person's own file."""
    base = _read(default_file or paths.default_options_file())
    user_file = paths.user_options_file() if user_file is None else user_file
    user, problems = None, []
    if user_file.exists():
        try:
            user = _read(user_file)
        except (OSError, ValueError) as e:
            problems.append(f"Your options.json could not be read ({e}). The built-in settings are used.")
    opts, more = merge(base, user)
    return opts, problems + more


def defaults(opts: dict) -> dict:
    return {s["key"]: s["default"] for s in opts["settings"]}


def valid(s: dict, v) -> bool:
    """Is v a value this setting can hold?"""
    kind = s["type"]
    if kind == "choice":
        if isinstance(v, str) and s.get("editable"):
            return True
        return v in [o[0] for o in s["options"]]
    if kind == "number":
        if v is None:
            return bool(s.get("optional"))
        return isinstance(v, int) and not isinstance(v, bool) and s["min"] <= v <= s["max"]
    if kind == "switch":
        return isinstance(v, bool)
    return isinstance(v, str)


def clean_values(opts: dict, stored: dict | None) -> dict:
    """The stored values where they still fit the settings list, and the defaults for the rest."""
    values = defaults(opts)
    for s in opts["settings"]:
        if isinstance(stored, dict) and s["key"] in stored and valid(s, stored[s["key"]]):
            values[s["key"]] = stored[s["key"]]
    return values


def _whole(text: str):
    return int(text) if re.fullmatch(r"-?\d+", text) else None


def value_problem(s: dict, value) -> str | None:
    """One plain sentence when this value is not what the setting's 'check' asks for, else None. An empty value is
    always fine: it adds no flag."""
    check = s.get("check")
    if not check or value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not text:
        return None
    label = s["label"]
    if check == "card_list":
        numbers = [n.strip() for n in text.split(",")]       # "0 1" is not taken as a list: Strata would read it as card 1
        if not all(n.isdigit() for n in numbers):
            return f"{label}: \"{text}\" is not a card number like 0 or a list like 0,1."
        twice = sorted({n for n in numbers if numbers.count(n) > 1})
        return f"{label}: card {twice[0]} is listed twice." if twice else None
    if check == "card_roles":
        seen, mains = set(), 0
        for part in text.replace(";", ",").split(","):
            part = part.strip()
            if not part:
                continue
            number, sep, role = part.replace(":", "=", 1).partition("=")
            number, role = number.strip(), role.strip().lower()
            if not sep or not number.isdigit() or role not in ROLES:
                return f"{label}: \"{part}\" is not a card number and a role. Write each card as number=role with main, helper or off, for example 1=main,0=helper."
            if number in seen:
                return f"{label}: card {number} is named twice."
            seen.add(number)
            mains += role == "main"
        if not seen:
            return f"{label}: no card is named. Write for example 1=main,0=helper."
        return f"{label}: only one card can be main." if mains > 1 else None
    if check == "context":
        m = re.fullmatch(r"(\d+(?:\.\d+)?)(k|m)?", text.lower().replace(" ", "").replace("_", "").replace(",", ""))
        if not m:
            return f"{label}: \"{text}\" is not a size. Use a number of tokens or a size such as 32k, 128k or 1m."
        tokens = round(float(m.group(1)) * {"k": 1024, "m": 1024 * 1024, None: 1}[m.group(2)])
        return f"{label}: {tokens} tokens is too small; the smallest is 1024." if tokens < 1024 else None
    if check == "whole":
        n = _whole(text)
        lo, hi = s.get("min"), s.get("max")
        if n is None or (isinstance(lo, int) and n < lo) or (isinstance(hi, int) and n > hi):
            span = f" from {lo} to {hi}" if isinstance(lo, int) and isinstance(hi, int) else ""
            return f"{label}: \"{text}\" is not a whole number{span}."
        return None
    if check in ("number", "above_zero"):
        try:
            n = float(text)
        except ValueError:
            n = math.nan
        if not math.isfinite(n):
            return f"{label}: \"{text}\" is not a number. Write it like 12 or 24.5."
        return f"{label}: use a number above 0." if check == "above_zero" and n <= 0 else None
    if check == "name_value":
        for word in text.split():
            name, sep, val = word.partition("=")
            if not sep or not name or not val:
                return f"{label}: \"{word}\" is not written as name=value."
        return None
    if check == "no_spaces":
        return f"{label}: \"{text}\" must be one word, without spaces." if len(text.split()) > 1 else None
    return None


def problems(opts: dict, values: dict) -> list[str]:
    """What the server would refuse about these values, as plain sentences, before anything is started: a value that
    does not pass its setting's 'check', and two settings filled in that cannot go together ('not_with')."""
    out, by_key, said = [], {s["key"]: s for s in opts["settings"]}, set()
    filled = lambda key: values.get(key) not in (None, "", False)
    for s in opts["settings"]:
        why = value_problem(s, values.get(s["key"]))
        if why:
            out.append(why)
        for other in s.get("not_with", []):
            pair = frozenset((s["key"], other))
            if other in by_key and filled(s["key"]) and filled(other) and pair not in said:
                said.add(pair)
                out.append(f"\"{s['label']}\" and \"{by_key[other]['label']}\" are both filled in. Use one of them, not both.")
    return out


def address(opts: dict, values: dict) -> str:
    """The server's address for these values, without a slash at the end."""
    text = opts.get("address") or DEFAULT_ADDRESS
    for key, v in values.items():
        text = text.replace("{" + key + "}", str(v))
    if "{port}" in text:
        text = text.replace("{port}", "8080")
    return text.rstrip("/")


USER_FILE_TEMPLATE = {
    "about": [
        "Your own changes to the launcher's settings list. The launcher reads this file when it opens.",
        "'settings': an entry with the key of a built-in setting replaces it; a new key adds a setting.",
        "'remove': keys of built-in settings to hide.",
        "The built-in list, with every field explained, is default_options.json in the program's folder.",
        "'_example' below is ignored. To try it, copy it into the 'settings' list and change it.",
    ],
    "_example": {
        "key": "my_switch",
        "group": "Other",
        "label": "My own switch",
        "help": "What it does, in a sentence.",
        "type": "switch",
        "default": False,
        "on": ["--set", "some-engine-setting=on"],
        "off": [],
    },
    "settings": [],
    "remove": [],
}


def write_user_template(path: Path) -> None:
    """Creates the person's options.json with a short explanation, unless it is already there."""
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(USER_FILE_TEMPLATE, f, indent=2)
        f.write("\n")
