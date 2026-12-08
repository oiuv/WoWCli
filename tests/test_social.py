import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import ByteReader
from wowcli.gameplay import social


class SocialTests(unittest.TestCase):
    def test_list_keeps_shared_contact_flags_and_online_fields(self):
        roster = (struct.pack("<IIQIII", 7, 2, 31, 0, 0, 3)
                  + "一起组队".encode("utf-8") + bytes(1)
                  + struct.pack("<BIII", 2, 12, 20, 1)
                  + struct.pack("<QIII", 45, 0, 0, 2) + bytes(1))
        mask, rows = social.decode_contacts(ByteReader(roster))
        self.assertEqual(mask, 7)
        self.assertEqual(rows[31], {"guid": "31", "friend": True, "ignored": True, "muted": False,
                                    "note": "一起组队", "online": True, "presence_flags": 2,
                                    "area_id": 12, "level": 20, "class_id": 1})
        self.assertNotIn("online", rows[45])
        self.assertEqual(rows[45]["ignored"], True)

    def test_presence_packet_does_not_finish_pending_remove(self):
        session = social.Contacts()
        world = SimpleNamespace(emit=Mock())
        session.pending = {5}, 31
        session.names[31] = "Aldric"
        session.receive(world, social.FRIEND_STATUS,
                        ByteReader(struct.pack("<BQ", social.OFFLINE, 31)))
        self.assertIsNone(session.reply)
        args, fields = world.emit.call_args
        self.assertEqual(args, ("contact_presence",))
        self.assertEqual(json.loads(fields["data"])["name"], "Aldric")
        session.receive(world, social.FRIEND_STATUS, ByteReader(struct.pack("<BQ", 5, 45)))
        self.assertIsNone(session.reply)
        session.receive(world, social.FRIEND_STATUS, ByteReader(struct.pack("<BQ", 5, 31)))
        self.assertEqual(session.reply, {"code": 5, "guid": "31"})

    def test_adding_existing_friend_preserves_current_note(self):
        session = social.Contacts()
        world = SimpleNamespace(send_packet=Mock())
        session.names[31] = "Aldric"
        session.rows[31] = {"friend": True, "note": "Existing note"}
        result = session.add(world, "aldric", "friend", social.ADD_FRIEND)
        self.assertEqual(result["status"], "already_listed")
        self.assertEqual(result["contact"]["note"], "Existing note")
        world.send_packet.assert_not_called()
