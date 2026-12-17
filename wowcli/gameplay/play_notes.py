"""Local quest focus and named places scoped to the realm and character."""

from contextlib import closing
import json
import sqlite3

from wowcli import local_profiles


def access(world, cli, category, action, name=None, data=None, replace=False):
    if not world.char_guid or world.play.me() is None:
        raise ValueError("wait for the character")
    if not cli.play_notes:
        raise ValueError("start play with --play-notes FILE")
    scope = json.dumps((cli.host.casefold(), cli.auth_port, cli.world_port, cli.realm,
                        str(world.char_guid), category), separators=(",", ":"))
    try:
        with closing(local_profiles.open_file(cli.play_notes, 0x57434E54, "play_notes")) as db:
            return local_profiles.access(db, "play_notes", scope, action, name, data, replace)
    except (OSError, sqlite3.Error) as exc:
        raise ValueError(f"could not access play notes: {exc}") from None
