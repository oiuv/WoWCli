# Check DB2 hotfix notices

Use `realm-hotfixes` in a game session to see which client records
the realm announced at character login. A query reads the current
login snapshot and sends no request.

```text
realm-hotfixes
realm-hotfixes table=item-sparse limit=10
realm-hotfixes table=0x919BE54E entry=32549
item-info 32549
```

- `table` accepts `item`, `item-sparse`, `broadcast-text` or a decimal
  or hexadecimal DB2 table hash. Use `entry` to look up a record ID.
- Results are sorted by newest `timestamp` (Unix seconds) first. Each
  table and entry pair keeps its latest notice. Unknown tables retain
  their numeric `table_hash`.
- `total` counts matches before pagination. The default page contains
  up to 25 records. Use `limit=1` through `limit=200` and pass
  `next_offset` back as `offset=N` while it has a value.
- `status=unavailable` means no valid snapshot was received. A received
  empty list gives `status=ok` with `total=0`.

[Item details](../items/equipment.md) include matching `realm_hotfixes` for
Item and Item-sparse. A null value indicates an unavailable snapshot.
The list describes update notices. Use `item-info` for current realm
values and the [offline catalog](../../README.md#static-client-data)
for locally extracted data. An empty list cannot prove the two agree.

## Protocol

At login, `SMSG_HOTFIX_INFO` (0x1EBA) carries a 20-bit count and
byte-aligned records. Each record contains three little-endian 32-bit
integers in timestamp, entry and table hash order. The date comes from
the notice. The separate `SMSG_DB_REPLY` used to read an item carries
the time the realm produced the reply.

## Live check

The isolated realm announced one Item-sparse update for entry 32549
with timestamp 1555257600. The notice matched the fixture's stored
record and `item-info 32549` returned the same notice with the name
Tier 5 Paladin Test Gear. Filtering for Item alone returned zero
matches. Hearthstone (6948) had an empty notice list.
