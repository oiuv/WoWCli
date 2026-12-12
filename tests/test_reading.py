import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import inventory, item_templates, reading


GUID = 0x4000000000000061


def page(number, following, text):
    raw = text.encode("utf-8")
    bits = cli.BitWriter()
    bits.bit(1)
    bits.bits(len(raw), 12)
    body = bits.flush() + struct.pack("<II", following, number) + raw + struct.pack("<I", number)
    return cli.ByteReader(body)


class ReadingTests(unittest.TestCase):
    def setUp(self):
        self.reading = reading.Reading()
        self.bag = [(255, 23, GUID, 889, 1)]
        self.play = SimpleNamespace(inventory=lambda: self.bag, _wait=lambda check, timeout: check())
        self.templates = item_templates.ItemTemplates()
        self.templates.fetch = Mock()
        self.templates.records[889] = item_templates.ItemTemplate("Letter", (0, 0, 0), 0, 0, first_page=16)
        self.world = SimpleNamespace(play=self.play, emit=Mock(), item_templates=self.templates,
                                     reading=self.reading, send_packet=Mock())

    def test_saved_letters_use_the_exact_guid_instead_of_a_page_template(self):
        self.bag[0] = (255, 23, GUID, 8383, 1)
        self.templates.records[8383] = item_templates.ItemTemplate("Plain Letter", (0, 0, 0), 0, 0, first_page=0)

        def respond(op, body):
            self.assertEqual((op, body), (0x0123, struct.pack("<Q", GUID)))
            for guid in (GUID, GUID + 1):
                packet = struct.pack("<BQ", 0, guid) + ("信件" if guid == GUID else "other").encode() + b"\0"
                self.reading.receive(0x1134, cli.ByteReader(packet))

        self.world.send_packet.side_effect = respond
        result = self.read(str(GUID))
        self.assertEqual(result["status"], "read")
        self.assertEqual(result["pages"][0]["text"], "信件")
        self.world.send_packet.side_effect = lambda *_: self.reading.receive(0x1134, cli.ByteReader(b"\x01"))
        self.assertEqual(self.read("255 23")["status"], "rejected")
        self.world.send_packet.side_effect = None
        self.assertEqual(self.read("8383")["status"], "unconfirmed")

    def read(self, target="889"):
        cli.run_verb(self.world, None, "item-read " + target, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("item_read",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def permit(self, guid=GUID, op=reading.READ_OK):
        self.reading.receive(op, cli.ByteReader(struct.pack("<Q", guid)))

    def test_request_follows_permission_and_receives_multiple_pages_in_one_query(self):
        def reply(op, body):
            if op == reading.READ_ITEM:
                self.assertEqual(body, b"\xff\x17")
                self.permit()
            else:
                self.assertEqual(op, reading.PAGE_QUERY)
                self.assertEqual(body, bytes.fromhex("10000000126041"))
                self.reading.receive(reading.PAGE_REPLY, page(99, 0, "other"))
                self.reading.receive(reading.PAGE_REPLY, page(16, 17, "第一行\n$N"))
                self.reading.receive(reading.PAGE_REPLY, page(17, 0, "end"))
        self.world.send_packet.side_effect = reply
        for arg in ("889", "255 23", str(GUID), hex(GUID)):
            result = self.read(arg)
            self.assertEqual(result["status"], "read")
            self.assertEqual([r["text"] for r in result["pages"]], ["第一行\n$N", "end"])
        self.assertEqual(self.world.send_packet.call_count, 8)

    def test_partial_reply_does_not_reuse_a_page_from_an_earlier_request(self):
        self.reading.receive(reading.PAGE_REPLY, page(17, 0, "earlier"))

        def reply(op, body):
            if op == reading.READ_ITEM:
                self.permit()
            else:
                self.reading.receive(reading.PAGE_REPLY, page(16, 17, "first"))
        self.world.send_packet.side_effect = reply
        result = self.read()
        self.assertEqual((result["status"], result["pending_page"]), ("unconfirmed", 17))
        self.assertEqual(len(result["pages"]), 1)

    def test_missing_or_cyclic_chains_do_not_claim_completion(self):
        for response, status in [(page(16, 16, "loop"), "repeated_page"), (cli.ByteReader(bytes(5)), "missing_page")]:
            self.world.send_packet.side_effect = lambda op, data: self.reading.receive(reading.PAGE_REPLY, response)
            self.assertEqual(self.reading.read_pages(self.world, cli.packed_guid, 16, GUID)["status"], status)

    def test_permission_must_match_the_selected_item_and_allow_reading(self):
        self.world.send_packet.side_effect = lambda op, body: self.permit(GUID + 1)
        self.assertEqual(self.read()["status"], "unconfirmed")
        self.world.send_packet.side_effect = lambda op, body: self.permit(op=reading.READ_FAILED)
        self.assertEqual(self.read()["status"], "rejected")
        self.assertEqual(self.world.send_packet.call_count, 2)

    def test_refuses_ambiguous_entries_missing_items_and_changed_slots(self):
        self.bag.append((255, 24, GUID + 1, 889, 1))
        with self.assertRaisesRegex(ValueError, "multiple copies"):
            self.read()
        with self.assertRaisesRegex(ValueError, "no matching"):
            inventory.find_carried(self.play, ["255", "25"])
        self.templates.fetch.side_effect = lambda *a: self.bag.pop(0)
        self.assertEqual(self.read("255 23")["status"], "inventory_changed")
        self.world.send_packet.assert_not_called()

    def test_sparse_layout_and_malformed_page_ids(self):
        body = struct.pack("<I", 889) + bytes(99 * 4 + 10) + struct.pack("<4I", 16, 0, 0, 34) + bytes(25 * 4)
        header = struct.pack("<4I", 889, 0, item_templates.ITEM_SPARSE_HASH, len(body))
        _, template = item_templates.decode_template(cli.ByteReader(header + body))
        self.assertEqual((template.first_page, template.start_quest), (16, 34))
        duplicate = page(16, 0, "entry")
        with self.assertRaisesRegex(ValueError, "identifiers"):
            reading.decode_page(cli.ByteReader(duplicate.data[:-4] + bytes(4)))
        with self.assertRaisesRegex(ValueError, "length"):
            reading.decode_page(cli.ByteReader(duplicate.data[:-1]))
