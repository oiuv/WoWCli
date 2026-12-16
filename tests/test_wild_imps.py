import unittest
from types import SimpleNamespace

from wowcli.gameplay import wild_imps


class WildImpObservationTests(unittest.TestCase):
    def test_unit_visibility_and_summon_packet_count_the_same_imp_once(self):
        old = SimpleNamespace(guid=20, kind="unit", entry=wild_imps.ENTRY, u64=lambda field: 10)
        new = SimpleNamespace(guid=21, kind="unit", entry=wild_imps.ENTRY, u64=lambda field: 10)
        other = SimpleNamespace(guid=22, kind="unit", entry=wild_imps.ENTRY, u64=lambda field: 11)
        play = SimpleNamespace(objs={old.guid: old})
        log = SimpleNamespace(events=[], sequence=1, summons={})
        world = SimpleNamespace(play=play, combat_log=log, char_guid=10)
        observation = wild_imps.Observation(world, (10, 20))
        summon = {"sequence": 2, "type": "summon", "source_guid": "10",
                  "target_guid": "21", "spell_id": wild_imps.WILD_IMP}
        bolt = {"sequence": 3, "type": "damage", "method": "spell", "source_guid": "21",
                "target_guid": "30", "spell_id": wild_imps.FEL_FIREBOLT}
        play.objs.update({new.guid: new, other.guid: other})
        log.events.extend((summon, bolt, dict(bolt, sequence=4, source_guid="20")))
        log.sequence = 4

        observation.sample()
        observation.sample()

        self.assertEqual(observation.count, 1)
        self.assertEqual(observation.report()["wild_imp_summons"], [summon])
        self.assertEqual(observation.report()["newly_visible_wild_imps"], [{"guid": "21", "entry": wild_imps.ENTRY}])
        self.assertEqual(observation.report()["wild_imp_firebolts"], [bolt])
