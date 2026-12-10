import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.archaeology_data import inside
from wowcli.cli import BitWriter, ByteReader, WorldClient
from wowcli.gameplay.archaeology import Archaeology, HISTORY, SURVEY_RESULT, active_projects


class ArchaeologyTests(unittest.TestCase):
    def test_native_digsite_boundaries_and_packed_research_projects(self):
        square = [(0, 0), (6, 0), (6, 6), (0, 6)]
        self.assertTrue(inside(square, (2, 2, 0)))
        self.assertFalse(inside(square, (7, 2, 0)))
        fields = {10: 9, 11: (635 << 16) | 91}
        self.assertEqual(active_projects(SimpleNamespace(u32=lambda n: fields.get(n, 0)), 10), [9, 635, 91])

    def test_survey_and_history_are_distinct_server_confirmations(self):
        art = Archaeology()
        world = SimpleNamespace(emit=Mock())
        art.receive(world, SURVEY_RESULT, ByteReader(struct.pack("<III", 6, 2, 1) + b"\x80"))
        self.assertEqual(art.survey, {"finds_total": 6, "finds_completed": 2, "branch_id": 1, "find_dug": True})
        bits = BitWriter()
        bits.bits(1, 20)
        art.receive(world, HISTORY, ByteReader(bits.flush() + struct.pack("<III", 9, 1, 123)))
        self.assertEqual(art.history, [{"project_id": 9, "completed_count": 1, "first_completed_at": 123}])

    def test_research_cast_uses_fragment_and_keystone_counts_in_wire_order(self):
        world = SimpleNamespace(send_packet=Mock(), emit=Mock())
        WorldClient.cast(world, 86857, sequence=7, research=((2, 23, 384), (1, 1, 52843)))
        opcode, payload = world.send_packet.call_args.args
        self.assertEqual(opcode, 0x0206)
        reader = ByteReader(payload)
        self.assertEqual(reader.read_bits(7), 0b0100000)
        self.assertEqual(reader.read_bits(2), 2)
        self.assertEqual(reader.read_bits(2), 0b11)  # No target mask or missile speed.
        self.assertEqual((reader.read_bits(2), reader.read_bits(2)), (2, 1))
        self.assertEqual(reader.read_bits(4), 0b1010)  # Has cast flags.
        self.assertEqual(reader.read_bits(16), 0)  # Neither a target nor an item GUID.
        self.assertEqual(reader.read_bits(5), 8)
        self.assertEqual([reader.read_u32() for _ in range(4)], [23, 384, 1, 52843])
        self.assertEqual((reader.read_u8(), reader.read_u32(), reader.remaining()), (7, 86857, 0))
