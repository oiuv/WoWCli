import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import tremor_totem


class TremorTotemTests(unittest.TestCase):
    def setUp(self):
        self.spellbook = Mock(slots={}, last_by_spell={})
        self.auras = {7: [], 8: []}
        combat = Mock()
        combat.snapshot.side_effect = lambda guid: {"auras": self.auras[guid], "aura_baseline_received": True}
        units = {guid: SimpleNamespace(kind="player", position=lambda: (0, 0, 0),
                                      alive=lambda: True, combat_reach=1.5, health=90, max_health=100)
                 for guid in self.auras}
        self.play = Mock(totems=self.spellbook, combat=combat, objs=units,
                         pending_worldport=None)
        group = {"members": [{"guid": "8", "name": "Ally", "online": True}]}
        self.world = SimpleNamespace(play=self.play, char_guid=7, char_name="Caster", map_id=0, pos=(0, 0, 0),
                                     party=SimpleNamespace(group=group),
                                     client_catalog=SimpleNamespace(tremor_removable_auras={33547: ["fear"]}))
        self.totem = {"guid": "90", "position": (3, 0, 0), "slot": 2, "spell_id": 8143}
        self.fear = {"spell_id": 33547, "caster_guid": "11", "remaining_ms": 5000, "flags": 16, "slot": 1}

    def test_removals_need_confirmed_placement_range_and_unexpired_aura(self):
        self.auras[7] = [self.fear, dict(self.fear, slot=2, remaining_ms=1)]
        self.auras[8] = [self.fear]
        self.play.objs[8].position = lambda: (45, 0, 0)

        def place(*args):
            self.auras[7] = self.auras[8] = []
            self.spellbook.slots[2] = (10.0, self.totem)
            return {"status": "placed", "totem": self.totem, "cast": {}}

        self.spellbook.place.side_effect = place
        self.spellbook.describe.return_value = self.totem
        with patch("wowcli.gameplay.tremor_totem.time.monotonic", side_effect=(10.0, 10.25)):
            result = tremor_totem._run(self.world, True, False, 6, 0)
        self.assertEqual(result["effect_status"], "observed")
        self.assertEqual(result["effect_evidence"], "aura_removed_after_placement")
        rows = {member["guid"]: member for member in result["members"]}
        self.assertEqual([aura["slot"] for aura in rows["7"]["removed_controls"]], [1])
        self.assertEqual(rows["8"]["removed_controls"], [])

    def test_preview_identifies_known_controls_and_does_not_send(self):
        self.auras[8] = [self.fear, dict(self.fear, spell_id=339, slot=2)]
        self.spellbook.place.return_value = {"status": "ready", "request_sent": False}
        result = tremor_totem._run(self.world, True, True, 6, 2)
        ally = next(row for row in result["members"] if row["guid"] == "8")
        self.assertEqual([aura["spell_id"] for aura in ally["controls"]], [33547])
        self.assertEqual(set(result["candidate_guids"]), {"7", "8"})
        self.assertFalse(result["request_sent"])
        self.spellbook.place.assert_called_once_with(self.world, 8143, True, 6, 0)
