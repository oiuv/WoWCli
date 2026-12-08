from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import ByteReader, UF_ITEM_DURABILITY, UF_ITEM_MAX_DURABILITY, UF_PLAYER_INV_SLOTS
from wowcli.gameplay import equipment, inventory


def _world_with_equipment(slots, carried):
    player = SimpleNamespace(u64=lambda offset: slots.get((offset - UF_PLAYER_INV_SLOTS) // 2, 0))
    play = SimpleNamespace(me=lambda: player, inventory=lambda: carried, objs={},
                           carried_slot_range=lambda _: range(6))
    return SimpleNamespace(play=play, send_packet=Mock(),
                           client_catalog=SimpleNamespace(lookup=lambda *_: None))


class EquipmentTests(unittest.TestCase):
    def test_server_rejection_is_matched_to_the_item(self):
        raw = bytes.fromhex("421a00d7410306180d")
        guid = 4611686018462582742
        failure = inventory.decode_failure(ByteReader(raw))
        self.assertEqual(failure, (13, (guid, 0)))
        carried = [(255, 25, guid, 17184, 1)]
        world = _world_with_equipment({}, carried)

        def wait(predicate, timeout):
            world.inventory_failure = (13, (guid + 1, 0))
            self.assertFalse(predicate())
            world.inventory_failure = failure
            self.assertTrue(predicate())

        world.play._wait = wait
        result = equipment.equip_carried(world, UF_PLAYER_INV_SLOTS, carried[0], target=16)
        self.assertEqual((result["status"], result["reason_code"]), ("rejected", 13))
        self.assertEqual(result["inventory_reason"], "two_handed_weapon_equipped")

    def test_snapshot_reads_durability_and_distinguishes_bags(self):
        world = _world_with_equipment({16: 11, 19: 33}, [])
        fields = {UF_ITEM_DURABILITY: 0, UF_ITEM_MAX_DURABILITY: 35}
        world.play.objs = {11: SimpleNamespace(entry=17184, u32=fields.get),
                           33: SimpleNamespace(entry=4238)}
        data = inventory.snapshot(world, UF_PLAYER_INV_SLOTS, (UF_ITEM_DURABILITY, UF_ITEM_MAX_DURABILITY))
        shield, = data["equipped"]
        self.assertEqual((shield["slot_name"], shield["durability"], shield["max_durability"]),
                         ("off-hand", 0, 35))
        self.assertEqual(data["equipped_bags"][0]["slot_name"], "bag1")
        self.assertEqual(data["equipped_bags"][0]["capacity"], 6)

    def test_exact_equip_waits_for_same_item_in_requested_slot(self):
        slots = {16: 12}
        carried = [(255, 25, 11, 17184, 1)]
        world = _world_with_equipment(slots, carried)

        def wait(predicate, timeout):
            carried.clear()
            self.assertFalse(predicate())
            slots[15] = 11
            self.assertFalse(predicate())
            del slots[15]
            slots[16] = 11
            return predicate()

        world.play._wait = wait
        result = equipment.equip_carried(world, UF_PLAYER_INV_SLOTS, carried[0], target=16)
        world.send_packet.assert_called_once_with(0x035D, bytes.fromhex("19 ff ff 10 bc"))
        self.assertEqual(result["status"], "equipped")
        self.assertEqual(result["slot_name"], "off-hand")
        self.assertEqual(result["item"]["guid"], "11")

    def test_unequip_waits_for_item_to_appear_in_inventory(self):
        slots, carried = {16: 11}, []
        world = _world_with_equipment(slots, carried)
        world.play.objs[11] = SimpleNamespace(entry=17184)

        def wait(predicate, timeout):
            self.assertFalse(predicate())
            del slots[16]
            self.assertFalse(predicate())
            carried.append((255, 25, 11, 17184, 1))
            return predicate()

        world.play._wait = wait
        result = equipment.unequip(world, UF_PLAYER_INV_SLOTS, 16, bag=0)
        world.send_packet.assert_called_once_with(0x067C, bytes.fromhex("10 ff 00"))
        self.assertEqual((result["status"], result["destination_bag"], result["destination_slot"]),
                         ("unequipped", 255, 25))
        result = equipment.unequip(world, UF_PLAYER_INV_SLOTS, 16, bag=0)
        self.assertEqual(result["status"], "already_empty")
        world.send_packet.assert_called_once()
