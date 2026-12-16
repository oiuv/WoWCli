# Chaos Bolt

Use Chaos Bolt as a Destruction Warlock to spend one Burning Ember on a
heavy hit. One Ember is 10 units in the displayed balance.

```text
chaos-bolt @target preview=1
chaos-bolt @target
```

Preview checks range, the estimated Ember cost, Backdraft, and any
active [Havoc](havoc.md) marks. With Pyroclasm, Chaos Bolt can spend three
Backdraft charges to shorten its cast. The result includes the realm's
initial cast time when received, the observed Backdraft charge change,
and the Ember balance reported on release.

To copy your Chaos Bolt, mark a different enemy with Havoc before casting.
A successful copy spends three Havoc charges. The result reports direct
damage separately for each target, including critical hits, and lists Havoc
charges before and after the cast.

## Live check

On a local build 18414 realm, an ordinary Destruction Warlock's unmodified
Chaos Bolt took three seconds and spent one Ember. Backdraft reduced the
reported cast time to 2.1 seconds and consumed three Backdraft charges.
At the same time, Havoc copied the hit to the marked enemy and used all
three of its charges. Both hits were critical, and the copied cast still
spent only one Ember.

With one Ember unit left, the client reported insufficient Embers before
sending a request.
