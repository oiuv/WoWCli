import unittest
from types import SimpleNamespace

from wowcli.gameplay import mirror_image


class MirrorImageTests(unittest.TestCase):
    def image(self, guid, creator=0, entry=31216, alive=True):
        return SimpleNamespace(guid=guid, entry=entry, kind="unit", alive=lambda: alive,
                               u64=lambda field: creator if field == 2 else 0)

    def test_only_living_owned_images_are_selected(self):
        units = [self.image(10, creator=7), self.image(11, creator=9), self.image(12),
                 self.image(13, creator=7, alive=False), self.image(14, creator=7, entry=58433),
                 self.image(15)]
        log = SimpleNamespace(summons={12: (7, 58832), 15: (7, 110684)})
        world = SimpleNamespace(char_guid=7, play=SimpleNamespace(objs={unit.guid: unit for unit in units}),
                                combat_log=log)
        result = list(mirror_image._visible_images(world, (1, 2)))
        self.assertEqual([unit.guid for unit in result], [10, 12])

    def test_equipped_glyph_is_visible_through_the_active_socket_layout(self):
        groups = [SimpleNamespace(glyph_ids=(699,)), SimpleNamespace(glyph_ids=(0,))]
        layout = SimpleNamespace(groups=groups, active_group=0)
        world = SimpleNamespace(play=SimpleNamespace(talent_layout=layout))
        self.assertTrue(mirror_image._glyph_equipped(world))
        layout.active_group = 1
        self.assertFalse(mirror_image._glyph_equipped(world))

    def test_observation_requires_a_matching_cast_from_an_owned_image_in_this_map(self):
        units = [self.image(10, creator=7, entry=47244), self.image(11, creator=9, entry=47244),
                 self.image(12, creator=7)]
        world = SimpleNamespace(char_guid=7, map_id=0, play=SimpleNamespace(objs={u.guid: u for u in units}),
                                combat_log=SimpleNamespace(summons={}))
        casts = mirror_image.MirrorImageCasts()
        for guid, spell in [(10, 59638), (11, 88082), (10, 88082), (12, 59638)]:
            cast = {"caster_guid": str(guid), "spell_id": spell, "target_guid": "113",
                    "server_time_ms": 90, "hits": ["113"], "misses": []}
            casts.observe(world, cast, (1, 2))
        self.assertEqual([row["caster_guid"] for row in casts.recent(0)], ["10", "12"])
        self.assertEqual([row["caster_guid"] for row in casts.recent(0, since=1)], ["12"])
        self.assertEqual(casts.recent(1), [])
