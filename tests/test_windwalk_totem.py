import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import windwalk_totem


def unit(x):
    return SimpleNamespace(kind="player", position=lambda: (x, 0, 0), alive=lambda: True,
                           combat_reach=1.5, health=900, max_health=1000)


class WindwalkTotemTests(unittest.TestCase):
    def setUp(self):
        self.book = Mock(slots={}, last_by_spell={})
        self.auras = {7: [], 8: [], 9: []}
        combat = Mock()
        combat.snapshot.side_effect = lambda guid: {"auras": self.auras[guid], "aura_baseline_received": True}
        self.play = Mock(totems=self.book, combat=combat, pending_worldport=None,
                         objs={7: unit(0), 8: unit(8), 9: unit(60)})
        self.world = SimpleNamespace(play=self.play, char_guid=7, char_name="Caster", map_id=0, pos=(0, 0, 0),
                                     party=SimpleNamespace(group={"members": [
                                         {"guid": "8", "name": "Nearby", "online": True},
                                         {"guid": "9", "name": "Far", "online": True},
                                     ]}),
                                     client_catalog=SimpleNamespace(movement_impairing_auras={339: 1}))

    def test_preview_lists_visible_members_within_nominal_range(self):
        self.book.place.return_value = {"status": "ready", "request_sent": False}
        result = windwalk_totem._run(self.world, True, True, 6, 2)
        self.assertEqual(set(result["candidate_guids"]), {"7", "8"})
        self.assertEqual({row["guid"] for row in result["members"]}, {"7", "8", "9"})
        self.assertFalse(result["request_sent"])
        self.book.place.assert_called_once_with(self.world, 108273, True, 6, 0)

    def test_placement_confirms_own_aura_and_observes_associated_root_removal(self):
        root = {"spell_id": 339, "caster_guid": "23", "slot": 1, "remaining_ms": 30000, "flags": 16, "effect_mask": 1}
        protection = {"spell_id": 114896, "caster_guid": "80", "slot": 2, "remaining_ms": None, "flags": 0}
        self.auras[8] = [root]
        self.auras[9] = [root]
        totem = {"guid": "80", "slot": 4, "spell_id": 108273, "position": (3, 0, 0)}

        def place(*args):
            self.book.slots[4] = self.book.last_by_spell[108273] = (1.0, totem)
            return {"status": "placed", "totem": totem, "cast": {}}

        def wait(observe, duration, step):
            self.auras[8] = [protection]
            self.auras[9] = [dict(protection, caster_guid="81")]
            self.play.windwalk_spell_observer({
                "spell_id": 339, "caster_guid": "23", "server_time_ms": 6000,
                "misses": [{"guid": guid, "reason_name": "IMMUNE"} for guid in ("8", "9")],
            })
            observe()

        self.book.place.side_effect = place
        self.book.describe.return_value = totem
        self.play._wait.side_effect = wait
        result = windwalk_totem._run(self.world, True, False, 6, 2)
        members = {row["guid"]: row for row in result["members"]}
        self.assertEqual(result["effect_status"], "observed")
        self.assertEqual(members["8"]["protection_observed"], protection)
        self.assertEqual(members["8"]["removed_movement_impairments"], [root])
        self.assertEqual([row["target_guid"] for row in result["immune_events"]], ["8"])
        self.assertIsNone(self.play.windwalk_spell_observer)
        self.assertIsNone(members["9"]["protection_observed"])
        self.assertEqual(members["9"]["removed_movement_impairments"], [])
