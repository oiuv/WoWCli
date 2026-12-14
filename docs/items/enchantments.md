# Equipment enchantments

`item-enchants ITEM_GUID|EQUIPMENT_SLOT` shows installed enchantments, charges and any reported temporary timer. `item-sockets` shows the gem and socket bonus descriptions at the character's level.

```text
item-enchants chest
enchant-preview 4643 level=60
enchant-preview spell=104395
enchant-preview scroll=SCROLL_GUID
enchant-spell 7418 wrists
enchant-scroll SCROLL_GUID chest
enchant-vellum 7418 VELLUM_GUID
```

Preview accepts an enchantment ID, a spell ID prefixed with `spell=`, or a carried scroll GUID prefixed with `scroll=`. The current character level is used by default. An explicit `level=1..90` compares the values from the 18414 client tables. The preview describes the effect itself. Equipment requirements and gem conditions still govern whether it applies.

Get exact scroll, vellum or equipment GUIDs from `inventory-state`. `enchant-spell` uses a learned spell on the character's own gear. `enchant-scroll` uses a carried enhancement such as an enchant scroll, a weapon oil or a belt buckle. `enchant-vellum` crafts the scroll for a learned enchanting recipe using vellum and the required reagents.

Replacing an existing enchant requires `replace=1`. `enchant_result` reports `applied` after the item's enchantment is observed and the source item or one of its charges is spent. `enchant_vellum_result` reports `crafted` after vellum disappears from the selected stack and the scroll arrives in the bags.

To enchant another character's item using a learned spell, use the non-transfer slot. [Trade-slot enchanting](../economy/trade.md#trade-slot-enchanting)

## Review nearby enchantments

Use `enchant-log [ITEM_GUID] [limit=N]` to read the last 10 matching notices
from the 50 most recent events in the session. Filtering happens before
the limit. The command also works for a nearby character's item if you
have its GUID from an `enchant_notice`.

Each row identifies the item, owner, slot, enchantment ID and caster when
available. `own_item` refers to the owner. Replacing an enchant can produce
two rows, first the old ID with a null caster and then the new ID with
the caster. A null caster alone cannot establish removal. Check the
current effects on your own gear with `item-enchants`.

## Cancel a temporary enchantment

```text
item-enchants main-hand
enchant-cancel-temp mainhand
enchant-cancel-temp ITEM_GUID confirm=1
```

Run the exact command returned by the preview to avoid selecting a replacement weapon. Only equipped items are eligible. The request removes the current temporary effect on that item. Inspect again if you have changed the effect since the preview.

`enchant_cancel_temp` reports `removed` only when the same item remains equipped and its temporary slot clears. A missing effect returns `no_temporary_enchant` without a request. For `unconfirmed`, check `item-enchants` again.

A shaman on an isolated build 18414 realm cast Flametongue Weapon with `cast 8024 item=main-hand`. The preview retained enchantment 5 and its timer. Confirmation cleared the effect, and the same weapon still had an empty temporary slot after login.

## Live verification

Two nearby players observed the same three notifications for a robe.
Scroll 38766 applied enchantment 41. Scroll 38773 replaced it with 242.
The item inspection confirmed 242. When the second character enchanted
a different vest, each client could still filter the two items separately
and reported `own_item` only for its own equipment.

On an isolated build 18414 realm, an ordinary level-90 priest used and replaced a chest scroll, cast a learned bracer enchant, and consumed vellum and reagents to make a scroll. Weapon oil spent one charge and showed a temporary timer. A steel buckle opened a prismatic socket on a carried belt. A fresh login confirmed the permanent enchants and the crafted scroll. The level comparison showed +6 and +160 Agility at levels 60 and 90, and the socket bonus displayed +120 Intellect at level 90.
