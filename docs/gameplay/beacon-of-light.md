# Beacon of Light

A Holy Paladin can mark a friendly target with Beacon of Light. Eligible
heals on other targets generate a separate healing event on the marked
target. The amount varies by the healing spell and active modifiers.

    beacon-of-light @party1 preview=1
    beacon-of-light @party1
    heal 635 @party2
    beacon-of-light status since=SEQUENCE wait=1

Use the returned `history_checkpoint` as `since` to see applications,
replacements, and the server's transfer healing events. Use
`last_sequence` to continue reading incrementally. The transfer entries
identify the recipient and healing amounts. Your normal healing commands
show the original heals in their own results.

Use `beacon-of-light @party2` to move the Beacon. The result reports
`replaced_guids` for previous markers whose removal was observed, and
`unconfirmed_previous_guids` when their removal could not be observed.
Running `beacon-of-light` without arguments shows the currently visible
marked targets and recent transfers.

## Live check

On a local build 18414 realm, Holy Light transferred 100%, Flash of
Light 50%, and Holy Radiance 15% of the observed healing on another
party member in the test. Moving Beacon removed the old aura and routed
the next transfer to the new target. Healing the marked target directly
produced just the original heal.
