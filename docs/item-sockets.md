# Equipment sockets

Log in with `python -m wowcli --cmd play --interactive`. Run `inventory-state` to find the GUID of each stack of gems and of any gear in your bags. The commands below use example GUIDs.

```text
item-sockets chest
socket-gems chest 1=4611686018427388001 2=4611686018427388002
item-sockets chest
```

Use an equipment slot name such as `chest` or the GUID of a worn or carried item. Socket numbers start at 1. Omitted sockets keep their contents. Each selected socket consumes one gem from the listed stack. Use a different stack GUID for each socket in a single command. To take two gems from one stack, use separate commands or split the stack first.

An occupied socket requires `replace=1`, which destroys its existing gem. A color mismatch can deactivate the socket bonus. The realm enforces special socket types and gem restrictions.

`item_sockets` reports the socket colors, enchantment IDs and active bonus. Extracted 18414 client data supplies gem names and renders their effects at the current character level. `item_socket_result` reports `socketed` after the response from the realm matches the item and the gem count drops. It reports `rejected` with a reason when the realm sends a matching inventory error, or `unconfirmed` when confirmation times out. Check the item and inventory before retrying an unconfirmed request.

## Preview socket changes

```text
socket-gems chest 1=4611686018427388001 2=4611686018427388002 preview=1
socket-gems chest 2=4611686018427388003 preview=1
```

The `item_socket_result` event keeps the current sockets at the top level.
With `status=preview`, inspect `projection.sockets` for the proposed gem,
effect and color match. `insert` and `replace` each consume one gem from
`consume_guid` when executed. `keep` and `empty` leave that socket alone.
`replaced_sockets` lists the gems that would be destroyed.
A preview never consumes gems, even with `replace=1`.

`projection.socket_bonus.active` checks every original socket, including
the ones you leave alone. An extra prismatic socket does not count
toward this bonus. A hybrid gem matches either of its colors. Missing
local gem data can leave `matches` or the projected bonus null. The
realm still checks item and character restrictions. Omit `preview=1`
to send the request and add `replace=1` only for a deliberate replacement.

## Check gem limits

Inspect `projection.limits` before sending a socket request. `scope=item`
covers the sockets on a carried item. `scope=equipped` also includes
the other equipped slots. Only the proposed contents of the target
count. Replacing a gem removes its old contribution.

A `blocked` result lists the rule, ID, maximum, affected sockets and
other slots in `checks`. The predicted rejection code is 76 for a
conflict on one piece, 67 for the same unique gem elsewhere, or 75
for a shared category on another equipped piece. `unknown` means
information was missing for a relevant rule. `clear` covers these
limits only. Check the actual response after socketing.

On the isolated realm, both 69922 and 69923 belonged to category 148
with a maximum of one. The preview predicted 76 for inserting both into
leggings, then 75 for adding the second to worn gloves. Both codes
matched the realm. The gloves accepted the gem in a bag. Equipping
them alongside the leggings then returned 75.

## Live verification

On the local realm a paladin previewed a red gem alone in robe 86180.
The preview showed an inactive bonus. Inserting a red and a yellow gem
together activated the 120 Intellect bonus.
Replacing the yellow gem with a blue one removed the bonus. A green gem
restored it. Each preview left the bag and robe unchanged. The matching
equipment changes took Intellect from 1225 to 1345, back to 1225 and
again to 1345.

On an isolated 18414 realm, a regular level-90 priest filled both sockets in worn robes in one command and activated the socket bonus. A second command replaced one gem. A separate carried item accepted a gem by GUID and left its other socket empty. After logout and a new login, both items retained their gems and recorded bonus state.
