import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import war_banners


FIELDS = war_banners.Fields(1, 2, 3)


def unit(guid, entry, kind="unit", owner=0, victim=0, x=1):
    fields = {1: owner, 3: victim}
    return SimpleNamespace(guid=guid, entry=entry, kind=kind, combat_reach=1.5,
                           u64=lambda field: fields.get(field, 0), position=lambda: (x, 0, 0),
                           alive=lambda: True, attackable=lambda: True)


class WarriorBannerTests(unittest.TestCase):
    def setUp(self):
        caster, ally = unit(7, 0, "player", x=0), unit(8, 0, "player")
        self.mob = unit(9, 94, victim=8)
        self.play = Mock(objs={7: caster, 8: ally, 9: self.mob}, known_spells={114192, 114203, 114207},
                         spellbook_seen=True, pending_worldport=None)
        self.play.me.return_value = caster
        self.play.is_dead.return_value = self.play.on_taxi.return_value = False
        self.play.combat.snapshot.return_value = {"auras": []}
        self.play.combat.blocking_cooldown.return_value = None
        self.play._wait.side_effect = lambda condition, timeout, step: condition()
        self.world = SimpleNamespace(play=self.play, char_guid=7, char_name="Bannerbearer", map_id=0, pos=(0, 0, 0),
                                     _mguid=lambda: 7, party=SimpleNamespace(group={"members": [{"guid": "8"}]}),
                                     casts=Mock(), client_catalog=None, combat_log=SimpleNamespace(summons={}))

    def test_requires_a_new_owned_banner_and_matches_its_taunt(self):
        self.play.objs[40] = unit(40, 59390, owner=7)
        self.play.objs[41] = unit(41, 59390, owner=8)

        def cast(*args, **kwargs):
            self.play.objs[42] = unit(42, 59390, owner=7)
            self.mob.u64 = lambda field: 7 if field == FIELDS.victim else 0
            outgoing_aura = {"spell_id": 114198, "caster_guid": "7", "remaining_ms": 5000}
            other_aura = dict(outgoing_aura, caster_guid="8")
            self.play.combat.snapshot.return_value = {"auras": [other_aura, outgoing_aura]}
            return {"status": "executed"}

        self.world.casts.run.side_effect = cast
        result = war_banners._place(self.world, "mocking", None, (1, 0, 0), False, 5, FIELDS)
        self.assertEqual(result["banner"]["guid"], "42")
        target, = result["affected"]
        self.assertTrue(target["switched"])
        self.assertEqual((target["previous_victim_guid"], target["victim_guid"]), ("8", "7"))
        self.assertEqual(target["aura"]["caster_guid"], "7")

    def test_shared_cooldown_blocks_without_sending_the_cast(self):
        self.play.combat.blocking_cooldown.return_value = {"shared_from_spell_id": 114192}
        result = war_banners._place(self.world, "demoralizing", None, None, False, 5, FIELDS)
        self.assertEqual(result["status"], "cooldown")
        self.assertFalse(result["request_sent"])
        self.world.casts.run.assert_not_called()
