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

To enchant another character's item using a learned spell, use the non-transfer slot. [Trade-slot enchanting](trade.md#trade-slot-enchanting)

## Live verification

On an isolated build 18414 realm, an ordinary level-90 priest used and replaced a chest scroll, cast a learned bracer enchant, and consumed vellum and reagents to make a scroll. Weapon oil spent one charge and showed a temporary timer. A steel buckle opened a prismatic socket on a carried belt. A fresh login confirmed the permanent enchants and the crafted scroll. The level comparison showed +6 and +160 Agility at levels 60 and 90, and the socket bonus displayed +120 Intellect at level 90.
