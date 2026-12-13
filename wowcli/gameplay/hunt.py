"""Track automatic combat separately from the result of fighting one specific GUID."""

from wowcli.gameplay.quest_progress import objective_progress
from wowcli.session import GameplayStopped, emit_data


class KillGoal:
    def __init__(self, play, entry, count, quest, until):
        self.play, self.entry = play, entry
        self.count, self.quest, self.until = count, quest, until
        self.queried = self.other_objective = False
        self.objective = None
        self.reason = None
        self.kills = self.deaths = 0
        self.last_guid = self.last_outcome = self.killer = None

    def _progress(self):
        """Credit packets can precede the field update and are absent after a relog."""
        if not self.quest:
            return None, None
        packet = self.play.quest_credit.get((self.quest, self.entry))
        if self.objective is not None:
            log = self.play.quest_log().get(self.quest)
            step = objective_progress(self.play.w, self.objective, log)
            count = step["progress"]
            required = self.objective["amount"]
            if count is not None and (not packet or packet[1] != required or count >= packet[0]):
                return (count, required), "quest_log"
        if packet and not self.other_objective and (self.objective is None or packet[1] == self.objective["amount"]):
            return packet, "quest_credit"
        return None, None

    def _load_objective(self):
        self.queried = True
        definition = self.play.w.quest_discovery.quest(self.play.w, self.quest)
        rows = [row for row in (definition or {}).get("objectives", ()) if row["object"] == self.entry]
        matches = [row for row in rows if row["type"] == 0 and row["amount"] > 0]
        self.other_objective = bool(rows) and len(matches) != 1
        if len(matches) == 1:
            self.objective = matches[0]

    def done(self, kills):
        if self.count is not None and kills >= self.count:
            self.reason = "count"
        elif self.until and self.play.cond(self.until):
            self.reason = "condition"
        elif self.quest:
            status = self.play.quest_status(self.quest)
            if not self.queried and status == "incomplete":
                self._load_objective()
                status = self.play.quest_status(self.quest)
            if status in ("complete", "rewarded"):
                self.reason = "quest_" + status
            else:
                progress, _ = self._progress()
                if progress and progress[0] >= progress[1] > 0:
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
        progress, source = self._progress()
        emit_data(self.play.w, "kill_result", {
            "entry": self.entry, "status": status, "reason": stopped or self.reason,
            "kills": self.kills, "count": self.count, "confirmed_deaths": self.deaths,
            "quest_only_credits": self.kills - self.deaths, "until": self.until,
            "last_target_guid": self.last_guid, "last_outcome": self.last_outcome,
            "killer_guid": self.killer, "optional": optional, "quest": self.quest,
            "quest_status": self.play.quest_status(self.quest) if self.quest else None,
            "objective_id": self.objective["id"] if self.objective else None, "credit_source": source,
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
