# World portals and dialogue routes

[All guides](../README.md) · [Cross-map travel](../travel.md)

Check the [portal data](../travel.md#prepare-portal-data) before planning a route. Start with [travel-route](../travel.md#plan-a-route) to see the selected source, then check [dialogue options](../travel.md#dialogue-teleports) if a choice is missing.

- **Capital cities**  [Capitals and Pandaria](#capitals-and-pandaria) · [Cataclysm portals in Stormwind and Orgrimmar](#cataclysm-portals-in-stormwind-and-orgrimmar) · [Return portals to Stormwind and Orgrimmar](#return-portals-to-stormwind-and-orgrimmar) · [Capital portals to the Blasted Lands](#capital-portals-to-the-blasted-lands)
- **Quest routes**  [To Ravenholdt](#to-ravenholdt) · [Shattrath to Caverns of Time](#shattrath-to-caverns-of-time) · [Shado-Pan Garrison and Shan'ze Dao](#shado-pan-garrison-and-shanze-dao) · [Icecrown Death Gates](#icecrown-death-gates) · [The Sepulcher and Dalaran Crater](#the-sepulcher-and-dalaran-crater)
- **Local travel**  [Fixed portals on the same map](#fixed-portals-on-the-same-map) · [Dalaran teleport crystals](#dalaran-teleport-crystals)

## Capitals and Pandaria

Re-export `travel-portals.json` for these routes. Supply coordinates to
select a landing on a continent with several destinations. For example,
in Stormwind an Alliance character can preview the journey, use the
portal to Paw'don Village, then return through the nearby portal.

```text
travel-route 870 -305.28,-1772.07,62.02
travel-to 870 -305.28,-1772.07,62.02
travel-to 0 -8998.14,861.254,29.6206
```

| From | Destination | Command |
| --- | --- | --- |
| Orgrimmar | Honeydew Village | `travel-to 870 3004.54,-543.62,248.15` |
| Honeydew Village | Orgrimmar | `travel-to 1 2025.91,-4705.53,28.3764` |
| Either faction's shrine | Dalaran | `travel-to 571 5807.75,588.24,661.93` |
| Darnassus | The Exodar | `travel-to 530 -4029.93,-11572.2,-138.296` |
| Stormwind or Orgrimmar | Tol Barad Peninsula | `travel-to 732` |

The planner uses your faction's portals, including the ones in the
Vale, Shattrath, Dalaran and Hellfire Peninsula. A force-cast leg checks
the actual arrival within three yards of the expected landing.

Stormwind's portal appears when **The King's Command** (29547) is
complete or rewarded. Sky Admiral Rogers can take you to the Jade Forest
after turn-in while **The Mission** (29548) is in progress. If both
routes are locked, check `quest_required` and `blocked_leg` before
walking. The portal reports `required_quest_id` and
`allowed_quest_states`. The conversation lists `quest_options`.

Four ordinary characters on an isolated realm used 32 portal spawns
across both factions. An Alliance character also verified the Stormwind
portal before and after turn-in and used Rogers's dialogue after accepting
The Mission. A second character with 29547 in progress stayed put for
both a map-only request and a request for the exact Paw'don landing.

## Cataclysm portals in Stormwind and Orgrimmar

Re-export `travel-portals.json` from the realm's world dump. Near the
portal ring, use the destination for your capital below. Replace
`travel-to` with `travel-route` for a preview. Coordinates also select
the correct gate when both ends are on the same continent.

| Destination | Stormwind (quest) | Orgrimmar (quest) |
| --- | --- | --- |
| Twilight Highlands | `travel-to 0 -4890.07,-6626.74,10.2846` (28716) | `travel-to 0 -4032.79,-6318.53,38.6954` (28717) |
| Uldum | `travel-to 1 -9443.31,-958.365,111.012` (28558) | `travel-to 1 -9443.31,-958.365,111.012` (28557) |
| Mount Hyjal | `travel-to 1 5534.08,-3624.69,1567.04` (25316) | `travel-to 1 5534.08,-3624.69,1567.04` (25316) |
| Deepholm | `travel-to 646 974.921,566.767,-47.5163` (27123) | `travel-to 646 995.808,471.879,-48.1177` (27123) |
| Vashj'ir | `travel-to 0 -6884.06,5963.37,-765.385` (14482) | `travel-to 0 -6561.97,6140.03,-671.06` (25924) |

Each gate requires the quest reward. If the route reports `quest_required`,
read `blocked_leg.required_quest_id` and `quest_status`. For `complete`,
turn the quest in. For example, the Alliance can use
`accept-go 206294 28716` at the Hero's Call Board and `turnin 29611 28716`
at the king. The Horde equivalents are `accept-go 206109 28717` and
`turnin 39605 28717` at the warchief.

The exporter verifies the visibility rule in `object_visibility_state`.
Vashj'ir uses realm-only spells 90244 and 90245, so the exporter checks
`spell_dbc` and `spelleffect_dbc` for a teleport to the database location.

On an isolated 18414 realm, two characters with the rewards preset
walked from the portal rings and confirmed all ten arrivals. Two more
characters accepted the Twilight Highlands quests, saw the gates remain
hidden at `complete`, turned the quests in and used the newly visible
portal. Their other four gates stayed locked.

## Return portals to Stormwind and Orgrimmar

Re-export `travel-portals.json` to include the return gates. The exporter
checks the realm's `spell_dbc` and `spelleffect_dbc` rows for spells
84505 and 84506. The character's faction determines which gate the client
can use. Give the city coordinates to select the exact landing.

| Starting area | Alliance to Stormwind | Horde to Orgrimmar |
| --- | --- | --- |
| Deepholm | 205272 | 205273 |
| Mount Hyjal | 209080 | 209081 |
| Hour of Twilight | — | 209081 |

```text
travel-to 0 -8208.25,429.244,118.11
travel-to 1 2049.2,-4376.8,98.8446
```

On the isolated 18414 realm, ordinary characters started within seven
yards of the gates and confirmed all five arrivals. The Horde gate on
Mount Hyjal gave a `same_map` arrival. The other four gave `cross_map`.
The Hour of Twilight test used heroic difficulty and a group leader with
achievement 6118 preset. Without it, the realm reported
`difficulty_not_available` with argument 2. The achievement requirement
came from the realm diagnostics and was absent from the client packet.

## Capital portals to the Blasted Lands

Stand near a capital portal labelled *Portal to Hellfire Peninsula*.
The first landing is on map 0 in the Blasted Lands. Include its coordinates
when starting on the same continent.

```text
travel-route 0 -11708.4,-3168,-5.07
travel-to 0 -11708.4,-3168,-5.07
```

Re-export the portal bundle to read the minimum level for spells 65728 and
65729 from the realm's `conditions` table. A simple minimum is shown as
`required_level`. If this route is selected for its landing and the character
is below the minimum, both commands return `level_required` with `level` and
`blocked_leg`. Other destinations skip the locked gates. With missing or
compound conditions, the server decides whether to allow the spell.

On the local realm all nine portals rejected direct use at level 57 (cast
failure 184) and teleported at level 58. The same characters then checked
both commands at every entrance. At 57 they stayed in place without a
click. At 58 all three same-map and six cross-map arrivals matched.

## To Ravenholdt

Re-export `travel-portals.json` to add Mostrasz's dialogue at the Vermillion
Redoubt. As a rogue eligible for To Ravenholdt, start near Corastrasza.
The journal should show quest 29934 as `incomplete` before the trip.

```text
accept 55488 29934
quest-journal 29934
travel-route 0 14.685211,-1463.118896,173.92
travel-to 0 14.685211,-1463.118896,173.92 timeout=45
quest-journal 29934
turnin 56375 29934
```

The route approaches Mostrasz (56314), checks menu 56314 for free option
0 and waits for a same-map teleport to Ravenholdt Manor. The two NPCs
named Mostrasz have different entries. Hand in the quest to 56375 at the
destination after the journal confirms credit.

On an isolated 5.4.8 realm a rogue with prerequisite 29802 already rewarded
started about 46 yards away. Before acceptance the planner and travel
command returned `quest_required` without moving. After acceptance the
realm confirmed the landing, the objective advanced from 0/1 to 1/1 and
the second Mostrasz granted the reward. After relogging and returning to
the start, the completed trip was no longer offered.

## Shattrath to Caverns of Time

Zephyr in Shattrath offers a teleport to the Caverns of Time at Revered
reputation with the Keepers of Time. Re-export `travel-portals.json` to
include this route. Near Zephyr, preview the route and then use it with
the existing travel commands.

```text
travel-route 1 -8167.18,-4766.80,33.96
travel-to 1
```

WoWCli checks the menu Zephyr sends before selecting the teleport. If the
option is unavailable, the leg reports `gossip_option_unavailable` and the
planner can try another available route.

On an isolated 5.4.8 realm, an ordinary character at Neutral saw no
teleport option and remained in Shattrath. A Revered character selected
Zephyr's option through `travel-to 1` and received the server-confirmed
arrival at the Caverns of Time. The fixture set the starting reputation
and positioned both characters near Zephyr.

## Shado-Pan Garrison and Shan'ze Dao

Re-export `travel-portals.json` to include portals that make the
player cast another spell. The client checks the two spells against
`SpellEffect.dbc` and looks up the second spell's destination.
`spell_id` is the object's activation spell and `teleport_spell_id` is
the spell that moves the player. The client only clicks the portal.

| Starting point | Command | Activation → teleport |
| --- | --- | --- |
| Shado-Pan Garrison | `travel-to 870 3710.95,5413.29,87.4116` | 122727 → 122726 |
| Shan'ze Dao | `travel-to 870 1882.4,4295.92,147.134` | 122716 → 122717 |

On an isolated realm, an Alliance and a Horde character began about 16
yards from opposite portals. Both walked to the entrance and made the
round trip, confirming all four same-map landings.

## Icecrown Death Gates

From Scourgeholme or the Pit of Fiends, preview the available gate with
`travel-route 571 6383.45,229.092,397.031`. Use `travel-to` with the same
arguments to walk to the gate and take it. Re-export `travel-portals.json`
to load the phase rules. All three gates use spell `57897`.

| Quest progress on the local realm | Available portals |
| --- | --- |
| Turned in `13086`, with `13141` unstarted, in progress or ready to turn in | Jayde (`30852`) |
| Turned in `13141` | Munch (`30850`) and Mograine (`30841`) |

On an isolated realm, two ordinary characters with different prepared
quest histories each started near an invisible gate. Route previews
chose a gate in their own phase. Starting about 19 yards from each
usable gate, the two characters walked up and verified all three
landings. They also repeated the trips from the two hidden gates. The
walk to the active gate and the transfer took 67 and 88 seconds. Two
characters before either stage received `quest_required` and stayed in
place.

## The Sepulcher and Dalaran Crater

Re-export `travel-portals.json` to include the two spell-click portals.
Use these commands in order when starting near Dalar Dawnweaver.

```text
travel-to 0 294.061,377.439,-63.9923
travel-to 0 452.427,1465.43,125.141
```

The local realm applies detection aura `85320` if quest `27476` is
complete or rewarded, or if `27483` is incomplete or complete.
`travel-route` and `travel-to` report `quest_required` for a blocked
portal landing. In `blocked_leg.quest_options`, choose one group and
satisfy all the conditions in it. Other trips skip locked shortcuts.
A visible, clickable portal takes priority. If past rewards are unknown,
the client can approach the portal to check it.

On an isolated realm with prerequisite progress prepared, one Horde
character accepted `27476` and kept it complete without handing it in.
A second had already turned it in and accepted `27483`. They approached
from opposite sides and made round trips. Two characters without either
quest stayed at their starting positions and received the requirements.

## Fixed portals on the same map

Use the destination coordinates, even when the entrance and exit have
the same map ID. The planner checks the walking approach and compares it
with the other routes. Each click still needs the matching spawn to be
visible in the character's phase.

| Start near | Run |
| --- | --- |
| Violet Citadel in Dalaran | `travel-to 571 5848.48,853.706,843.182` |
| The Purple Parlor or Wintergrasp Fortress | `travel-to 571 5819.26,829.774,680.22` |
| Surface Portal in Naz'anak, Icecrown | `travel-to 571 6203.87,2262.17,497.197` |
| Temple of Earth | `travel-to 646 2338.16,143.69,179.19` |
| Therazane's Throne | `travel-to 646 1076.78,537.665,-44.5984` |
| Bloodstone pair `203753` / `203752` | `travel-to 0 -11315.5,-3441.84,7.46792` or `travel-to 0 -11216.2,-3508.11,8.09556` |
| Bloodstone pair `203181` / `203180` | `travel-to 0 -11361.5,-2717,13.23` or `travel-to 0 -11457,-2633.3,3.84` |
| Garrosh'ar Point Gunship Portal `215834` | `travel-to 870 -668.426,-1482.39,130.3` |
| Honeydew Glade Gunship Portal `215766` | `travel-to 870 3139.04,-721.228,325` |

Four ordinary characters on a local realm verified the selected spawns and
server arrivals for all twelve entrances. The Dalaran, Deepholm and
Bloodstone round trips included walking from the landing to the next portal.

## Dalaran teleport crystals

Re-export the portal data and start with Archmage Celindra (`29156`)
at the Violet Gate. If she does not offer quest 12790, complete
*The Magical Kingdom of Dalaran* first. The isolated realm tests
used 12794 for Alliance and 12791 for Horde.

```text
accept 29156 12790
travel-route 571 5731.77,1014.64,174.48
travel-to 571 5731.77,1014.64,174.48
quest-journal 12790
travel-to 571 5807.75,588.063,660.939
quest-journal 12790
turnin 29156 12790
```

The first trip down grants the return flag. Check it with
`quest-journal 12845`. Both ground crystals use the same return
command. The portal leg includes `spawn_id`, `required_quest_id` and
`allowed_quest_states`. If the client knows the requirement is unmet,
`travel-to` stops with `quest_required` and the leg reports
`quest_status`. With no reward history yet, the server decides.

The downward crystal is usable during quest 12790 and after its reward.
If both objectives are complete, turn the quest in before going down
again. The return crystal reads the hidden reward for quest 12845.

Ordinary characters verified the two objective counters, the hidden flag,
quest hand-in, travel after the reward and both return spawns on a local
realm. Two other characters verified the initial locks.
