"""Observe a Warlock's Wild Imps through combat events and unit ownership."""

from wowcli.gameplay import combat_log


WILD_IMP, FEL_FIREBOLT, ENTRY = 104317, 104318, 55659


def visible(world, owner_fields):
    for unit in world.play.objs.values():
        if (unit.kind == "unit" and unit.entry == ENTRY
                and combat_log.summon_owner(world.combat_log, unit, owner_fields, (WILD_IMP,)) == world.char_guid):
            yield unit


class Observation:
    def __init__(self, world, owner_fields):
        self.world = world
        self.owner_fields = owner_fields
        self.caster = str(world.char_guid)
        self.log = world.combat_log
        self.checkpoint = self.log.sequence
        self.baseline = {unit.guid for unit in visible(world, owner_fields)}
        self.newly_visible = {}
        self.summons = {}
        self.bolts = []

    def sample(self):
        for unit in visible(self.world, self.owner_fields):
            if unit.guid not in self.baseline:
                self.newly_visible.setdefault(str(unit.guid), {"guid": str(unit.guid), "entry": unit.entry})

        events = [row for row in self.log.events if row["sequence"] > self.checkpoint]
        for row in events:
            if row["type"] == "summon" and row["source_guid"] == self.caster and row["spell_id"] == WILD_IMP:
                self.summons.setdefault(row["target_guid"], row)
            elif row["type"] == "damage" and row["spell_id"] == FEL_FIREBOLT and row["method"] == "spell":
                self.bolts.append(row)
        self.checkpoint = self.log.sequence
        return events

    @property
    def count(self):
        return len(self.summons.keys() | self.newly_visible.keys())

    def report(self):
        imp_guids = self.summons.keys() | self.newly_visible.keys()
        return {"wild_imp_summons": list(self.summons.values()),
                "newly_visible_wild_imps": list(self.newly_visible.values()),
                "wild_imp_firebolts": [row for row in self.bolts if row["source_guid"] in imp_guids]}
