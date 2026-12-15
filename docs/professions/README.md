# Professions

[All guides](../README.md#professions) · [Fishing](fishing.md) · [Archaeology](archaeology.md)

Run `professions` in an interactive player session to see learned primary and
secondary professions. Each entry contains the live skill ID, tier, rank, and
maximum rank. Names and categories come from `SkillLine.dbc`. The secondary
list includes First Aid, Cooking and its six paths, Fishing and Archaeology.
Racial traits and riding skills are excluded.

Run `profession-recipes SKILL_ID [spell=ID]` for learned item-creation,
research and enchanting recipes. The list reports skill requirements, current
bag materials, fixed or variable products, possible recipe discovery, and
cooldowns observed from the realm. Recipe data comes from the extracted 18414 tables.

Use [spell-focus](../gameplay/spell-info.md#find-a-forge-or-other-spell-focus)
to locate a suitable fire, forge or anvil before crafting.

## Disenchant, prospect or mill carried items

```text
inventory-state
disenchant 255 23
prospect 255 24 confirm=1
mill ITEM_GUID confirm=1
```

Use a bag and slot or a full item GUID from `inventory-state`. Without
`confirm=1`, each command previews the selected stack, known skill
requirements and expected consumption. Disenchanting processes one carried
piece of gear. Prospecting and milling require five matching items in one
stack. The realm checks the exact disenchanting requirement and generates
the materials.

A confirmed command casts once and collects from the resulting loot window.
The `material_processing` event reports the individual product receipts and
`consumed_count`. If a product cannot fit in the bags, free some space and
repeat the command with the same item GUID to collect the remaining products.
The realm consumes the input when it closes the window. Keep an incomplete
window open until the products are collected. After an unconfirmed cast,
check `loot-state` before retrying.

On an isolated 18414 realm, ordinary players confirmed these conversions in
their bags. One Raider Shortsword (15210) yielded Greater Magic Essence
(10939), five Copper Ore (2770) yielded Tigerseye (818), and five Silverleaf
(765) yielded Alabaster Pigment (39151). With a full backpack, milling
preserved the five herbs and the open pigment window. After freeing one
slot, repeating the command collected the same roll without recasting.

## Check a teammate's recipes

```text
profession-inspect Neryth 129
profession-inspect @target 129 spell=3275
profession-inspect @self 129
```

Use the first form to see a group member's First Aid rank and linked
recipes. The second checks for Linen Bandage on the selected player.
You can also supply the GUID of a visible player.

In `profession_inspection`, check for `status=observed` before using
`rank`, `max_rank` or the filtered `listed` flag. `spell_count` covers
the whole reply. `spell_ids` applies the optional filter. `recipes`
adds locally available names, item IDs and material requirements.
If a recipe table is missing, the result keeps the IDs and reports
`recipe_data_error`. Only your own `profession-recipes` command
can report bag counts and cooldowns.

The client uses the link flag in `SkillLine.dbc` and a matching ability
in `SkillLineAbility.dbc`. The realm can ignore the request when the player
is offline or lacks the profession. This produces `unconfirmed`.
A profession such as Mining without link support is rejected locally.

On an isolated build 18414 realm, a group member queried First Aid at
rank 1/75 and saw Linen Bandage (3275). The result matched across maps.
A separate Alchemy check returned the same three recipes to the owner
and teammate. Filtering by 2330 listed Minor Healing Potion.

## Unlearn a primary profession

Use `professions` to find the skill ID. Run `profession-unlearn 171` to
preview the effect on Alchemy. Check the skill name, current rank,
specialization IDs and number of recipes visible in the learned spellbook.
See `profession-recipes 171` for the individual recipes.

**Unlearning removes ranks and recipes.** Only send the preview's
`profession-unlearn 171 confirm=1` command when you intend to give up
the entire profession. The command rejects secondary skills. It reports
`unlearned` after the skill disappears from the character and counts
observed recipe removals separately. For `unconfirmed`, check
`professions` again before deciding whether to retry.

On an isolated 18414 realm a character learned Alchemy and First Aid
from Stormwind trainers. The preview showed three recipes and left both
skills intact. Confirmation removed Alchemy and all three recipes.
After login the character still had First Aid and relearned Alchemy
from the trainer.

## Professional specialties

Use `profession-specializations [SKILL_ID]` to see which specialization spells
the realm has added to the character's spellbook. Learn or change a specialty
through the appropriate quest or trainer dialogue. Use `gossip-open` and
`gossip-choose` to follow the trainer's current menu.

To drop a specialty while keeping the profession, look for
`unlearn_preview` on the active option. This build supports two Engineering
and three Alchemy specialties. Use the **specialty spell ID** for this
command. For example, preview Gnomish Engineering with
`profession-spec-unlearn 20219`.

Read `affected_recipes` and `reset_quest_id` first. Engineering may lose
specialty recipes. To proceed, run the returned command with `confirm=1`.
The `profession_spec_unlearn` event reports `unlearned` only after the
specialty and its listed recipes leave the spellbook. The quest ID is the
expected reset from the realm's handler. Check `profession-specializations`
and `profession-recipes` if the result is `unconfirmed`.

On an isolated realm an ordinary character learned both primary professions
from trainers. The fixture supplied the five specialties in turn and two
specialty recipes. Each removal succeeded. Gnomish Engineering removed
12895 and Goblin Engineering removed 12715. The ordinary Engineering and
Alchemy recipes stayed available. A new login after removing Gnomish
Engineering and Potion Master confirmed the profession ranks and spellbook.

## Preview a batch

```text
craft 2657 count=5 preview=1
```

For a learned recipe, `preview=1` returns `craft_result.status=preview`.
It never casts or consumes materials. Each item lists the amount per cast,
`total_needed`, `in_bags` and `missing_count`. Check `materials_sufficient`
for this batch and `max_by_materials` for the number of casts supported
by the current bags. That limit is null when no materials are listed.
A cast may make several items. The preview does not predict bonus items.

Read `supplies_status` for the combined material and tool check.
[Specific tools](../gameplay/spell-info.md#check-materials-and-tools) are reusable.
Tool categories are shown for reference. At an anvil on the isolated realm,
six Copper Bars supported one Copper Chain Belt (2661). The category list
included Blacksmith Hammer and the realm allowed the cast without one.

When a recipe consumes equipment, `craft` requires the item in a bag.
For Green Iron Hauberk (3508), a worn Green Leather Armor (4255) showed
as `equipped=1` and `missing_count=1`. Crafting stopped with `missing_materials`.
After unequipping the armor, the preview and cast succeeded and the
character received item 3844.

Inspect `cooldown` and [spell_focus](../gameplay/spell-info.md#find-a-forge-or-other-spell-focus)
separately. A preview can request nearby object descriptions. Other
requirements, including available bag space, can still block a cast.

At Goldshire on an isolated realm, three Copper Ore supported three
casts. Previewing five showed a shortage of two. Previewing two
showed no shortage. Neither preview changed the bags. After
`craft 2657 count=2` produced two Copper Bars, the next preview
showed one cast left.

## Craft an item or research a recipe

Run `craft SPELL_ID [count=N]`. The client checks bag materials and visible
cooldowns before each cast. It confirms fixed and variable products from bag
changes. Research with no fixed product can also be confirmed when the realm
adds a learned recipe. `craft_result` reports confirmed casts, actual product
quantities, and any `discovered_recipes` by spell ID and name.

Alchemy specialization can yield extra items. The quantity in `craft_result`
is the observed gain. Use `profession-recipes SKILL_ID spell=ID` to inspect a
new recipe or check the most recent cooldown on a research spell. A
`cooldown` result has a remaining time when the realm has supplied one.

A batch stops on missing materials, a cooldown, a server rejection, or a cast
without a confirmed product or discovery. It reports what completed before
it stopped. Check the bags and recipe list before repeating an
`unconfirmed` cast.

## Minimap tracking

Run `minimap-tracking` to check the realm's current resource, creature and
hidden tracking flags. The output lists known tracking spells and observed
tracking auras using the extracted 18414 spell tables. Use the spell ID or
its full name as shown by the client for your locale.

```text
minimap-tracking on Find Herbs
wait 2
minimap-tracking on 2580
minimap-tracking
minimap-tracking off Find Herbs
```

The examples use Find Herbs (2383) and Find Minerals (2580). Learn the
corresponding profession first. `enabled` and `disabled` mean the relevant
realm tracking flags showed the requested state. `unchanged` means the flag
was already in that state. Allow the spell global cooldown between casts. If
the realm reports `NOT_READY`, wait and retry the requested spell. WoWCli
reports changes in `minimap_tracking_changed`. Use `gather-nearby` for the
specific resource nodes visible to your character.

On 2026-12-15, an ordinary character learned Herbalism and Mining in
Goldshire, activated both tracking spells, and turned them off independently.
The realm's resource tracking mask changed through 2, 6, 4 and 0. An
ordinary hunter separately activated and removed Track Beasts and Track
Hidden, and the corresponding realm flags changed each time.

## Gather herbs and ore

Learn Herbalism or Mining from a profession trainer. Use the nearby list
to choose a visible node by GUID or filter the list by profession.

```text
gather-nearby 60 profession=herbalism usable=1
gather NODE_GUID preview=1
gather NODE_GUID
```

The default search radius is 100 yards. Each row includes the profession,
the skill requirement from the realm's object template and extracted
18414 `Lock.dbc`, and your base and effective ranks. `usable=1` keeps rows
whose learned spell and skill requirement have been confirmed. When the
skill fields are incomplete, the row reports `skill_unconfirmed`.

A preview reports the current requirement and rank deficit while the
character stays in place. A regular gathering request with sufficient skill
walks to the chosen node and confirms the items added to the bags. Its
`gather_result` includes `skill_before`, `skill_after` and `skill_gain`
after loot collection. An unknown gain is returned as `null`. If the route
fails, `approach_failed` leaves the session available for another command.
Use `loot-state` to inspect a window left open by `loot_pending`.

## Skin a corpse

Learn Skinning from a profession trainer and collect the corpse's ordinary
loot. Use `gather-nearby` to find corpses listed with
`profession: "skinning"`. The preview calculates the required skill from the
corpse's observed level using the realm's 5.4.8 skinning check.

Pass a corpse's GUID to `gather TARGET_GUID` to approach it, skin it,
and confirm the items added to the bags. If the corpse still has ordinary
loot, `gather_result` reports `loot_required`. Use
`loot-open SOURCE_GUID` followed by `loot-all`, then gather the
same corpse. When the realm returns `TRY_AGAIN` for a skinning attempt,
the result includes `retryable: true` and the corpse can be attempted again.
See the [loot guide](../items/loot.md) for individual loot commands.

## Live check

On an isolated 5.4.8 realm, an ordinary alchemist used Lauranna Thar'well's
native dialogue to unlearn and relearn Potion Mastery. The fixture supplied the
prerequisite quest state and materials, and fixed two crafting outcomes. One
Master Healing Potion cast yielded two potions and unlocked Potion of the
Mountains, which the character then crafted. Northrend Alchemy Research
reported a random item and the newly learned Elixir of Mighty Fortitude.
An immediate retry returned `cooldown` without consuming materials. Relogging
confirmed the specialty, discovered recipe, items and server cooldown.

The ordinary character who learned Apprentice First Aid reported rank 1 and
maximum rank 75. The learned recipe list contained Linen Bandage (spell 3275)
with product item 1251 and one required Linen Cloth (item 2589). The current bag
count for Linen Cloth was zero.

A test character attempted Charred Wolf Meat (2538) away from a fire and the
realm rejected it with code 105. After creating a Basic Campfire, the recipe
produced one Charred Wolf Meat (2679) and consumed one Stringy Wolf Meat
(2672). The craft result reported one confirmed cast and one product.

An ordinary level 5 character learned Herbalism and Mining from Lien Farner
in Goldshire. A Peacebloom node yielded three Peacebloom (2447). A Copper Vein
yielded one Copper Ore (2770) and four Rough Stone (2835). The bags contained
the same items after reconnecting. Both professions gained a skill point.
The skill preview showed a 49-point shortfall at rank 1 for Mageroyal and
Tin Veins. A direct low-rank Mageroyal cast was rejected by the realm.
Characters with sufficient rank gathered both and confirmed their skill gains.

An ordinary level 4 character learned Skinning from Runda in Razor Hill.
The character defeated a Dire Mottled Boar and the first gathering request
reported `loot_required`. After collecting the ordinary loot, the character
skinned the same corpse and gained one Ruined Leather Scraps (2934).
A second attempt found the corpse unavailable. The scrap and Skinning rank 2
were still present after reconnecting. A separate level 24 corpse required
Skinning rank 120 in the preview and the realm rejected a low-rank attempt.
