"""Read the active character's name and level through the public plugin API."""

from wowcli.plugins import Plugin, PluginCommand

PLUGIN_API_VERSION = 1
USAGE = "plugin character-preview level"


def level(context, args):
    if args:
        raise ValueError(f"usage: {USAGE}")

    for event in context.run("state"):
        if event["event"] == "player_state":
            state = event["fields"]["data"]
            return {"character": state["character"], "level": state["level"]}
    raise ValueError("no player_state received from state")


def create_plugin():
    return Plugin("character-preview", {"level": PluginCommand(USAGE, level)})
