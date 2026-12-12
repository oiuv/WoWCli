import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call

from wowcli import cli
from wowcli.gameplay import quests, reading


GUID = 0xF1100020B0010007


class ObjectReadTests(unittest.TestCase):
    def setUp(self):
        self.target = SimpleNamespace(guid=GUID, entry=42, go_flags=0, kind="go", position=lambda: (0, 0, 5))
        self.info = {"type": 9, "found": True, "first_page": 234, "name": "Sign"}
        self.play = SimpleNamespace(objs={GUID: self.target}, nearest=Mock(return_value=self.target),
                                    me=lambda: object(), is_dead=lambda: False, walk_to=Mock(return_value="ok"),
                                    _wait=lambda check, timeout: check())
        self.reader = reading.Reading()
        self.reader.read_pages = Mock(return_value={"status": "read", "pages": [{"id": 234}]})
        self.world = SimpleNamespace(play=self.play, reading=self.reader, emit=Mock(), gameobject_use=Mock(),
                                     quest_discovery=SimpleNamespace(game_object=Mock(return_value=self.info)))

    def read(self, target=42):
        cli.run_verb(self.world, None, "object-read " + str(target), strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("object_read",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def notify(self, guid):
        payload = cli.packed_guid(guid, (0, 3, 2, 6, 5, 1, 7, 4), (6, 2, 7, 0, 5, 3, 1, 4))
        self.reader.receive(reading.OBJECT_PAGE, cli.ByteReader(payload))

    def test_template_type_selects_the_correct_page_without_losing_the_lock(self):
        def decode(kind):
            fields = [111] + [0] * 6 + [222] + [0] * 24
            payload = struct.pack("<II", kind, 7) + bytes(7) + struct.pack("<32I", *fields) + struct.pack("<fBI", 1, 0, 0)
            return quests.decode_game_object(cli.ByteReader(b"\x80" + struct.pack("<II", 99, len(payload)) + payload))
        self.assertEqual(decode(9)["first_page"], 111)
        self.assertEqual((decode(10)["first_page"], decode(10)["lock_id"]), (222, 111))
        self.assertNotIn("first_page", decode(3))

    def test_plain_text_walks_and_reports_use_without_activating_a_script(self):
        self.assertEqual(self.read()["status"], "read")
        self.play.walk_to.assert_called_once()
        self.world.gameobject_use.assert_called_once_with(GUID, report=True)
        self.reader.read_pages.assert_called_once_with(self.world, cli.packed_guid, 234, GUID)

    def test_interactive_book_waits_for_the_correct_instance(self):
        self.info["type"] = 10
        self.world.gameobject_use.side_effect = lambda guid, report=False: self.notify(guid + 1)
        self.assertEqual(self.read(GUID)["status"], "unconfirmed")
        self.reader.read_pages.assert_not_called()
        self.assertIsNone(self.reader.pending)
        self.world.gameobject_use.reset_mock()
        self.world.gameobject_use.side_effect = lambda guid, report=False: self.notify(guid) if not report else None
        self.assertEqual(self.read(hex(GUID))["status"], "read")
        self.assertEqual(self.world.gameobject_use.call_args_list, [call(GUID), call(GUID, report=True)])

    def test_inactive_unreadable_and_disappearing_objects_do_not_get_used(self):
        self.target.go_flags = 0x10
        self.assertEqual(self.read()["status"], "unavailable")
        self.target.go_flags = 0
        self.info["first_page"] = None
        self.assertEqual(self.read()["status"], "not_readable")
        self.play.walk_to.assert_not_called()
        self.info["first_page"] = 234
        self.play.walk_to.side_effect = lambda *a, **kw: self.play.objs.clear() or "ok"
        self.assertEqual(self.read()["status"], "unavailable")
        self.world.gameobject_use.assert_not_called()
        self.reader.read_pages.assert_not_called()

    def test_unreachable_or_wrong_target_never_queries_a_page(self):
        self.play.walk_to.return_value = "stuck"
        self.assertEqual(self.read()["status"], "unreachable")
        self.target.kind = "unit"
        with self.assertRaisesRegex(ValueError, "no visible object"):
            self.read(GUID)
        self.reader.read_pages.assert_not_called()
