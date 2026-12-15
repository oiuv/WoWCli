import unittest
from types import SimpleNamespace

from wowcli.gameplay import ground_protection, spell_areas

AMZ = ground_protection.SPELLS["anti-magic-zone"]


def player(guid, x):
    return SimpleNamespace(guid=guid, kind="player", combat_reach=1, health=100, max_health=100,
                           alive=lambda: True, position=lambda: (x, 0, 0))


def area(guid, owner, x):
    fields = {spell_areas.SPELL_ID: AMZ.spell_id, spell_areas.DURATION: 3000}
    return SimpleNamespace(guid=guid, kind="area-trigger", entry=AMZ.entry,
                           position=lambda: (x, 0, 0), u32=fields.__getitem__, u64=lambda field: owner)


class AntiMagicZoneTests(unittest.TestCase):
    def test_observation_requires_new_spatially_unambiguous_recipient_aura(self):
        owner, protected, overlap, outside, stale = 1, 2, 3, 4, 5
        own_zone, other_zone = area(91, owner, 0), area(92, 10, 10)
        units = {guid: player(guid, x) for guid, x in
                 ((owner, 15), (protected, 1), (overlap, 6), (outside, 18), (stale, -3))}
        member_rows = [{"guid": str(guid), "name": str(guid), "online": True} for guid in units]
        slots = {
            guid: {1: (stamp, {"spell_id": AMZ.protection, "caster_guid": str(guid),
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
        result = ground_protection._observe(world, AMZ, lambda: True, own_zone, (0, 0, 0), 11, 1, 3)
        self.assertEqual([row["guid"] for row in result["protected"]], [str(protected)])
        self.assertEqual(result["overlapping_guids"], [str(overlap)])
        self.assertEqual([hit["sequence"] for hit in result["damage"]], [6])
        self.assertEqual(result["observation_end"], "zone_ended")


    def test_barrier_observes_an_outside_group_recipient_within_the_height_limit(self):
        spell = ground_protection.SPELLS["power-word-barrier"]
        owner, outsider, above = 1, 2, 3
        zone = area(90, owner, 0)
        zone.entry = spell.entry
        zone.u32 = {spell_areas.SPELL_ID: spell.spell_id, spell_areas.DURATION: 10000}.__getitem__
        units = {}
        for guid, height in ((owner, 0), (outsider, 9), (above, 11)):
            unit = player(guid, 5)
            unit.position = lambda z=height: (5, 0, z)
            unit.entry = 0
            units[guid] = unit
        slots = {guid: {1: (12, {"spell_id": spell.protection, "caster_guid": str(guid),
                                "remaining_ms": None})} for guid in (outsider, above)}
        play = SimpleNamespace(objs={**units, zone.guid: zone}, combat=SimpleNamespace(auras=slots),
                               _wait=lambda cond, timeout, step: cond())
        world = SimpleNamespace(play=play, char_guid=owner, char_name="Rook", pos=(20, 0, 0),
                                party=SimpleNamespace(group=None), social=SimpleNamespace(names={}),
                                combat_log=SimpleNamespace(events=[], sequence=0, started=10))
        result = ground_protection._observe(world, spell, lambda: True, zone, (0, 0, 0), 11, 0, 1)
        self.assertEqual([row["guid"] for row in result["protected"]], [str(outsider)])
        self.assertFalse(result["protected"][0]["group_member"])
