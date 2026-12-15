import unittest
from types import SimpleNamespace

from wowcli.gameplay.uplift import _heals, _refreshes


class UpliftObservationTests(unittest.TestCase):
    def test_heals_are_scoped_to_the_cast_caster_and_its_confirmed_hits(self):
        log = SimpleNamespace(events=[
            {"sequence": 2, "type": "heal", "spell_id": 116670, "source_guid": "1", "target_guid": "2"},
            {"sequence": 3, "type": "heal", "spell_id": 119611, "source_guid": "1", "target_guid": "2"},
            {"sequence": 4, "type": "heal", "spell_id": 116670, "source_guid": "4", "target_guid": "2"},
            {"sequence": 5, "type": "heal", "spell_id": 116670, "source_guid": "1", "target_guid": "3"},
            {"sequence": 6, "type": "heal", "spell_id": 116670, "source_guid": "1", "target_guid": "2"},
        ])
        self.assertEqual([row["sequence"] for row in _heals(log, 2, "1", {"2"})], [6])

    def test_a_jump_is_distinct_from_a_thunder_focus_tea_refresh(self):
        tracker = SimpleNamespace(events=[
            {"sequence": 1, "type": "aura", "action": "refreshed", "spell_id": 119611, "target_guid": "2"},
            {"sequence": 2, "type": "aura", "action": "applied", "spell_id": 119611, "target_guid": "2"},
            {"sequence": 3, "type": "aura", "action": "charges_changed", "spell_id": 119611, "target_guid": "2"},
            {"sequence": 4, "type": "aura", "action": "refreshed", "spell_id": 119611, "target_guid": "4"},
            {"sequence": 5, "type": "aura", "action": "refreshed", "spell_id": 119611, "target_guid": "3"},
        ])
        self.assertEqual(_refreshes(tracker, 1, {"2", "3"}), {"3"})
