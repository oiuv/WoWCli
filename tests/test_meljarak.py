import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import meljarak


class MeljarakTests(unittest.TestCase):
    def setUp(self):
        self.auras = {}
        self.ally = SimpleNamespace(guid=2, kind="player", alive=lambda: True, position=lambda: (1, 0, 0))
        self.prison = SimpleNamespace(guid=3, npc_flags=0x01000000, alive=lambda: True,
                                      position=lambda: (1, 0, 0), u64=Mock(return_value=2))
        self.play = SimpleNamespace(combat=SimpleNamespace(auras=self.auras),
                                    objs={2: self.ally, 3: self.prison},
                                    objects_of=Mock(return_value=[self.prison]), walk_to=Mock(), _wait=Mock(),
                                    pending_worldport=None, is_dead=lambda: False, vehicle=False,
                                    flight=SimpleNamespace(airborne=False), on_taxi=lambda: False)
        self.world = SimpleNamespace(play=self.play, char_guid=1, char_name="Rhian", map_id=meljarak.MAP_ID,
                                     pos=(0, 0, 0), on_transport=False, spellclick=Mock(),
                                     party=SimpleNamespace(group={"members": [{"guid": "2", "name": "Tala"}]}))
        self.aura(2, meljarak.TRAPPED)

    def aura(self, guid, spell):
        self.auras.setdefault(guid, {})[spell] = (0, {"spell_id": spell})

    def test_prison_rescue_requires_aura_changes_and_prison_removal(self):
        def receive_updates(confirmed, *_args, **_kwargs):
            del self.auras[2][meljarak.TRAPPED]
            self.assertFalse(confirmed())
            self.aura(1, meljarak.RESIDUE)
            self.assertFalse(confirmed())
            del self.play.objs[3]
            self.assertTrue(confirmed())

        self.play._wait.side_effect = receive_updates
        result = meljarak._free(self.world, "tala", 18, lambda: 5)
        self.assertEqual(result["status"], "ally_freed")
        self.assertEqual(result["owner_guid"], "2")
        self.world.spellclick.assert_called_once_with(3)

    def test_prison_without_matching_party_creator_is_not_clicked(self):
        self.prison.u64.return_value = 4
        result = meljarak._free(self.world, "3", 18, lambda: 5)
        self.assertEqual(result["status"], "prison_unavailable")
        self.world.spellclick.assert_not_called()

    def test_unowned_prison_requires_unique_trapped_player_at_spawn_point(self):
        self.prison.u64.return_value = 0
        self.assertEqual(list(meljarak._prisons(self.world, 18))[0][1], self.ally.guid)
        other = SimpleNamespace(guid=4, kind="player", alive=lambda: True, position=lambda: (2, 0, 0))
        self.play.objs[4] = other
        self.aura(4, meljarak.TRAPPED)
        result = meljarak._free(self.world, "Tala", 18, lambda: 5)
        self.assertEqual(result["status"], "prison_unavailable")
        self.world.spellclick.assert_not_called()

    def test_trapped_character_uses_current_position_for_their_own_prison(self):
        self.prison.u64.return_value = 0
        del self.auras[2][meljarak.TRAPPED]
        self.aura(1, meljarak.TRAPPED)
        self.assertEqual(list(meljarak._prisons(self.world, 18)), [(self.prison, 1, "Rhian")])

    def test_watchful_eye_rejects_a_third_spear_at_two_control_limit(self):
        boss = SimpleNamespace(guid=6)
        self.play.nearest = Mock(return_value=boss)
        adds = [SimpleNamespace(guid=guid, alive=lambda: True, attackable=lambda: True)
                for guid in (10, 11, 12)]
        self.play.objects_of.side_effect = lambda entry, kinds: adds if entry == 65498 else []
        self.aura(1, meljarak.SPEAR_READY)
        self.aura(boss.guid, meljarak.WATCHFUL_EYE[1])
        for add in adds[:2]:
            self.aura(add.guid, meljarak.SPEAR)
        self.assertEqual(meljarak._spear(self.world, 12, lambda: 5)["status"], "control_limit_reached")
