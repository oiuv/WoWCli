"""Launch WoWCli with python -m wowcli."""

import sys


if __name__ == "__main__":
    if sys.argv[1:2] == ["data"]:
        from .client_data import run_data

        raise SystemExit(run_data(sys.argv[2:]))
    from .cli import run

    raise SystemExit(run())
