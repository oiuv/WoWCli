# Equipment sockets

Log in with `python -m wowcli --cmd play --interactive`. Run `inventory-state` to find the GUID of each stack of gems and of any gear in your bags. The commands below use example GUIDs.

```text
item-sockets chest
socket-gems chest 1=4611686018427388001 2=4611686018427388002
item-sockets chest
```

Use an equipment slot name such as `chest` or the GUID of a worn or carried item. Socket numbers start at 1. Omitted sockets keep their contents. Each selected socket consumes one gem from the listed stack. Use a different stack GUID for each socket in a single command. To take two gems from one stack, use separate commands or split the stack first.

An occupied socket requires `replace=1`, which destroys its existing gem. A color mismatch can deactivate the socket bonus. The realm enforces special socket types and gem restrictions.

`item_sockets` reports the socket colors, enchantment IDs and active bonus. Extracted 18414 client data supplies gem names and effect templates. Tokens such as `$k1` stand for values calculated from the character's level. `item_socket_result` reports `socketed` after the response from the realm matches the item and the gem count drops. It reports `rejected` with a reason when the realm sends a matching inventory error, or `unconfirmed` when confirmation times out. Check the item and inventory before retrying an unconfirmed request.

## Live verification

On an isolated 18414 realm, a regular level-90 priest filled both sockets in worn robes in one command and activated the socket bonus. A second command replaced one gem. A separate carried item accepted a gem by GUID and left its other socket empty. After logout and a new login, both items retained their gems and recorded bonus state.
