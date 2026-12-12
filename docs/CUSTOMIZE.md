# Make Strata Launcher yours

The launcher looks after Strata or Basalt, and each has a settings list of its own. The first two sections are
about Strata's; [Basalt's settings list](#basalts-settings-list) comes after them.

## Extra flags

With Strata chosen, **Extra flags** on the **Setup** tab takes any other `strata launch` flags. They are added to
every start. Example:

```
--set resident-experts=on
```

## Your own settings list

The settings the window shows are data, not code. The built-in list for Strata is
[`default_options.json`](../src/strata_launcher/default_options.json). To change it, press **Change the settings list…**
on the **App** tab. That opens your own `options.json` in your settings folder. Close the launcher and open it again
after you change the file.

In your file:

- `settings`: a list. An entry with the key of a built-in setting replaces it. A new key adds a setting.
- `remove`: keys of built-in settings to hide.
- `address`: the address the launcher asks for live figures. `{port}` is the value of the setting with the key `port`.

Example: add a switch, give the port another default, and hide two settings.

```json
{
  "settings": [
    {
      "key": "low_ram",
      "group": "Speed and memory",
      "label": "Low-RAM mode",
      "help": "Keeps in RAM only the parts of the model that no graphics card holds.",
      "type": "switch",
      "default": true,
      "on": ["--set", "resident-experts=on"],
      "off": []
    },
    {
      "key": "port",
      "group": "Access",
      "label": "Port",
      "type": "number",
      "default": 9000,
      "min": 1024,
      "max": 65535,
      "flags": ["--port", "{value}"]
    }
  ],
  "remove": ["feed", "tune"]
}
```

Setting types:

| Type | Fields | What it adds to the command |
| --- | --- | --- |
| `choice` | `options` (a list of `[value, text shown]`), `flags`, optional `flags_for`, optional `"editable": true` | `flags` with `{value}` replaced. `flags_for` gives other flags for particular values. |
| `number` | `min`, `max`, `step`, `flags`, optional `"optional": true` | `flags` with `{value}` replaced. With `optional`, "Strata's default" adds nothing. |
| `switch` | `on`, `off` | The `on` flags or the `off` flags. |
| `text` | `flags`, optional `placeholder` | `flags` with `{value}` replaced. Empty adds nothing. |

More fields, all optional:

| Field | What it does |
| --- | --- |
| `"common": false` | The setting shows only with **Show every setting** on, when it is searched for, or when it has a value. |
| `"wide": true` | More room for the field. |
| `"repeat": true` | The flags are added once for each word of the value (`--set a=1 --set b=2`). |
| `"once": true` | A switch that is turned off again after a start that worked. |
| `"not_with": ["key"]` | Settings that cannot be filled in together with this one. Start says so and starts nothing. |
| `"check"` | The value is checked before a start: `card_list` (`0` or `0,1`), `card_roles` (`1=main,0=helper`), `context` (`32k`, `1m` or tokens from 1024), `whole` (a whole number from `min` to `max`), `number`, `above_zero`, `name_value`, `no_spaces`. |

A broken entry does not stop the launcher. It is left out, and the Log tab says what is wrong with it.

The built-in list follows Strata's own list of flags. `tests/data/` holds the lists the tests compare against, and
[DEVELOPMENT.md](DEVELOPMENT.md) says how to renew them for a newer Strata or Basalt.

## Basalt's settings list

While the launcher is set to Basalt, the Settings tab shows another list: Basalt's settings. The built-in one is
[`basalt_options.json`](../src/strata_launcher/basalt_options.json). These settings are not flags: each one names a
place in Basalt's config file, and Save writes the changed ones there. In your `options.json`:

- `basalt_settings`: a list. An entry with the key of a built-in Basalt setting replaces it. A new key adds one.
- `basalt_remove`: keys of built-in Basalt settings to hide.

Every Basalt setting has `where` (`server`, `engine` or `model`, the part of the config it belongs to), `name` (its
name in the config file) and, if the value is not text, `as`: `int` (a whole number), `number` (any number), `bool`
(true or false), `list` (the parts between commas; with `"items": "number"` they are written as numbers, and
`"count"` says how many there must be) or `auto` (true, false or a number when the text is one, else text). The types
are `choice`, `number` (always with `"optional": true`) and `text`. An empty value takes the setting out of the file,
so Basalt uses its own default. `common` and `wide` work as above; `"systems": ["linux"]` leaves a setting out on
other systems. Limits that Basalt itself puts on a value can be given, so that a value Basalt would refuse is not
written: `least` and `most` (the smallest and largest number), `above` (larger than this), `"whole": true` (no
fraction) and `words` (words it takes in place of a number, such as `["auto"]`). The built-in list already has
every setting of Basalt's guide, and the tab's **Other settings** card takes any other name Basalt has, so you need
this only to change a label, a default list of choices or what shows first.

**Other settings** checks each name you type against the names of one Basalt version (`names` in
`basalt_options.json`, taken from Basalt's own tables), because Basalt does not start with a name it does not know.
If your Basalt is newer and has a setting that list lacks, add its name:

```json
{ "basalt_names": ["a-new-setting"] }
```

Example: show Basalt's `stall-seconds` without **Show every setting**.

```json
{
  "basalt_settings": [
    {
      "key": "stall",
      "group": "Speed and memory",
      "label": "End a stalled request after (seconds)",
      "help": "When a request shows no progress for this long, Basalt ends the engine and starts it again. Basalt's default is 60; 0 means never. Raise it when prompt layers read experts from a slow drive.",
      "type": "number",
      "optional": true,
      "default": null,
      "min": 0,
      "max": 86400,
      "step": 10,
      "where": "engine",
      "name": "stall-seconds"
    }
  ]
}
```

Basalt's own guide lists every name: `docs/configuration/index.md` in Basalt's folder. Basalt checks the names when
it starts, so try a new setting with a restart while you can watch the Log tab.
