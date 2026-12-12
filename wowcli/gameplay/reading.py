"""Read held books and follow the realm's linked page replies for build 18414."""

import struct

from wowcli.gameplay import inventory
from wowcli.session import emit_data


READ_ITEM, READ_OK, READ_FAILED = 0x0D00, 0x0305, 0x0E8B
PAGE_QUERY, PAGE_REPLY = 0x1022, 0x081E
REPLIES = {READ_OK, READ_FAILED, PAGE_REPLY}


def page_request(encode, page, guid):
    return struct.pack("<I", page) + encode(guid, (2, 1, 3, 7, 6, 4, 0, 5), (0, 6, 3, 5, 1, 7, 4, 2))


def decode_page(reader):
    if not reader.read_bit():
        if reader.read_u32() or reader.remaining():
            raise ValueError("unexpected missing page response")
        return None
    length = reader.read_bits(12)
    if reader.remaining() != length + 12:
        raise ValueError("invalid page length")
    following, page = reader.read_u32(), reader.read_u32()
    text = reader.read_string(length).decode("utf-8", errors="replace")
    if not page or reader.read_u32() != page:
        raise ValueError("mismatched page identifiers")
    return {"id": page, "next": following, "text": text}


class Reading:
    def __init__(self):
        self.pending = None
        self.permission = None
        self.expected = None
        self.pages = []
        self.seen = set()
        self.error = None

    def receive(self, op, reader):
        if op in (READ_OK, READ_FAILED):
            if reader.remaining() != 8:
                raise ValueError("invalid read-item reply")
            if reader.read_u64() == self.pending:
                self.permission = op == READ_OK
        elif op == PAGE_REPLY and self.expected:
            page = decode_page(reader)
            if page is None:
                self.error = "missing_page"
            elif page["id"] == self.expected:
                self.pages.append(page)
                self.seen.add(page["id"])
                self.expected = page["next"]
                if self.expected in self.seen:
                    self.error = "repeated_page"

    def read_pages(self, world, encode, first_page, guid):
        # One request streams the entire chain. Only accept the next expected ID.
        self.expected, self.pages, self.seen, self.error = first_page, [], set(), None
        try:
            world.send_packet(PAGE_QUERY, page_request(encode, first_page, guid))
            world.play._wait(lambda: self.error or not self.expected, 5.0)
            if self.error or self.expected:
                return {"status": self.error or "unconfirmed", "pages": self.pages, "pending_page": self.expected}
            return {"status": "read", "pages": self.pages}
        finally:
            self.expected = None

    def read_item(self, world, writer, encode, args):
        play = world.play
        item = inventory.find_carried(play, args, allow_entry=True)
        bag, slot, guid, entry, _ = item
        world.item_templates.fetch(world, writer, [(guid, entry)])
        template = world.item_templates.records[entry]
        result = {"entry": entry, "guid": str(guid), "name": template.name, "bag": bag, "slot": slot, "pages": []}
        if not template.first_page:
            return dict(result, status="not_readable")
        if item not in play.inventory():
            return dict(result, status="inventory_changed")
        self.pending, self.permission = guid, None
        try:
            world.send_packet(READ_ITEM, bytes((bag, slot)))
            play._wait(lambda: self.permission is not None, 5.0)
            if self.permission is None:
                return dict(result, status="unconfirmed")
            if not self.permission:
                return dict(result, status="rejected")
            return dict(result, **self.read_pages(world, encode, template.first_page, guid))
        finally:
            self.pending = None

    def execute(self, world, writer, encode, args):
        if len(args) not in (1, 2):
            raise ValueError("usage: item-read ENTRY|ITEM_GUID or item-read BAG SLOT")
        emit_data(world, "item_read", self.read_item(world, writer, encode, args))
