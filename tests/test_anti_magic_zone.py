import unittest
from types import SimpleNamespace

from wowcli.gameplay import anti_magic_zone, spell_areas


def player(guid, x):
    return SimpleNamespace(guid=guid, kind="player", combat_reach=1, health=100, max_health=100,
                           alive=lambda: True, position=lambda: (x, 0, 0))


def area(guid, owner, x):
    fields = {spell_areas.SPELL_ID: anti_magic_zone.SPELL, spell_areas.DURATION: 3000}
    return SimpleNamespace(guid=guid, kind="area-trigger", entry=anti_magic_zone.ENTRY,
                           position=lambda: (x, 0, 0), u32=fields.__getitem__, u64=lambda field: owner)


class AntiMagicZoneTests(unittest.TestCase):
    def test_observation_requires_new_spatially_unambiguous_recipient_aura(self):
        owner, protected, overlap, outside, stale = 1, 2, 3, 4, 5
        own_zone, other_zone = area(91, owner, 0), area(92, 10, 10)
        units = {guid: player(guid, x) for guid, x in
                 ((owner, 15), (protected, 1), (overlap, 6), (outside, 18), (stale, -3))}
        member_rows = [{"guid": str(guid), "name": str(guid), "online": True} for guid in units]
        slots = {
            guid: {1: (stamp, {"spell_id": anti_magic_zone.PROTECTION, "caster_guid": str(guid),
                               "remaining_ms": None, "effect_amounts": [-40.0]})}
            for guid, stamp in ((protected, 12), (overlap, 12), (outside, 12), (stale, 9))
        }
        objects = {**units, own_zone.guid: own_zone, other_zone.guid: other_zone}
        entries = [{"sequence": sequence, "target_guid": str(guid), "type": "damage", "method": "periodic",
                    "time_ms": time_ms}
                   for sequence, guid, time_ms in
                   ((1, protected, 2500), (2, protected, 1500), (3, overlap, 2500),
                    (4, outside, 2500), (5, stale, 2500), (6, protected, 2500))]

        def wait(condition, timeout, step):
            self.assertFalse(condition())
            del objects[own_zone.guid]
            self.assertTrue(condition())

        play = SimpleNamespace(objs=objects, combat=SimpleNamespace(auras=slots), _wait=wait)
        world = SimpleNamespace(play=play, char_guid=owner, char_name="Rook", pos=(15, 0, 0),
                                party=SimpleNamespace(group={"members": member_rows}),
                                combat_log=SimpleNamespace(events=entries, sequence=6, started=10))
        result = anti_magic_zone._observe(world, lambda: True, own_zone, (0, 0, 0), 11, 1, 3)
        self.assertEqual([row["guid"] for row in result["protected"]], [str(protected)])
        self.assertEqual(result["overlapping_guids"], [str(overlap)])
        self.assertEqual([hit["sequence"] for hit in result["damage"]], [6])
        self.assertEqual(result["observation_end"], "zone_ended")
