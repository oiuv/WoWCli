"""DB2 update notices sent by the 18414 realm at character login."""

from wowcli.gameplay.dialogue_text import BROADCAST_TEXT_HASH
from wowcli.gameplay.item_templates import ITEM_BASE_HASH
from wowcli.gameplay.loot_packets import ITEM_SPARSE_HASH


HOTFIX_INFO = 0x1EBA
TABLES = {"item": ITEM_BASE_HASH, "item-sparse": ITEM_SPARSE_HASH, "broadcast-text": BROADCAST_TEXT_HASH}
TABLE_NAMES = {value: name for name, value in TABLES.items()}
USAGE = "usage: realm-hotfixes [table=NAME_OR_HASH] [entry=ID] [offset=N] [limit=N]"


def _number(value, low=0, high=0xFFFFFFFF):
    try:
        result = int(value, 16 if value.lower().startswith("0x") else 10)
    except ValueError:
        raise ValueError(USAGE) from None
    if not low <= result <= high:
        raise ValueError(USAGE)
    return result


def _notice(table, entry, timestamp):
    return {"table": TABLE_NAMES.get(table), "table_hash": table, "entry": entry,
            "timestamp": timestamp}


class HotfixIndex:
    """One timestamp per table and entry, following ObjectMgr::GetHotfixDate."""

    def __init__(self):
        self.latest = None

    def receive(self, reader):
        count = reader.read_bits(20)
        if reader.remaining() != 12 * count:
            raise ValueError("invalid hotfix info length")
        latest = {}
        for _ in range(count):
            timestamp, entry, table = reader.read_u32(), reader.read_u32(), reader.read_u32()
            key = table, entry
            latest[key] = max(latest.get(key, 0), timestamp)
        self.latest = latest

    def for_item(self, entry):
        if self.latest is None:
            return None
        return [_notice(table, entry, self.latest[table, entry])
                for table in (ITEM_BASE_HASH, ITEM_SPARSE_HASH) if (table, entry) in self.latest]

    def query(self, args):
        options = {}
        for value in args:
            key, _, arg = value.partition("=")
            if key in options or key not in ("table", "entry", "offset", "limit") or not arg:
                raise ValueError(USAGE)
            options[key] = arg
        table = options.get("table")
        if table is not None:
            table = TABLES.get(table.lower()) or _number(table, 1)
        entry = _number(options["entry"]) if "entry" in options else None
        offset = _number(options.get("offset", "0"))
        limit = _number(options.get("limit", "25"), 1, 200)
        matches = [(key, stamp) for key, stamp in (self.latest or {}).items()
                   if (table is None or key[0] == table) and (entry is None or key[1] == entry)]
        matches.sort(key=lambda pair: (-pair[1], pair[0]))
        page = [_notice(*key, stamp) for key, stamp in matches[offset:offset + limit]]
        return {"status": "ok" if self.latest is not None else "unavailable",
                "total": len(matches), "records": page,
                "next_offset": offset + limit if offset + limit < len(matches) else None,
                "request_sent": False}
