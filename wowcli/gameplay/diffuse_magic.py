"""Check the monk's mitigation and new harmful auras on their original casters."""

import time

from wowcli.gameplay import auras, damage_observation


SPELL = 122783
BASE_EFFECTS = {"base_duration_ms": 6000, "expected_spell_damage_reduction_pct": 90}


class AuraTransfer:
    def __init__(self, play, guid):
        self.play, self.guid = play, guid
        self.before = damage_observation.harmful_auras(play, guid)
        self.sources = {}
        for spell, caster in self.before:
            source = int(caster) if caster is not None else 0
            unit = play.objs.get(source)
            if unit is not None and source != guid:
                current = self._source_aura(source, spell)
                self.sources[(spell, caster)] = (unit, current)

    def _source_aura(self, source, spell):
        return auras.observed_aura(self.play.combat.auras.get(source, {}), spell, source)

    def confirm(self, aura, started, deadline, context_status):
        amounts = aura["effect_amounts"]
        reduction = abs(amounts[0]) if amounts and aura["effect_mask"] & 1 and amounts[0] <= 0 else None
        removed = damage_observation.removed_auras(self.play, self.guid, self.before, started)
        candidates = {(row["spell_id"], row["caster_guid"]) for row in removed} & self.sources.keys()
        returned = {}

        def confirmed():
            if context_status():
                return True
            for key in candidates - returned.keys():
                spell, caster = key
                source = int(caster)
                unit, before = self.sources[key]
                if self.play.objs.get(source) is not unit:
                    continue
                current = self._source_aura(source, spell)
                if (current is not None and current[1] >= started and current[2]["flags"] & 0x10
                        and auras.observed_change(before, current) is not None):
                    row = auras.reported_aura(current)
                    if row["remaining_ms"] != 0:
                        returned[key] = {"target_guid": caster, "aura": row}
            return candidates == returned.keys()

        if candidates:
            self.play._wait(confirmed, min(0.35, max(0.0, deadline - time.monotonic())), step=0.05)

        return {
            "observed_spell_damage_reduction_pct": reduction,
            "harmful_auras_removed": removed,
            "returned_auras": [returned[key] for key in self.before if key in returned],
        }
