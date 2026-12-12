"""The Settings tab with every setting of both servers: finding a setting, the rarely needed ones, Basalt's other
settings, several models, card settings Basalt or Strata would refuse, and putting Basalt's config file back.
No server and no stand-in is started here, so these tests run on every system, Windows included."""
import json
import sys
import time

import pytest

pytest.importorskip("PySide6")

from conftest import FAKE_BASALT  # noqa: E402
from PySide6.QtCore import QCoreApplication  # noqa: E402

from strata_launcher import basaltconf, config  # noqa: E402


def pump(check, seconds=10.0):
    end = time.time() + seconds
    while time.time() < end:
        QCoreApplication.processEvents()
        if check():
            return True
        time.sleep(0.02)
    return False


def said(win, text, kind=None):
    return any(text in t and (kind is None or k == kind) for k, t in win.records)


@pytest.fixture
def basalt_file(fake_env, tmp_path):
    """A Basalt config of the test's own, and the launcher set to Basalt started by a command. Nothing is started."""
    home = tmp_path / "basalt"
    (home / "models").mkdir(parents=True)
    for name in ("demo.basalt", "other.basalt"):
        (home / "models" / name).write_text("stand-in", encoding="utf-8")
    conf = home / "basalt.json"

    def write(data=None, **launcher):
        conf.write_text(json.dumps(data or {"version": 2, "models": [{"model": "models/demo.basalt", "alias": "demo"}],
                                            "engine": {"max-context": 65536}, "server": {"port": fake_env["port"]}}, indent=2) + "\n", encoding="utf-8")
        fake_env["cfg_dir"].mkdir(parents=True, exist_ok=True)
        cfg = {"version": 2, "server": "basalt", "strata_command": fake_env["strata"], "source": {"kind": "model", "model": "demo-q4"},
               "basalt": {"folder": str(FAKE_BASALT), "config": str(conf), "key_file": "", "log": "", "how": "command", "unit": "", "command": ""},
               "values": {"port": fake_env["port"]}, "check_updates": False, "check_strata_updates": False, "nvidia_smi": "off", "own_scope": False}
        cfg.update(launcher)
        (fake_env["cfg_dir"] / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        return conf
    return write


def open_window():
    from strata_launcher.ui import app as ui_app
    _app, win = ui_app.create(["test"], single=False)
    win.show()
    return win


def close(win):
    win.close()
    pump(lambda: False, 0.2)


def shown(win, rows):
    return {key for key, (_s, row, card) in rows.items() if not row.isHidden() and not card.isHidden()}


def test_basalt_common_settings_first_and_every_setting_on_request(basalt_file, fake_env):
    basalt_file()
    win = open_window()
    try:
        every = set(win.brows)
        linux = sys.platform.startswith("linux")             # three settings exist in Basalt on Linux only
        assert len(every) == (140 if linux else 137)
        common = shown(win, win.brows)
        assert common == {key for key, (s, _row, _card) in win.brows.items() if s.get("common", True)}
        assert {"model", "alias", "context", "running", "gpu", "gpu_mode", "host", "port"} <= common and len(common) == (22 if linux else 21)
        assert f"{len(every) - len(common)} more settings" in win.find_note.text()
        assert win.basalt_other_card.isHidden() and win.basalt_entry_card.isHidden() and win.btn_defaults.isHidden()
        win.sw_all.setChecked(True)
        assert shown(win, win.brows) == every and not win.basalt_other_card.isHidden() and win.find_note.text() == ""
        assert config.load(fake_env["cfg_dir"] / "config.json")[0]["all_settings"] is True     # remembered for the next time
        win.sw_all.setChecked(False)
        win.find_edit.setText("gpu-share")                   # by Basalt's own name for it, although it is not a common setting
        assert shown(win, win.brows) == {"gpu_share"} and "1 setting found" in win.find_note.text()
        win.find_edit.setText("cards share")                 # by words of its label and help
        assert "gpu_share" in shown(win, win.brows)
        win.find_edit.setText("no such thing anywhere")
        assert shown(win, win.brows) == set() and "No setting has these words" in win.find_note.text()
        win.find_edit.setText("")
        assert shown(win, win.brows) == common
    finally:
        close(win)


def test_a_rarely_needed_setting_with_a_value_in_the_file_is_always_shown(basalt_file):
    basalt_file({"version": 2, "models": [{"model": "models/demo.basalt", "gpu": "0,1", "gpu-mode": "peer", "gpu-share": "3,1"}],
                 "engine": {"peer-reserve-mib": 900, "gap-warnings": True}, "server": {"cors-origin": ["https://a.example"]}})
    win = open_window()
    try:
        common = shown(win, win.brows)
        assert {"gpu_share", "peer_reserve", "cors_origin"} <= common
        get = lambda key: win.get_field(key, win.bfields)
        assert get("gpu_share") == "3,1" and get("peer_reserve") == 900 and get("cors_origin") == "https://a.example"
        assert not win.basalt_other_card.isHidden() and win.bother["engine"].toPlainText() == "gap-warnings = true"
        assert not win.dirty and not win.basalt_edits() and not win.basalt_other_edits()
    finally:
        close(win)


def test_other_settings_and_new_kinds_are_saved_into_basalts_file(basalt_file):
    conf = basalt_file()
    win = open_window()
    try:
        win.sw_all.setChecked(True)
        win.set_field("temperature", "0.6", win.bfields)
        win.set_field("allowed_host", "pc.example, laptop.example", win.bfields)
        win.set_field("kv_pool", "false", win.bfields)
        win.bother["engine"].setPlainText("gap-warnings = true\nreproducible = true")
        assert win.dirty and set(win.basalt_edits()) == {"temperature", "allowed_host", "kv_pool"} and set(win.basalt_other_edits()) == {"engine"}
        win.btn_save.click()
        data = json.loads(conf.read_text(encoding="utf-8"))
        assert data["models"][0] == {"model": "models/demo.basalt", "alias": "demo", "temperature": 0.6, "kv-pool": False}
        assert data["engine"] == {"max-context": 65536, "gap-warnings": True, "reproducible": True}
        assert data["server"]["allowed-host"] == ["pc.example", "laptop.example"]
        assert said(win, "Wrote Basalt's config file") and not win.dirty and not win.basalt_edits() and not win.basalt_other_edits()
        win.bother["server"].setPlainText("api-key = secret-thing")          # a key never goes into the file from here
        win.btn_save.click()
        assert said(win, "cannot be in Basalt's config file", "warn") and "secret-thing" not in conf.read_text(encoding="utf-8")
        assert not any("secret-thing" in text for _kind, text in win.records)
    finally:
        close(win)


def test_card_settings_basalt_would_refuse_are_not_saved_and_the_file_can_be_put_back(basalt_file):
    conf = basalt_file()
    first = conf.read_text(encoding="utf-8")
    win = open_window()
    try:
        assert not win.btn_basalt_back.isEnabled()           # the launcher has written nothing yet: nothing to put back
        win.set_field("gpu", "0,1", win.bfields)             # two cards and no word on what they do together
        win.btn_save.click()
        assert said(win, "Basalt would refuse to start with these card settings", "warn") and said(win, "must be set", "warn")
        assert conf.read_text(encoding="utf-8") == first and win.dirty and basaltconf.backups(conf) == []
        win.set_basalt_field("gpu_mode", "peer")
        win.set_field("gpu_share", "3,1,1", win.bfields)
        win.btn_save.click()
        assert said(win, "has 3 numbers for 2 cards", "warn") and conf.read_text(encoding="utf-8") == first
        win.set_field("gpu_share", "3,1", win.bfields)
        win.btn_save.click()
        entry = json.loads(conf.read_text(encoding="utf-8"))["models"][0]
        assert (entry["gpu"], entry["gpu-mode"], entry["gpu-share"]) == ("0,1", "peer", "3,1") and not win.dirty
        assert win.btn_basalt_back.isEnabled() and "would refuse" not in win.settings_note.text()
        win.btn_basalt_back.click()
        assert conf.read_text(encoding="utf-8") == first and said(win, "is back as it was")
        assert win.get_field("gpu", win.bfields) == "" and win.get_field("gpu_share", win.bfields) == "" and not win.dirty
        win.btn_basalt_back.click()                          # pressing again undoes the putting back
        assert json.loads(conf.read_text(encoding="utf-8"))["models"][0]["gpu-share"] == "3,1"
    finally:
        close(win)


def test_a_file_basalt_would_refuse_is_named_above_the_settings(basalt_file):
    basalt_file({"version": 2, "models": [{"model": "models/demo.basalt", "gpu": "0", "gpu-mode": "tensor", "gpu-share": "3,1"}],
                 "engine": {"vram-reserve-mib": 2048.5}})
    win = open_window()
    try:
        note = win.settings_note.text()
        assert note.count("Basalt would refuse to start with the file as it is:") == 1 and "no model runs" in note and "names one card" in note
        assert note.count("<br>– ") == 3                     # said once, then a line for each of the three faults
        assert "a value its field here cannot show" in note and "2048.5" in note
        mode = win.bfields["gpu_mode"][1]
        assert win.get_field("gpu_mode", win.bfields) == "tensor" and "from the file" in mode.currentText()
        assert [mode.itemData(i) for i in range(mode.count())][:4] == ["", "peer", "split", "pool"]       # tensor is not offered by the list itself
    finally:
        close(win)


def test_each_model_of_a_config_with_several_has_its_own_settings(basalt_file):
    conf = basalt_file({"version": 2, "engine": {"max-context": 65536},
                        "models": [{"model": "models/demo.basalt", "alias": "big"}, {"model": "models/other.basalt", "max-running": 4}]})
    win = open_window()
    try:
        assert not win.basalt_entry_card.isHidden() and [win.basalt_entry.itemText(i) for i in range(2)] == ["1. big", "2. other.basalt"]
        assert "names 2 models" in win.settings_note.text() and win.get_field("alias", win.bfields) == "big"
        win.set_field("running", "2", win.bfields)
        win.basalt_entry.setCurrentIndex(1)                  # with a change not saved: stays, and says why
        assert win.basalt_entry.currentIndex() == 0 and said(win, "changes that are not saved", "warn")
        win.btn_save.click()
        win.basalt_entry.setCurrentIndex(1)
        get = lambda key: win.get_field(key, win.bfields)
        assert win.bentry == 1 and get("alias") == "" and get("running") == "4" and get("model") == "models/other.basalt" and get("context") == "65536"
        win.set_field("running", "8", win.bfields)
        win.btn_save.click()
        models = json.loads(conf.read_text(encoding="utf-8"))["models"]
        assert models == [{"model": "models/demo.basalt", "alias": "big", "max-running": 2}, {"model": "models/other.basalt", "max-running": 8}]
    finally:
        close(win)


def test_strata_has_every_launch_setting_and_start_names_what_strata_would_refuse(basalt_file):
    basalt_file(server="strata")
    win = open_window()
    try:
        assert len(win.rows) == 48 and "speed" not in win.rows
        common = shown(win, win.rows)
        assert {"context", "parallel", "vision", "gpu", "gpu_roles", "split_engine", "backend", "access", "listen", "port"} <= common
        assert "effort" not in common and "34 more settings" in win.find_note.text() and not win.btn_defaults.isHidden()
        assert win.btn_basalt_back.isHidden() and win.basalt_other_card.isHidden()
        win.find_edit.setText("--split-engine")              # by Strata's own flag
        assert shown(win, win.rows) == {"split_engine"}
        win.find_edit.setText("")
        win.set_field("gpu", "0,1")
        win.set_field("gpu_roles", "0=main,1=helper")
        win.btn_start.click()
        assert said(win, "Nothing was started.", "warn") and said(win, "Use one of them, not both.", "warn") and win.busy is None
        win.set_field("gpu", "")
        win.set_field("gpu_roles", "0=main,1=main")
        win.btn_start.click()
        assert said(win, "only one card can be main", "warn") and win.busy is None
        win.set_field("gpu_roles", "")
        win.set_field("parallel", "48")
        win.set_field("effort", "xhigh")
        win.set_field("set", "prefill=65536 kv-resident=40960")
        text = win.preview.text() if hasattr(win.preview, "text") else win.preview.toPlainText()
        assert "--parallel 48" in text and "--effort xhigh" in text and "--set prefill=65536 --set kv-resident=40960" in text
        win.refresh_settings_shown()
        assert "effort" in shown(win, win.rows)              # a rarely needed setting that now has a value is shown
    finally:
        close(win)


def test_a_setting_for_one_start_goes_off_again_after_a_start_that_worked(basalt_file, fake_env):
    basalt_file(server="strata")
    win = open_window()
    try:
        win.sw_all.setChecked(True)
        win.set_field("new_key", True)
        win.set_field("deterministic", True)
        win.btn_save.click()
        assert config.load(fake_env["cfg_dir"] / "config.json")[0]["values"]["new_key"] is True
        win.on_done("Starting…", False, "Strata did not start.")     # a start that failed: the choice stays
        assert win.get_field("new_key") is True
        win.on_done("Starting…", True, "Strata is ready at http://127.0.0.1:1")
        saved = config.load(fake_env["cfg_dir"] / "config.json")[0]["values"]
        assert win.get_field("new_key") is False and saved["new_key"] is False and saved["deterministic"] is True
        assert said(win, "\"Make a new API key at the next start\" was for this one start and is off again.")
    finally:
        close(win)


# ---------- second review: what Basalt would refuse, several models, a narrow window ----------
def test_a_value_or_a_name_basalt_would_refuse_is_not_written_from_the_window(basalt_file):
    conf = basalt_file()
    first = conf.read_text(encoding="utf-8")
    win = open_window()
    try:
        win.sw_all.setChecked(True)
        win.set_field("top_p", "2", win.bfields)
        win.btn_save.click()
        assert said(win, "Top-p: 2 is not a number above 0 and at most 1. Basalt would refuse to start with it.", "warn")
        assert conf.read_text(encoding="utf-8") == first and win.dirty and basaltconf.backups(conf) == []
        win.set_field("top_p", "0.9", win.bfields)
        win.bother["engine"].setPlainText("no-such-flag = 1")
        win.btn_save.click()
        assert said(win, "Basalt 0.7.3 has no setting named \"no-such-flag\"", "warn") and conf.read_text(encoding="utf-8") == first
        win.bother["engine"].setPlainText("gap-warnings = true")
        win.btn_save.click()
        data = json.loads(conf.read_text(encoding="utf-8"))
        assert data["models"][0]["top-p"] == 0.9 and data["engine"]["gap-warnings"] is True and not win.dirty
    finally:
        close(win)


def test_with_the_cards_not_counted_the_log_says_what_was_not_checked(basalt_file):
    conf = basalt_file()                                     # the driver's tool is switched off in these settings: no card count
    win = open_window()
    try:
        assert win.card_count() is None
        win.sw_all.setChecked(True)
        win.set_field("gpu", "0,5", win.bfields)
        win.set_basalt_field("gpu_mode", "peer")
        win.btn_save.click()
        assert json.loads(conf.read_text(encoding="utf-8"))["models"][0]["gpu"] == "0,5"
        assert said(win, "could not check that card 5", "warn")
    finally:
        close(win)


def test_several_models_the_log_says_whom_a_change_is_for(basalt_file):
    conf = basalt_file({"version": 2, "engine": {"max-context": 65536, "kv": "int8"},
                        "models": [{"model": "models/demo.basalt", "kv": "fp16"}, {"model": "models/other.basalt"}]})
    win = open_window()
    try:
        assert "written for that model alone" in win.settings_note.text()
        win.sw_all.setChecked(True)
        win.set_basalt_field("kv", "")
        win.set_field("context", "32768", win.bfields)
        win.btn_save.click()
        assert said(win, "fp16 → int8, the value all models share, for this model")
        assert said(win, "65536 → 32768, for every model (the file sets it for all models at once)")
        data = json.loads(conf.read_text(encoding="utf-8"))
        assert data["engine"] == {"max-context": 32768, "kv": "int8"} and data["models"][0] == {"model": "models/demo.basalt"}
    finally:
        close(win)


def test_a_long_drive_name_does_not_widen_the_page_in_a_small_window(basalt_file):
    """The smallest window the launcher takes (640x520): the Performance page stays as wide as the window, so nothing is
    cut off at the right, and the tiles go into rows of two. A drive's long name takes a second line instead."""
    from PySide6.QtWidgets import QScrollArea

    from strata_launcher.ui.widgets import Meter, TileGrid
    from strata_launcher.ui.window import TABS
    basalt_file()
    win = open_window()
    try:
        cards = [{"index": i, "name": "Example 16GB", "used": 9000.0, "total": 16384.0, "util": 40.0, "temp": 60.0, "power": 120.0} for i in (0, 1)]
        sample = {"cpu_pct": 10.0, "ram_total": 64.0, "ram_avail": 30.0, "swap_total": 8.0, "swap_free": 8.0,
                  "drives": [{"id": "d0", "model": "Example Datacenter NVMe Solid State Drive With Heatsink 4TB", "temp": 47.0, "hottest": 55.0,
                              "warn": 84.0, "crit": 88.0, "holds_model": True}]}
        win.refresh_hardware(sample, cards)
        win.tabs.setCurrentIndex(TABS.index("performance"))
        win.resize(640, 520)
        pump(lambda: False, 0.6)
        page = win.tabs.currentWidget()
        area = page if isinstance(page, QScrollArea) else page.findChild(QScrollArea)
        assert area.widget().width() <= area.viewport().width(), (area.widget().width(), area.viewport().width())
        titles = [m.title.text() for m in area.widget().findChildren(Meter)]
        assert "Card 0 · Example 16GB memory" in titles and "Card 1 · Example 16GB memory" in titles      # same make: told apart by number
        assert any(t.endswith("4TB temperature (holds the model)") for t in titles)
        grids = area.widget().findChildren(TileGrid)
        assert grids and all(g.now <= 2 or g.need(g.now) <= g.width() for g in grids)
        assert win.bother["engine"].objectName() == "typed"  # the boxes one types other settings into have a frame like other fields
    finally:
        close(win)


def test_the_tiles_stay_in_one_row_whatever_they_say(basalt_file):
    """A long word in a tile ("Writing a tool call") once made the tiles too wide for one row: the "Right now" row
    turned into two rows and back every few seconds, and the page under it jumped. The width of the words no longer
    counts; a word that does not fit is shortened, and shown whole when the pointer rests on it."""
    from strata_launcher.ui.window import TABS
    basalt_file()
    win = open_window()
    try:
        win.tabs.setCurrentIndex(TABS.index("performance"))
        win.resize(1000, 900)
        pump(lambda: False, 0.4)
        grid, tile = win.now_tiles["state"].parentWidget(), win.now_tiles["state"]
        assert grid.now == 4
        for word in ("Writing a tool call about a very long subject indeed", "Idle", "Thinking", "Reading the prompt"):
            tile.set(word, "1 of 2 slots busy")
            pump(lambda: False, 0.2)
            assert grid.now == 4, word
        # Read back at once, with no events in between: the window's once-a-second refresh would set the tile again
        tile.set("Writing a tool call about a very long subject indeed", "")
        assert tile.full.startswith("Writing") and tile.value.text().endswith("…") and tile.value.toolTip() == tile.full
        tile.set("Idle", "")
        assert tile.value.text() == "Idle" and tile.value.toolTip() == ""
    finally:
        close(win)


def test_the_window_says_when_a_save_would_change_more_than_the_value(basalt_file):
    """First review, point 11: a file laid out by hand is written in the plain layout, and a name written twice keeps
    only its last value. Both were silent."""
    conf = basalt_file()
    win = open_window()
    try:
        assert "laid out by hand" not in win.settings_note.text() and "twice" not in win.settings_note.text()      # written by the launcher's own writer
        conf.write_text('{"version": 2, "models": [{"model": "models/demo.basalt",   "alias": "demo"}],\n "engine": {"max-context": 65536}}\n', encoding="utf-8")
        win.load_basalt_values(force=True)
        assert "The file is laid out by hand." in win.settings_note.text()
        conf.write_text('{"version": 2, "models": [{"model": "models/demo.basalt"}], "engine": {"max-context": 4096, "kv": "int8", "max-context": 65536}}', encoding="utf-8")
        win.load_basalt_values(force=True)
        note = win.settings_note.text()
        assert 'writes "max-context" twice' in note and "keeps only that one" in note and win.get_field("context", win.bfields) == "65536"
    finally:
        close(win)
