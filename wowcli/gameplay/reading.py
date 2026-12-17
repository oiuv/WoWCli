"""Read books and world objects and follow the realm's linked page replies for build 18414."""

import struct

from wowcli.gameplay import inventory
from wowcli.packet import PacketGuid
from wowcli.gameplay.story_journal import emit_story


LETTER_ENTRY = 8383
TEXT_QUERY, TEXT_RESULT = 0x0123, 0x1134
READ_ITEM, READ_OK, READ_FAILED = 0x0D00, 0x0305, 0x0E8B
PAGE_QUERY, PAGE_REPLY = 0x1022, 0x081E
OBJECT_PAGE = 0x14AF
UNAVAILABLE = 0x01 | 0x02 | 0x10  # In use, locked or not selectable.
REPLIES = {TEXT_RESULT, READ_OK, READ_FAILED, PAGE_REPLY, OBJECT_PAGE}


def page_request(encode, page, guid):
    return struct.pack("<I", page) + encode(guid, (2, 1, 3, 7, 6, 4, 0, 5), (0, 6, 3, 5, 1, 7, 4, 2))


def decode_text(reader):
    status = reader.read_u8()
    if status == 1 and not reader.remaining():
        return None, None
    if status:
        raise ValueError("invalid item text result")
    guid = reader.read_u64()
    text = reader.read_cstr().decode("utf-8", errors="replace")
    if reader.remaining():
        raise ValueError("unexpected item text trailer")
    return guid, text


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
        self.letter_guid = self.letter = None
        self.permission = None
        self.expected = None
        self.pages = []
        self.seen = set()
        self.error = None

    def receive(self, op, reader):
        if op == TEXT_RESULT and self.letter_guid is not None:
            guid, text = decode_text(reader)
            if guid is None:
                self.letter = False
            elif guid == self.letter_guid:
                self.letter = text
        elif op in (READ_OK, READ_FAILED):
            if reader.remaining() != 8:
                raise ValueError("invalid read-item reply")
            if reader.read_u64() == self.pending:
                self.permission = op == READ_OK
        elif op == OBJECT_PAGE:
            guid = PacketGuid()
            guid.masks(reader, (0, 3, 2, 6, 5, 1, 7, 4))
            guid.seqs(reader, (6, 2, 7, 0, 5, 3, 1, 4))
            if reader.remaining():
                raise ValueError("unexpected object page payload")
            if guid.value() == self.pending:
                self.permission = True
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

    def _letter(self, world, guid, result):
        self.letter_guid, self.letter = guid, None
        try:
            world.send_packet(TEXT_QUERY, struct.pack("<Q", guid))
            if not world.play._wait(lambda: self.letter is not None, 5.0):
                return dict(result, status="unconfirmed")
            if self.letter is False:
                return dict(result, status="rejected")
            return dict(result, status="read", pages=[{"id": None, "next": 0, "text": self.letter}])
        finally:
            self.letter_guid = self.letter = None

    def read_item(self, world, writer, encode, args):
        play = world.play
        item = inventory.find_carried(play, args, allow_entry=True)
        bag, slot, guid, entry, _ = item
        world.item_templates.fetch(world, writer, [(guid, entry)])
        template = world.item_templates.records[entry]
        result = {"entry": entry, "guid": str(guid), "name": template.name, "bag": bag, "slot": slot, "pages": []}
        if item not in play.inventory():
            return dict(result, status="inventory_changed")
        if entry == LETTER_ENTRY:
            return self._letter(world, guid, result)
        if not template.first_page:
            return dict(result, status="not_readable")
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

    def read_object(self, world, encode, args):
        if len(args) != 1:
            raise ValueError("usage: object-read ENTRY|OBJECT_GUID")
        try:
            key = int(args[0], 16 if args[0].lower().startswith("0x") else 10)
        except ValueError:
            raise ValueError("usage: object-read ENTRY|OBJECT_GUID") from None
        play = world.play
        if play.me() is None or play.is_dead():
            raise ValueError("the character must be alive and in the world")
        target = play.objs.get(key) if key > 0xFFFFFFFF else play.nearest(key, ("go",))
        if not target or target.kind != "go" or not target.position():
            raise ValueError("no visible object matches, use nearby 60 kind=go to list objects")
        guid = target.guid
        info = world.quest_discovery.game_object(world, target.entry)
        if not info or not info["found"]:
            raise ValueError("object information unavailable")
        result = {"entry": target.entry, "guid": str(guid), "name": info.get("name"), "pages": []}
        first = info.get("first_page")
        if not first:
            return dict(result, status="not_readable")

        def position():
            current = play.objs.get(guid)
            return current.position() if current and current.entry == target.entry else None

        if not position() or play.objs[guid].go_flags & UNAVAILABLE:
            return dict(result, status="unavailable")
        reached = play.walk_to(position, 3.5, "object-read", args, timeout=60, stuck_s=15, fail="return")
        if reached != "ok":
            return dict(result, status="unreachable", reason=reached)
        if not position() or play.objs[guid].go_flags & UNAVAILABLE:
            return dict(result, status="unavailable")
        if info["type"] == 10:
            # Interactive objects send a page notification for the specific instance.
            self.pending, self.permission = guid, None
            try:
                world.gameobject_use(guid)
                if not play._wait(lambda: self.permission is True, 5.0):
                    return dict(result, status="unconfirmed")
            finally:
                self.pending = None
        world.gameobject_use(guid, report=True)
        return dict(result, **self.read_pages(world, encode, first, guid))

    def execute(self, world, writer, encode, args):
        if len(args) not in (1, 2):
            raise ValueError("usage: item-read ENTRY|ITEM_GUID or item-read BAG SLOT")
        emit_story(world, "item_read", self.read_item(world, writer, encode, args))
