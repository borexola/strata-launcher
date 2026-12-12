"""The command line. Without options it opens the window."""

from __future__ import annotations

import argparse
import os
import sys

from . import APP_NAME, __version__, basalt, command, config, options, paths, serverctl, strata
from .proc import Runner, clean_frozen_environment, own_scope


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="strata-launcher", description=f"{APP_NAME}: set up, start, stop and watch a Strata or Basalt server. "
                                "Without options it opens the window.")
    p.add_argument("--version", action="store_true", help="print the launcher's version")
    p.add_argument("--print", action="store_true", dest="print_command", help="print the command Start runs for the saved settings")
    p.add_argument("--start", action="store_true", help="do what the Start button does, without the window")
    p.add_argument("--stop", action="store_true", help="do what the Stop button does, without the window")
    p.add_argument("--status", action="store_true", help="say what is serving now")
    p.add_argument("--at-login", action="store_true", help="used by the start-at-sign-in entry")
    p.add_argument("--tab", choices=("settings", "performance", "log", "setup", "app"), help="open the window on this tab")
    p.add_argument("--selftest", action="store_true",
                   help="open the window, press its real buttons against a stand-in for Strata or Basalt and count threads and programs")
    p.add_argument("--selftest-seconds", type=float, default=6.0, help=argparse.SUPPRESS)
    p.add_argument("--my-settings", action="store_true",
                   help="when run from a source tree: use your real settings folder instead of the tree's .dev-settings")
    return p


def _saved():
    cfg, _notes, _existed = config.load()
    opts, _problems = options.load()
    cfg["values"] = options.clean_values(opts, cfg.get("values"))
    if not cfg.get("strata_command"):
        cfg["strata_command"] = strata.discover() or ""
    return cfg, opts


def _need_strata(cfg) -> bool:
    if cfg.get("strata_command"):
        return True
    print("Strata was not found. Open the launcher and choose its folder on the Setup tab.", file=sys.stderr)
    return False


def _basalt(args, cfg, opts) -> int:
    """--print, --status, --stop and --start while the launcher is set to Basalt."""
    ctl = serverctl.BasaltControl()
    cfg, changes = serverctl.follow_unit(cfg, serverctl.ask_unit(cfg, ctl.runner))     # the service says what it starts
    if changes:
        print(basalt.drift_text(cfg["basalt"]["unit"].strip(), changes, paths.short), file=sys.stderr)
    url = serverctl.url_for(cfg, opts)
    port, held = serverctl.port_of(url), serverctl.holder(url)
    if args.print_command:
        print(basalt.start_text(cfg))
        return 0
    if args.status:
        print({"": f"Nothing is serving on port {port}.", "silent": f"Another program holds port {port}."}.get(
            held, f"{basalt.name(held)} is serving at {url}."))
        return 0
    if args.stop:
        why = basalt.stop_refusal("basalt", held, port)
        ok, message = (False, why) if why else ctl.stop(cfg, url, print)
    else:
        why = basalt.start_refusal("basalt", held, port) or basalt.problem(cfg)
        ok, message = (False, why) if why else ctl.start(cfg, url, print, restart=held == "basalt")
    print(message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    clean_frozen_environment()
    args = parser().parse_args(argv)
    if args.version:
        print(f"{APP_NAME} {__version__}")
        return 0
    if args.selftest and not os.environ.get("STRATA_LAUNCHER_CONFIG_DIR"):
        from . import selftest
        print(selftest.NEEDS_OWN_FOLDER)                     # never on a settings folder nobody named, not even the source tree's
        return 2
    kept = paths.keep_development_runs_apart(args.my_settings)
    if kept:
        print(f"This is a run from the source tree, so it keeps its settings in {kept} and leaves your real settings alone. "
              "Add --my-settings to use your real settings.", file=sys.stderr)
    if args.print_command or args.start or args.stop or args.status:
        cfg, opts = _saved()
        if cfg.get("server") == "basalt":
            return _basalt(args, cfg, opts)
        if not _need_strata(cfg):
            return 2
        runner = Runner()
        if args.print_command:
            print(command.printable(command.launch_command(cfg, opts)))
            return 0
        if args.status:
            _code, out = runner.capture(command.status_command(cfg), timeout=60)
            runs = strata.parse_status(out)
            print("\n".join(f"{r['name']}: {r['state']} at {r['url']}" for r in runs) or "Nothing is serving.")
            return 0
        url = serverctl.url_for(cfg, opts)
        if args.stop:
            why = basalt.stop_refusal("strata", serverctl.holder(url), serverctl.port_of(url))
            if why:
                print(why, file=sys.stderr)
                return 1
            return 0 if runner.stream(command.stop_command(cfg), print) == 0 else 1
        why = basalt.start_refusal("strata", serverctl.holder(url), serverctl.port_of(url))
        if why:
            print(why, file=sys.stderr)
            return 1
        why = command.source_problem(cfg["source"])
        if why:
            print(why, file=sys.stderr)
            return 2
        cmd = command.launch_command(cfg, opts)
        return 0 if runner.stream(own_scope(cmd) if cfg.get("own_scope", True) else cmd, print) == 0 else 1
    if args.selftest:
        from . import selftest
        return selftest.run(seconds=args.selftest_seconds)
    from .ui import app
    return app.run([sys.argv[0]] + argv)


if __name__ == "__main__":
    sys.exit(main())
