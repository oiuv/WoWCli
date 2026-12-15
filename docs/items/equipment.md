# Equipment

Run `inventory-state` to see the contents of your bags, your equipment, and the bags
you have equipped. Equipment rows include slot names and the durability reported by
the realm for items with durability.

- `equip ITEM_ENTRY` equips the first matching item in your bags.
- `equip-from BAG SLOT` equips the item in a specific bag position. Add
  `to=EQUIPMENT_SLOT` to choose the target, for example `equip-from 255 26 to=waist`.
- `unequip EQUIPMENT_SLOT` returns the item to your bags. Add `bag=255` for the
  backpack or use an equipped bag number from 19 to 22.

Use the numeric equipment slot or its name from `inventory-state`. The
`equipment_move` event identifies the item and observed slot after the server update.
For an unequip, it includes the item's destination bag and slot. If the realm
explicitly refuses the move, the result includes `rejected` and its `reason_code`.
A move with neither confirmation nor a matching refusal remains `unconfirmed`.

Some newly equipped items require a short wait before use. Check
[`cooldowns`](../gameplay/spell-costs.md#check-spell-and-item-cooldowns) with the item entry or spell ID.

## Equip a specific copy

Use `equip-from ITEM_GUID to=SLOT` when two items share the same name or
entry. Copy the item's `guid` from `inventory-state` as a decimal or
hexadecimal string. The character can still equip that exact item if
it has moved to another bag. If it's already in the requested slot,
`equipment_move` reports `already_equipped` and sends no request.

Use `equip-from finger1 to=finger2` to swap the two rings using the
first ring's GUID. A named source always means the item in that slot
right now. Retrying the slot swap can reverse it. Use a GUID to repeat
a request for the same copy.

## Install a bag or swap two bags

Use `equip-from ITEM_GUID to=bag2` to install a specific bag. If two bags
share an entry, use the GUID of the one you want. A repeat request for the
same GUID and slot returns `already_equipped` with `request_sent=false`.
Move a replacement out of its destination bag before installing it there.

Use `equip-from bag1 to=bag2` to swap two equipped bags. The realm accepts
bag swaps by position, so the client looks up the current position before
sending and checks the exact GUID in the destination slot afterward.
Recheck `inventory-state` for the new item positions and `bag-space ITEM`
for usable capacity. In a realm test, all seven Peacebloom moved with the
herb bag from slot 19 to 20 and stayed there after login.

## Slot names

| Slots | Names in order |
| --- | --- |
| 0-9 | `head`, `neck`, `shoulders`, `shirt`, `chest`, `waist`, `legs`, `feet`, `wrists`, `hands` |
| 10-14 | `finger1`, `finger2`, `trinket1`, `trinket2`, `back` |
| 15-18 | `main-hand`, `off-hand`, `ranged`, `tabard` |
| 19-22 | `bag1`, `bag2`, `bag3`, `bag4` |

Equipment commands and `cast item=` accept both `mainhand` and `main-hand`, and both `offhand` and `off-hand`.

## Inspect an item

Use `item-info` to look up an item on the connected realm. No world database
login is needed. The command leaves the character and inventory unchanged.

| Example | Result |
| --- | --- |
| `item-info 10045` | Look up the template for Simple Linen Pants, even if you do not own a pair. |
| `item-info chest` | Inspect the item in a named equipment slot. |
| `item-info 255 23` | Inspect the first slot of the backpack. |
| `item-info ITEM_GUID` | Use the full decimal or hexadecimal GUID from `inventory-state` to select one copy. |

The `item_info` event reports the localized name and description, template
stats, use spells, socket colors, binding rule and vendor price in copper.
A template lookup leaves `instance` null. An owned item also includes the
stack count, position, soulbound flag and upgrade ID. Its `item_level`
includes known upgrade bonuses. An unresolved upgrade leaves that level null.

Read `comparison` for the current item in each relevant slot and the
difference in item level or bag capacity. An empty slot has `equipped: null`.
For example, both ring slots are shown. Weapon comparisons use the primary
slot for the item type. The `requirements.unmet` list covers observed level,
class, race, faction, skill, spell and reputation restrictions. Unknown
reputation stays null. The realm still checks proficiency, unique items and
other equipment rules when you equip an item.

### Read an item's set bonuses

```text
item-info 16730
item-info 19682
```

Check `item_set` for the set ID and thresholds. Run `set-bonuses` to
check the pieces you are wearing. See [Item set bonuses](item-sets.md)
for the skill checks, observed effects and offline lookup. Each slot's
[`set_changes`](item-sets.md#preview-a-single-replacement)
predicts which bonuses you would gain or lose.

### Check an item's map, zone and holiday

```text
item-info 11078
item-info 25853
item-info 22218
```

Check `restrictions.location_status` before carrying an item out of an
instance. A restricted item can disappear when you leave its zone.
`match` means all required location IDs agree. `mismatch` means at least
one differs. `unknown` means a required location is unavailable.
`unrestricted` means the realm template specifies neither a map nor a
zone. A zone test uses the character's zone, even in a smaller subarea.

`holiday_id` is a separate use condition. A holiday name comes from the
local client tables when available. Use [calendar-holidays 423](../social/calendar.md#look-up-a-holiday)
to check its listed dates. The realm decides if that event is
active. Keep the ID if a local name is missing.

On the local realm the key 11078 matched zone 1584 in Blackrock Depths
and item 25853 matched map 560 in Old Hillsbrad. Each showed a mismatch
before entry and after exit. Item 22218 required Love is in the Air
(423). Snowball (17202) had no holiday requirement.

On a local build 18414 realm, a warrior and a paladin each saw a six-level
increase for item 10045 over their starting pants. Only the warrior saw a
class restriction for White Tiger Legguards (85320). The GUID and slot
lookups matched for each character's chest item.

## Choose gear from the bags

Start with `gear-up preview=1`. Read the `gear_up` event's `moves` for
the exact item GUID, current occupant and target slot. Check `skipped` for
reasons such as `class`, `proficiency`, `no_upgrade` or `bind_on_equip`.
Run `gear-up` to recompute and apply the changes.

### Check shared item limits

```text
item-info 50359
item-info 50366
gear-up preview=1
```

`unique_equipped` applies to a single entry. `limit_category` can cap
several different entries together. Check `id`, `maximum` and `mode`.
`have` restricts possession, while `equip` restricts equipment. The realm
checks both on equip. For offline details use
`python -m wowcli data lookup item-limit 44`.

`gear-up` checks other equipped items and earlier planned moves, excluding
the slot being replaced. It tries an alternative before skipping a
conflict. See `item_limit_category`, `conflicting_slots` or
`limit_data_unavailable` in `skipped`.

On the test realm both versions of Althor's Abacus (50359 and 50366)
belonged to category 44, maximum one. Equipping the second alongside
the first returned 75 (`equipped_category_limit`). Automatic selection
replaced the first in its own slot. With two empty slots, it selected
only 50366. Healthstone 5509 reported a possession limit of one, and
gem 36766 shared an equip limit of three.

### Check gems before equipping

The planner checks the [socketed gems](item-sockets.md#check-gem-limits)
on each copy of an item, excluding the piece to be replaced. An earlier
move in the same plan can add or remove a conflict. For rings and
trinkets the planner tries the other eligible slot before skipping.

Look for `reason=gem_limit` in `skipped`. The `gem_limits.checks` rows
show the sockets, other slots and predicted rejection codes. Missing
gem data that prevents a decision gives `gem_data_unavailable`. Other
upgrades can still proceed. The planner never replaces gems.

On the isolated realm, gloves 94821 with gem 69923 conflicted with
leggings 94985 holding 69922. Both the preview and the realm indicated
code 75. After a manual gem change to 76692, `gear-up keep-sets=1`
equipped the gloves and a belt. The leggings kept 69922.

### Preserve eligible set bonuses

```text
gear-up preview=1 keep-sets=1
gear-up keep-sets=1
set-bonuses
```

Read each move's [`set_changes`](item-sets.md#preview-a-single-replacement)
in plan order. The default still ranks ordinary gear by item level.
`keep-sets=1` tries each available slot before skipping an upgrade
that would lose a bonus (`set_bonus`) or remove a piece from a set with
an unknown definition (`set_data_unavailable`). The check includes
earlier planned moves. A change to another equipped slot during
execution stops the guarded plan with `inventory_changed`.

On the isolated realm a warrior with four Valor pieces had level 77
Chromatic Boots in the backpack. The default plan showed the loss of
spell 30770. With `keep-sets=1`, the character kept the level 59 Boots of
Valor and equipped different leggings, two rings and bracers. A second
guarded run made no further changes.

### How gear upgrades are chosen

- Empty bag slots take the largest general-purpose bags first. Equipped
  bags stay in place.
- Ordinary gear is ranked by item level. For rings and trinkets the weaker
  slot is considered first. The comparison does not score stats for a spec.
  The client preserves heirlooms and avoids conflicting hand choices.
- Unbound bind-on-equip items stay in the bags by default. Add `bind=1`
  to both preview and execution to include them. Equipping can permanently
  bind those items.
- Each move checks the original bag position and current occupant before
  sending. The item GUID must appear in the requested slot. A refusal,
  changed position or missing confirmation stops further moves. Earlier
  successes remain in `equipped`.

Sales are opt-in, including for clients configured with a world database.
For example, `gear-up junk-below=4` checks free space **after** equipping.
With fewer than four slots free, it looks for a vendor within 60 yards,
[sells eligible grey items](../economy/merchants.md#selling-whole-stacks) and tries
to return. The `cleanup` field reports that separate result. A preview
never walks, equips or sells. Use `sell VENDOR junk preview=1` to review
the current sale candidates separately.

On a local build 18414 realm, a warrior equipped eight- and six-slot
bags, boots, pants and bracers. A repeat run changed nothing. The
bind-on-equip chest required `bind=1`. Relogging preserved both bags,
the equipped items and the binding. A new ring replaced only the weaker
ring. With 17 slots free, a cleanup threshold of 17 kept all items,
while 18 sold three grey stacks for 156 copper.

## Gear sets

Use `gear-sets` to list up to ten sets saved on this character. Each
set reports the slots that differ from your current gear. Inspect a set
by its zero-based index or quoted name.
The detailed view shows each target item, its GUID and the current GUID.

```text
inventory-state
gear-set-save "Field gear"
gear-set-save 远行 ignore=feet,tabard
gear-sets
gear-sets "Field gear"
gear-sets 1
```

The server stores the 19 wearable slots. A filled slot requests the exact
item, an empty slot requests removal, and an ignored slot keeps whatever
is worn there. The four bags are outside the set. Use a nonnumeric name
of up to 31 characters when creating a set. The client reports `saved`
after receiving its server ID.

To replace a set with your current gear, use `gear-set-save 远行 replace=1`.
This keeps the existing ignored slots. Use `ignore=none` to save all slots.
To preview deletion, run `gear-set-delete 远行`. Add `confirm=1` to remove
the saved set. This leaves the items on your character or in your bags.

This build sends no immediate acknowledgement for replacing or deleting
a set. The results `update_sent` and `delete_sent` leave a pending marker
until the next login. Inspect `gear-sets` after logging back in. A pending
deletion reserves its index to prevent accidental reuse.

On the isolated realm, a warrior and a paladin each saved three sets,
updated one and deleted another. After relogging both still had the
original four items and two sets, including the Chinese name and ignored
slots of the updated set.

## Switch gear sets

```text
gear-sets
gear-set-use "Field gear" preview=1
gear-set-use "Field gear"
gear-sets "Field gear"
```

Preview the affected slots and bag space before switching. A saved
item must be worn or carried. Retrieve banked items first. The client
stops for missing items, a conflict with an ignored slot, or too little
bag space. A slot saved empty will move the current item to a bag.

Inspect `gear_set_use.set_changes` in the preview for the
[net change in set bonuses](item-sets.md#preview-a-saved-outfit).
An empty list means no piece counts changed. A null value means
a required item or template was unavailable.

The `gear_set_use` event reports `equipped` once the server accepts the
request and all 19 slots match, including any slots left untouched.
For `partial` or `unconfirmed` results, inspect `changed_slots`,
`different_slots` and `inventory-state` before retrying. A zero result
code alone does not establish that every item moved.

A warrior and paladin switched between two saved sets on the isolated
realm. The warrior's banked chest item blocked the request until restored.
The paladin needed two bag spaces. With one space the client left all
items in place. With two spaces the switch and return both succeeded.

## Show or hide armor and draw weapons

`appearance [NAME_OR_GUID]` reports visible appearance settings for yourself or
a nearby player. Change only your own settings:

```text
appearance helm hide
appearance cloak show
appearance weapon melee
appearance weapon ranged
appearance weapon sheathed
```

Helm and cloak settings apply to their equipped items. Weapon mode controls
whether the character sheathes weapons or displays equipped melee or ranged
weapons. Use `inventory-state` to check which items the character is wearing.
Another player's appearance can be queried by full GUID or known name once the
player is visible.

Changes wait up to two seconds for the realm's field update. Set `wait=SECONDS`
to choose a different limit. Each `appearance_result` records the requested
value, whether a packet was sent, and the observed appearance. A setting that
already matches returns `unchanged` without a packet. If the realm does not
report the requested value before the limit, the result is `unconfirmed`.

On 2026-12-15, two ordinary characters on a local 18414 realm verified that
visibility changes and all three weapon modes reached the observer. The acting
character logged out and back in with both visibility settings intact.

## Change your hairstyle at a barbershop

`barber-options` reads your current appearance and lists hair, facial
features and skin styles for the character's race and gender. The `id`
is the style to pass to the command. The `value` is the index stored on the
character. Each haircut lists its available hair color indices. Some
races have no skin styles in the barbershop.

Find the barbershop in game and approach a chair. `barber-sit` uses the
nearest chair within five yards. Pass its visible GUID to choose a
specific chair. A `ready` result confirms the barbershop opened and
the character sat down.

```text
barber-options
barber-style hair=STYLE_ID color=INDEX
barber-sit [CHAIR_GUID]
barber-style hair=STYLE_ID color=INDEX confirm=1
```

`barber-style` takes any combination of `hair=STYLE_ID`, `color=INDEX`,
`facial=STYLE_ID` and `skin=STYLE_ID`. Omitted options keep their current
values. Run `barber-style` without `confirm=1` to preview the cost in copper
using the extracted client tables.
A purchase requires a seated character and sufficient copper. WoWCli
checks the server result, the new appearance and the copper deduction.

Use build 18414 `BarberShopStyle.dbc`, `CharSections.dbc` and
`gtBarberShopCostBase.dbc` under the local client data directory.

On 2026-12-15, an ordinary character on a local 18414 realm used an
original Stormwind barber chair and changed haircut and color. Both the
preview and the server charged 160,845 copper. The new appearance and
balance persisted across a logout and login.

## Repairs

Use `npc-services 40 service=repair` to find a merchant. For example,
in Goldshire you can check the cost of repairing your gear with Kurran
Steele before deciding whether to pay.

```text
repair-list
repair-list 74
repair-item 74 chest
repair-list 74
```

Use `guid=GUID` with an NPC entry to select the exact merchant from
`npc-services`. The selector applies to both estimates and payments.

| Command | Effect |
| --- | --- |
| `repair-list` | Show damaged equipped and carried items with current and maximum durability and estimated base prices. |
| `repair-list NPC_ENTRY [guid=GUID]` | Estimate the price at a visible merchant, including the character's reputation discount. |
| `repair-item NPC_ENTRY EQUIPMENT_SLOT` | Repair the item in a named or numbered equipment slot, for example `chest`. |
| `repair-item NPC_ENTRY BAG SLOT` | Repair a carried item. Use the bag and slot in the damage list. |
| `repair-all NPC_ENTRY` | Ask the merchant to repair equipped and carried items. `repair NPC_ENTRY` does the same. |

Listing costs never moves the character or sends a payment. Check
`estimated_copper` on each item and on the whole list. The estimate uses
`DurabilityCosts.dbc`, `DurabilityQuality.dbc` and the standard repair
rate. It rounds each price down before and after the discount, with a
minimum of one copper per damaged item. If an item price is unknown,
the total and `estimated_affordable` are null. A realm with custom rates
may charge a different amount.

Repairs pay from the character's wallet. A `repair_result` includes the
durability changes, any remaining damage, and the observed copper spent.
The result can be `repaired`, `partially_repaired`, `already_full`, or
`unconfirmed` if the client observed no repair. The realm sends no
standalone acknowledgment for repairs. WoWCli verifies them using the
item and wallet updates after `CMSG_REPAIR_ITEM`.

## Live check

On an isolated realm a character equipped two Blood Rings in different
slots and swapped them by name. The realm rejected a ring in the head
slot with code 20 and kept the equipped ring in place. Replacing a ring
by bag position, then restoring it by GUID, preserved the expected
copies in both slots after a fresh login.

An ordinary level 5 paladin equipped a belt in the specified waist slot and
auto-equipped gloves. The original `equip` command also put the character's vest
back on and reported the chest slot. The client displayed each item's durability.
The realm rejected an attempt to equip a shield while the character held a
two-handed hammer, and the client reported reason code 13.

The belt and gloves were still equipped after login. The player removed them
with automatic placement and an explicit backpack destination, restoring the
original equipment, items, and bag positions before logging out.

## Live repair check

On an isolated 18414 realm, a warrior with Friendly Stormwind reputation
checked four damaged items. Base prices totaled 11 copper. With the
merchant's 5% discount and per-item rounding the estimate was 8 copper.
A mismatched merchant GUID left the wallet and durability unchanged.
Kurran Steele charged 3 copper for the vest and 5 for the remaining
three items. A repeat cost zero. Relogging confirmed full durability
and 202 copper left from the original 210.

At Kurran Steele in Goldshire, Aldric tried to repair a broken sword
with 11 copper. The realm left both the sword and wallet unchanged.
After selling gray loot, Aldric repaired the equipped vest for 41 copper
and repaired the pants from a backpack slot for 30 copper. A repair-all
request restored six remaining items for 69 copper. Repeating it with
full durability spent nothing. A new session showed the repaired
equipment, no remaining damaged items, and the same 94 copper balance.
