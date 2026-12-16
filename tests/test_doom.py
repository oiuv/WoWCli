import unittest
from types import SimpleNamespace

from wowcli.gameplay import doom, wild_imps


class DoomTests(unittest.TestCase):
    def test_observes_the_casters_ticks_summons_and_imp_damage_independently(self):
        target = SimpleNamespace(guid=20, kind="unit", entry=7, alive=lambda: True)
        own_imp = SimpleNamespace(guid=32, kind="unit", entry=wild_imps.ENTRY, u64=lambda field: 10)
        other_imp = SimpleNamespace(guid=31, kind="unit", entry=wild_imps.ENTRY, u64=lambda field: 11)
        prior_imp = SimpleNamespace(guid=33, kind="unit", entry=wild_imps.ENTRY, u64=lambda field: 10)
        tick = {"sequence": 2, "type": "damage", "method": "periodic", "source_guid": "10",
                "target_guid": "20", "spell_id": doom.SPELL, "critical": True, "effective_amount": 40}
        summon = {"sequence": 3, "type": "summon", "source_guid": "10",
                  "target_guid": "30", "spell_id": wild_imps.WILD_IMP}
        bolt = {"sequence": 6, "type": "damage", "method": "spell", "source_guid": "30",
                "target_guid": "20", "spell_id": wild_imps.FEL_FIREBOLT, "critical": False, "effective_amount": 11}
        log = SimpleNamespace(events=[dict(tick, sequence=1)], sequence=1, summons={})
        aura = {"spell_id": doom.SPELL, "caster_guid": "10", "remaining_ms": None}

        def wait(collect, seconds, step):
            play.objs.update({own_imp.guid: own_imp, other_imp.guid: other_imp})
            log.events.extend([
                dict(tick, source_guid="11"),
                summon,
                dict(tick, sequence=4),
                dict(summon, sequence=5, source_guid="11", target_guid="31"),
                bolt,
                dict(bolt, sequence=7, source_guid="31"),
                dict(tick, sequence=8, target_guid="21"),
                dict(bolt, sequence=9, source_guid="32", target_guid="21"),
                dict(bolt, sequence=10, source_guid="33"),
            ])
            log.sequence = 10
            self.assertFalse(collect())
            self.assertFalse(collect())

        play = SimpleNamespace(_wait=wait, objs={20: target, prior_imp.guid: prior_imp}, combat=SimpleNamespace(auras={20: {0: (0, aura)}}))
        world = SimpleNamespace(char_guid=10, play=play, combat_log=log)

        observed = doom._observe(world, target, 18, lambda: True, (10, 20))

        self.assertEqual(observed["ticks"], [dict(tick, sequence=4)])
        self.assertEqual(observed["critical_ticks"], 1)
        self.assertEqual(observed["effective_damage"], 40)
        self.assertEqual(observed["wild_imp_summons"], [summon])
        self.assertEqual(observed["newly_visible_wild_imps"], [{"guid": "32", "entry": wild_imps.ENTRY}])
        self.assertEqual(observed["wild_imp_firebolts"], [bolt, dict(bolt, sequence=9, source_guid="32", target_guid="21")])
