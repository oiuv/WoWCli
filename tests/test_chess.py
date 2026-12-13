import struct
from types import SimpleNamespace
import unittest

from wowcli.cli import BitWriter, ByteReader, guid_byte_seq
from wowcli.gameplay import chess, controlled_cast


class ChessTest(unittest.TestCase):
    def test_native_board_labels_resolve_both_kings_and_the_target_square(self):
        spawns = (
            (17208, (-11089.7, -1887.13, 220.75)),
            (17305, (-11094.0, -1890.54, 220.75)),
            (17305, (-11085.4, -1883.67, 220.75)),
            (17208, (-11063.7, -1866.28, 220.75)),
        )
        play = SimpleNamespace(objs={
            guid: SimpleNamespace(kind="unit", entry=entry, position=lambda point=point: point)
            for guid, (entry, point) in enumerate(spawns)
        })
        board = chess.Board(play)
        self.assertEqual(set(board.cells), {"E1", "E2", "E3", "E8"})
        self.assertEqual(board.cells["E3"], spawns[2][1])

    def test_ground_move_sends_destination_and_sequence_in_native_order(self):
        caster = 0xF130433B00000015
        spell = 37146
        x, y, z = (-11085.4, -1883.67, 220.75)
        payload = controlled_cast.pet_cast(BitWriter, guid_byte_seq, caster, spell, 9, destination=(x, y, z))
        self.assertTrue(payload[0] & 0x80)
        self.assertEqual(payload[-17:], struct.pack("<fffBI", z, y, x, 9, spell))
        self.assertFalse(controlled_cast.pet_cast(BitWriter, guid_byte_seq, caster, spell, 9)[0] & 0x80)

    def test_settlement_requires_a_complete_packet_from_medivh_in_karazhan(self):
        events = []
        world = SimpleNamespace(map_id=0, emit=lambda kind, **fields: events.append(kind))
        progress = chess.Progress()
        medivh = bytes.fromhex("b1f040223100")

        def packet(sound, source):
            return bytes([0x3F]) + struct.pack("<I", sound) + source

        progress.receive_sound(world, ByteReader(packet(10355, medivh)))
        self.assertIsNone(progress.last_result)
        world.map_id = chess.MAP_ID
        progress.receive_sound(world, ByteReader(packet(10355, medivh[:-1])))
        progress.receive_sound(world, ByteReader(packet(10355, bytes.fromhex("b0") + medivh[1:])))
        self.assertIsNone(progress.last_result)
        progress.receive_sound(world, ByteReader(packet(10355, medivh)))
        self.assertEqual(progress.last_result["result"], "won")
        progress.receive_sound(world, ByteReader(packet(10356, medivh)))
        self.assertEqual(progress.last_result["result"], "lost")
        self.assertEqual(events, ["chess_settlement", "chess_settlement"])
        progress.reset()
        self.assertIsNone(progress.last_result)
