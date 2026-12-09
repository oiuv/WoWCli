import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import ByteReader, run_verb
from wowcli.gameplay import instance_lockouts


# Two ten-bit headers after the twenty-bit count, followed by the aligned rows.
# Row GUID 0x0807060504030201 has every byte present. Row GUID 0x34 is sparse.
LOCKOUT_REPLY = (
    bytes.fromhex("00 00 2E FC 60 09 06 04 02 00")
    + struct.pack("<iI", 7200, 0x12)
    + bytes.fromhex("03") + struct.pack("<II", 1008, 5) + bytes.fromhex("05 07")
    + bytes.fromhex("35") + struct.pack("<iIII", -12, 0, 33, 2)
)


class InstanceLockoutTests(unittest.TestCase):
    def test_decode_packed_guid_and_flags(self):
        raid, dungeon = instance_lockouts.decode_reply(ByteReader(LOCKOUT_REPLY))
        self.assertEqual(raid, {"instance_guid": str(0x0807060504030201), "map_id": 1008, "difficulty_id": 5,
                                "reset_seconds": 7200, "encounter_mask": 0x12, "extended": False, "expired": False})
        self.assertEqual(dungeon, {"instance_guid": str(0x34), "map_id": 33, "difficulty_id": 2,
                                    "reset_seconds": 0, "encounter_mask": 0, "extended": True, "expired": True})
        with self.assertRaises(ValueError):
            instance_lockouts.decode_reply(ByteReader(LOCKOUT_REPLY + b"\0"))

    def test_command_distinguishes_filtered_empty_reply_and_timeout(self):
        tracker = instance_lockouts.InstanceLockouts()
        catalog = SimpleNamespace(lookup=Mock(side_effect=FileNotFoundError))
        world = SimpleNamespace(instance_lockouts=tracker, client_catalog=catalog, send_packet=Mock(), emit=Mock())

        def query(command, reply=None):
            def wait(predicate, timeout):
                self.assertFalse(predicate())
                if reply is not None:
                    tracker.receive(ByteReader(reply))
                return predicate()

            world.play = SimpleNamespace(_wait=wait)
            run_verb(world, None, command, strict=True)
            world.send_packet.assert_called_with(instance_lockouts.REQUEST, b"")
            event = world.emit.call_args
            self.assertEqual(event.args[0], "instance_lockouts")
            return json.loads(event.kwargs["data"])

        filtered = query("instance-lockouts 33", LOCKOUT_REPLY)
        self.assertEqual((filtered["status"], filtered["map_id"]), ("confirmed", 33))
        row, = filtered["lockouts"]
        self.assertEqual(row["map_id"], 33)
        self.assertIsNone(row["map_name"])
        self.assertEqual(query("instance-lockouts"), {"status": "unconfirmed", "map_id": None, "lockouts": None})
        self.assertEqual(query("instance-lockouts", bytes(3)), {"status": "confirmed", "map_id": None, "lockouts": []})
