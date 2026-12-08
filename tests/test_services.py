import struct
import unittest

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import services


class NpcServiceTests(unittest.TestCase):
    def test_trainer_cost_requirements_and_state(self):
        bits = BitWriter()
        bits.bits(0, 2)
        bits.bits(1, 19)
        bits.bits(4, 11)
        bits.bits(0, 6)
        payload = struct.pack("<B7IB", 10, 123, 7, 8, 0, 0, 33, 75, 1)
        result = services.decode_trainer(ByteReader(bits.flush() + payload + b"Test" + struct.pack("<II", 99, 2)))
        self.assertEqual((result["entry"], result["title"], result["trainer_type"]), (99, "Test", 2))
        self.assertEqual(result["spells"][0], {
            "spell_id": 7, "cost_copper": 123, "required_level": 10, "required_spells": [8],
            "required_skill": 33, "required_rank": 75, "state": 1,
        })
