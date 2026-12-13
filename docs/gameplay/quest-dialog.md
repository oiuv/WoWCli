# Read a quest dialog

Use `quest-dialog` to select one quest at a visible giver. This opens
the real quest dialog. The realm can automatically add a quest during
selection. For a lookup without interacting, use `quest-info QUEST_ID`.

```text
quest-nearby 80
quest-list 206111 go=1
quest-dialog 206111 27726 go=1
quest-journal 27726
```

For an NPC omit `go=1`. Add `guid=GUID` to keep the [same giver](../quest-discovery.md#choose-a-particular-quest-giver)
across these commands. Use `wait=0` for an immediate search and
`timeout=S` for the whole interaction.

Read the `quest_dialog` result. A `details` response includes the
localized title, summary, story, objectives and rewards sent for the
current character. The rewards are a preview. Use the
[turn-in receipt](../quest-discovery.md#quest-journal-and-rewards)
to verify actual gains. Some quests open a `request_items` window
directly. A `rejected` result carries the realm's refusal. An
`unconfirmed` result means no matching answer was seen.

Check `added_to_log` and `quest_status` before sending `accept` or
`accept-go`. The client sends no acceptance packet for `quest-dialog`.
`auto_launched` is a display flag. It does not confirm acceptance.

## Listen for quest windows

The `quest_details` event also arrives when opening a giver, selecting
a quest or seeing a follow-up. Match both `giver_guid` and `quest`.
Area triggers can open a dialog with the player's own GUID. Explicit
party shares use a separate [invitation event](../quest-discovery.md#share-quests-with-the-group).

## Live check

On an isolated 18414 realm, the Hero's Call Board displayed 27726
without adding it to the journal. After `accept-go`, the same query
returned `already_on_quest` (13). Harlan Bagley showed objective
253166 for quest 333, requiring one item 2724. Opening item 1357
returned the item's own GUID for quest 26353. The map was consumed.

The second player accepted a party prompt for 27726 and shared 27727
back manually. The receiver got a manual invitation with distinct
sender and recipient GUIDs, accepted it and confirmed it in the journal.
