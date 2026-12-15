import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import gathering, loot


FIELDS = gathering.Fields(10, 11, 12, 100, 13)


def player_skill(skill, rank, cap=75, bonus=0):
    values = {100: skill, 228: rank, 356: cap, 420: bonus}
    return SimpleNamespace(u32=lambda field: values.get(field, 0))


def chest(guid, entry):
    return SimpleNamespace(guid=guid, entry=entry, kind="go",
                           u32=lambda field: {10: 3 << 8, 11: 0}[field],
                           position=lambda: (5.0, 0.0, 0.0))


def world_with(objects, known, skill, creatures=None, game_objects=None, catalog=None):
    play = SimpleNamespace(objs={obj.guid: obj for obj in objects}, known_spells=known, spellbook_seen=True,
                           me=Mock(return_value=skill), is_dead=Mock(return_value=False),
                           pending_worldport=None, walk_to=Mock(return_value="stuck"))
    discovery = SimpleNamespace(creatures=creatures or {}, game_objects=game_objects or {}, prime_givers=Mock())
    return SimpleNamespace(play=play, pos=(0.0, 0.0, 0.0), map_id=1, char_guid=3, loot_state=loot.LootSession(),
                           casts=Mock(), quest_discovery=discovery, client_catalog=catalog)


class GatheringTests(unittest.TestCase):
    def test_only_looted_skinning_corpses_are_listed(self):
        def corpse(guid, entry, dynflags=0, alive=False):
            return SimpleNamespace(guid=guid, entry=entry, kind="unit", dynflags=dynflags,
                                   unit_flags=gathering.UNIT_FLAG_SKINNABLE, alive=lambda: alive,
                                   u32=lambda field: 9, position=lambda: (5.0, 0.0, 0.0))

        bodies = [corpse(10, 1), corpse(11, 1, loot.LOOTABLE), corpse(12, 2), corpse(13, 1, alive=True)]
        world = world_with(bodies, {8613}, player_skill(393, 1), creatures={
            1: {"found": True, "flags": 0, "name": "Beast"},
            2: {"found": True, "flags": 0x200, "name": "Other profession"},
        })
        nodes = gathering.nearby(world, FIELDS, 25)["nodes"]
        self.assertEqual([(node["guid"], node["profession"], node["spell_id"], node["required_rank"]) for node in nodes],
                         [("10", "skinning", 8613, 0)])
        result = gathering.gather(world, None, FIELDS, 11, preview=True)
        self.assertEqual(result["status"], "loot_required")
        self.assertIsNone(world.loot_state.requested)

    def test_unreachable_node_leaves_session_open_without_casting(self):
        obj = chest(41, 1618)
        world = world_with([obj], {2366}, player_skill(182, 1),
                           game_objects={1618: {"lock_id": 3, "name": "Peacebloom"}},
                           catalog=SimpleNamespace(lock_skills=Mock(return_value=[(2, 0)])))
        result = gathering.gather(world, None, FIELDS, 41)
        self.assertEqual(result["status"], "approach_failed")
        self.assertEqual(world.play.walk_to.call_args.kwargs["fail"], "return")
        world.casts.run.assert_not_called()
        self.assertIsNone(world.loot_state.requested)

    def test_prospect_uses_effective_skill_and_batches_distinct_templates(self):
        objects = [chest(41, 1618), chest(42, 1620), chest(43, 1618)]
        profiles = {1618: {"lock_id": 3, "name": "Herb"}, 1620: {"lock_id": 4, "name": "Advanced Herb"}}
        world = world_with(objects, {2366}, player_skill(182, 8, bonus=2), game_objects=profiles,
                           catalog=SimpleNamespace(lock_skills=lambda lock: [(2, {3: 10, 4: 11}[lock])]))
        result = gathering.nearby(world, FIELDS, 25, "herbalism", usable=True)
        self.assertEqual([row["guid"] for row in result["nodes"]], ["41", "43"])
        self.assertEqual(result["nodes"][0]["skill"], {"rank": 8, "max_rank": 75, "effective_rank": 10})
        templates = world.quest_discovery.prime_givers.call_args.args[1]
        self.assertEqual(set(templates), {("go", 1618), ("go", 1620)})
        preview = gathering.gather(world, None, FIELDS, 41, preview=True)
        blocked = gathering.gather(world, None, FIELDS, 42)
        self.assertEqual((preview["status"], blocked["status"], blocked["rank_deficit"]), ("ready", "skill_too_low", 1))
        self.assertFalse(preview["request_sent"])
        self.assertFalse(blocked["request_sent"])
        world.play.walk_to.assert_not_called()
        world.casts.run.assert_not_called()

    def test_skinning_retry_result_preserves_the_next_attempt(self):
        corpse = SimpleNamespace(guid=10, entry=1, kind="unit", dynflags=0,
                                 unit_flags=gathering.UNIT_FLAG_SKINNABLE, alive=lambda: False,
                                 u32=lambda field: 6, position=lambda: (5.0, 0.0, 0.0))
        world = world_with([corpse], {8613}, player_skill(393, 1), creatures={
            1: {"found": True, "flags": 0, "name": "Beast"},
        })
        world.play.walk_to.return_value = "ok"
        world.casts.run.return_value = {"status": "rejected", "reason": 136, "reason_name": "TRY_AGAIN"}
        result = gathering.gather(world, None, FIELDS, 10)
        self.assertEqual(result["status"], "cast_rejected")
        self.assertTrue(result["request_sent"])
        self.assertTrue(result["retryable"])
        self.assertIsNone(world.loot_state.requested)

    def test_skinning_thresholds(self):
        cases = {0: None, 9: 0, 10: 0, 19: 90, 20: 100, 73: 365, 74: 375,
                 79: 425, 80: 435, 85: 470, 87: 500, 88: 520, 90: 560}
        for level, expected in cases.items():
            with self.subTest(level=level):
                self.assertEqual(gathering.skinning_requirement(level), expected)
