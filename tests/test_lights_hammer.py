import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import lights_hammer


FIELDS = (1, 2)
FACTION = 3


def hammer(guid, owner):
    return SimpleNamespace(guid=guid, kind="unit", entry=59738, alive=lambda: True,
                           position=lambda: (1, 2, 3), u64=lambda field: owner if field == 1 else 0)


class LightsHammerTests(unittest.TestCase):
    def setUp(self):
        enemy = SimpleNamespace(guid=10, kind="unit", entry=94, alive=lambda: True)
        me = SimpleNamespace(u32=lambda field: 1)
        self.play = Mock(objs={10: enemy, 40: hammer(40, 7)}, known_spells={114158}, pending_worldport=None)
        self.play.me.return_value = me
        self.play.is_dead.return_value = self.play.on_taxi.return_value = False
        self.play.combat.blocking_cooldown.return_value = None
        self.play.combat.auras = {}
        self.play.combat.snapshot.side_effect = lambda guid: {
            "auras": [aura for _, aura in self.play.combat.auras.get(guid, {}).values()]}
        self.play._wait.side_effect = lambda condition, timeout, step: condition()
        self.log = SimpleNamespace(events=[], sequence=4, summons={})
        self.world = SimpleNamespace(play=self.play, char_guid=7, pos=(0, 0, 0), map_id=0,
                                     _mguid=lambda: 7, client_catalog=None, casts=Mock(), combat_log=self.log)

    def test_matches_new_owned_hammer_and_effects_that_precede_cast_ack(self):
        damage = {"sequence": 5, "spell_id": 114919, "type": "damage", "source_guid": "7",
                  "target_guid": "10", "effective_amount": 12}
        heal = {"sequence": 6, "spell_id": 119952, "type": "heal", "source_guid": "7",
                "target_guid": "7", "effective_amount": 18, "overheal": 5, "absorbed": 0}
        self.log.events.append(dict(damage, sequence=4))

        def cast(*args, **kwargs):
            self.play.objs.update({41: hammer(41, 8), 42: hammer(42, 0)})
            self.log.summons[42] = (7, 122773)
            self.log.events.extend([damage, heal, dict(heal, sequence=7, source_guid="8")])
            self.log.sequence = 7
            aura = {"spell_id": 114919, "caster_guid": "7", "remaining_ms": 1900}
            stamp = time.monotonic()
            self.play.combat.auras[10] = {0: (stamp, dict(aura, effect_mask=1, slot=0)),
                                         1: (stamp, dict(aura, effect_mask=2, slot=1))}
            return {"status": "executed", "combat_log_sequence": 7}

        self.world.casts.run.side_effect = cast
        outcome = lights_hammer._run(self.world, "place", None, None, False, 6, 5, FIELDS, FACTION)
        self.assertEqual(outcome["status"], "placed")
        self.assertEqual(outcome["hammer"]["guid"], "42")
        self.assertEqual(outcome["effect_status"], "observed")
        self.assertEqual(outcome["effective_damage"], 12)
        self.assertEqual(outcome["healing"]["effective_amount"], 18)
        self.assertEqual([row["aura"]["effect_mask"] for row in outcome["slowed"]], [2])
