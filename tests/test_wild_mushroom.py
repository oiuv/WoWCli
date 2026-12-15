import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import wild_mushroom


FIELDS = (1, 2)


class WildMushroomTests(unittest.TestCase):
    def setUp(self):
        self.unit = SimpleNamespace(guid=30, kind="unit", entry=47649, combat_reach=1.5,
                                    alive=lambda: True, position=lambda: (0, 0, 0),
                                    u64=lambda field: 7 if field == FIELDS[0] else 0)
        self.play = Mock(objs={30: self.unit}, known_spells={145205, 102791}, pending_worldport=None,
                         spellbook_seen=True, talent_layout=None)
        self.play.me.return_value = SimpleNamespace(combat_reach=1.5)
        self.play.is_dead.return_value = self.play.on_taxi.return_value = False
        self.play._wait.side_effect = lambda condition, timeout, step: condition()
        self.play.combat.blocking_cooldown.return_value = None
        self.play.combat.snapshot.return_value = {"auras": []}
        self.log = SimpleNamespace(sequence=1, events=[], summons={})
        self.world = SimpleNamespace(play=self.play, char_guid=7, map_id=0, pos=(0, 0, 0),
                                     _mguid=lambda: 7, client_catalog=None, combat_log=self.log,
                                     casts=Mock())

    def test_bloom_includes_heal_that_arrives_before_cast_acknowledgement(self):
        event = {"type": "heal", "source_guid": "7", "target_guid": "8", "spell_id": 102792,
                 "sequence": 1, "effective_amount": 17, "overheal": 0, "absorbed": 0}
        self.log.events.append(event)

        def cast(*args, **kwargs):
            del self.play.objs[30]
            self.log.events.extend([dict(event, sequence=2), dict(event, sequence=3, source_guid="9")])
            self.log.events.append({"sequence": 4, "type": "kill", "source_guid": "7"})
            self.log.sequence = 4
            return {"status": "executed", "combat_log_sequence": 4}

        self.world.casts.run.side_effect = cast
        result = wild_mushroom._run(self.world, "bloom", None, None, False, 6, FIELDS)
        self.assertEqual(result["status"], "consumed")
        self.assertEqual(result["consumed_guids"], ["30"])
        self.assertEqual([row["sequence"] for row in result["effects"]], [2])
        self.assertEqual(result["healing"]["effective_amount"], 17)

    def test_efflorescence_uses_ground_coordinates_with_known_restoration_spell(self):
        self.play.talent_layout = SimpleNamespace(active_group=1, groups=[
            SimpleNamespace(glyph_ids=(0, 0)), SimpleNamespace(glyph_ids=(0, 1062))
        ])
        self.world.casts.run.return_value = {"status": "executed"}
        pos = (1, 2, 0)

        result = wild_mushroom._run(self.world, "plant", None, pos, False, 6, FIELDS)

        self.assertEqual(result["placement_target"], "ground")
        self.world.casts.run.assert_called_once_with(self.world, 145205, None, 6, destination=pos, check_cooldown=True)
