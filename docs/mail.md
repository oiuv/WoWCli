# Mail and attachments

Use `nearby 60 kind=go` to find a mailbox entry, then run `mail-list MAILBOX_ENTRY`.
The `mail_list` event includes message IDs, subjects, and attachment IDs and counts
for mail that has arrived.

Run `mail-take MAILBOX_ENTRY MAIL_ID ATTACHMENT_ID` at the mailbox to put an
attachment in your bags. Use the attachment ID from the message. If the message
has a cash-on-delivery charge, pass the exact copper amount as `cod=N`.

The `mail_take` event reports `taken` after the realm acknowledges the request
and the item count increases in the player's bags. For a refusal it includes the
mail error code and any inventory error. Use `mail-list` to refresh the inbox.

The attachment's `unlocked` field describes its item lock flag. The realm
confirms collection in a separate result.

## Live check

After cancelling a test auction, the character opened the Stormwind mailbox
(entry 197134). The client identified the returned attachment and claimed it.
The receipt's attachment list was empty and the original carried stack was
restored. Both observations persisted after login.

## Collect money

Run `mail-money MAILBOX_ENTRY MAIL_ID` to claim the copper shown on that message.
The `mail_money` event reports `taken` after the realm acknowledges the claim
and the player's copper balance increases by that amount.

## Live refund check

Cancelling a listing with a 250-copper bid generated a refund message. The
buyer used `mail-money` and verified that the balance returned to its value
before the bid.
