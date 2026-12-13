from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import (BitWriter, ByteReader, TrackedObject, UF_ENTRY, UF_ITEM_DURABILITY,
                        UF_ITEM_MAX_DURABILITY, UF_PLAYER_INV_SLOTS)
from wowcli.gameplay import equipment, inventory


def _world_with_equipment(slots, carried):
    player = SimpleNamespace(u64=lambda offset: slots.get((offset - UF_PLAYER_INV_SLOTS) // 2, 0))
    play = SimpleNamespace(me=lambda: player, inventory=lambda: carried, objs={},
                           carried_slot_range=lambda _: range(6))
    return SimpleNamespace(play=play, send_packet=Mock(),
                           client_catalog=SimpleNamespace(lookup=lambda *_: None))


def _bag(guid, entry):
    bag = TrackedObject(guid, 2)
    bag.fields[UF_ENTRY] = entry
    return bag


class EquipmentTests(unittest.TestCase):
    def test_instance_equip_confirms_the_exact_copy_even_if_it_moved(self):
        guid = 0x0807060504030201
        slots, carried = {}, [(255, 25, guid, 4998, 1), (255, 26, 111, 4998, 1)]
        world = _world_with_equipment(slots, carried)
        world.play.objs[guid] = SimpleNamespace(entry=4998)

        def wait(predicate, timeout):
            carried.reverse()
            slots[10] = 111
            self.assertFalse(predicate())
            slots[10] = guid
            self.assertTrue(predicate())

        world.play._wait = wait
        result = equipment.equip_instance(world, BitWriter, UF_PLAYER_INV_SLOTS, hex(guid), 10)
        world.send_packet.assert_called_once_with(0x036F, bytes.fromhex("0a e7 c0 06 05 03 09 02 00 04 07"))
        self.assertEqual(result["status"], "equipped")
        self.assertEqual(result["item"]["guid"], str(guid))
        self.assertEqual(result["slot_name"], "finger1")

    def test_worn_slots_can_be_swapped_by_name_and_repeating_the_guid_is_a_noop(self):
        slots = {10: 23, 11: 45, 19: 65}
        world = _world_with_equipment(slots, [])
        world.play.objs = {guid: SimpleNamespace(entry=4998, typeid=1) for guid in slots.values()}

        def wait(predicate, timeout):
            slots[10], slots[11] = slots[11], slots[10]
            self.assertTrue(predicate())

        world.play._wait = wait
        result = equipment.equip_instance(world, BitWriter, UF_PLAYER_INV_SLOTS, "finger1", 11)
        self.assertEqual((result["status"], result["slot_name"]), ("equipped", "finger2"))
        again = equipment.equip_instance(world, BitWriter, UF_PLAYER_INV_SLOTS, "23", 11)
        self.assertEqual(again["status"], "already_equipped")
        self.assertFalse(again["request_sent"])
        for item, target in (("65", 11), ("23", 19), ("8888", 11)):
            with self.assertRaises(ValueError):
                equipment.equip_instance(world, BitWriter, UF_PLAYER_INV_SLOTS, item, target)
        world.send_packet.assert_called_once_with(0x036F, bytes.fromhex("0b 20 00 16"))

    def test_bag_guid_resolves_the_live_position_and_confirms_the_selected_copy(self):
        slots = {}
        world = _world_with_equipment(slots, [(255, 24, 11, 4496, 1), (20, 2, 12, 4496, 1)])
        world.play.objs[12] = _bag(12, 4496)

        def wait(predicate, timeout):
            slots[19] = 11
            self.assertFalse(predicate())
            slots[19] = 12
            self.assertTrue(predicate())

        world.play._wait = wait
        result = equipment.equip_instance(world, BitWriter, UF_PLAYER_INV_SLOTS, "0xc", 19)
        self.assertEqual((result["status"], result["item"]["guid"], result["slot_name"]), ("equipped", "12", "bag1"))
        self.assertTrue(result["request_sent"])
        again = equipment.equip_instance(world, BitWriter, UF_PLAYER_INV_SLOTS, "12", 19)
        self.assertFalse(again["request_sent"])
        world.send_packet.assert_called_once_with(inventory.SWAP_ITEM, inventory.swap_packet((20, 2), (255, 19)))

    def test_equipped_bags_can_swap_but_a_bag_inside_its_destination_must_move_first(self):
        slots = {19: 65, 20: 66}
        world = _world_with_equipment(slots, [(19, 4, 67, 4500, 1)])
        world.play.objs = {guid: _bag(guid, 4500) for guid in (65, 66, 67)}
        with self.assertRaisesRegex(ValueError, "destination bag"):
            equipment.equip_instance(world, BitWriter, UF_PLAYER_INV_SLOTS, "67", 19)
        world.send_packet.assert_not_called()

        def wait(predicate, timeout):
            slots[19], slots[20] = slots[20], slots[19]
            self.assertTrue(predicate())

        world.play._wait = wait
        result = equipment.equip_instance(world, BitWriter, UF_PLAYER_INV_SLOTS, "bag1", 20)
        self.assertEqual((result["slot_name"], result["item"]["guid"]), ("bag2", "65"))
        world.send_packet.assert_called_once_with(inventory.SWAP_ITEM, inventory.swap_packet((255, 19), (255, 20)))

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
