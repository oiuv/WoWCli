"""Track automatic combat separately from the result of fighting one specific GUID."""

from wowcli.session import GameplayStopped, emit_data


class KillGoal:
    def __init__(self, play, entry, count, quest, until):
        self.play, self.entry = play, entry
        self.count, self.quest, self.until = count, quest, until
        self.reason = None
        self.kills = self.deaths = 0
        self.last_guid = self.last_outcome = self.killer = None

    def done(self, kills):
        if self.count is not None and kills >= self.count:
            self.reason = "count"
        elif self.until and self.play.cond(self.until):
            self.reason = "condition"
        elif self.quest:
            status = self.play.quest_status(self.quest)
            progress = self.play.quest_credit.get((self.quest, self.entry))
            if status in ("complete", "rewarded"):
                self.reason = "quest_" + status
            elif progress and progress[0] >= progress[1] > 0:
                self.reason = "quest_credit"
        return self.reason is not None

    def counted(self, kills, guid, outcome, since):
        self.kills = kills
        self.last_guid = str(guid)
        self.last_outcome = outcome
        self.killer = None
        if outcome == "dead":
            self.deaths += 1
            event = self.play.w.combat_log.kill_since(self.entry, guid, since)
            if event:
                self.killer = event["source_guid"]

    def report(self, status, *, stopped=None, optional=False):
        progress = self.play.quest_credit.get((self.quest, self.entry)) if self.quest else None
        emit_data(self.play.w, "kill_result", {
            "entry": self.entry, "status": status, "reason": stopped or self.reason,
            "kills": self.kills, "count": self.count, "confirmed_deaths": self.deaths,
            "quest_only_credits": self.kills - self.deaths, "until": self.until,
            "last_target_guid": self.last_guid, "last_outcome": self.last_outcome,
            "killer_guid": self.killer, "optional": optional, "quest": self.quest,
            "quest_status": self.play.quest_status(self.quest) if self.quest else None,
            "quest_credit": {"count": progress[0], "required": progress[1]} if progress else None,
        })


def execute(play, args, positional, options, target_guid, quest, stuck, rest_limit):
    entry = int(positional[0])
    count = int(options["count"]) if "count" in options else (None if quest else 1)
    if (len(positional) != 1 or len(args) != 1 + len(options) or not 0 < entry < 1 << 32
            or count is not None and count <= 0 or quest is not None and not 0 < quest < 1 << 32):
        raise ValueError("expected kill ENTRY [count=N] [quest=Q] with positive IDs and count")
    goal = KillGoal(play, entry, count, quest, options.get("until"))
    loot = options.get("loot", "0") not in ("0", "")
    optional = options.get("optional") == "1"
    play.no_pet_attack = options.get("nopet") == "1"
    play.brave = options.get("brave") == "1"
    try:
        kills = play.kill_loop("kill", args, entry, goal.done, loot, float(options.get("timeout", 900)),
                               stuck, quest, leave_vehicle=options.get("vehicle") != "1",
                               target_guid=target_guid, rest_limit=rest_limit,
                               on_counted=goal.counted if target_guid is None else None)
    except GameplayStopped as exc:
        if target_guid is None:
            reason = exc.details["reason"]
            goal.report("timed_out" if reason.startswith("timeout ") else "stopped",
                        stopped=reason, optional=optional)
        if not optional:
            raise
        kills = goal.kills
    else:
        if target_guid is None:
            goal.report("goal_met", optional=optional)
    finally:
        play.no_pet_attack = False
        play.brave = False
    play.ok("kill", args, f"kills={kills} quest={play.quest_state_str(quest)}")
