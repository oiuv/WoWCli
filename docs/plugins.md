# Optional plugins

Enable the bundled quest progress plugin for one play session.

```powershell
python -m wowcli --cmd play --interactive --plugin quest-tracker
```

Run `plugins` or `help` to find available commands. Run
`plugin quest-tracker summary [QUEST_ID]` to combine the current quest journal
with the latest objective credit observed during this login. Omit the quest
ID for all active quests. The command reports a `plugin_result` event on stdout
and in the JSONL event log when enabled.

Use the ordinary play command to start with zero plugins. Repeat `--plugin`
to enable more than one extension. Plugin commands use the same names and
arguments in interactive mode, `--step`, and `--script`.

## Write a plugin

Put a Python module on the import path and pass its dotted name to `--plugin`.
WoWCli loads explicitly requested modules into the client process. Load modules
you trust to run under your account.

A module declares `PLUGIN_API_VERSION` and provides a `create_plugin()`
factory that returns a fresh `Plugin` for the session. Commands register a help
line and a handler. The handler receives a `PluginContext` and a list of
arguments, then returns a JSON-serializable dictionary.

Save this example as `character_preview.py` in the repository root, start
WoWCli with `--plugin character_preview`, and run `plugin character-preview level`.

```python
from wowcli.plugins import Plugin, PluginCommand

PLUGIN_API_VERSION = 1


def level(context, args):
    if args:
        raise ValueError("usage: plugin character-preview level")
    state = next(entry["fields"]["data"] for entry in context.run("state")
                 if entry["event"] == "player_state")
    return {"character": state["character"], "level": state["level"]}


def create_plugin():
    return Plugin("character-preview", {
        "level": PluginCommand("plugin character-preview level", level),
    })
```

Call `context.run("state")` or another built-in command from a plugin command
handler on the session thread. The returned list contains events observed
during that command. Select the event that confirms the observation or action.

For event subscriptions, pass the event names as a frozenset and provide an
`observe(event, fields)` callback. The fields use the same shape as the JSONL
event log. Keep observers short so the client can continue processing
packets. An observer that raises an exception stops receiving events for the
session and reports the error in `plugins`.

The bundled plugin demonstrates subscriptions to `quest_credit` and
`quest_abandon_result`. [Quest tracker source](../wowcli/plugins/quest_tracker.py)

## Live check

An ordinary orc completed one Northwatch Scout kill for *Invaders in Our Home*
(25172) in a default session. The journal showed 1/7 and `plugins` listed no
enabled extensions. After logging back in with `quest-tracker`, the plugin
read the saved 1/7 from the core journal. The next kill produced 2/7 and
the plugin summary included the matching credit. The JSONL event log
recorded the same plugin result.
