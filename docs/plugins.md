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

## Character changes

Subscribe to `character_left` to clear any character-specific plugin data
when the realm confirms logout. The event includes the previous character's
name and GUID. A later `character_switch_result` reports the next active
character after a successful in-session switch. When interactive recovery is
enabled, subscribe to `session_disconnected` to invalidate observations from
the dropped connection. Plugin actions interrupted during a built-in command
receive the same uncertainty result as direct gameplay commands.

## Run a kill quest

Start a play session with `--plugin quest-runner`. For *Invaders in Our Home*
(25172), accept the quest from Gornek before running these commands.

```text
plugin quest-runner plan 25172
plugin quest-runner run 25172 giver=3143
```

`plan` shows the targets, current and required kill counts, and matching map markers.
`run` uses the journal counters to fight only the remaining number of targets.
It walks to a matching marker on the current map if one is available. A
visible target can be used when the objective has no matching marker.

Wait for `ready_to_turn_in` to confirm completion. The optional `giver`
opens the reward offer after completion. Claim it with `quest-claim QUEST_ID
[ITEM_ID]` after checking the choices. Other objective types are listed in
`manual_objectives`. If an action stops partway through, rerun the command
to continue from the progress recorded in the journal.

## Write a plugin

Put a Python module on the import path and pass its dotted name to `--plugin`.
WoWCli loads explicitly requested modules into the client process. Load modules
you trust to run under your account.

A module declares `PLUGIN_API_VERSION` and provides a `create_plugin()`
factory that returns a fresh `Plugin` for the session. Commands register a help
line and a handler. The handler receives a `PluginContext` and a list of
arguments, then returns a JSON-serializable dictionary.

### Personal plugins

A fresh checkout includes `plugins_local/` at the repository root. Its
`.gitignore` keeps personal modules and packages out of Git. WoWCli only
loads a personal plugin when you request it with `--plugin`.

Save this example as `plugins_local/character_preview.py`. Start WoWCli
from the repository root and explicitly enable the plugin by its dotted name.

```powershell
python -m wowcli --cmd play --interactive --plugin plugins_local.character_preview
```

In the session, run `plugin character-preview level`.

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

A subsequent playtest used `quest-runner` for the same quest. The read-only
plan showed 2/7 and located the Northwatch Scout objective marker. The runner
walked to the area, reached 7/7, returned to Gornek, and displayed three
reward choices. The first manual claim hit a full backpack. After equipping
existing bracers to free a slot, the player claimed Hearth Defender Bracers,
500 XP, and 250 copper. After relogging, the runner reported
`already_rewarded` without taking another gameplay action.
