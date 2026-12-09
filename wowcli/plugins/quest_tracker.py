"""Summarize quest objectives and observed credit in the current session."""

from wowcli.plugins import API_VERSION, Plugin, PluginCommand


PLUGIN_API_VERSION = API_VERSION


class QuestTracker:
    def __init__(self):
        self.credits = {}

    def observe(self, event, fields):
        if event in ("character_left", "session_disconnected"):
            self.credits.clear()
            return
        row = fields["data"]
        quest = row["quest"]
        if event == "quest_credit":
            self.credits.setdefault(quest, {})[(row["type"], row["object"])] = row
        elif event == "quest_abandon_result" and row["status"] == "abandoned":
            self.credits.pop(quest, None)

    def summary(self, context, args):
        if len(args) > 1:
            raise ValueError("usage: plugin quest-tracker summary [QUEST_ID]")
        events = context.run(" ".join(["quest-journal", *args]))
        journal = next(item["fields"]["data"] for item in events if item["event"] == "quest_journal")
        return {"quests": [
            dict(entry, recent_credit=list(self.credits.get(entry["quest"], {}).values()))
            for entry in journal["quests"]
        ]}


def create_plugin():
    tracker = QuestTracker()
    return Plugin(
        name="quest-tracker",
        commands={"summary": PluginCommand("plugin quest-tracker summary [QUEST_ID]", tracker.summary)},
        events=frozenset({"quest_credit", "quest_abandon_result", "character_left", "session_disconnected"}),
        observe=tracker.observe,
    )
