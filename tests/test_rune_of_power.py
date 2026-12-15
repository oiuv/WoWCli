import unittest
from types import SimpleNamespace

from wowcli.gameplay import rune_of_power, spell_areas
from wowcli.packet import BitWriter, ByteReader


def despawn_packet(guid):
    value = guid.to_bytes(8, "little")
    mask = BitWriter()
    for index in (0, 2, 4, 1, 7, 3, 6, 5):
        mask.bit(bool(value[index]))
    order = (0, 2, 4, 5, 7, 3, 1, 6)
    return mask.flush() + bytes(value[i] ^ 1 for i in order if value[i])


class RuneOfPowerTests(unittest.TestCase):
    def test_despawn_only_marks_previous_runes_for_the_active_cast(self):
        owned = 0x0F1B013000000002
        other = 0x0F1B013000000009
        watcher = rune_of_power.RuneOfPower()
        self.assertEqual(spell_areas.decode_despawn(ByteReader(despawn_packet(owned))), owned)
        watcher.pending_despawns = {owned: False}
        watcher.receive_despawn(ByteReader(despawn_packet(other)))
        self.assertEqual(watcher.pending_despawns, {owned: False})
        watcher.receive_despawn(ByteReader(despawn_packet(owned)))
        self.assertEqual(watcher.pending_despawns, {owned: True})

    def test_visible_runes_are_filtered_by_spell_and_owner(self):
        def area(guid, owner, spell):
            fields = {spell_areas.SPELL_ID: spell, spell_areas.DURATION: 60000}
            return SimpleNamespace(guid=guid, entry=304, kind="area-trigger",
                                   u32=fields.__getitem__, u64=lambda _: owner,
                                   position=lambda: (3., 4., 2.))

        units = [area(1, 5, 116011), area(2, 6, 116011), area(3, 5, 51052)]
        world = SimpleNamespace(char_guid=5, pos=(0., 0., 0.),
                                play=SimpleNamespace(objs={unit.guid: unit for unit in units}))
        runes = rune_of_power._runes(world)
        self.assertEqual(list(runes), [1])
        self.assertEqual(runes[1]["horizontal_distance_yards"], 5.)
