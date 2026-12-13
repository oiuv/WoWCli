# Mail and attachments

Use `nearby 60 kind=go` to find a mailbox entry, then run `mail-list MAILBOX_ENTRY`.
The `mail_list` event includes message IDs, subjects, and attachment IDs and counts
for mail that has arrived.

Run `mail-take MAILBOX_ENTRY MAIL_ID ATTACHMENT_ID` at the mailbox to put an
attachment in your bags. Use the attachment ID from the message. If the message
has a cash-on-delivery charge, pass the exact copper amount as `cod=N`.

The `mail_take` event reports `taken` after the realm acknowledges the request,
the item count increases in the player's bags and any COD charge is deducted.
It reports the observed charge as `spent_copper`. A refusal includes the mail
error code and any inventory error. Use `mail-list` to refresh the inbox.

The attachment's `unlocked` field describes its item lock flag. The realm
confirms collection in a separate result.

## Use a mailbox NPC

A numeric mailbox entry selects a game object. Use `npc:ENTRY` instead
when a living NPC offers mail service. For example, approach Hopswift
on the Timeless Isle and run the following commands.

```text
gossip-open 73629
gossip-choose 0
mail-list npc:73629
```

Confirm that option 0 offers mail service in the current menu.
`gossip_choose` reports `window=mailbox` when the realm opens the window
for the same NPC. You can also address the NPC directly with `mail-list`.
The same address format works in any command that takes a mailbox entry.
Results identify `mailbox_kind` as `npc` or `go`. Copy, return and delete
previews keep the prefix in their confirmation commands.

In an isolated session, Hopswift and the Goldshire mailbox (142075)
returned the same four unread IDs and attachment counts. An attachment
blocked deletion. The preview for an empty message retained the NPC
address. The check left the inbox unchanged.

## Check unread mail

Run `mail-unread` anywhere. The realm returns up to three delivered,
unread sender previews. `preview_full` means the three slots are filled.
Open a mailbox for message IDs and the full subjects. `mail_arrived` can
also appear at login. Refresh the preview after a notification.

```text
mail-unread
mail-list 197134
mail-mark-read 197134 MAIL_ID
```

`mail-list` exposes `read` and leaves the flag alone. Marking a message
requires a nearby mailbox. The client reads the list again to verify the
same ID. `already_read` skips a duplicate request. If the result is
`unconfirmed`, refresh the list before retrying.

On an isolated 18414 realm, five delivered unread messages produced three
previews. A repeated mark sent no second request. After clearing the inbox's
unread flags, a delayed test message triggered a fresh arrival event and
appeared in the preview. All read flags persisted across login. The check
also compared the original messages, money and attachments.

## Live check

After cancelling a test auction, the character opened the Stormwind mailbox
(entry 197134). The client identified the returned attachment and claimed it.
The receipt's attachment list was empty and the original carried stack was
restored. Both observations persisted after login.

## Return a message

At the mailbox, find the message ID and preview the original sender,
subject, copper and remaining attachments. The preview includes a
confirmation command for an eligible message.

```text
mail-list 197134
mail-return 197134 MAIL_ID
mail-return 197134 MAIL_ID confirm=1
```

The client checks the sender's character name with the realm on each
request. A missing name yields `sender_unconfirmed`. Only regular
player mail is eligible. System messages, COD payments and previously
returned letters cannot be returned. `returned_to_sender` in the inbox
marks a returned message. Returning an unopened COD attachment does
not pay the sender.

`mail_return` reports `returned` after a matching server receipt and
a complete inbox refresh without the original ID. A partial inbox
or missing confirmation yields `unconfirmed`. Check the mailbox before
retrying. Delivery back to the original sender is a separate event and
cross-account items can take time to arrive.

On an isolated 18414 realm, an ordinary character returned 23 copper
to a player on another account. A second character on the sender's account
returned three Refreshing Spring Waters with a five-copper COD charge.
The recipient paid nothing. The sender logged back in and saw both new
message IDs, all 23 copper, all three waters and zero COD. Attempts to
return either letter again sent no request.

## Delete an empty message

```text
mail-list 197134
mail-delete 197134 MAIL_ID
mail-delete 197134 MAIL_ID confirm=1
```

Review the subject, read status, `has_text` and `copied` before deleting.
To keep the text, [save a letter](#save-a-letter) first. The preview
includes a confirmation command only when the message is empty. Even
with `confirm=1`, WoWCli checks the current inbox and stops at
`has_contents` for attachments, copper or COD. An ID outside the
returned list produces `not_listed`. Neither status sends a delete request.

`mail_delete` reports `deleted` after a matching acknowledgement and a
complete inbox refresh without the ID. For `unconfirmed`, inspect the
inbox again before retrying.

On an isolated 18414 realm, both returned messages above were protected
until the character claimed the copper and the water. After deletion and
relogin, all 23 copper and three waters remained with the character.
The unrelated system message and its attachment stayed in the inbox.

## Save a letter

```text
mail-list 197134
mail-copy 197134 MAIL_ID
mail-copy 197134 MAIL_ID confirm=1
item-read ITEM_GUID
```

At a mailbox, preview the subject and use the confirmation command to
save the body as a Plain Letter. This uses one bag slot. The client skips
messages with no text or template and messages already marked `copied`.
It reports `copied` only after a successful mail reply and exactly one new
letter GUID. If unconfirmed, inspect the mailbox and bags before retrying.

Run the returned `item-read` command anywhere. The realm stores the text
per item, so use its GUID or bag and slot to distinguish letters. A saved
letter returns a single page with a null page ID.

An isolated 18414 character saved two test letters at Stormwind mailbox
197134. Attempts to copy them twice stopped before sending a request.
The copy flags and each letter's distinct text survived a fresh login.

## Collect money

Run `mail-money MAILBOX_ENTRY MAIL_ID` to claim the copper shown on that message.
The `mail_money` event reports `taken` after the realm acknowledges the claim
and the player's copper balance increases by that amount.

## Live refund check

Cancelling a listing with a 250-copper bid generated a refund message. The
buyer used `mail-money` and verified that the balance returned to its value
before the bid.

## Send mail

Type commands like these in an interactive game session.

```text
mail-send 197134 Recipient "A delivery for you" body="Meet me at the inn." money=11
mail-send 197134 Recipient "Extra supplies" items=255:27,19:2
mail-send 197134 Recipient "Order for pickup" items=255:27 cod=5
```

Use `inventory-state` to find the bag and slot for an attachment. Each
position sends the whole stack. Use `item-split` first to send part of a
stack. A message holds up to 12 attachments and costs 30 copper per attached
stack, with a minimum postage of 30 copper. The `money` and `cod` options
take copper amounts. Choose `money` to enclose coins or `cod` to request
payment. A cash-on-delivery message requires at least one attachment.

The `mail_send` event reports the recipient, subject, postage, observed
amount spent and attachments. A `sent` result requires a realm acknowledgment,
the matching wallet change and the removal of the attached items from the
sender's bags. The realm can delay messages with items sent across accounts.
Check the recipient's mailbox before repeating an `unconfirmed` send.

## Live sending check

Two ordinary characters on different accounts exchanged a message in
Stormwind. The recipient saw the Chinese subject and body and collected the
11 enclosed copper. The sender paid 41 copper including postage. The realm
also rejected a separate attempt to send mail to the active character, and
the player's balance stayed the same.

Two characters on the same account tested a cash-on-delivery message sent
from Stormwind to Kharanos. The sender split two units of Refreshing Spring
Water into separate attachments and paid 60 copper in postage. The recipient
paid the requested 3 copper when collecting the first attachment and
collected the second without an additional charge. Both items and the
recipient's balance persisted after logging back in. The sender collected
the 3-copper payment from the resulting message.
