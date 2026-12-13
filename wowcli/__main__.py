"""Launch WoWCli with python -m wowcli."""

import os
import sys


def configure_pipes():
    """Give redirected commands and events a stable encoding across system locales."""
    if os.environ.get("PYTHONIOENCODING"):
        return
    streams = ((sys.stdin, "surrogateescape"), (sys.stdout, "replace"), (sys.stderr, "backslashreplace"))
    for stream, errors in streams:
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors=errors)


if __name__ == "__main__":
    configure_pipes()
    if sys.argv[1:2] == ["help"]:
        from .help_cli import run_help

        raise SystemExit(run_help(sys.argv[2:]))
    if sys.argv[1:2] == ["data"]:
        from .client_data import run_data

        raise SystemExit(run_data(sys.argv[2:]))
    from .cli import run

    raise SystemExit(run())
