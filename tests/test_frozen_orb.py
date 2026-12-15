import unittest
from types import SimpleNamespace

from wowcli.gameplay import frozen_orb


class FrozenOrbTests(unittest.TestCase):
    def test_orbs_are_filtered_by_entry_owner_and_liveness(self):
        def unit(guid, owner, *, entry=frozen_orb.ENTRY, alive=True):
            return SimpleNamespace(guid=guid, entry=entry, kind="unit", alive=lambda: alive,
                                   u64=lambda field: owner if field == 1 else 0)

        units = [unit(10, 7), unit(11, 9), unit(12, 0), unit(13, 7, alive=False), unit(14, 7, entry=31216)]
        world = SimpleNamespace(char_guid=7, play=SimpleNamespace(objs={unit.guid: unit for unit in units}),
                                combat_log=SimpleNamespace(summons={12: (7, frozen_orb.SPELL)}))
        self.assertEqual([unit.guid for unit in frozen_orb._owned_orbs(world, (1, 2))], [10, 12])

    def test_damage_must_be_fresh_and_belong_to_this_players_orb_spell(self):
        events = [
            {"sequence": 1, "type": "damage", "source_guid": "7", "spell_id": frozen_orb.DAMAGE},
            {"sequence": 2, "type": "damage", "source_guid": "7", "spell_id": frozen_orb.DAMAGE},
            {"sequence": 3, "type": "damage", "source_guid": "9", "spell_id": frozen_orb.DAMAGE},
            {"sequence": 4, "type": "damage", "source_guid": "7", "spell_id": 30455},
            {"sequence": 5, "type": "miss", "source_guid": "7", "spell_id": frozen_orb.DAMAGE},
        ]
        found = frozen_orb._hits(SimpleNamespace(events=events), "7", 1)
        self.assertEqual([event["sequence"] for event in found], [2])
