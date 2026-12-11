import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import spirit_kings as kings


def unit(guid, kind, point, *, seat=None):
    return SimpleNamespace(guid=guid, kind=kind, seated_transport=seat, position=lambda: point,
                           alive=lambda: True, attackable=lambda: True)


class SpiritKingsTests(unittest.TestCase):
    def setUp(self):
        self.auras = {}
        self.arrow = unit(8, "unit", (4, 2, 3), seat=(2, 0))
        self.ally = unit(2, "player", (4, 2, 3))
        self.play = SimpleNamespace(
            combat=SimpleNamespace(auras=self.auras), objs={2: self.ally},
            objects_of=Mock(return_value=[self.arrow]), face=Mock(), _wait=Mock(),
        )
        self.world = SimpleNamespace(
            play=self.play, party=SimpleNamespace(group={"members": [{"guid": "2", "name": "Allyn"}]}),
            char_guid=1, map_id=kings.MAP_ID, pos=(1, 2, 3),
            casts=Mock(), combat_log=SimpleNamespace(sequence=4, events=[]),
        )
        self.world.casts.run.return_value = {"status": "executed"}

    def aura(self, player, spell):
        self.auras.setdefault(player, {})[spell] = (0, {"spell_id": spell})

    def test_arrow_passenger_link_wins_and_both_pin_auras_must_clear(self):
        self.aura(2, kings.PINNED)
        self.aura(2, kings.PINNED_DAMAGE)
        self.aura(3, kings.PINNED)
        self.play.objs[3] = unit(3, "player", (4, 2, 3))
        self.world.party.group["members"].append({"guid": "3", "name": "Rynn"})

        def update(predicate, timeout, step):
            del self.auras[2][kings.PINNED]
            self.assertFalse(predicate())
            del self.auras[2][kings.PINNED_DAMAGE]
            self.assertTrue(predicate())

        self.play._wait.side_effect = update
        result = kings._assist(self.world, "free", 20271, None, 10)
        self.assertEqual((result["status"], result["target_guid"], result["ally_guid"]), ("freed", "8", "2"))
        self.world.casts.run.assert_called_once_with(self.world, 20271, 8, 8)

    def test_pinned_player_gets_specific_feedback_with_server_vehicle_state(self):
        self.aura(1, kings.PINNED)
        self.play.pending_worldport = None
        self.play.vehicle = True
        with patch.object(kings, "emit_data") as emit:
            kings.execute(self.world, ["free", "20271"])
        self.assertEqual(emit.call_args.args[-1]["status"], "character_pinned")
        self.world.casts.run.assert_not_called()

    def test_shout_cast_requires_affected_party_member_and_observed_clear(self):
        self.assertEqual(kings._assist(self.world, "break-shout", 20271, "Allyn", 10)["status"], "shout_inactive")
        self.assertEqual(kings._assist(self.world, "break-shout", 20271, "3", 10)["status"], "ally_unavailable")
        self.world.casts.run.assert_not_called()

        self.aura(2, kings.SHOUT)
        result = kings._assist(self.world, "break-shout", 20271, "allyn", 10)
        self.assertEqual((result["status"], result["target_guid"]), ("shout_active", "2"))
        self.world.casts.run.assert_called_once_with(self.world, 20271, 2, 8)
