"""Quest states that make an area aura (and the associated portal) visible."""

from dataclasses import dataclass


# QuestStatus bits in spell_area match the 18414 server's IsFitToRequirements.
STATES = {1: "none", 2: "complete", 8: "incomplete", 32: "failed", 64: "rewarded"}


@dataclass(frozen=True)
class QuestState:
    quest: int
    states: tuple[str, ...]

    def allows(self, world):
        actual = world.play.quest_status(self.quest)
        if actual in self.states:
            return True
        # A missing completion bitmap leaves a past reward unknown.
        return (actual == "none" and "rewarded" in self.states
                and world.quest_progress.completed(self.quest) is None)


def from_spell_area(fields):
    """Collect one alternative. A row can require both start and end quest states."""
    if fields[4:8] != ["0", "0", "2", "1"]:
        return None  # No assumptions about race, gender, aura or manual casting.
    return [(int(quest), int(mask)) for quest, mask in zip(fields[2:4], fields[8:10]) if int(quest)]


def load_rules(rows):
    alternatives = []
    for row in rows:
        conditions = []
        for quest, mask in row:
            if type(quest) is not int or quest <= 0 or type(mask) is not int or mask <= 0 or mask & ~sum(STATES):
                raise ValueError("invalid portal visibility condition")
            conditions.append(QuestState(quest, tuple(state for bit, state in STATES.items() if mask & bit)))
        if not conditions:
            raise ValueError("empty portal visibility condition")
        alternatives.append(tuple(conditions))
    return tuple(alternatives)


def describe(rules):
    return [[{"quest_id": condition.quest, "allowed_states": condition.states} for condition in row]
            for row in rules]
